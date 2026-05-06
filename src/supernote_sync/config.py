from dataclasses import dataclass
from pathlib import Path
import os

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    supernote_email: str
    supernote_password: str
    anthropic_api_key: str
    vault_path: Path
    inbox_folder: str
    delete_after_sync: bool
    state_path: Path

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            supernote_email=os.environ["SUPERNOTE_EMAIL"],
            supernote_password=os.environ["SUPERNOTE_PASSWORD"],
            anthropic_api_key=os.environ["ANTHROPIC_API_KEY"],
            vault_path=Path(os.environ["OBSIDIAN_VAULT_PATH"]).expanduser(),
            inbox_folder=os.environ.get("SUPERNOTE_INBOX_FOLDER", "/Inbox"),
            delete_after_sync=os.environ.get("SUPERNOTE_DELETE_AFTER_SYNC", "false").lower() == "true",
            state_path=Path(os.environ.get("STATE_PATH", "~/.supernote-sync/state.json")).expanduser(),
        )
