"""CLI: send typed text to a Supernote as a real .note text-box file.

Examples:
    supernote-sync send "Hello from Claude" --to /Inbox
    supernote-sync send --file notes.txt --to /Inbox --name today.note
    echo "piped text" | supernote-sync send -
    supernote-sync ls /Inbox
"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import click

from .config import Config
from .supernote import SupernoteClient
from .synthesize import synthesize_textbox_note
from .watcher import mirror_once, mirror_loop

TEMPLATE = Path(__file__).parent / "templates" / "textbox.note"


@click.group()
@click.option("-v", "--verbose", is_flag=True)
@click.option("--api-base", default=None,
              help="Override Supernote API base URL (for Private Cloud). "
                   "Also reads SUPERNOTE_API_BASE.")
@click.option("--insecure", is_flag=True, help="Skip TLS verification (self-signed certs).")
@click.option("--ca-bundle", default=None, type=click.Path(exists=True, dir_okay=False),
              help="Path to a CA bundle file for verifying self-signed certs.")
@click.pass_context
def main(ctx: click.Context, verbose: bool, api_base: str | None,
         insecure: bool, ca_bundle: str | None) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    ctx.ensure_object(dict)
    ctx.obj["api_base_override"] = api_base
    ctx.obj["verify_override"] = False if insecure else (ca_bundle if ca_bundle else None)


def _client_from_ctx(ctx: click.Context) -> SupernoteClient:
    cfg = Config.from_env()
    api_base = ctx.obj.get("api_base_override") or cfg.api_base
    verify_override = ctx.obj.get("verify_override")
    verify = verify_override if verify_override is not None else cfg.verify_tls
    return SupernoteClient(cfg.email, cfg.password, api_base=api_base, verify_tls=verify)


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
@click.pass_context
def send(ctx: click.Context, text: str | None, file_path: Path | None, dest_folder: str,
         name: str | None, font_size: int, position: str, save_local: Path | None) -> None:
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

        client = _client_from_ctx(ctx)
        client.put(out_path, dest_folder)
        logging.info("Uploaded %s -> %s", name, dest_folder)


@main.command()
@click.argument("folder", default="/")
@click.pass_context
def ls(ctx: click.Context, folder: str) -> None:
    """List a folder on Supernote Cloud."""
    client = _client_from_ctx(ctx)
    files = client.list_folder(folder)
    if not files:
        click.echo(f"(no .note files in {folder})")
        return
    for f in files:
        click.echo(f"  {f.size:>8}  {f.updated_at}  {f.name}")


@main.command()
@click.argument("root", type=click.Path(file_okay=False, path_type=Path))
@click.option("--interval", default=5.0, show_default=True, type=float,
              help="Seconds between sync passes.")
@click.option("--once", is_flag=True,
              help="Run a single bidirectional pass and exit.")
@click.option("--allow-deletes", is_flag=True,
              help="Propagate local rm/mv as remote deletes (debounced).")
@click.option("--delete-debounce", default=3, show_default=True, type=int,
              help="Consecutive passes a local file must be missing before "
                   "remote deletion is propagated.")
@click.option("--audit-db-url", default=None,
              help="MariaDB DSN for Private Cloud (mysql://user:pass@host:3306/supernotedb). "
                   "Enables real-time D/U/R event propagation via f_file_action. "
                   "Also reads SUPERNOTE_AUDIT_DB_URL.")
@click.pass_context
def mirror(ctx: click.Context, root: Path, interval: float, once: bool,
           allow_deletes: bool, delete_debounce: int, audit_db_url: str | None) -> None:
    """Two-way mirror between ROOT and the Supernote Cloud tree.

    ROOT itself IS the full mirror — no subprefix. `<ROOT>/Inbox/foo.note`
    maps to `/Inbox/foo.note` on the device.

    State is kept in `<ROOT>/.supernote-sync/state.json`. Conflict policy
    is last-write-wins by mtime. Deletions are propagated only with
    `--allow-deletes`, after the file has been missing locally for
    `--delete-debounce` passes (to ride out volume hiccups).

    Designed to run as a sidecar; producers in the main container just
    write/read files under ROOT as if it were a local filesystem.
    """
    client = _client_from_ctx(ctx)
    audit = None
    audit_url = audit_db_url or os.environ.get("SUPERNOTE_AUDIT_DB_URL")
    if audit_url:
        from .audit import AuditClient
        cfg = Config.from_env()
        audit = AuditClient(audit_url, cfg.email)
    if once:
        pulled, pushed, deleted, audit_n = mirror_once(
            client, root, allow_deletes=allow_deletes,
            delete_debounce=delete_debounce, audit=audit,
        )
        click.echo(f"pulled {pulled}, pushed {pushed}, deleted {deleted}, audit-events {audit_n}")
    else:
        mirror_loop(client, root, interval=interval,
                    allow_deletes=allow_deletes, delete_debounce=delete_debounce,
                    audit=audit)


if __name__ == "__main__":
    main()
