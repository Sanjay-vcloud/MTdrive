"""Device-local Telegram application credentials."""

import re
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import dotenv_values, set_key

from . import account


def _valid(api_id: str, api_hash: str) -> bool:
    return bool(
        re.fullmatch(r"[0-9]+", api_id)
        and api_id.strip("0")
        and re.fullmatch(r"[0-9a-fA-F]{32}", api_hash)
    )


def is_configured() -> bool:
    values = dotenv_values(account.DATA_DIR / ".env", interpolate=False)
    return _valid(values.get("TELEGRAM_API_ID") or "", values.get("TELEGRAM_API_HASH") or "")


def save(api_id: str, api_hash: str) -> Path:
    """Publish both values together while retaining unrelated dotenv settings."""
    if not _valid(api_id, api_hash):
        raise ValueError("Enter a positive API ID and a 32-character hexadecimal API hash.")
    directory = account.DATA_DIR
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / ".env"
    with TemporaryDirectory(dir=directory) as tmp:
        staged = Path(tmp) / ".env"
        if path.exists():
            staged.write_bytes(path.read_bytes())
        set_key(staged, "TELEGRAM_API_ID", api_id)
        set_key(staged, "TELEGRAM_API_HASH", api_hash)
        staged.chmod(0o600)
        staged.replace(path)
    return path
