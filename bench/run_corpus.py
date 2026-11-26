"""Rebuild every kerned font in a directory and record the sizes.

Usage:
    python bench/run_corpus.py --out bench/results.json
    python bench/run_corpus.py --fonts /usr/share/fonts --limit 20

For every font the script records three sizes for the same kerning data: the
lookup the vendor shipped, the lookup a compiler emits from a plain pair list,
and the lookup kernfold builds. It then verifies the rebuilt font by resolving
it again from disk and by shaping pairs with HarfBuzz.
"""

import argparse
import glob
import json
import os
import platform
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kernfold import rebuild_font
from kernfold.verify import compare_maps, harfbuzz_pairs, resolved_maps

DEFAULT_DIRS = {
    "Windows": [r"C:\Windows\Fonts"],
    "Darwin": ["/System/Library/Fonts", "/Library/Fonts"],
    "Linux": ["/usr/share/fonts"],
}


def font_paths(dirs):
    out = []
    for directory in dirs:
        for extension in ("ttf", "otf", "TTF", "OTF"):
            out.extend(glob.glob(os.path.join(directory, "**", "*." + extension),
                                 recursive=True))
    return sorted(set(out), key=lambda p: os.path.basename(p).lower())


def run_font(path, workdir, min_pairs, max_hb_pairs):
    name = os.path.basename(path)
    out_path = os.path.join(workdir, "rebuilt.ttf")
    started = time.time()
    report = rebuild_font(path, out_path=out_path)
    if report["pairs"] < min_pairs:
        return None
    before = resolved_maps(path)
    after = resolved_maps(out_path)
    pairs = set()
    roundtrip_ok = True
    diff_count = 0
    for index, mapping in before.items():
        ok, diffs = compare_maps(mapping, after.get(index, {}))
        roundtrip_ok = roundtrip_ok and ok
        diff_count += len(diffs)
        pairs.update(mapping)
    shaped = harfbuzz_pairs(path, out_path, pairs, max_pairs=max_hb_pairs)
    tables_before = report.get("tables_before") or {}
    tables_after = report.get("tables_after") or {}
    row = {
        "font": name,
        "path": path,
        "pairs": report["pairs"],
        "lookups": len(report["lookups"]),
        "skipped_lookups": report["skipped"],
        "shipped_bytes": report["shipped_bytes"],
        "flat_bytes": report["flat_bytes"],
        "kernfold_bytes": report["kernfold_bytes"],
        "shipped_brotli": report["shipped_brotli"],
        "flat_brotli": report["flat_brotli"],
        "kernfold_brotli": report["kernfold_brotli"],
        "subtables": sum(r["subtables"] for r in report["lookups"]),
        "class_matrices": sum(r["class_matrices"] for r in report["lookups"]),
        "flat_blocks": sum(r["flat_blocks"] for r in report["lookups"]),
        "model_bytes": sum(r["model_bytes"] for r in report["lookups"]),
        "gpos_before": tables_before.get("gpos_bytes"),
        "gpos_after": tables_after.get("gpos_bytes"),
        "gpos_brotli_before": tables_before.get("gpos_brotli"),
        "gpos_brotli_after": tables_after.get("gpos_brotli"),
        "file_before": tables_before.get("file_bytes"),
        "file_after": tables_after.get("file_bytes"),
        "roundtrip_ok": roundtrip_ok,
        "roundtrip_diffs": diff_count,
        "hb_compared": shaped["compared"],
        "hb_nonzero": shaped["nonzero_confirmed"],
        "hb_skipped": shaped["skipped"],
        "hb_mismatches": len(shaped["mismatches"]),
        "hb_scripts": shaped["scripts"],
        "seconds": round(time.time() - started, 2),
    }
    return row


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--fonts", action="append", default=None,
                        help="directory to scan, repeatable")
    parser.add_argument("--out", default="bench/results.json")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--min-pairs", type=int, default=200)
    parser.add_argument("--max-hb-pairs", type=int, default=4000)
    args = parser.parse_args(argv)

    dirs = args.fonts or DEFAULT_DIRS.get(platform.system(), ["/usr/share/fonts"])
    paths = font_paths(dirs)
    if args.limit:
        paths = paths[: args.limit]
    print("scanning %d font files in %s" % (len(paths), ", ".join(dirs)))

    rows, errors, empty = [], [], 0
    workdir = tempfile.mkdtemp(prefix="kernfold-")
    for path in paths:
        try:
            row = run_font(path, workdir, args.min_pairs, args.max_hb_pairs)
        except Exception as exc:
            errors.append({"font": os.path.basename(path), "error": "%s: %s"
                           % (type(exc).__name__, str(exc)[:160])})
            continue
        if row is None:
            empty += 1
            continue
        rows.append(row)
        print("%-34s pairs %7d  shipped %8d  flat %9d  kernfold %8d  "
              "verified %s  %5.1fs"
              % (row["font"], row["pairs"], row["shipped_bytes"], row["flat_bytes"],
                 row["kernfold_bytes"],
                 "yes" if row["roundtrip_ok"] and not row["hb_mismatches"] else "NO",
                 row["seconds"]))

    totals = {
        key: sum(r[key] for r in rows)
        for key in ("pairs", "shipped_bytes", "flat_bytes", "kernfold_bytes",
                    "shipped_brotli", "flat_brotli", "kernfold_brotli",
                    "subtables", "hb_compared", "hb_nonzero", "hb_mismatches",
                    "roundtrip_diffs")
    }
    for key in ("gpos_before", "gpos_after", "gpos_brotli_before",
                "gpos_brotli_after", "file_before", "file_after"):
        totals[key] = sum(r[key] for r in rows if r[key] is not None)
    totals["fonts"] = len(rows)
    totals["fonts_verified"] = sum(
        1 for r in rows if r["roundtrip_ok"] and not r["hb_mismatches"]
    )
    result = {
        "platform": platform.platform(),
        "dirs": dirs,
        "rows": rows,
        "totals": totals,
        "errors": errors,
        "fonts_without_kern": empty,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as handle:
        json.dump(result, handle, indent=1)

    print()
    print("fonts rebuilt         %d (%d fully verified)"
          % (totals["fonts"], totals["fonts_verified"]))
    print("kern pairs            %d" % totals["pairs"])
    print("shipped GPOS bytes    %d" % totals["shipped_bytes"])
    print("flat pair GPOS bytes  %d" % totals["flat_bytes"])
    print("kernfold GPOS bytes   %d" % totals["kernfold_bytes"])
    print("vs shipped            %.2fx smaller"
          % (totals["shipped_bytes"] / max(totals["kernfold_bytes"], 1)))
    print("vs flat pair list     %.2fx smaller"
          % (totals["flat_bytes"] / max(totals["kernfold_bytes"], 1)))
    print("brotli: shipped %d, flat %d, kernfold %d"
          % (totals["shipped_brotli"], totals["flat_brotli"],
             totals["kernfold_brotli"]))
    print("HarfBuzz comparisons  %d (%d carried a non zero adjustment), %d mismatches"
          % (totals["hb_compared"], totals["hb_nonzero"], totals["hb_mismatches"]))
    print("round trip differences %d" % totals["roundtrip_diffs"])
    print("GPOS table bytes      %d before, %d after (%.2fx)"
          % (totals["gpos_before"], totals["gpos_after"],
             totals["gpos_before"] / max(totals["gpos_after"], 1)))
    print("GPOS after brotli     %d before, %d after (%.2fx)"
          % (totals["gpos_brotli_before"], totals["gpos_brotli_after"],
             totals["gpos_brotli_before"] / max(totals["gpos_brotli_after"], 1)))
    print("font file bytes       %d before, %d after (%.1f KB saved)"
          % (totals["file_before"], totals["file_after"],
             (totals["file_before"] - totals["file_after"]) / 1024.0))
    print("errors %d, fonts without kern pairs %d" % (len(errors), empty))
    print("wrote %s" % args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
