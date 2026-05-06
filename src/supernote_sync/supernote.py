"""Supernote Cloud client wrapper.

Uses `sncloud` (https://github.com/adrianba/sncloud) — unofficial. If the
upstream API drifts, only this module should need updating.
"""
from dataclasses import dataclass
from pathlib import Path

from sncloud import SNClient  # type: ignore


@dataclass
class RemoteFile:
    id: str
    name: str
    folder: str
    updated_at: str
    size: int


class SupernoteClient:
    def __init__(self, email: str, password: str):
        self._client = SNClient()
        self._client.login(email, password)

    def list_folder(self, folder_path: str) -> list[RemoteFile]:
        items = self._client.ls(folder_path)
        out: list[RemoteFile] = []
        for item in items:
            name = item.get("name") or item.get("fileName") or ""
            if not name.endswith(".note"):
                continue
            out.append(
                RemoteFile(
                    id=str(item.get("id") or item.get("fileId")),
                    name=name,
                    folder=folder_path,
                    updated_at=str(item.get("updated_at") or item.get("updateTime") or ""),
                    size=int(item.get("size") or 0),
                )
            )
        return out

    def download(self, file_id: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        self._client.download(file_id, str(dest))

    def delete(self, file_id: str) -> None:
        self._client.delete(file_id)
