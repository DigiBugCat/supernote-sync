# supernote-sync

CLI for sending typed text to a Supernote tablet as a real `.note` text-box file.

## Setup

```sh
cd ~/projects/supernote-sync
uv venv
uv sync
cp .env.example .env
# edit .env: set SUPERNOTE_EMAIL and SUPERNOTE_PASSWORD
```

## Usage

```sh
# Send literal text
uv run supernote-sync send "Hello from Claude" --to /Inbox

# Send contents of a file
uv run supernote-sync send --file notes.txt --to /Inbox --name today.note

# Pipe from stdin
echo "piped text" | uv run supernote-sync send -

# List a folder on Supernote Cloud (sanity check that auth works)
uv run supernote-sync ls /Inbox
```

Options for `send`:

- `--to /Folder` — Supernote Cloud folder (must exist on the device)
- `--name foo.note` — filename on Supernote (default: `claude-YYYYMMDD-HHMMSS.note`)
- `--font-size 36` — text size in px
- `--position X,Y` — top-left pixel coordinate (page is 1404×1872)
- `--save-local path.note` — also save a local copy of the synthesized file

## How it works

`.note` files store typed text as a rasterized bitmap inside the
`MAINLAYER LAYERBITMAP` block (RATTA_RLE-encoded), with a fixed-size
"anchor stroke" in `TOTALPATH` and a generic MyScript iink ZIP envelope
in `RECOGNFILE`. The synthesizer:

1. Renders your text to a 1404×1872 grayscale page via PIL
2. Encodes it with `ratta_rle.py` (X2-series, lossless roundtrip)
3. Patches a bundled template fixture: swaps the bitmap, updates the
   `DISABLE` bbox to wrap the text, and shifts every offset in the file
   that pointed past the old bitmap (fixed-point iteration handles
   decimal-digit-boundary cascades)
4. Uploads the result via the unofficial `sncloud` client

See `docs/note-format-findings.md` for the full reverse-engineering writeup.
