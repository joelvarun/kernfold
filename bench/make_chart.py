"""Draw docs/before_after.png from bench/results.json.

    python bench/make_chart.py
"""

import argparse
import json
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SOFT = "#52514e"
GRID = "#dedcd5"
SHIPPED = "#2a78d6"
FLAT = "#eb6834"
KERNFOLD = "#1baf7a"
KB = 1024.0


def kb(value):
    return value / KB


def label_bars(axes, bars, values, color):
    span = axes.get_xlim()[1]
    for bar, value in zip(bars, values):
        width = bar.get_width()
        inside = width > span * 0.32
        axes.text(
            width - span * 0.012 if inside else width + span * 0.012,
            bar.get_y() + bar.get_height() / 2,
            "%.0f" % kb(value) if value >= 1024 else "%.1f" % kb(value),
            va="center",
            ha="right" if inside else "left",
            fontsize=7.5,
            color=SURFACE if inside else color,
            fontweight="bold" if inside else "normal",
        )


def tidy(axes):
    axes.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        axes.spines[side].set_visible(False)
    axes.spines["bottom"].set_color(GRID)
    axes.xaxis.grid(True, color=GRID, linewidth=0.8)
    axes.set_axisbelow(True)
    axes.tick_params(colors=INK_SOFT, labelsize=8, length=0)


def per_font_panel(axes, rows, count):
    rows = sorted(rows, key=lambda r: -r["shipped_bytes"])[:count][::-1]
    names = [os.path.splitext(r["font"])[0][:19] for r in rows]
    shipped = [r["shipped_bytes"] for r in rows]
    ours = [r["kernfold_bytes"] for r in rows]
    positions = range(len(rows))
    height = 0.38
    upper = axes.barh([p + height / 2 + 0.015 for p in positions], [kb(v) for v in shipped],
                      height=height, color=SHIPPED, label="shipped in the font")
    lower = axes.barh([p - height / 2 - 0.015 for p in positions], [kb(v) for v in ours],
                      height=height, color=KERNFOLD, label="kernfold")
    axes.set_yticks(list(positions))
    axes.set_yticklabels(names, fontsize=8.5, color=INK)
    axes.set_xlabel("GPOS kerning bytes (KB)", fontsize=8.5, color=INK_SOFT)
    axes.set_xlim(0, kb(max(shipped)) * 1.22)
    tidy(axes)
    label_bars(axes, upper, shipped, SHIPPED)
    label_bars(axes, lower, ours, KERNFOLD)
    axes.legend(loc="lower right", bbox_to_anchor=(0.86, 0.005), frameon=False,
                fontsize=8.5, labelcolor=INK, handlelength=1.1)
    axes.set_title(
        "Per font: the kerning table the vendor shipped, re encoded",
        fontsize=10.5, color=INK, loc="left", pad=10,
    )
    for index, row in enumerate(rows):
        axes.text(
            axes.get_xlim()[1] * 0.99, index,
            "%.2fx" % (row["shipped_bytes"] / float(row["kernfold_bytes"])),
            ha="right", va="center", fontsize=8, color=INK_SOFT,
        )
    axes.text(
        axes.get_xlim()[1] * 0.99, len(rows) - 0.42, "shipped / kernfold",
        ha="right", va="bottom", fontsize=7.5, color=INK_SOFT,
    )


def totals_panel(axes, totals, keys, title, note):
    labels = ["flat pair list", "shipped in the font", "kernfold"]
    colors = [FLAT, SHIPPED, KERNFOLD]
    values = [totals[k] for k in keys]
    positions = [2, 1, 0]
    bars = axes.barh(positions, [kb(v) for v in values], height=0.56, color=colors)
    axes.set_xlim(0, kb(max(values)) * 1.3)
    axes.set_yticks(positions)
    axes.set_yticklabels(labels, fontsize=8.5, color=INK)
    tidy(axes)
    axes.set_xlabel(note, fontsize=8.5, color=INK_SOFT)
    span = axes.get_xlim()[1]
    for bar, value, color in zip(bars, values, colors):
        width = bar.get_width()
        inside = width > span * 0.4
        axes.text(
            width - span * 0.015 if inside else width + span * 0.015,
            bar.get_y() + bar.get_height() / 2,
            "%.0f KB" % kb(value),
            va="center", ha="right" if inside else "left", fontsize=8,
            color=SURFACE if inside else color,
            fontweight="bold" if inside else "normal",
        )
    axes.set_title(title, fontsize=10, color=INK, loc="left", pad=8)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", default="bench/results.json")
    parser.add_argument("--out", default="docs/before_after.png")
    parser.add_argument("--fonts", type=int, default=12)
    args = parser.parse_args(argv)

    with open(args.results) as handle:
        data = json.load(handle)
    rows = data["rows"]
    totals = data["totals"]

    figure = plt.figure(figsize=(12.6, 7.4), dpi=170, facecolor=SURFACE)
    grid = GridSpec(2, 2, width_ratios=[1.45, 1.0], height_ratios=[1, 1],
                    left=0.115, right=0.985, top=0.80, bottom=0.115,
                    wspace=0.30, hspace=0.52)
    left = figure.add_subplot(grid[:, 0])
    upper_right = figure.add_subplot(grid[0, 1])
    lower_right = figure.add_subplot(grid[1, 1])

    per_font_panel(left, rows, args.fonts)
    totals_panel(
        upper_right, totals,
        ("flat_bytes", "shipped_bytes", "kernfold_bytes"),
        "All %d fonts: bytes in the font file" % totals["fonts"],
        "GPOS kerning bytes (KB)",
    )
    totals_panel(
        lower_right, totals,
        ("flat_brotli", "shipped_brotli", "kernfold_brotli"),
        "All %d fonts: the same bytes after brotli" % totals["fonts"],
        "brotli compressed kerning bytes (KB)",
    )

    figure.text(
        0.055, 0.945,
        "Same kerning, smaller table: %d GPOS kern pairs across %d fonts"
        % (totals["pairs"], totals["fonts"]),
        fontsize=15, color=INK, fontweight="bold", ha="left",
    )
    figure.text(
        0.055, 0.905,
        "kernfold re encodes each kern lookup. Every pair was resolved again "
        "from the rebuilt file and %d HarfBuzz comparisons were run: %d differences, "
        "%d mismatches."
        % (totals["hb_compared"], totals["roundtrip_diffs"], totals["hb_mismatches"]),
        fontsize=9.5, color=INK_SOFT, ha="left",
    )
    figure.text(
        0.055, 0.030,
        "Lower is better. Totals: %.2fx smaller than the shipped tables, "
        "%.2fx smaller than a flat pair list; after brotli %.2fx and %.2fx. "
        "Numbers come from bench/results.json."
        % (totals["shipped_bytes"] / float(totals["kernfold_bytes"]),
           totals["flat_bytes"] / float(totals["kernfold_bytes"]),
           totals["shipped_brotli"] / float(totals["kernfold_brotli"]),
           totals["flat_brotli"] / float(totals["kernfold_brotli"])),
        fontsize=8.5, color=INK_SOFT, ha="left",
    )

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    figure.savefig(args.out, facecolor=SURFACE)
    print("wrote %s" % args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
