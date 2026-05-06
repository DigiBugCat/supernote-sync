"""CLI entry point: `supernote-sync` or `python -m supernote_sync`."""
import logging
import time

import click

from .config import Config
from .pipeline import sync_once


@click.command()
@click.option("--watch", is_flag=True, help="Loop forever, polling at --interval seconds.")
@click.option("--interval", default=300, show_default=True, help="Seconds between polls when --watch.")
@click.option("-v", "--verbose", is_flag=True)
def main(watch: bool, interval: int, verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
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


if __name__ == "__main__":
    main()
