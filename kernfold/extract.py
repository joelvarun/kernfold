"""Read a font's GPOS pair positioning lookups and resolve each one to an
exact pair map.

A lookup is resolved, not merely flattened. The OpenType shaping rule is that
a lookup's subtables are tried in order and the first one that matches the pair
wins, so a format 2 subtable whose class matrix holds a zero for a pair shadows
every later subtable for that pair. HarfBuzz implements exactly that, and so
does `resolve_lookup` below.
"""

from .valuerec import DeviceTablePresent, ZERO, read_pair


class OutOfScope(Exception):
    """Lookup uses a construct kernfold does not re-encode."""


def unwrap(lookup):
    """Return the lookup's subtables, following extension subtables."""
    if lookup.LookupType == 9:
        return [s.ExtSubTable for s in lookup.SubTable], True
    return list(lookup.SubTable), False


def is_pairpos(subtables):
    return bool(subtables) and all(
        s.__class__.__name__ == "PairPos" for s in subtables
    )


def kern_lookup_indices(gpos):
    """Lookup indices reached by any 'kern' feature record, in table order."""
    found = set()
    for record in gpos.FeatureList.FeatureRecord:
        if record.FeatureTag == "kern":
            found.update(record.Feature.LookupListIndex)
    return sorted(found)


def _read_format1(sub):
    rows = {}
    for glyph, pairset in zip(sub.Coverage.glyphs, sub.PairSet):
        row = {}
        for rec in pairset.PairValueRecord:
            row[rec.SecondGlyph] = read_pair(
                getattr(rec, "Value1", None), getattr(rec, "Value2", None)
            )
        rows[glyph] = row
    return ("fmt1", set(rows), rows)


def _read_format2(sub):
    cd1 = dict(sub.ClassDef1.classDefs)
    cd2 = dict(sub.ClassDef2.classDefs)
    matrix = {}
    for i, c1rec in enumerate(sub.Class1Record):
        for j, c2rec in enumerate(c1rec.Class2Record):
            value = read_pair(
                getattr(c2rec, "Value1", None), getattr(c2rec, "Value2", None)
            )
            if value != ZERO:
                matrix[(i, j)] = value
    by_class2 = {}
    for glyph, klass in cd2.items():
        by_class2.setdefault(klass, []).append(glyph)
    data = (cd1, cd2, matrix, sub.Class1Count, sub.Class2Count, by_class2)
    return ("fmt2", set(sub.Coverage.glyphs), data)


def resolve_lookup(subtables):
    """Effective non-zero pair map of one PairPos lookup.

    Returns a dict mapping (first glyph, second glyph) to an 8-tuple value.
    """
    try:
        parsed = []
        for sub in subtables:
            if sub.Format == 1:
                parsed.append(_read_format1(sub))
            elif sub.Format == 2:
                parsed.append(_read_format2(sub))
            else:
                raise OutOfScope("PairPos format %r" % (sub.Format,))
    except DeviceTablePresent as exc:
        raise OutOfScope("device table %s" % (exc,))

    candidates = set()
    for kind, coverage, data in parsed:
        if kind == "fmt1":
            for glyph, row in data.items():
                for second, value in row.items():
                    if value != ZERO:
                        candidates.add((glyph, second))
        else:
            cd1, cd2, matrix, c1count, c2count, by_class2 = data
            first_by_class = {}
            for glyph in coverage:
                first_by_class.setdefault(cd1.get(glyph, 0), []).append(glyph)
            for (i, j) in matrix:
                for first in first_by_class.get(i, ()):
                    for second in by_class2.get(j, ()):
                        candidates.add((first, second))

    effective = {}
    for pair in candidates:
        first, second = pair
        for kind, coverage, data in parsed:
            if first not in coverage:
                continue
            if kind == "fmt1":
                row = data[first]
                if second in row:
                    if row[second] != ZERO:
                        effective[pair] = row[second]
                    break
            else:
                cd1, cd2, matrix, c1count, c2count, _ = data
                klass1 = cd1.get(first, 0)
                klass2 = cd2.get(second, 0)
                if klass1 >= c1count or klass2 >= c2count:
                    continue
                value = matrix.get((klass1, klass2), ZERO)
                if value != ZERO:
                    effective[pair] = value
                break
    return effective


def kern_lookups(font):
    """Yield (index, lookup, subtables, is_extension) for kern PairPos lookups."""
    if "GPOS" not in font:
        return
    gpos = font["GPOS"].table
    if gpos.LookupList is None or gpos.FeatureList is None:
        return
    for index in kern_lookup_indices(gpos):
        lookup = gpos.LookupList.Lookup[index]
        subtables, extension = unwrap(lookup)
        if not is_pairpos(subtables):
            continue
        yield index, lookup, subtables, extension
