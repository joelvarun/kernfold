"""Correctness tests. Run with: python -m unittest discover -s tests"""

import io
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fontTools.fontBuilder import FontBuilder
from fontTools.otlLib import builder as otl
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import otTables as ot

from kernfold import build as B
from kernfold import cost as C
from kernfold import partition as P
from kernfold.classes import row_classes, verify_minimal, witness
from kernfold.extract import kern_lookups, resolve_lookup
from kernfold.valuerec import ZERO, make_minimal_records

LETTERS = [chr(c) for c in range(ord("A"), ord("Z") + 1)] + [
    chr(c) for c in range(ord("a"), ord("z") + 1)
]


def make_font(names):
    builder = FontBuilder(1000, isTTF=True)
    order = [".notdef"] + list(names)
    builder.setupGlyphOrder(order)
    builder.setupCharacterMap({0xE000 + i: name for i, name in enumerate(names)})
    empty = TTGlyphPen(None).glyph()
    builder.setupGlyf({name: empty for name in order})
    builder.setupHorizontalMetrics({name: (600, 0) for name in order})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": "Kernfold Test", "styleName": "Regular"})
    builder.setupOS2()
    builder.setupPost()
    return builder.font


def attach_gpos(font, subtables):
    lookup = otl.buildLookup(subtables)
    lookup_list = ot.LookupList()
    lookup_list.Lookup = [lookup]
    lookup_list.LookupCount = 1
    feature = ot.Feature()
    feature.FeatureParams = None
    feature.LookupListIndex = [0]
    feature.LookupCount = 1
    record = ot.FeatureRecord()
    record.FeatureTag = "kern"
    record.Feature = feature
    feature_list = ot.FeatureList()
    feature_list.FeatureRecord = [record]
    feature_list.FeatureCount = 1
    langsys = ot.LangSys()
    langsys.LookupOrder = None
    langsys.ReqFeatureIndex = 0xFFFF
    langsys.FeatureIndex = [0]
    langsys.FeatureCount = 1
    script = ot.Script()
    script.DefaultLangSys = langsys
    script.LangSysRecord = []
    script.LangSysCount = 0
    script_record = ot.ScriptRecord()
    script_record.ScriptTag = "DFLT"
    script_record.Script = script
    script_list = ot.ScriptList()
    script_list.ScriptRecord = [script_record]
    script_list.ScriptCount = 1
    gpos = ot.GPOS()
    gpos.Version = 0x00010000
    gpos.ScriptList = script_list
    gpos.FeatureList = feature_list
    gpos.LookupList = lookup_list
    table = newTable("GPOS")
    table.table = gpos
    font["GPOS"] = table
    return font


def save_and_reload(font):
    buffer = io.BytesIO()
    font.save(buffer)
    buffer.seek(0)
    return TTFont(buffer)


def structured_pairs(seed=7, lefts=40, rights=30, classes=5):
    """A pair map with genuine class structure plus a few exceptions."""
    random.seed(seed)
    names = LETTERS[: max(lefts, rights)]
    left_class = {name: i % classes for i, name in enumerate(names[:lefts])}
    right_class = {name: i % classes for i, name in enumerate(names[:rights])}
    table = [[random.choice([0, -40, -25, 15]) for _ in range(classes)]
             for _ in range(classes)]
    pairs = {}
    for left, li in left_class.items():
        for right, ri in right_class.items():
            value = table[li][ri]
            if value:
                pairs[(left, right)] = (0, 0, value, 0, 0, 0, 0, 0)
    for _ in range(12):
        left = random.choice(names[:lefts])
        right = random.choice(names[:rights])
        pairs[(left, right)] = (0, 0, random.choice([-77, 91]), 0, 0, 0, 0, 0)
    return names, pairs


def single_block_inputs(pairs):
    rows = {}
    for (first, second), value in pairs.items():
        rows.setdefault(first, {})[second] = value
    groups, signatures = row_classes(rows)
    return signatures, groups


class ClassTests(unittest.TestCase):
    def test_identical_rows_share_a_class(self):
        rows = {"A": {"V": 1}, "B": {"V": 1}, "C": {"V": 2}}
        groups, signatures = row_classes(rows)
        self.assertEqual(len(groups), 2)
        self.assertIn(["A", "B"], [sorted(g) for g in groups])
        ok, witnesses, reason = verify_minimal(rows, groups)
        self.assertTrue(ok, reason)
        self.assertTrue(witnesses)

    def test_witness_reports_the_differing_glyph(self):
        found = witness({"V": 1}, {"V": 2})
        self.assertEqual(found[0], "V")
        self.assertIsNone(witness({"V": 1}, {"V": 1}))

    def test_partition_covers_every_first_glyph_once(self):
        names, pairs = structured_pairs()
        order = {name: i + 1 for i, name in enumerate(names)}
        blocks = P.optimize(pairs, order)
        covered = [g for b in blocks for group in b["glyphs"] for g in group]
        self.assertEqual(len(covered), len(set(covered)))
        self.assertEqual(set(covered), {p[0] for p in pairs})

    def test_partition_is_not_worse_than_one_matrix(self):
        names, pairs = structured_pairs()
        order = {name: i + 1 for i, name in enumerate(names)}
        blocks = P.optimize(pairs, order)
        single = P.make_block(*single_block_inputs(pairs), order)
        self.assertLessEqual(P.total_bytes(blocks), single["cost"] + 8)


