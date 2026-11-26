"""Rebuild one font's kerning and show what the optimizer found.

    python examples/demo.py                      # picks a system font
    python examples/demo.py "C:/Windows/Fonts/cambriab.ttf"

Prints the three sizes for the same kerning data, the class structure kernfold
derived, a few witnesses proving the class count cannot be reduced, and the
result of resolving the rebuilt file again plus shaping it with HarfBuzz.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fontTools.ttLib import TTFont

from kernfold import partition as P
from kernfold import rebuild_font
from kernfold.classes import row_classes, verify_minimal
from kernfold.extract import kern_lookups, resolve_lookup
from kernfold.verify import compare_maps, harfbuzz_pairs, resolved_maps

CANDIDATES = [
    r"C:\Windows\Fonts\cambriab.ttf",
    r"C:\Windows\Fonts\constan.ttf",
    r"C:\Windows\Fonts\trebuc.ttf",
    r"C:\Windows\Fonts\verdana.ttf",
    "/System/Library/Fonts/Supplemental/Georgia.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
]


def pick_font(argv):
    if len(argv) > 1:
        return argv[1]
    for path in CANDIDATES:
        if os.path.exists(path):
            return path
    import matplotlib

    fallback = os.path.join(
        os.path.dirname(matplotlib.__file__), "mpl-data", "fonts", "ttf",
        "DejaVuSans.ttf",
    )
    if os.path.exists(fallback):
        return fallback
    raise SystemExit("pass a font path: python examples/demo.py FONT.ttf")


def main():
    path = pick_font(sys.argv)
    print("font: %s" % path)

    font = TTFont(path, lazy=True, fontNumber=0)
    order = font.getReverseGlyphMap()
    biggest = None
    for index, _lookup, subtables, _ext in kern_lookups(font):
        pairs = resolve_lookup(subtables)
        if biggest is None or len(pairs) > len(biggest[1]):
            biggest = (index, pairs)
    font.close()
    if biggest is None or not biggest[1]:
        raise SystemExit("this font has no GPOS pair kerning")
    index, pairs = biggest

    print()
    print("largest kern lookup: index %d, %d pairs, %d first glyphs, %d second glyphs"
          % (index, len(pairs), len({p[0] for p in pairs}), len({p[1] for p in pairs})))

    rows = {}
    for (first, second), value in pairs.items():
        rows.setdefault(first, {})[second] = value
    groups, _signatures = row_classes(rows)
    ok, witnesses, reason = verify_minimal(rows, groups, max_witnesses=64)
    print("distinct rows: %d classes over %d first glyphs (%s)"
          % (len(groups), len(rows), reason))
    print("largest class holds %d glyphs: %s"
          % (len(groups[0]), " ".join(groups[0][:12])
             + (" ..." if len(groups[0]) > 12 else "")))
    print("minimality witnesses (classes cannot merge further): %s" % ok)
    for first, second, glyph, left, right in witnesses[:3]:
        print("  %s and %s differ at %s: x advance %d against %d"
              % (first, second, glyph, left[2], right[2]))

    blocks = P.optimize(pairs, order)
    info = P.describe(blocks)
    print()
    print("subtables chosen: %d (%d class matrices, %d flat), largest %d bytes"
          % (info["subtables"], info["class_matrices"], info["flat_subtables"],
             info["largest_subtable"]))
    shapes = sorted((b["class_counts"] for b in blocks
                     if b["encoding"] == "fmt2"), reverse=True)[:5]
    print("biggest class matrices (class1 by class2): %s"
          % ", ".join("%d x %d" % s for s in shapes))

    workdir = tempfile.mkdtemp(prefix="kernfold-demo-")
    out_path = os.path.join(workdir, os.path.basename(path))
    report = rebuild_font(path, out_path=out_path)
    print()
    print("whole font, every kern lookup")
    print("  shipped       %8d bytes  (brotli %7d)"
          % (report["shipped_bytes"], report["shipped_brotli"]))
    print("  flat pairs    %8d bytes  (brotli %7d)"
          % (report["flat_bytes"], report["flat_brotli"]))
    print("  kernfold      %8d bytes  (brotli %7d)"
          % (report["kernfold_bytes"], report["kernfold_brotli"]))
    print("  smaller than shipped %.2fx, than flat pairs %.2fx"
          % (report["shipped_bytes"] / report["kernfold_bytes"],
             report["flat_bytes"] / report["kernfold_bytes"]))

    before = resolved_maps(path)
    after = resolved_maps(out_path)
    total = 0
    diffs = 0
    everything = set()
    for lookup_index, mapping in before.items():
        _ok, found = compare_maps(mapping, after.get(lookup_index, {}))
        total += len(mapping)
        diffs += len(found)
        everything.update(mapping)
    shaped = harfbuzz_pairs(path, out_path, everything, max_pairs=4000)
    print()
    print("verification")
    print("  pairs resolved again from the rebuilt file  %d, differences %d"
          % (total, diffs))
    print("  HarfBuzz comparisons across scripts %s      %d"
          % (",".join(shaped["scripts"]), shaped["compared"]))
    print("  comparisons carrying a non zero adjustment  %d"
          % shaped["nonzero_confirmed"])
    print("  mismatches                                  %d"
          % len(shaped["mismatches"]))
    print()
    print("rebuilt font written to %s" % out_path)


if __name__ == "__main__":
    main()
