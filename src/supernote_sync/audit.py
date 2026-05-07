"""Audit-log connector for Supernote Private Cloud's MariaDB.

Queries the `f_file_action` table for real-time file events (add/delete/
rename/move) so the mirror can propagate remote-side changes to the
local filesystem immediately, without waiting for the polling debounce.

Only useful when running against a Private Cloud you control. For
`cloud.supernote.com` this isn't available — the mirror falls back to
polling + debounce.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlparse

import pymysql

log = logging.getLogger(__name__)

ACTION_ADD = "A"
ACTION_DELETE = "D"
ACTION_RENAME = "U"
ACTION_MOVE = "R"


@dataclass
class FileAction:
    id: int
    file_id: int
    file_name: str
    new_file_name: str | None
    path: str | None
    new_path: str | None
    is_folder: bool
    action: str               # one of A / D / U / R
    update_time: datetime


class AuditClient:
    def __init__(self, db_url: str, user_email: str):
        """db_url: mysql://user:pass@host:3306/supernotedb"""
        u = urlparse(db_url)
        if u.scheme not in ("mysql", "mysql+pymysql", "mariadb"):
            raise ValueError(f"unsupported scheme {u.scheme!r}, want mysql:// or mariadb://")
        self._conn = pymysql.connect(
            host=u.hostname or "localhost",
            port=u.port or 3306,
            user=u.username or "supernote",
            password=u.password or "",
            database=(u.path or "/supernotedb").lstrip("/"),
            charset="utf8mb4",
            autocommit=True,
            cursorclass=pymysql.cursors.DictCursor,
        )
        self._user_id = self._resolve_user_id(user_email)
        log.info("audit-db connected to %s; user_id=%d", u.hostname, self._user_id)

    def _resolve_user_id(self, email: str) -> int:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM u_user WHERE email = %s OR account = %s LIMIT 1",
                (email, email),
            )
            row = cur.fetchone()
        if not row:
            raise ValueError(f"no user found for email/account {email!r} in u_user")
        return int(row["id"])

    def actions_since(self, since: datetime, limit: int = 1000) -> list[FileAction]:
        """Return file actions for our user with update_time > since,
        ordered oldest-first so we can replay them in order."""
        with self._conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, file_id, file_name, new_file_name, path, new_path,
                       is_folder, action, update_time
                FROM f_file_action
                WHERE user_id = %s AND update_time > %s
                ORDER BY update_time ASC, id ASC
                LIMIT %s
                """,
                (self._user_id, since, limit),
            )
            rows = cur.fetchall()
        return [
            FileAction(
                id=int(r["id"]),
                file_id=int(r["file_id"]),
                file_name=r["file_name"],
                new_file_name=r["new_file_name"],
                path=r["path"],
                new_path=r["new_path"],
                is_folder=(r["is_folder"] == "Y"),
                action=r["action"],
                update_time=r["update_time"],
            )
            for r in rows
        ]

    def close(self) -> None:
        self._conn.close()
