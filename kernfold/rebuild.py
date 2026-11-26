"""Top level: rebuild every kern lookup in a font and report the sizes."""

import io

import brotli
from fontTools.otlLib import builder as otl
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables import otBase

from . import build as B
from . import cost as C
from . import partition as P
from .extract import OutOfScope, kern_lookups, resolve_lookup
from .valuerec import make_minimal_records, pair_size, value_format

BROTLI_QUALITY = 11


class LookupReport(dict):
    """Per lookup sizes and structure, as a plain dict for easy JSON output."""


class FontReport(dict):
    pass


def _compressed(blobs):
    data = b"".join(blobs)
    if not data:
        return 0
    return len(brotli.compress(data, quality=BROTLI_QUALITY))


def _blobs(subtables, font):
    out = []
    for sub in subtables:
        writer = B.subtable_writer()
        sub.compile(writer, font)
        out.append(writer.getAllData())
    return out


def _shipped_size(lookup, subtables, font, extension):
    split, _sizes = B.lookup_size(subtables, font, extension=extension)
    whole = None
    try:
        writer = otBase.OTTableWriter(tableTag="GPOS")
        lookup.compile(writer, font)
        whole = len(writer.getAllData())
    except Exception:
        whole = None
    if whole is None:
        return split
    return min(split, whole)


FLAT_CHUNK_LIMIT = 60000


def _flat_chunks(pairs, order, limit=FLAT_CHUNK_LIMIT):
    """Split pairs into groups of first glyphs that each fit a 16 bit offset.

    A PairPos format 1 subtable addresses its PairSets with 16 bit offsets, so
    a large pair list has to be split across subtables. fontTools does this at
    font compile time through its overflow repair path; doing it up front here
    gives the baseline the same treatment without relying on that repair.
    """
    rows = {}
    for (first, second), value in pairs.items():
        rows.setdefault(first, {})[second] = value
    values = list(pairs.values())
    value_size = pair_size(value_format(values, 0), value_format(values, 1))
    chunks = []
    current = {}
    lengths = []
    for first in sorted(rows, key=lambda g: order[g]):
        row = rows[first]
        trial = lengths + [len(row)]
        gids = [order[g] for g in current] + [order[first]]
        if current and C.pairpos1_bytes(trial, gids, value_size) > limit:
            chunks.append(current)
            current, lengths = {}, []
        current[first] = row
        lengths.append(len(row))
    if current:
        chunks.append(current)
    return chunks


def _flat_baseline(pairs, font, order):
    """What a compiler emits when all it has is a pair list."""
    glyph_map = font.getReverseGlyphMap()
    subtables = []
    for chunk in _flat_chunks(pairs, order):
        records = {}
        for first, row in chunk.items():
            for second, value in row.items():
                records[(first, second)] = make_minimal_records(value)
        subtables.extend(otl.buildPairPosGlyphs(records, glyph_map))
    size, _sizes = B.lookup_size(subtables, font)
    return size, subtables


def table_sizes(font):
    """Compiled GPOS size, its brotli size and the whole file size.

    The font is written to memory and read back, so these are the sizes a
    consumer of the file would see, not a model of them. Measuring the whole
    GPOS table sidesteps any question about how the bytes of one lookup should
    be attributed when tables are shared.
    """
    try:
        buffer = io.BytesIO()
        font.save(buffer)
        data = buffer.getvalue()
        reader = TTFont(io.BytesIO(data), lazy=True)
        gpos = reader.reader["GPOS"]
        reader.close()
        return {
            "gpos_bytes": len(gpos),
            "gpos_brotli": len(brotli.compress(gpos, quality=BROTLI_QUALITY)),
            "file_bytes": len(data),
        }
    except Exception as exc:
        return {"gpos_bytes": None, "gpos_brotli": None, "file_bytes": None,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:80])}


def rebuild_font(path, out_path=None, log=None, optimizer_kwargs=None,
                 measure_tables=True):
    """Rebuild the kern lookups of one font.

    Returns a FontReport. When `out_path` is given the rebuilt font is written.
    """
    font = TTFont(path, fontNumber=0)
    order = font.getReverseGlyphMap()
    before_tables = table_sizes(font) if measure_tables else {}
    reports = []
    skipped = []
    for index, lookup, subtables, extension in kern_lookups(font):
        try:
            pairs = resolve_lookup(subtables)
        except OutOfScope as exc:
            skipped.append({"lookup": index, "reason": str(exc)})
            continue
        if not pairs:
            skipped.append({"lookup": index, "reason": "no effective pairs"})
            continue
        shipped = _shipped_size(lookup, subtables, font, extension)
        shipped_blobs = _blobs(subtables, font)
        flat_size, flat_subtables = _flat_baseline(pairs, font, order)
        flat_blobs = _blobs(flat_subtables, font)
        blocks = P.optimize(pairs, order, log=log, **(optimizer_kwargs or {}))
        new_subtables = B.build_subtables(blocks, order)
        ours, sizes = B.lookup_size(new_subtables, font)
        our_blobs = _blobs(new_subtables, font)
        info = P.describe(blocks)
        reports.append(
            LookupReport(
                lookup=index,
                pairs=len(pairs),
                first_glyphs=len({p[0] for p in pairs}),
                second_glyphs=len({p[1] for p in pairs}),
                shipped_bytes=shipped,
                shipped_subtables=len(subtables),
                flat_bytes=flat_size,
                flat_subtables=len(flat_subtables),
                kernfold_bytes=ours,
                shipped_brotli=_compressed(shipped_blobs),
                flat_brotli=_compressed(flat_blobs),
                kernfold_brotli=_compressed(our_blobs),
                model_bytes=info["model_bytes"],
                subtables=info["subtables"],
                class_matrices=info["class_matrices"],
                flat_blocks=info["flat_subtables"],
                largest_subtable=max(sizes, default=0),
            )
        )
        B.install(lookup, new_subtables, extension=sum(sizes) > C.OFFSET_LIMIT)
    after_tables = table_sizes(font) if (measure_tables and reports) else {}
    report = FontReport(
        path=path,
        tables_before=before_tables,
        tables_after=after_tables,
        lookups=reports,
        skipped=skipped,
        pairs=sum(r["pairs"] for r in reports),
        shipped_bytes=sum(r["shipped_bytes"] for r in reports),
        flat_bytes=sum(r["flat_bytes"] for r in reports),
        kernfold_bytes=sum(r["kernfold_bytes"] for r in reports),
        shipped_brotli=sum(r["shipped_brotli"] for r in reports),
        flat_brotli=sum(r["flat_brotli"] for r in reports),
        kernfold_brotli=sum(r["kernfold_brotli"] for r in reports),
    )
    if out_path and reports:
        font.save(out_path)
    font.close()
    return report