class CostTests(unittest.TestCase):
    def test_model_matches_compiled_size(self):
        names, pairs = structured_pairs()
        font = make_font(names)
        order = font.getReverseGlyphMap()
        blocks = P.optimize(pairs, order)
        subtables = B.build_subtables(blocks, order)
        for block, subtable in zip(blocks, subtables):
            real = B.compile_size(subtable, font)
            self.assertLessEqual(abs(real - block["cost"]), max(4, real * 0.02))

    def test_coverage_prefers_ranges_when_dense(self):
        self.assertEqual(C.coverage_bytes(list(range(100, 200))), 10)
        self.assertEqual(C.coverage_bytes(list(range(100, 200, 2))), 4 + 2 * 50)


class RoundTripTests(unittest.TestCase):
    def rebuild(self, names, pairs):
        font = make_font(names)
        order = font.getReverseGlyphMap()
        records = {p: make_minimal_records(v) for p, v in pairs.items()}
        flat = otl.buildPairPosGlyphs(records, order)
        attach_gpos(font, flat)
        reloaded = save_and_reload(font)
        resolved = {}
        for _index, _lookup, subtables, _ext in kern_lookups(reloaded):
            resolved.update(resolve_lookup(subtables))
        flat_bytes, _sizes = B.lookup_size(flat, font)
        blocks = P.optimize(resolved, order)
        subtables = B.build_subtables(blocks, order)
        rebuilt = save_and_reload(attach_gpos(make_font(names), subtables))
        after = {}
        for _index, _lookup, subs, _ext in kern_lookups(rebuilt):
            after.update(resolve_lookup(subs))
        ours, _sizes = B.lookup_size(subtables, font)
        return resolved, after, flat_bytes, ours

    def test_pairs_survive_a_round_trip(self):
        names, pairs = structured_pairs()
        before, after, flat_bytes, ours = self.rebuild(names, pairs)
        self.assertEqual(before, pairs)
        self.assertEqual(before, after)
        self.assertLess(ours, flat_bytes)

    def test_zero_values_are_not_emitted(self):
        names, pairs = structured_pairs()
        pairs[("A", "A")] = ZERO
        before, after, _flat, _ours = self.rebuild(names, pairs)
        self.assertNotIn(("A", "A"), before)
        self.assertNotIn(("A", "A"), after)

    def test_shadowing_zero_cell_wins(self):
        """A zero in an earlier class matrix hides a later flat pair."""
        names = LETTERS[:6]
        font = make_font(names)
        order = font.getReverseGlyphMap()
        matrix = otl.buildPairPosClassesSubtable(
            {(frozenset(["A"]), frozenset(["B"])): (None, None)}, order
        )
        flat = otl.buildPairPosGlyphsSubtable(
            {("A", "B"): make_minimal_records((0, 0, -50, 0, 0, 0, 0, 0))}, order
        )
        attach_gpos(font, [matrix, flat])
        reloaded = save_and_reload(font)
        resolved = {}
        for _index, _lookup, subtables, _ext in kern_lookups(reloaded):
            resolved.update(resolve_lookup(subtables))
        self.assertEqual(resolved, {})


class ShaperTests(unittest.TestCase):
    def test_harfbuzz_sees_the_same_advances(self):
        import tempfile

        from kernfold.verify import harfbuzz_pairs

        names, pairs = structured_pairs()
        font = make_font(names)
        order = font.getReverseGlyphMap()
        records = {p: make_minimal_records(v) for p, v in pairs.items()}
        attach_gpos(font, otl.buildPairPosGlyphs(records, order))
        directory = tempfile.mkdtemp(prefix="kernfold-test-")
        source = os.path.join(directory, "before.ttf")
        target = os.path.join(directory, "after.ttf")
        font.save(source)
        blocks = P.optimize(pairs, order)
        rebuilt = attach_gpos(make_font(names), B.build_subtables(blocks, order))
        rebuilt.save(target)
        result = harfbuzz_pairs(source, target, set(pairs))
        self.assertEqual(result["mismatches"], [])
        self.assertGreater(result["nonzero_confirmed"], 0)


if __name__ == "__main__":
    unittest.main()
