"""CLI: send typed text to a Supernote as a real .note text-box file.

Examples:
    supernote-sync send "Hello from Claude" --to /Inbox
    supernote-sync send --file notes.txt --to /Inbox --name today.note
    echo "piped text" | supernote-sync send -
    supernote-sync ls /Inbox
"""
from __future__ import annotations

import logging
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import click

from .config import Config
from .supernote import SupernoteClient
from .synthesize import synthesize_textbox_note

TEMPLATE = Path(__file__).parent / "templates" / "textbox.note"


@click.group()
@click.option("-v", "--verbose", is_flag=True)
def main(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@main.command()
@click.argument("text", required=False)
@click.option("--file", "file_path", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Read text from a file instead of an arg.")
@click.option("--to", "dest_folder", default="/", show_default=True,
              help="Supernote folder to upload into (must exist).")
@click.option("--name", "name", default=None,
              help="Filename on Supernote (default: timestamped).")
@click.option("--font-size", default=36, show_default=True, type=int)
@click.option("--position", default="100,100", show_default=True,
              help="Top-left pixel coordinate of the text, as 'X,Y' (1404x1872 page).")
@click.option("--save-local", type=click.Path(dir_okay=False, path_type=Path),
              help="Also save the synthesized .note locally at this path.")
def send(text: str | None, file_path: Path | None, dest_folder: str, name: str | None,
         font_size: int, position: str, save_local: Path | None) -> None:
    """Render TEXT into a real Supernote text-box .note file and upload it."""
    if text == "-" or (text is None and file_path is None):
        body = sys.stdin.read()
    elif file_path is not None:
        body = file_path.read_text(encoding="utf-8")
    else:
        body = text
    if not body.strip():
        raise click.UsageError("No text to send.")

    px, py = (int(s) for s in position.split(","))
    if name is None:
        name = f"claude-{datetime.now().strftime('%Y%m%d-%H%M%S')}.note"

    cfg = Config.from_env()
    with tempfile.TemporaryDirectory() as tmp:
        out_path = Path(tmp) / name
        synthesize_textbox_note(
            text=body,
            template_path=TEMPLATE,
            out_path=out_path,
            position=(px, py),
            font_size=font_size,
        )
        logging.info("Synthesized %s (%d bytes)", out_path.name, out_path.stat().st_size)
        if save_local:
            save_local.write_bytes(out_path.read_bytes())
            logging.info("Saved local copy to %s", save_local)

        client = SupernoteClient(cfg.email, cfg.password)
        client.put(out_path, dest_folder)
        logging.info("Uploaded %s -> %s on Supernote Cloud", name, dest_folder)


@main.command()
@click.argument("folder", default="/")
def ls(folder: str) -> None:
    """List a folder on Supernote Cloud."""
    cfg = Config.from_env()
    client = SupernoteClient(cfg.email, cfg.password)
    files = client.list_folder(folder)
    if not files:
        click.echo(f"(no .note files in {folder})")
        return
    for f in files:
        click.echo(f"  {f.size:>8}  {f.updated_at}  {f.name}")


if __name__ == "__main__":
    main()
