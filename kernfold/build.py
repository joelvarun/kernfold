"""Emit real otTables PairPos subtables from the optimizer's blocks."""

from fontTools.ttLib.tables import otBase, otTables as ot

from .cost import OFFSET_LIMIT
from .classes import column_classes
from .valuerec import ZERO, make_record


def _sorted_by_gid(glyphs, order):
    return sorted(glyphs, key=lambda g: order[g])


def build_format1(block, order):
    rows = {}
    for row, group in zip(block["rows"], block["glyphs"]):
        for glyph in group:
            rows[glyph] = row
    fmt1, fmt2 = block["formats"]
    sub = ot.PairPos()
    sub.Format = 1
    sub.ValueFormat1 = fmt1
    sub.ValueFormat2 = fmt2
    coverage = _sorted_by_gid(rows, order)
    sub.Coverage = ot.Coverage()
    sub.Coverage.glyphs = coverage
    sub.PairSet = []
    for glyph in coverage:
        pairset = ot.PairSet()
        pairset.PairValueRecord = []
        for second in _sorted_by_gid(rows[glyph], order):
            value = rows[glyph][second]
            record = ot.PairValueRecord()
            record.SecondGlyph = second
            record.Value1 = make_record(value, 0, fmt1)
            record.Value2 = make_record(value, 1, fmt2)
            pairset.PairValueRecord.append(record)
        pairset.PairValueCount = len(pairset.PairValueRecord)
        sub.PairSet.append(pairset)
    sub.PairSetCount = len(sub.PairSet)
    return sub


def build_format2(block, order):
    rows = block["rows"]
    glyph_groups = block["glyphs"]
    fmt1, fmt2 = block["formats"]
    class1_count = len(rows)
    biggest = max(range(class1_count), key=lambda i: len(glyph_groups[i]))
    class_of_row = {}
    index = 1
    for i in range(class1_count):
        if i == biggest:
            class_of_row[i] = 0
        else:
            class_of_row[i] = index
            index += 1
    row_of_class = {k: i for i, k in class_of_row.items()}

    groups, vectors = column_classes(rows)
    sub = ot.PairPos()
    sub.Format = 2
    sub.ValueFormat1 = fmt1
    sub.ValueFormat2 = fmt2
    sub.Coverage = ot.Coverage()
    sub.Coverage.glyphs = _sorted_by_gid(
        [g for group in glyph_groups for g in group], order
    )
    sub.ClassDef1 = ot.ClassDef()
    sub.ClassDef1.classDefs = {
        glyph: class_of_row[i]
        for i in range(class1_count)
        if class_of_row[i] != 0
        for glyph in glyph_groups[i]
    }
    sub.ClassDef2 = ot.ClassDef()
    sub.ClassDef2.classDefs = {
        glyph: j + 1 for j, group in enumerate(groups) for glyph in group
    }
    sub.Class1Count = class1_count
    sub.Class2Count = len(groups) + 1
    sub.Class1Record = []
    for klass in range(class1_count):
        row_index = row_of_class[klass]
        record = ot.Class1Record()
        record.Class2Record = []
        for klass2 in range(sub.Class2Count):
            cell = ot.Class2Record()
            value = ZERO if klass2 == 0 else vectors[klass2 - 1][row_index]
            cell.Value1 = make_record(value, 0, fmt1)
            cell.Value2 = make_record(value, 1, fmt2)
            record.Class2Record.append(cell)
        sub.Class1Record.append(record)
    return sub


def build_subtables(blocks, order):
    out = []
    for block in blocks:
        if block["encoding"] == "fmt2":
            out.append(build_format2(block, order))
        else:
            out.append(build_format1(block, order))
    return out


class _LookupTypeSink:
    """Absorbs the LookupType back reference a subtable writes to its parent.

    A PairPos subtable is normally compiled by its Lookup, which supplies that
    reference. Compiling one subtable on its own needs a stand in.
    """

    def setValue(self, value):
        self.value = value


def subtable_writer():
    return otBase.OTTableWriter(
        localState={"LookupType": _LookupTypeSink()}, tableTag="GPOS"
    )


def compile_size(subtable, font):
    """Bytes a single subtable occupies, including everything it points at."""
    writer = subtable_writer()
    subtable.compile(writer, font)
    return len(writer.getAllData())


def lookup_size(subtables, font, extension=None):
    """Lookup header plus subtables, each subtable compiled on its own.

    Compiling subtables separately denies both the original and the rebuilt
    lookup any credit for sharing tables between subtables, which keeps the
    comparison in the benchmark symmetric.
    """
    sizes = [compile_size(s, font) for s in subtables]
    body = sum(sizes)
    if extension is None:
        extension = body > OFFSET_LIMIT
    head = 6 + 2 * len(sizes)
    if extension:
        head += 8 * len(sizes)
    return head + body, sizes


def wrap_extension(subtables):
    wrapped = []
    for sub in subtables:
        ext = ot.ExtensionPos()
        ext.Format = 1
        ext.ExtensionLookupType = 2
        ext.ExtSubTable = sub
        wrapped.append(ext)
    return wrapped


def install(lookup, subtables, extension=False):
    """Replace a lookup's subtables in place."""
    if extension:
        lookup.LookupType = 9
        lookup.SubTable = wrap_extension(subtables)
    else:
        lookup.LookupType = 2
        lookup.SubTable = subtables
    lookup.SubTableCount = len(lookup.SubTable)
    return lookup
