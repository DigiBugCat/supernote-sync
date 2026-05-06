"""End-to-end sync pipeline: Supernote Cloud → Claude → Obsidian."""
import json
import logging
import tempfile
from pathlib import Path

from .categorize import categorize
from .config import Config
from .extract import render_pages
from .obsidian import write_note
from .supernote import SupernoteClient

log = logging.getLogger(__name__)


def _load_state(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def _save_state(path: Path, state: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2))


def sync_once(cfg: Config) -> int:
    client = SupernoteClient(cfg.supernote_email, cfg.supernote_password)
    state = _load_state(cfg.state_path)

    files = client.list_folder(cfg.inbox_folder)
    log.info("Found %d .note files in %s", len(files), cfg.inbox_folder)

    processed = 0
    for f in files:
        key = str(f.id)
        if state.get(key) == f.updated_at:
            continue

        log.info("Processing %s", f.name)
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            note_path = tmpdir / f.name
            client.download(f, note_path)

            pages = render_pages(note_path, tmpdir / "pages")
            if not pages:
                log.warning("No pages rendered for %s; skipping", f.name)
                continue

            result = categorize(cfg.anthropic_api_key, pages)
            written = write_note(cfg.vault_path, result, f.name)
            log.info("Wrote %s", written)

        if cfg.delete_after_sync:
            client.delete(f)
            log.info("Deleted %s from Supernote", f.name)
            state.pop(key, None)
        else:
            state[key] = f.updated_at

        _save_state(cfg.state_path, state)
        processed += 1

    return processed
