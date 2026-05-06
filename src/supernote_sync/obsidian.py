"""Write categorized notes into an Obsidian vault."""
from datetime import datetime
from pathlib import Path

from .categorize import Categorized


def write_note(vault: Path, note: Categorized, source_name: str) -> Path:
    folder = vault / note.category
    if note.subfolder:
        sub = note.subfolder
        if sub.startswith(note.category + "/"):
            sub = sub[len(note.category) + 1:]
        folder = folder / sub
    folder.mkdir(parents=True, exist_ok=True)

    path = folder / f"{note.filename}.md"
    if path.exists():
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = folder / f"{note.filename}-{ts}.md"

    fm_lines = [
        "---",
        f"title: {note.title}",
        f"created: {datetime.now().isoformat(timespec='seconds')}",
        f"source: supernote/{source_name}",
    ]
    if note.tags:
        fm_lines.append("tags:")
        fm_lines.extend(f"  - {t}" for t in note.tags)
    fm_lines.append("---")
    fm_lines.append("")

    body = "\n".join(fm_lines) + note.markdown.rstrip() + "\n"
    path.write_text(body, encoding="utf-8")
    return path
