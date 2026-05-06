# Supernote `.note` Text Box Format — Findings

Reverse-engineered from 7 paired test files generated on a Supernote Nomad
(firmware `SN_FILE_VER_20230015`, device `N6`). Earlier OSS work (supernotelib,
walnut356's writeup) covered everything except the text-box machinery.

## What's actually in a "Text Box"

The `T` tool on the device does **not** create a separately-stored typed-text
element. It produces three artefacts in the page that all together represent
the box:

| Artefact | Where | What it does |
|---|---|---|
| Visible glyph | `MAINLAYER → LAYERBITMAP` (RATTA_RLE) | The pixels you see — the only source of truth for what's rendered |
| Anchor stroke | `TOTALPATH` (806-byte fixed stroke per box) | A placeholder stroke used by the iink engine; size doesn't change with content length |
| Recognition envelope | `RECOGNFILE` (ZIP) | MyScript iink BDOM template — re-populated by on-device OCR after the fact |

Plus four new keys on the page metadata:

- `PAGETEXTBOX: 1` — flag indicating this page contains at least one text box
- `DISABLE: x,y,w,h|x,y,w,h|...` — bbox per box (pixel coordinates), pipe-delimited
- `IDTABLE: 0` and `EXTERNALLINKINFO: 0` — present but empty in our corpus

And `STYLE_style_white:<offset>` is added to the file footer (a style block).

## Empirical evidence (sizes per fixture)

| Fixture | bitmap | strokes | TOTALPATH | DISABLE |
|---|---|---|---|---|
| 01-empty | 324 | 0 | none | none |
| 02-letter-a | 928 | 1 (806B) | 814 | `702,928,109,64\|` |
| 03-letter-b | 932 | 1 (806B) | 814 | `700,927,109,64\|` |
| 04-AB | 1474 | 1 (806B) | 814 | `700,927,109,64\|` |
| 05-A-moved | 928 | 1 (814B) | 822 | `1179,1659,109,64\|` |
| 06-A-bigger | 1426 | 1 (806B) | 814 | `702,928,193,113\|` |
| 07-A-and-B | 1538 | **2** (806B each) | 1624 | `702,928,109,64\|561,544,109,64\|` |

Read across:
- **Number of strokes in TOTALPATH = number of text boxes** (not characters).
- **Bitmap size grows with content**: more characters or larger font → bigger RLE.
- **Bbox is in pixel space** (canvas is 1404×1872 on Nomad). Larger font → wider bbox.
- **A vs B have identical RECOGNFILE ZIPs** — the iink envelope is generic; the differentiator is the bitmap.

## Practical implication for synthesis

To make a "Claude wrote a sheet of paper" `.note` file:

1. **Render text to a 1404×N grayscale bitmap** using PIL + a system font.
2. **RATTA_RLE-encode** the bitmap (we have supernotelib's decoder as a reference for the inverse).
3. **Copy a placeholder TOTALPATH stroke** (806 bytes) verbatim from any single-box fixture — its content doesn't depend on the rendered text.
4. **Copy a placeholder RECOGNFILE ZIP** from a fixture — same story.
5. **Set page metadata**: `PAGETEXTBOX:1`, `DISABLE:0,0,1404,N|`, the LAYERBITMAP/TOTALPATH/RECOGNFILE offsets.
6. **Assemble the file** with header, footer, and the standard layer/page kv blocks. Length-prefix everything.

The only non-trivial piece is the RATTA_RLE encoder. Everything else is byte-shuffling.

## What we did NOT figure out

- Whether typed text in a box can be edited after creation (suspect: no — the bitmap is the source of truth).
- The internal structure of the 806-byte placeholder stroke (we can use it opaquely).
- Whether the device runs OCR on synthesized boxes; if it does, the iink ZIP would be overwritten with real content on first sync.

## Source files

- `scripts/analyze.py` — the diff harness.
- `tests/fixtures/0[1-7]-*.note` — paired test corpus (gitignored; private).
