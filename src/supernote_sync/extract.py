"""Render Supernote .note files to per-page PNG images."""
from pathlib import Path

import supernotelib as sn
from supernotelib.converter import ImageConverter


def render_pages(note_path: Path, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    notebook = sn.load_notebook(str(note_path))
    converter = ImageConverter(notebook)
    paths: list[Path] = []
    for i in range(notebook.get_total_pages()):
        img = converter.convert(i)
        page_path = out_dir / f"page_{i + 1:03d}.png"
        img.save(page_path)
        paths.append(page_path)
    return paths
