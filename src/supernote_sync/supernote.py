"""Supernote Cloud client wrapper.

Wraps `sncloud` (https://pypi.org/project/sncloud/) so the rest of the pipeline
deals in plain `RemoteFile` records and doesn't import the upstream models.
"""
from dataclasses import dataclass
from pathlib import Path

from sncloud import SNClient
from sncloud.models import File


@dataclass
class RemoteFile:
    obj: File
    id: int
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
            if not isinstance(item, File):
                continue
            if not item.file_name.endswith(".note"):
                continue
            out.append(
                RemoteFile(
                    obj=item,
                    id=item.id,
                    name=item.file_name,
                    folder=folder_path,
                    updated_at=item.update_time.isoformat(),
                    size=item.size_,
                )
            )
        return out

    def download(self, file: RemoteFile, dest: Path) -> None:
        # sncloud.get(item, dir) downloads into `dir` using the remote filename
        # and returns the resulting absolute path as a string.
        dest.parent.mkdir(parents=True, exist_ok=True)
        result = Path(self._client.get(file.obj, dest.parent))
        if result != dest:
            result.rename(dest)

    def delete(self, file: RemoteFile) -> None:
        self._client.delete(file.obj)

    def put(self, local_path: Path, dest_folder: str = "/") -> str:
        return self._client.put(local_path, dest_folder)
