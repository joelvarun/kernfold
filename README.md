# kernfold

Rebuilds a font's GPOS kerning as the smallest exact PairPos encoding, then proves the rebuilt table kerns identically with HarfBuzz.

## The problem

Kerning is pair data: a value attached to an ordered pair of glyphs. OpenType does not store it that way. The format that fits a 200,000 pair table into tens of kilobytes is PairPos format 2, a dense matrix indexed by a class of the first glyph and a class of the second glyph. Those classes are an authoring artefact. They come from a feature file that a type designer wrote by hand, and no open tool derives them from the pair data.

Two things follow.

If all you have is pairs, you get the flat encoding. That is the case whenever kerning arrives as pairs rather than as hand written classes: a legacy `kern` table being upgraded to GPOS, a UFO with no kerning groups, kerning produced by a script or a model, or kerning read back out of a font you are subsetting. `fontTools.otlLib.builder.buildPairPosGlyphs` is the standard answer, and it emits one PairSet per first glyph, which is several times larger than the same kerning needs to be.

If you do have hand written classes, they were grouped for human convenience and the subtable split follows a convention rather than a byte count. Shipped fonts have slack in them for that reason, and the slack is not small.

In both cases nothing checks the result against a shaper. The usual test is that the text looks right.

## What it does

`kernfold` takes the kerning that is already in a font, forgets how it was stored, and stores it again as the smallest exact encoding it can find.

- **resolve.** Read every GPOS lookup reached by the `kern` feature and resolve it to an exact pair map. A lookup's subtables are tried in order and the first one that matches wins, so a zero cell in an early class matrix shadows every later subtable for that pair. Real fonts contain those shadows. `kernfold` implements the rule HarfBuzz implements, so the pair map it extracts is the kerning the shaper actually applies, not the union of what the tables contain.
- **classes.** Group first glyphs by identical rows and second glyphs by identical columns. This is the coarsest exact class partition and it comes with a minimality certificate (see below).
- **partition.** Split the first glyphs across several subtables with disjoint coverage, which is exact no matter what order a shaper tries them in. The split is chosen against an exact OpenType byte model: start with one block per distinct row, merge two blocks while merging pays for itself, then peel out rows that inflate a matrix into a subtable of their own.
- **build.** Emit real `otTables` PairPos subtables, format 2 matrices and format 1 flat subtables, wrapped in extension lookups when a lookup outgrows a 16 bit offset, and write the font.
- **verify.** Resolve the rebuilt file from disk again and compare every pair, then shape each pair with HarfBuzz in the original and the rebuilt font, under every script that registers `kern`, and compare the advances it reports.

## Why it is interesting

**The class derivation is provable, not heuristic.** Two first glyphs may share a class only if their rows agree on every second glyph, because the matrix would otherwise hand them the same value. So the partition induced by row equality is the unique coarsest valid one, every other valid assignment refines it, and no exact class encoding of the same pairs can use fewer classes. `kernfold` emits witnesses: for each pair of classes, a second glyph where the two rows disagree and the two values that disagree there.

**The bytes are in the split, not in the classes.** One matrix over every kerned glyph is dense and mostly zero. Real kerning is a handful of structured blocks plus a tail of one off exceptions, and finding that structure is where the size goes. Choosing the split is NP hard in general, so this part is a search, driven by a byte cost model accurate to a fraction of a percent of the compiled size.

**The baseline is real.** The comparison is not against a straw man encoder. It is against the table the font vendor shipped, built from hand written classes by commercial font tooling, and against what `fontTools` emits from the same pairs. The same kerning, three encodings, measured by compiling them.

**Verification reaches the pairs that matter.** Most kern pairs in a real font involve glyphs with no Unicode codepoint: small caps, old style figures, positional alternates reachable only through GSUB. HarfBuzz shapes text, so those pairs cannot be shaped directly. `kernfold` builds in memory copies of both fonts with a format 12 character map that gives every glyph a plane 15 private use codepoint, which leaves the glyph set and GPOS untouched and makes every pair shapeable.

## Architecture

