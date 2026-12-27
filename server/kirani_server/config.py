import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    api_token: str
    # systemd creates it, owned by kirani (StateDirectory in kirani-server.service, ADR 0020)
    photo_dir: Path = Path("/var/lib/kirani/receipts")


def load_settings() -> Settings:
    """Read settings from the environment (on the server: /etc/kirani/kirani.env via systemd)."""
    missing = [name for name in ("KIRANI_DATABASE_URL", "KIRANI_API_TOKEN") if not os.environ.get(name)]
    if missing:
        raise RuntimeError("Missing settings: " + ", ".join(missing))
    return Settings(
        database_url=os.environ["KIRANI_DATABASE_URL"],
        api_token=os.environ["KIRANI_API_TOKEN"],
        photo_dir=Path(os.environ.get("KIRANI_PHOTO_DIR", "/var/lib/kirani/receipts")),
    )
