from dataclasses import dataclass
import os

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    email: str
    password: str
    api_base: str | None
    verify_tls: bool | str

    @classmethod
    def from_env(cls) -> "Config":
        missing = [k for k in ("SUPERNOTE_EMAIL", "SUPERNOTE_PASSWORD") if not os.environ.get(k)]
        if missing:
            raise SystemExit(
                f"Missing required env vars: {', '.join(missing)}. "
                f"Copy .env.example to .env and fill in values."
            )
        api_base = os.environ.get("SUPERNOTE_API_BASE") or None
        verify_raw = os.environ.get("SUPERNOTE_VERIFY_TLS", "true").lower()
        if verify_raw in ("false", "0", "no"):
            verify_tls: bool | str = False
        elif verify_raw in ("true", "1", "yes", ""):
            verify_tls = True
        else:
            verify_tls = verify_raw  # treat as path to CA bundle
        return cls(
            email=os.environ["SUPERNOTE_EMAIL"],
            password=os.environ["SUPERNOTE_PASSWORD"],
            api_base=api_base,
            verify_tls=verify_tls,
        )
