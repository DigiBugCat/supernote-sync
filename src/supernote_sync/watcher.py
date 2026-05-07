"""Bidirectional mirror between a local directory and the Supernote Cloud.

Subdirectories under the mirror root map 1:1 to remote folders. State lives
in `<root>/.supernote-sync/state.json` and tracks per-file (id, remote
update_time, local mtime, local relative path, missing-pass counter).

Supports `--allow-deletes` for true filesystem semantics: when a file goes
missing locally for `--delete-debounce` consecutive passes, the remote is
deleted. Off by default — a transient volume hiccup shouldn't nuke remote
files. The debounce is the safety margin.

Designed to run forever as a sidecar; `--once` does a single pass for tests.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, asdict, field
from datetime import datetime
from pathlib import Path

from .audit import (
    ACTION_ADD, ACTION_DELETE, ACTION_MOVE, ACTION_RENAME, AuditClient, FileAction,
)
from .supernote import RemoteFile, SupernoteClient

log = logging.getLogger(__name__)

STATE_DIR = ".supernote-sync"
STATE_FILE = "state.json"
AUDIT_CURSOR_FILE = "audit_cursor.txt"


@dataclass
class FileState:
    id: int
    remote_updated_at: str
    local_mtime: float
    local_path: str         # path relative to mirror root
    missing_count: int = 0  # consecutive passes the local file has been gone


def _state_path(root: Path) -> Path:
    return root / STATE_DIR / STATE_FILE


def _load_state(root: Path) -> dict[str, FileState]:
    p = _state_path(root)
    if not p.exists():
        return {}
    raw = json.loads(p.read_text())
    out: dict[str, FileState] = {}
    for k, v in raw.items():
        # tolerate older state files missing the new fields
        out[k] = FileState(
            id=v["id"],
            remote_updated_at=v["remote_updated_at"],
            local_mtime=v["local_mtime"],
            local_path=v.get("local_path", ""),
            missing_count=v.get("missing_count", 0),
        )
    return out


def _save_state(root: Path, state: dict[str, FileState]) -> None:
    p = _state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: asdict(v) for k, v in state.items()}, indent=2))
    tmp.replace(p)


def _audit_cursor_path(root: Path) -> Path:
    return root / STATE_DIR / AUDIT_CURSOR_FILE


def _load_audit_cursor(root: Path) -> datetime:
    p = _audit_cursor_path(root)
    if not p.exists():
        return datetime(1970, 1, 1)
    return datetime.fromisoformat(p.read_text().strip())


def _save_audit_cursor(root: Path, dt: datetime) -> None:
    p = _audit_cursor_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(dt.isoformat())


def _local_rel_for(remote: RemoteFile) -> str:
    folder = remote.folder.lstrip("/")
    return f"{folder}/{remote.name}" if folder else remote.name


def _local_abs(root: Path, rel: str) -> Path:
    return root / rel


def _remote_folder_for(local_path: Path, root: Path) -> str:
    rel = local_path.relative_to(root)
    parents = rel.parent.parts
    return "/" + "/".join(parents) if parents else "/"


def _is_skippable(rel_parts: tuple[str, ...]) -> bool:
    return any(part.startswith(".") for part in rel_parts)


def _local_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(root).parts
        if _is_skippable(rel_parts):
            continue
        if not p.name.endswith(".note"):
            continue
        out.append(p)
    return out


def _walk_remote_index(client: SupernoteClient) -> dict[tuple[str, str], RemoteFile]:
    """One full remote walk → (folder, name) -> RemoteFile."""
    idx: dict[tuple[str, str], RemoteFile] = {}
    for folder, files in client.walk("/"):
        for rf in files:
            idx[(folder, rf.name)] = rf
    return idx


# ---------- pull / push / delete passes ---------------------------------------


def pull_remote(client: SupernoteClient, root: Path,
                state: dict[str, FileState],
                remote_index: dict[tuple[str, str], RemoteFile],
                allow_deletes: bool = False) -> int:
    n = 0
    for (folder, _name), rf in remote_index.items():
        key = str(rf.id)
        rel = _local_rel_for(rf)
        local = _local_abs(root, rel)
        cached = state.get(key)

        # If we've seen this file before, the local copy is missing, but the
        # remote hasn't changed since we last synced, the user deleted it
        # locally. With --allow-deletes the reaper will propagate; without it
        # the safe behavior is to re-pull. Either way, don't race the reaper.
        if (cached is not None and not local.exists()
                and cached.remote_updated_at == rf.updated_at):
            if allow_deletes:
                continue  # let reap_deletes handle it
            # else: fall through to re-pull (safe default)

        need = (
            not local.exists()
            or cached is None
            or cached.remote_updated_at != rf.updated_at
        )
        if not need:
            continue
        try:
            local.parent.mkdir(parents=True, exist_ok=True)
            client.download(rf, local)
            state[key] = FileState(
                id=rf.id,
                remote_updated_at=rf.updated_at,
                local_mtime=local.stat().st_mtime,
                local_path=rel,
                missing_count=0,
            )
            _save_state(root, state)
            log.info("pulled %s", rel)
            n += 1
        except Exception:
            log.exception("pull failed: %s", rf.name)
    return n


def push_local(client: SupernoteClient, root: Path,
               state: dict[str, FileState],
               remote_index: dict[tuple[str, str], RemoteFile]) -> int:
    n = 0
    for local in _local_files(root):
        folder = _remote_folder_for(local, root)
        rel = str(local.relative_to(root))
        local_mtime = local.stat().st_mtime
        rf = remote_index.get((folder, local.name))

        if rf is None:
            # New local file — upload, then look up the new remote id.
            try:
                client.put(local, folder)
                for f in client.list_folder(folder):
                    if f.name == local.name:
                        state[str(f.id)] = FileState(
                            id=f.id,
                            remote_updated_at=f.updated_at,
                            local_mtime=local_mtime,
                            local_path=rel,
                            missing_count=0,
                        )
                        remote_index[(folder, local.name)] = f
                        break
                _save_state(root, state)
                log.info("pushed %s -> %s (new)", rel, folder)
                n += 1
            except Exception:
                log.exception("push failed: %s", local)
            continue

        # Existing remote — only re-upload if local changed since last sync.
        cached = state.get(str(rf.id))
        last_mtime = cached.local_mtime if cached else 0.0
        if local_mtime > last_mtime + 1.0:
            try:
                client.put(local, folder)
                state[str(rf.id)] = FileState(
                    id=rf.id,
                    remote_updated_at=rf.updated_at,
                    local_mtime=local_mtime,
                    local_path=rel,
                    missing_count=0,
                )
                _save_state(root, state)
                log.info("pushed %s -> %s (update)", rel, folder)
                n += 1
            except Exception:
                log.exception("push update failed: %s", local)
        else:
            # Up-to-date; reset missing counter just in case.
            if cached and cached.missing_count > 0:
                cached.missing_count = 0
                _save_state(root, state)
    return n


def apply_audit_events(audit: AuditClient, root: Path,
                       state: dict[str, FileState]) -> int:
    """Apply remote-side D/U/R events to the local filesystem immediately,
    based on entries in `f_file_action`. Returns count of events processed."""
    cursor = _load_audit_cursor(root)
    events = audit.actions_since(cursor)
    if not events:
        return 0

    n = 0
    last_seen = cursor
    for ev in events:
        if ev.is_folder:
            # We mirror files only; ignore folder events for now.
            last_seen = ev.update_time
            continue
        if not ev.file_name.endswith(".note"):
            last_seen = ev.update_time
            continue

        key = str(ev.file_id)
        cached = state.get(key)

        if ev.action == ACTION_DELETE:
            if cached and cached.local_path:
                local = _local_abs(root, cached.local_path)
                if local.exists():
                    try:
                        local.unlink()
                        log.info("audit: deleted local %s", cached.local_path)
                    except OSError:
                        log.exception("audit: failed to delete %s", local)
            state.pop(key, None)
            n += 1

        elif ev.action == ACTION_RENAME:
            if cached and cached.local_path and ev.new_file_name:
                old_local = _local_abs(root, cached.local_path)
                new_rel = str(Path(cached.local_path).with_name(ev.new_file_name))
                new_local = _local_abs(root, new_rel)
                if old_local.exists():
                    try:
                        new_local.parent.mkdir(parents=True, exist_ok=True)
                        old_local.rename(new_local)
                        cached.local_path = new_rel
                        log.info("audit: renamed %s -> %s",
                                 cached.local_path, new_rel)
                        n += 1
                    except OSError:
                        log.exception("audit: rename failed: %s", old_local)

        elif ev.action == ACTION_MOVE:
            if cached and cached.local_path and ev.new_path:
                old_local = _local_abs(root, cached.local_path)
                new_folder = ev.new_path.lstrip("/")
                new_rel = (
                    f"{new_folder}/{ev.file_name}" if new_folder else ev.file_name
                )
                new_local = _local_abs(root, new_rel)
                if old_local.exists():
                    try:
                        new_local.parent.mkdir(parents=True, exist_ok=True)
                        old_local.rename(new_local)
                        cached.local_path = new_rel
                        log.info("audit: moved %s -> %s",
                                 cached.local_path, new_rel)
                        n += 1
                    except OSError:
                        log.exception("audit: move failed: %s", old_local)

        # ACTION_ADD: skip — the pull pass picks these up from `ls`.

        last_seen = ev.update_time

    if events:
        _save_state(root, state)
        _save_audit_cursor(root, last_seen)
    return n


def reap_deletes(client: SupernoteClient, root: Path,
                 state: dict[str, FileState],
                 remote_index: dict[tuple[str, str], RemoteFile],
                 debounce: int) -> int:
    """Find tracked files whose local copy has been gone for `debounce`
    consecutive passes and delete them remotely."""
    deleted = 0
    for key in list(state.keys()):
        s = state[key]
        if not s.local_path:
            continue  # legacy entry; can't validate
        local = _local_abs(root, s.local_path)
        if local.exists():
            if s.missing_count != 0:
                s.missing_count = 0
            continue
        # Local is missing — increment counter.
        s.missing_count += 1
        if s.missing_count < debounce:
            log.info("missing %s (%d/%d)", s.local_path, s.missing_count, debounce)
            continue
        # Debounce hit — propagate delete.
        # Resolve current remote position via index (which keys by folder+name).
        # We have the file's id; scan the index.
        rf = next((f for f in remote_index.values() if f.id == s.id), None)
        if rf is None:
            # Already gone remotely; just drop state.
            state.pop(key, None)
            log.info("dropped state for %s (already gone remotely)", s.local_path)
            continue
        try:
            client.delete(rf)
            state.pop(key, None)
            remote_index.pop((rf.folder, rf.name), None)
            log.info("deleted remote: %s/%s (local gone for %d passes)",
                     rf.folder, rf.name, s.missing_count)
            deleted += 1
        except Exception:
            log.exception("delete failed: %s/%s", rf.folder, rf.name)
    _save_state(root, state)
    return deleted


# ---------- top-level orchestration -------------------------------------------


def mirror_once(client: SupernoteClient, root: Path,
                allow_deletes: bool = False, delete_debounce: int = 3,
                audit: AuditClient | None = None) -> tuple[int, int, int, int]:
    """Returns (pulled, pushed, deleted_remote, audit_events_applied)."""
    state = _load_state(root)
    audit_n = apply_audit_events(audit, root, state) if audit is not None else 0
    remote_index = _walk_remote_index(client)
    pulled = pull_remote(client, root, state, remote_index, allow_deletes=allow_deletes)
    pushed = push_local(client, root, state, remote_index)
    deleted = 0
    if allow_deletes:
        deleted = reap_deletes(client, root, state, remote_index, delete_debounce)
    return pulled, pushed, deleted, audit_n


def mirror_loop(client: SupernoteClient, root: Path, interval: float = 5.0,
                allow_deletes: bool = False, delete_debounce: int = 3,
                audit: AuditClient | None = None) -> None:
    """Poll every `interval` seconds. Polling rather than inotify because
    RWX volumes (NFS/CephFS) drop inotify events; the latency is fine for
    human-scale workflows."""
    audit_status = "on" if audit else "off"
    log.info(
        "mirroring %s every %.1fs (allow_deletes=%s, debounce=%d, audit=%s, state at %s/)",
        root, interval, allow_deletes, delete_debounce, audit_status, STATE_DIR,
    )
    root.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            pulled, pushed, deleted, audit_n = mirror_once(
                client, root, allow_deletes=allow_deletes,
                delete_debounce=delete_debounce, audit=audit,
            )
            if pulled or pushed or deleted or audit_n:
                log.info("pass: %d pulled, %d pushed, %d local-deleted, %d audit-events",
                         pulled, pushed, deleted, audit_n)
        except Exception:
            log.exception("mirror pass failed; will retry")
        time.sleep(interval)