[FigJam board: kernfold architecture](https://www.figma.com/board/rv3oKKGy6FXLIikezxyrVU)

The board shows the path from a font file to a rebuilt font: extraction and resolution of the kern lookups, the coarsest class partition with its witnesses, the cost driven block partition that feeds back into the byte model, the subtable builder, and the two verification paths that produce the size report.

Algorithm flow for one lookup:

```mermaid
graph TD
  A["Resolved pair map"] --> B["One block per distinct row"]
  B --> C["Candidate merges from shared second glyphs"]
  C --> D{"cost(A) + cost(B) + 2 > cost(A + B)?"}
  D -->|"yes"| E["Merge, recompute classes and cost"]
  D -->|"no"| F["Keep separate"]
  E --> C
  F --> G["Peel rows that inflate a matrix"]
  G --> H["Per block: class matrix or flat pairs, whichever is smaller"]
  H --> I["PairPos subtables, disjoint coverage"]
```

## Results

![Before vs After](docs/before_after.png)

The metric is bytes: the size of the GPOS lookups that hold a font's kern pairs, measured by compiling them, not by modelling them. Three encodings of exactly the same kerning are compared across the 80 kerned fonts installed on a Windows 11 machine, 5,633,839 pairs in total:

- **flat pair list**, the baseline: `fontTools.otlLib.builder.buildPairPosGlyphs`, which is what feaLib's `PairPosBuilder` falls back to for glyph pairs, split across subtables so each one fits a 16 bit offset. This is what you get when your input is pairs and nothing else.
- **shipped in the font**: the lookup the vendor actually ships, built from hand written kerning classes by commercial font tooling. Where a lookup can be measured two ways, the smaller of the two is used, so this baseline gets the benefit of the doubt.
- **kernfold**: the rebuilt lookup, with each subtable compiled on its own and no credit for sharing between subtables.

Totals across the 80 fonts: 3,779,942 bytes shipped against 2,292,256 bytes rebuilt, **1.65x smaller**, and **3.79x smaller** than the flat pair list at 8,678,876 bytes. kernfold is smaller than the shipped table on every one of the 80 fonts, with a median of 1.49x and a best case of 5.25x on `arial.ttf`.

End to end, with every other table in the font untouched, the GPOS tables of those fonts drop from 6,309,056 to 4,407,516 bytes (1.43x, 1.86 MB removed) and the font files from 84.0 MB to 82.1 MB.

After brotli the picture is weaker and should be read honestly. Across the corpus the compressed kerning drops from 930 KB to 728 KB, 1.28x, but on 17 of the 80 fonts the compressed table came out larger than the original: `arial.ttf` goes from 3,494 to 4,162 bytes. A flat pair list is repetitive and brotli eats the repetition, while a class matrix is already dense and leaves it less to do. If the font is delivered as woff2 and nothing else, the win is smaller and not universal. If it is installed, memory mapped, embedded, or served uncompressed, the raw number is the one you get.

| font | kern pairs | flat pair list | shipped | kernfold | vs shipped | vs flat |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| ebrimabd.ttf | 223373 | 808982 | 534188 | 303262 | 1.76x | 2.67x |
| ebrima.ttf | 201797 | 712550 | 457000 | 271780 | 1.68x | 2.62x |
| Gabriola.ttf | 742163 | 1056554 | 191998 | 146306 | 1.31x | 7.22x |
| calibril.ttf | 536954 | 727732 | 151382 | 76278 | 1.98x | 9.54x |
| calibrili.ttf | 425679 | 651664 | 133344 | 64996 | 2.05x | 10.03x |
| SansSerifCollection.ttf | 81993 | 96402 | 88840 | 65670 | 1.35x | 1.47x |
| calibri.ttf | 348366 | 435068 | 84626 | 56726 | 1.49x | 7.67x |
| calibrib.ttf | 337171 | 416076 | 79624 | 53316 | 1.49x | 7.80x |
| cambriab.ttf | 207231 | 299278 | 76880 | 55696 | 1.38x | 5.37x |
| constan.ttf | 59508 | 87268 | 75570 | 40518 | 1.87x | 2.15x |
| constanb.ttf | 59482 | 88858 | 74776 | 40170 | 1.86x | 2.21x |
| cambriaz.ttf | 227983 | 323446 | 73516 | 51878 | 1.42x | 6.23x |
| **all 80 fonts** | 5633839 | 8678876 | 3779942 | 2292256 | 1.65x | 3.79x |

Every number above is in `bench/results.json`, which also carries the verification counters:

- all 5,633,839 pairs were resolved again from the rebuilt files on disk, with **0 differences**
- **1,247,396 HarfBuzz comparisons** were made against the original fonts, under every script that registers the `kern` feature, 1,247,394 of them carrying a non zero adjustment, with **0 mismatches**
- the byte cost model the optimizer searches with lands within **0.157 percent** of the compiled size over the whole corpus
- the whole corpus, including rebuilding, writing and verifying each font, takes 570 seconds

## How to run it

```
pip install -r requirements.txt
```

Measure one font without writing anything:

```
python -m kernfold report "C:/Windows/Fonts/cambriab.ttf"
```

Rebuild a font and verify the result against the original:

```
python -m kernfold rebuild "C:/Windows/Fonts/cambriab.ttf" -o cambriab.kf.ttf --verify
```

Walk through one font, including the derived class structure and the minimality witnesses:

```
python examples/demo.py
python examples/demo.py /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf
```

Rerun the whole benchmark and redraw the chart. The font directory defaults to the system one for the platform:

```
python bench/run_corpus.py --out bench/results.json
python bench/run_corpus.py --fonts /usr/share/fonts --out bench/results.json
python bench/make_chart.py
```

Tests, including a round trip through a synthetic font built with `fontTools.fontBuilder` and a HarfBuzz comparison:

```
python -m unittest discover -s tests
```

## Example output

`python examples/demo.py` on a stock Windows install:

```
font: C:\Windows\Fonts\cambriab.ttf

largest kern lookup: index 0, 207162 pairs, 1764 first glyphs, 2058 second glyphs
distinct rows: 318 classes over 1764 first glyphs (coarsest)
largest class holds 71 glyphs: d dcroat dotlessi glyph01151 glyph01642 glyph01929 i iacute ibreve icircumflex idieresis igrave ...
minimality witnesses (classes cannot merge further): True
  d and a differ at uni01B4: x advance -54 against -65
  d and b differ at uni01B4: x advance -54 against -44
  d and glyph00265 differ at uni01B4: x advance -54 against 0

subtables chosen: 64 (40 class matrices, 24 flat), largest 14646 bytes
biggest class matrices (class1 by class2): 46 x 100, 24 x 64, 18 x 85, 18 x 57, 14 x 45

whole font, every kern lookup
  shipped          76880 bytes  (brotli   25678)
  flat pairs      299278 bytes  (brotli   38557)
  kernfold         55696 bytes  (brotli   19199)
  smaller than shipped 1.38x, than flat pairs 5.37x

verification
  pairs resolved again from the rebuilt file  207231, differences 0
  HarfBuzz comparisons across scripts armn,cyrl,grek,latn      16000
  comparisons carrying a non zero adjustment  16000
  mismatches                                  0
```

Read that top block as the structure of the font's kerning: 1,764 glyphs that kern, but only 318 distinct rows between them, and 71 of those glyphs behave exactly like `d`. The witnesses are the other half of the claim. `d` and `a` cannot share a class because they disagree at `uni01B4`, where one wants minus 54 and the other minus 65, so 318 is not a number the search arrived at, it is the smallest a class matrix can have.

`python -m kernfold report "C:/Windows/Fonts/verdana.ttf"`:

```
font            verdana.ttf
kern lookups    1
  lookup 0   pairs 19062   first glyphs 429   subtables 31   (21 class matrices, 10 flat)
kern pairs      19062
GPOS kern bytes
  shipped by the font      27114   brotli    8043
  flat pair list           30302   brotli    8093
  kernfold                 15186   brotli    5744
  smaller than shipped      1.79x  brotli   1.40x
  smaller than flat         2.00x  brotli   1.41x
```

## Limitations

- Lookups whose value records carry Device or VariationIndex tables are reported and left untouched. Variable font kerning deltas are out of scope.
- Each lookup is re-encoded on its own. Pairs shared between two lookups are stored twice, exactly as in the original.
- The class count inside a block is proved minimal. The split into blocks is a search with no global optimality proof, so the sizes here are an upper bound on what this encoding can do.
- Only GPOS is touched. A legacy `kern` table, if the font has one, is left alone.
- The byte model and the compiled size can differ slightly because fontTools shares identical subtables when it writes them. The benchmark records both and the gap is well under one percent.
- Rows that differ in only a few places still cost a full matrix row each. They could be merged if the differences were written into a flat subtable placed earlier in the lookup, which is exactly how a feature file expresses kerning exceptions. kernfold does not do this. A measurement on `cambriab.ttf` put the recoverable bytes in the low single digit percent once the blocks are already small, which is why it is not implemented.
- Compressed delivery is the weak case, see Results: on 17 of the 80 fonts the brotli size went up.
