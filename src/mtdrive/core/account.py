import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .telegram_client import Login

DATA_DIR = (
    Path(os.environ.get("MTDRIVE_DATA_DIR", Path.home() / ".mtdrive"))
    .expanduser()
    .resolve()
)


@dataclass(frozen=True)
class AccountDetails:
    """Local account details from the registry."""

    account_id: int
    first_name: str | None
    username: str | None
    is_premium: bool
    login_at: str
    last_used_at: str
    is_logged_in: bool


def account_directory(account_id: int) -> Path:
    """Build the local data path for a Telegram account.

    Args:
        account_id: Positive Telegram account ID.

    Returns:
        The account's data directory path.
    """
    if type(account_id) is not int or account_id <= 0:
        raise ValueError("Telegram account ID must be a positive integer.")
    return DATA_DIR / "accounts" / str(account_id)


def _session_path(account_id: int) -> Path:
    """Build the Telethon session path.

    Args:
        account_id: Telegram account ID.

    Returns:
        The path to the account's session file.
    """
    return account_directory(account_id) / "MTDrive.session"


def get_account_status() -> tuple[int | None, list[AccountDetails]]:
    """Return the active ID and all logged-in profiles."""
    from .db_manager import get_account_status as read_status

    return read_status()


async def add_account(login: "Login") -> tuple[str | None, int]:
    """Authenticate with the supplied callback and return the first name and ID."""
    from .telegram_client import add_session

    user = await add_session(login)
    return user.first_name, user.id


def select_saved_account(account_id: int) -> None:
    """Select a locally logged-in account. Network operations verify its identity."""
    from .db_manager import set_active_account

    if not _session_path(account_id).is_file():
        raise RuntimeError(f"No saved Telegram session for account {account_id}.")
    set_active_account(account_id)


async def switch_account(account_id: int) -> None:
    """Verify the saved Telegram session and select that account.

    Args:
        account_id: Telegram account ID to select.

    Returns:
        None.
    """
    from .db_manager import set_active_account
    from .telegram_client import connect_account

    async with connect_account(account_id=account_id):
        set_active_account(account_id)


async def logout_account(account_id: int) -> None:
    """Revoke a saved Telegram session and update the local account registry.

    Args:
        account_id: Telegram account ID to log out.

    Returns:
        None.
    """
    from .db_manager import mark_account_logged_out
    from .telegram_client import connect_account

    async with connect_account(account_id=account_id) as client:
        if not await client.log_out():
            raise RuntimeError(f"Telegram could not log out account {account_id}.")
        mark_account_logged_out(account_id)
