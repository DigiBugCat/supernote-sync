# supernote-sync

Polls a Supernote Cloud `Inbox/` folder, transcribes each `.note` via Claude vision, drops the result into an Obsidian vault under `Projects/`, `Journal/`, `Meetings/`, or `Reference/`, and (optionally) deletes the source from Supernote so the device stays a clean scratchpad.

## Setup

```sh
cd ~/projects/supernote-sync
uv venv
uv sync
cp .env.example .env
# edit .env: SUPERNOTE_EMAIL, SUPERNOTE_PASSWORD, ANTHROPIC_API_KEY, OBSIDIAN_VAULT_PATH
```

## Run

Pull notes:
```sh
uv run supernote-sync sync                       # one-shot
uv run supernote-sync sync --watch --interval 300  # watch loop
```

Push a PDF to the device:
```sh
uv run supernote-sync push ./paper.pdf --to /Reading
```
Only `.pdf` is supported (Supernote renders PDFs natively and lets you annotate them; `.note` is proprietary and can't be synthesized). The destination folder must already exist on Supernote Cloud.

## Flow

1. `SupernoteClient.list_folder("/Inbox")` — list `.note` files via `sncloud`.
2. `render_pages(...)` — `supernotelib` rasterizes each page to PNG.
3. `categorize(...)` — Claude vision returns JSON: `{category, subfolder, filename, title, tags, markdown}`.
4. `write_note(...)` — markdown lands in `<vault>/<category>/<subfolder>/<filename>.md` with frontmatter.
5. If `SUPERNOTE_DELETE_AFTER_SYNC=true`, the original `.note` is deleted from Supernote Cloud.

State (so unchanged files aren't reprocessed) lives at `~/.supernote-sync/state.json`.

## Notes

- `sncloud` is unofficial; the field names in `supernote.py::list_folder` may need tweaking for your account's response shape — log a raw `ls()` once and adjust if needed.
- Categories are fixed (`Projects/Journal/Meetings/Reference`) but Claude is free to invent the sub-folder. Edit `CATEGORIES` in `categorize.py` to change.
- All notes in `/Inbox` are fair game; everything else on the device is left alone.
