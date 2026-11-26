"""Verification. Two independent checks, both run by the benchmark.

1. Round trip: re-read the rebuilt font from disk and resolve its kern lookups
   with the same first match wins resolver used on the original. Every pair in
   the original map must be present with an identical value, and the rebuilt
   map must not contain any pair the original did not have.

2. HarfBuzz: shape the two glyphs of a pair with the original font and with the
   rebuilt font and compare the advance HarfBuzz reports. This checks the whole
   chain (compiled bytes, class lookup, subtable order) against the shaper that
   actually ships in browsers, for every pair whose glyphs are reachable from
   the character map.
"""

import uharfbuzz as hb
from fontTools.ttLib import TTFont

from .extract import kern_lookups, resolve_lookup

SHAPE_FEATURES = {
    "kern": True,
    "liga": False,
    "clig": False,
    "calt": False,
    "rlig": False,
    "dlig": False,
}


def resolved_maps(path):
    font = TTFont(path, lazy=True, fontNumber=0)
    out = {}
    for index, _lookup, subtables, _ext in kern_lookups(font):
        out[index] = resolve_lookup(subtables)
    font.close()
    return out


def compare_maps(before, after):
    """Return (ok, list of differences) for two resolved pair maps."""
    diffs = []
    for pair, value in before.items():
        got = after.get(pair)
        if got != value:
            diffs.append((pair, value, got))
    for pair, value in after.items():
        if pair not in before:
            diffs.append((pair, None, value))
    return not diffs, diffs


def reverse_cmap(path):
    font = TTFont(path, lazy=True, fontNumber=0)
    best = font.getBestCmap()
    font.close()
    out = {}
    for codepoint, name in sorted(best.items()):
        out.setdefault(name, codepoint)
    return out


class Shaper:
    def __init__(self, path):
        blob = hb.Blob.from_file_path(path)
        self.face = hb.Face(blob)
        self.font = hb.Font(self.face)

    def advance(self, cp1, cp2):
        buf = hb.Buffer()
        buf.add_codepoints([cp1, cp2])
        buf.guess_segment_properties()
        hb.shape(self.font, buf, SHAPE_FEATURES)
        infos = buf.glyph_infos
        if len(infos) != 2:
            return None
        positions = buf.glyph_positions
        return (
            infos[0].codepoint,
            infos[1].codepoint,
            positions[0].x_advance,
            positions[1].x_advance,
        )


def harfbuzz_check(path_before, path_after, pairs, limit=None):
    """Compare shaped advances for pairs reachable from the character map."""
    codepoints = reverse_cmap(path_before)
    before = Shaper(path_before)
    after = Shaper(path_after)
    checked = 0
    skipped = 0
    mismatches = []
    for first, second in pairs:
        cp1 = codepoints.get(first)
        cp2 = codepoints.get(second)
        if cp1 is None or cp2 is None:
            skipped += 1
            continue
        got_before = before.advance(cp1, cp2)
        got_after = after.advance(cp1, cp2)
        if got_before is None or got_after is None:
            skipped += 1
            continue
        if got_before[:2] != got_after[:2]:
            skipped += 1
            continue
        if got_before[2:] != got_after[2:]:
            mismatches.append(((first, second), got_before, got_after))
        checked += 1
        if limit and checked >= limit:
            break
    return {"checked": checked, "skipped": skipped, "mismatches": mismatches}


PUA_BASE = 0xF0000


