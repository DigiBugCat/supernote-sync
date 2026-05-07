"""Supernote Cloud client wrapper.

Wraps `sncloud` (https://pypi.org/project/sncloud/) so the rest of the pipeline
deals in plain `RemoteFile` records and doesn't import the upstream models.
Supports overriding the API base URL for self-hosted Private Cloud deployments.
"""
from dataclasses import dataclass
from pathlib import Path

import httpx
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
    def __init__(
        self,
        email: str,
        password: str,
        api_base: str | None = None,
        verify_tls: bool | str = True,
    ):
        """
        api_base: override the sncloud API root (e.g. "https://supernote.example.com/api"
                  for a Private Cloud deployment). When None, hits cloud.supernote.com.
        verify_tls: passed to httpx — True (system trust store), False (skip), or
                    a path to a CA bundle for self-signed private-cloud certs.
        """
        self._client = SNClient()
        if api_base is not None:
            self._client.BASE_URL = api_base.rstrip("/")
        if verify_tls is not True:
            # rebuild the underlying httpx client with the cert override
            self._client._client = httpx.Client(timeout=60, verify=verify_tls)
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

    def walk(self, folder_path: str = "/"):
        """Recursively yield (folder_path, [RemoteFile, ...]) tuples for every
        folder reachable from `folder_path`. Useful for full-tree mirroring."""
        from sncloud.models import Directory  # local to avoid leaking
        stack = [folder_path]
        while stack:
            cur = stack.pop()
            items = self._client.ls(cur)
            files: list[RemoteFile] = []
            for item in items:
                if isinstance(item, Directory):
                    sub = (cur.rstrip("/") + "/" + item.file_name) if cur != "/" else "/" + item.file_name
                    stack.append(sub)
                elif isinstance(item, File) and item.file_name.endswith(".note"):
                    files.append(
                        RemoteFile(
                            obj=item,
                            id=item.id,
                            name=item.file_name,
                            folder=cur,
                            updated_at=item.update_time.isoformat(),
                            size=item.size_,
                        )
                    )
            yield cur, files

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
