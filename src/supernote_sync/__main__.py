"""CLI: `supernote-sync sync` (pull) and `supernote-sync push` (upload PDFs)."""
import logging
import time
from pathlib import Path

import click

from .config import Config
from .pipeline import sync_once
from .supernote import SupernoteClient


@click.group()
@click.option("-v", "--verbose", is_flag=True)
def main(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@main.command()
@click.option("--watch", is_flag=True, help="Loop forever, polling at --interval seconds.")
@click.option("--interval", default=300, show_default=True, help="Seconds between polls when --watch.")
def sync(watch: bool, interval: int) -> None:
    """Pull .note files from Supernote and sort into Obsidian."""
    cfg = Config.from_env()
    while True:
        try:
            n = sync_once(cfg)
            logging.info("Sync done; processed %d files", n)
        except Exception:
            logging.exception("Sync failed")
        if not watch:
            break
        time.sleep(interval)


@main.command()
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--to", "dest_folder", default="/", show_default=True,
              help="Supernote folder to upload into (must already exist).")
def push(file: Path, dest_folder: str) -> None:
    """Push a local PDF to Supernote Cloud."""
    if file.suffix.lower() != ".pdf":
        raise click.UsageError(f"Only .pdf files are supported (got {file.suffix or 'no extension'})")
    cfg = Config.from_env()
    client = SupernoteClient(cfg.supernote_email, cfg.supernote_password)
    client.put(file, dest_folder)
    logging.info("Uploaded %s → %s", file.name, dest_folder)


if __name__ == "__main__":
    main()