def pua_probe(path):
    """Serialize a copy of the font whose character map reaches every glyph.

    Most kern pairs in a real font involve glyphs with no Unicode codepoint:
    small caps, old style figures and other alternates reachable only through
    GSUB. HarfBuzz shapes text, not glyph ids, so those pairs cannot be shaped
    directly. This builds an in memory copy with a format 12 character map that
    assigns every glyph a plane 15 private use codepoint, which leaves the
    glyph set and GPOS untouched but makes every pair shapeable.
    """
    import io

    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable

    font = TTFont(path, fontNumber=0)
    names = font.getGlyphOrder()
    mapping = {PUA_BASE + i: name for i, name in enumerate(names)}
    sub = CmapSubtable.newSubtable(12)
    sub.platformID = 3
    sub.platEncID = 10
    sub.format = 12
    sub.reserved = 0
    sub.length = 0
    sub.language = 0
    sub.nGroups = 0
    sub.cmap = mapping
    font["cmap"].tables = [sub]
    font["cmap"].tableVersion = 0
    buffer = io.BytesIO()
    font.save(buffer)
    font.close()
    return buffer.getvalue(), {name: PUA_BASE + i for i, name in enumerate(names)}


def kern_script_tags(path):
    """Script tags whose kern feature is registered, for shaping under each."""
    font = TTFont(path, lazy=True, fontNumber=0)
    tags = []
    try:
        gpos = font["GPOS"].table
        kern_indices = {
            i
            for i, record in enumerate(gpos.FeatureList.FeatureRecord)
            if record.FeatureTag == "kern"
        }
        for record in gpos.ScriptList.ScriptRecord:
            script = record.Script
            systems = [script.DefaultLangSys] + [
                r.LangSys for r in (script.LangSysRecord or [])
            ]
            for system in systems:
                if system and kern_indices.intersection(system.FeatureIndex):
                    tags.append(record.ScriptTag.strip())
                    break
    except Exception:
        pass
    font.close()
    return tags or ["DFLT"]


class BlobShaper:
    def __init__(self, data):
        self.face = hb.Face(hb.Blob(data))
        self.font = hb.Font(self.face)

    def shape(self, cp1, cp2, script):
        buf = hb.Buffer()
        buf.add_codepoints([cp1, cp2])
        buf.direction = "ltr"
        buf.language = "en"
        buf.set_script_from_ot_tag(script)
        hb.shape(self.font, buf, SHAPE_FEATURES)
        infos = buf.glyph_infos
        if len(infos) != 2:
            return None
        positions = buf.glyph_positions
        return (
            infos[0].codepoint,
            infos[1].codepoint,
            positions[0].x_advance,
            positions[0].y_advance,
            positions[1].x_advance,
            positions[1].y_advance,
        )


def harfbuzz_pairs(path_before, path_after, pairs, max_pairs=5000):
    """Shape every sampled pair under every script that registers kern.

    Returns counts of comparisons, of comparisons that carried a non zero
    adjustment, and any mismatch between the two fonts.
    """
    before_data, codepoints = pua_probe(path_before)
    after_data, _ = pua_probe(path_after)
    before = BlobShaper(before_data)
    after = BlobShaper(after_data)
    scripts = kern_script_tags(path_before)
    sample = sorted(pairs)
    if len(sample) > max_pairs:
        step = len(sample) / float(max_pairs)
        sample = [sample[int(i * step)] for i in range(max_pairs)]
    compared = 0
    nonzero = 0
    skipped = 0
    mismatches = []
    for first, second in sample:
        cp1 = codepoints.get(first)
        cp2 = codepoints.get(second)
        if cp1 is None or cp2 is None:
            skipped += 1
            continue
        for script in scripts:
            got_before = before.shape(cp1, cp2, script)
            got_after = after.shape(cp1, cp2, script)
            if got_before is None or got_after is None:
                skipped += 1
                continue
            if got_before[:2] != got_after[:2]:
                skipped += 1
                continue
            compared += 1
            if got_before[2:] != got_after[2:]:
                mismatches.append(((first, second), script, got_before, got_after))
            elif got_before[2] or got_before[4] or got_before[3] or got_before[5]:
                nonzero += 1
    return {
        "pairs_sampled": len(sample),
        "scripts": scripts,
        "compared": compared,
        "nonzero_confirmed": nonzero,
        "skipped": skipped,
        "mismatches": mismatches,
    }
