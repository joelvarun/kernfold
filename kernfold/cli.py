"""Command line interface.

    python -m kernfold report FONT
    python -m kernfold rebuild FONT -o OUT [--verify]
"""

import argparse
import json
import os
import sys

from .rebuild import rebuild_font
from .verify import compare_maps, harfbuzz_pairs, resolved_maps


def _ratio(before, after):
    if not after:
        return 0.0
    return before / float(after)


def _print_report(report):
    print("font            %s" % os.path.basename(report["path"]))
    print("kern lookups    %d" % len(report["lookups"]))
    for row in report["lookups"]:
        print("  lookup %-3d pairs %-7d first glyphs %-5d subtables %-4d "
              "(%d class matrices, %d flat)"
              % (row["lookup"], row["pairs"], row["first_glyphs"],
                 row["subtables"], row["class_matrices"], row["flat_blocks"]))
    for row in report["skipped"]:
        print("  lookup %-3d skipped: %s" % (row["lookup"], row["reason"]))
    print("kern pairs      %d" % report["pairs"])
    print("GPOS kern bytes")
    print("  shipped by the font   %8d   brotli %7d"
          % (report["shipped_bytes"], report["shipped_brotli"]))
    print("  flat pair list        %8d   brotli %7d"
          % (report["flat_bytes"], report["flat_brotli"]))
    print("  kernfold              %8d   brotli %7d"
          % (report["kernfold_bytes"], report["kernfold_brotli"]))
    print("  smaller than shipped  %8.2fx  brotli %6.2fx"
          % (_ratio(report["shipped_bytes"], report["kernfold_bytes"]),
             _ratio(report["shipped_brotli"], report["kernfold_brotli"])))
    print("  smaller than flat     %8.2fx  brotli %6.2fx"
          % (_ratio(report["flat_bytes"], report["kernfold_bytes"]),
             _ratio(report["flat_brotli"], report["kernfold_brotli"])))


def _verify(source, rebuilt, max_pairs):
    before = resolved_maps(source)
    after = resolved_maps(rebuilt)
    pairs = set()
    diffs = 0
    for index, mapping in before.items():
        ok, found = compare_maps(mapping, after.get(index, {}))
        diffs += len(found)
        pairs.update(mapping)
    shaped = harfbuzz_pairs(source, rebuilt, pairs, max_pairs=max_pairs)
    print("verification")
    print("  pairs resolved again from the rebuilt file  %d" % len(pairs))
    print("  differences                                 %d" % diffs)
    print("  HarfBuzz comparisons                        %d across scripts %s"
          % (shaped["compared"], ", ".join(shaped["scripts"])))
    print("  comparisons with a non zero adjustment      %d"
          % shaped["nonzero_confirmed"])
    print("  HarfBuzz mismatches                         %d"
          % len(shaped["mismatches"]))
    return diffs == 0 and not shaped["mismatches"]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="kernfold")
    sub = parser.add_subparsers(dest="command", required=True)

    report_cmd = sub.add_parser("report", help="measure without writing a font")
    report_cmd.add_argument("font")
    report_cmd.add_argument("--json", action="store_true")

    rebuild_cmd = sub.add_parser("rebuild", help="write a font with rebuilt kerning")
    rebuild_cmd.add_argument("font")
    rebuild_cmd.add_argument("-o", "--out", required=True)
    rebuild_cmd.add_argument("--verify", action="store_true")
    rebuild_cmd.add_argument("--max-verify-pairs", type=int, default=4000)
    rebuild_cmd.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    out = getattr(args, "out", None)
    report = rebuild_font(args.font, out_path=out)
    if args.json:
        print(json.dumps(report, indent=1))
    else:
        _print_report(report)
    if getattr(args, "verify", False):
        if not report["lookups"]:
            print("verification skipped: no kern pairs")
            return 0
        ok = _verify(args.font, out, args.max_verify_pairs)
        if not ok:
            print("VERIFICATION FAILED")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
