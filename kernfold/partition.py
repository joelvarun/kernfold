"""Partition the first glyphs into subtables, then encode each subtable.

One class matrix over every kerned glyph is dense and wasteful: real kerning is
a few structured blocks (uppercase against punctuation, lowercase against
lowercase) plus a tail of one-off exceptions. Splitting the first glyphs across
several subtables with disjoint coverage is exact regardless of order, because
each first glyph is then handled by exactly one subtable.

Choosing the split is the hard part. kernfold starts from the coarsest row
partition (one block per distinct row, which is the finest useful split) and
merges blocks while merging pays for itself under the byte cost model, then
peels rows back out of blocks they inflate.
"""

from . import cost as C
from .classes import column_classes, row_classes
from .valuerec import ZERO, pair_size, value_format

SUBTABLE_OVERHEAD = 2
DEFAULT_MAX_SUBTABLE = 60000


def _value_size(rows):
    values = [v for row in rows for v in row.values()]
    if not values:
        return 0, (0, 0)
    fmt1 = value_format(values, 0)
    fmt2 = value_format(values, 1)
    return pair_size(fmt1, fmt2), (fmt1, fmt2)


def make_block(rows, glyph_groups, order):
    """Build a block from parallel lists of row classes and glyph groups."""
    block = {"rows": rows, "glyphs": glyph_groups}
    block["support"] = set()
    for row in rows:
        block["support"].update(row)
    vsize, formats = _value_size(rows)
    block["vsize"] = vsize
    block["formats"] = formats
    block["gids"] = [order[g] for group in glyph_groups for g in group]
    _score(block, order)
    return block


def _score(block, order):
    rows, glyph_groups = block["rows"], block["glyphs"]
    vsize = block["vsize"]
    gids = block["gids"]
    row_lengths = [len(rows[i]) for i, group in enumerate(glyph_groups) for _ in group]
    flat = C.pairpos1_bytes(row_lengths, gids, vsize)
    groups, _vectors = column_classes(rows)
    class1 = len(rows)
    class2 = len(groups) + 1
    biggest = max(range(class1), key=lambda i: len(glyph_groups[i]))
    cd1 = {}
    index = 1
    for i in range(class1):
        if i == biggest:
            continue
        for glyph in glyph_groups[i]:
            cd1[order[glyph]] = index
        index += 1
    cd2 = {}
    for j, group in enumerate(groups):
        for glyph in group:
            cd2[order[glyph]] = j + 1
    matrix = C.pairpos2_bytes(
        class1, class2, C.classdef_bytes(cd1), C.classdef_bytes(cd2), gids, vsize
    )
    block["class_counts"] = (class1, class2)
    block["flat_bytes"] = flat
    block["matrix_bytes"] = matrix
    if matrix <= flat:
        block["encoding"] = "fmt2"
        block["cost"] = matrix
    else:
        block["encoding"] = "fmt1"
        block["cost"] = flat
    return block["cost"]


def _merge(a, b, order):
    return make_block(a["rows"] + b["rows"], a["glyphs"] + b["glyphs"], order)


def _candidates(blocks, fanout):
    index = {}
    for position, block in enumerate(blocks):
        for second in block["support"]:
            index.setdefault(second, []).append(position)
    shared = {}
    for positions in index.values():
        if len(positions) > 600:
            positions = positions[:600]
        for i, left in enumerate(positions):
            for right in positions[i + 1 : i + 1 + fanout]:
                key = (left, right)
                shared[key] = shared.get(key, 0) + 1
    scored = []
    for (left, right), count in shared.items():
        small = min(len(blocks[left]["support"]), len(blocks[right]["support"]))
        scored.append((-count / small, -count, left, right))
    scored.sort()
    return scored


def optimize(pairs, order, fanout=6, max_rounds=40, max_subtable=DEFAULT_MAX_SUBTABLE,
             budget=20000, peel_rounds=2, log=None):
    """Return a list of blocks covering `pairs` with disjoint first glyphs."""
    rows_by_first = {}
    for (first, second), value in pairs.items():
        if value != ZERO:
            rows_by_first.setdefault(first, {})[second] = value
    if not rows_by_first:
        return []
    groups, signatures = row_classes(rows_by_first)
    blocks = [make_block([signatures[i]], [groups[i]], order) for i in range(len(groups))]

    for round_index in range(max_rounds):
        scored = _candidates(blocks, fanout)
        taken = set()
        merged = 0
        for _rank, _count, left, right in scored[:budget]:
            if left in taken or right in taken:
                continue
            a, b = blocks[left], blocks[right]
            width = len(a["rows"]) + len(b["rows"])
            span = len(a["support"] | b["support"]) + 1
            if width * span > 4_000_000:
                continue
            candidate = _merge(a, b, order)
            if candidate["cost"] > max_subtable:
                continue
            if a["cost"] + b["cost"] + SUBTABLE_OVERHEAD > candidate["cost"]:
                blocks[left] = candidate
                blocks[right] = None
                taken.add(left)
                taken.add(right)
                merged += 1
        blocks = [b for b in blocks if b is not None]
        if log:
            log("merge round %d: %d blocks, %d bytes, %d merges"
                % (round_index, len(blocks), total_bytes(blocks), merged))
        if not merged:
            break

    for round_index in range(peel_rounds):
        moved = _peel(blocks, order, max_subtable)
        if log:
            log("peel round %d: %d blocks, %d bytes, %d rows moved"
                % (round_index, len(blocks), total_bytes(blocks), moved))
        if not moved:
            break
    return blocks


def _peel(blocks, order, max_subtable):
    """Move row classes that inflate a matrix into a flat subtable."""
    moved = 0
    for position in range(len(blocks)):
        block = blocks[position]
        if block["encoding"] != "fmt2" or len(block["rows"]) < 3:
            continue
        best = None
        for i in range(len(block["rows"])):
            rows = block["rows"][:i] + block["rows"][i + 1 :]
            glyphs = block["glyphs"][:i] + block["glyphs"][i + 1 :]
            kept = make_block(rows, glyphs, order)
            peeled = make_block([block["rows"][i]], [block["glyphs"][i]], order)
            gain = block["cost"] - kept["cost"] - peeled["cost"] - SUBTABLE_OVERHEAD
            if gain > 0 and (best is None or gain > best[0]):
                best = (gain, kept, peeled)
        if best is not None and best[1]["cost"] <= max_subtable:
            blocks[position] = best[1]
            blocks.append(best[2])
            moved += 1
    return moved


def total_bytes(blocks, extension=False):
    return C.lookup_bytes([b["cost"] for b in blocks], extension=extension)


def describe(blocks):
    matrices = [b for b in blocks if b["encoding"] == "fmt2"]
    flats = [b for b in blocks if b["encoding"] == "fmt1"]
    return {
        "subtables": len(blocks),
        "class_matrices": len(matrices),
        "flat_subtables": len(flats),
        "model_bytes": total_bytes(blocks),
        "largest_subtable": max([b["cost"] for b in blocks], default=0),
    }
