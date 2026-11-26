"""Exact byte cost of the OpenType tables kernfold emits.

Every formula here is the on-disk size defined by the OpenType spec, with the
smaller of the two available formats chosen the way fontTools chooses it. The
optimizer searches with these formulas; the benchmark reports sizes measured by
actually compiling the tables, and `bench/run_corpus.py` records the gap.
"""


def _ranges(sorted_items):
    """Number of runs of consecutive ids carrying equal payload."""
    n = 1
    prev_id, prev_val = sorted_items[0]
    for gid, val in sorted_items[1:]:
        if gid != prev_id + 1 or val != prev_val:
            n += 1
        prev_id, prev_val = gid, val
    return n


def coverage_bytes(gids):
    """Coverage table: format 1 is a glyph list, format 2 is a range list."""
    ids = sorted(gids)
    if not ids:
        return 4
    items = [(i, 0) for i in ids]
    return min(4 + 2 * len(ids), 4 + 6 * _ranges(items))


def classdef_bytes(class_of):
    """ClassDef table over a dict of glyph id to non-zero class."""
    if not class_of:
        return 4
    items = sorted(class_of.items())
    lo, hi = items[0][0], items[-1][0]
    fmt1 = 6 + 2 * (hi - lo + 1)
    fmt2 = 4 + 6 * _ranges(items)
    return min(fmt1, fmt2)


def pairpos1_bytes(row_lengths, gids, value_size):
    """PairPos format 1: a PairSet per first glyph."""
    body = sum(2 + (2 + value_size) * n for n in row_lengths)
    return 10 + 2 * len(row_lengths) + body + coverage_bytes(gids)


def pairpos2_bytes(class1_count, class2_count, cd1_bytes, cd2_bytes, gids, value_size):
    """PairPos format 2: a dense class1 by class2 matrix."""
    matrix = class1_count * class2_count * value_size
    return 16 + cd1_bytes + cd2_bytes + matrix + coverage_bytes(gids)


def lookup_bytes(subtable_sizes, extension=False):
    """Lookup table header plus its subtable offsets.

    Subtable offsets are 16 bit, so a lookup whose subtables do not fit in
    64 KB has to be wrapped in extension subtables (8 bytes each).
    """
    n = len(subtable_sizes)
    head = 6 + 2 * n
    if extension:
        return head + 8 * n + sum(subtable_sizes)
    return head + sum(subtable_sizes)


OFFSET_LIMIT = 0xFFFF
