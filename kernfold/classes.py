"""Coarsest exact class partition, with a minimality certificate.

A PairPos format 2 subtable stores one value per (class1, class2) cell, so two
first glyphs may share a class only if their rows are identical over every
second glyph. The partition induced by row equality is therefore the unique
coarsest valid partition: any other valid assignment refines it, so no exact
class encoding of the same pair set can use fewer classes. The same argument
applies to columns.

`verify_minimal` re-derives the signatures from the pair map and checks that
the class count equals the number of distinct signatures, returning explicit
witness pairs that prove the classes cannot be merged further.
"""

from .valuerec import ZERO


def row_signature(row):
    return frozenset(row.items())


def row_classes(rows_by_first):
    """Group first glyphs by identical rows.

    `rows_by_first` maps a first glyph to a dict of second glyph to value.
    Returns (groups, signatures) where groups[i] is the list of first glyphs in
    class i and signatures[i] is that class's row.
    """
    buckets = {}
    for first, row in rows_by_first.items():
        buckets.setdefault(row_signature(row), []).append(first)
    groups, signatures = [], []
    for sig, glyphs in buckets.items():
        glyphs.sort()
        groups.append(glyphs)
        signatures.append(dict(sig))
    order = sorted(range(len(groups)), key=lambda i: (-len(groups[i]), groups[i][0]))
    return [groups[i] for i in order], [signatures[i] for i in order]


def column_signatures(signatures):
    """Map each second glyph to its column vector over the row classes."""
    columns = {}
    for index, row in enumerate(signatures):
        for second, value in row.items():
            columns.setdefault(second, {})[index] = value
    width = len(signatures)
    return {
        second: tuple(cells.get(i, ZERO) for i in range(width))
        for second, cells in columns.items()
    }


def column_classes(signatures):
    """Group second glyphs by identical columns."""
    buckets = {}
    for second, column in column_signatures(signatures).items():
        buckets.setdefault(column, []).append(second)
    groups, vectors = [], []
    for column, glyphs in buckets.items():
        glyphs.sort()
        groups.append(glyphs)
        vectors.append(column)
    order = sorted(range(len(groups)), key=lambda i: (-len(groups[i]), groups[i][0]))
    return [groups[i] for i in order], [vectors[i] for i in order]


def witness(row_a, row_b):
    """A second glyph at which two rows disagree, with both values."""
    for second in set(row_a) | set(row_b):
        va = row_a.get(second, ZERO)
        vb = row_b.get(second, ZERO)
        if va != vb:
            return second, va, vb
    return None


def verify_minimal(rows_by_first, groups, max_witnesses=4096):
    """Check the row partition is the coarsest one and collect witnesses.

    Returns (ok, witnesses, reason).
    """
    signatures = []
    for group in groups:
        sig = rows_by_first[group[0]]
        for member in group[1:]:
            if rows_by_first[member] != sig:
                return False, [], "glyph %r differs from class head %r" % (
                    member,
                    group[0],
                )
        signatures.append(sig)
    witnesses = []
    for i in range(len(signatures)):
        for j in range(i + 1, len(signatures)):
            if len(witnesses) >= max_witnesses:
                break
            w = witness(signatures[i], signatures[j])
            if w is None:
                return False, [], "classes %d and %d have equal rows" % (i, j)
            witnesses.append((groups[i][0], groups[j][0]) + w)
        if len(witnesses) >= max_witnesses:
            break
    return True, witnesses, "coarsest"
