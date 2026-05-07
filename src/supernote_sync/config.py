from dataclasses import dataclass
import os

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    email: str
    password: str

    @classmethod
    def from_env(cls) -> "Config":
        missing = [k for k in ("SUPERNOTE_EMAIL", "SUPERNOTE_PASSWORD") if not os.environ.get(k)]
        if missing:
            raise SystemExit(
                f"Missing required env vars: {', '.join(missing)}. "
                f"Copy .env.example to .env and fill in values."
            )
        return cls(
            email=os.environ["SUPERNOTE_EMAIL"],
            password=os.environ["SUPERNOTE_PASSWORD"],
        )
