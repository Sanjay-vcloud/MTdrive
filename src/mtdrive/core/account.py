import os
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(
    os.environ.get("MTDRIVE_DATA_DIR", Path.home() / ".mtdrive")
).expanduser().resolve()


@dataclass(frozen=True)
class AccountDetails:
    account_id: int
    first_name: str | None
    username: str | None
    is_premium: bool
    login_at: str
    last_used_at: str
    is_logged_in: bool


def account_directory(account_id: int) -> Path:
    if type(account_id) is not int or account_id <= 0:
        raise ValueError("Telegram account ID must be a positive integer.")
    return DATA_DIR / "accounts" / str(account_id)


def _session_path(account_id: int) -> Path:
    return account_directory(account_id) / "MTDrive.session"


async def add_account() -> None:
    from .telegram_client import connect_account

    async with connect_account(interactive=True, addacc=True) as client:
        me = await client.get_me()
        if me is None:
            raise RuntimeError("Failed to retrieve the logged-in Telegram user.")
        print(f"Logged in as {me.first_name} (ID: {me.id})")



async def switch_account(account_id: int) -> None:
    from .db_manager import set_active_account
    from .telegram_client import connect_account

    async with connect_account(account_id=account_id, interactive=False):
        set_active_account(account_id)

    print(f"Switched to Telegram account {account_id}.")

async def logout_account(account_id: int) -> None:
    from .db_manager import mark_account_logged_out
    from .telegram_client import connect_account

    async with connect_account(account_id=account_id, interactive=False) as client:
        await client.log_out()
        mark_account_logged_out(account_id)

    print(f"Logged out of Telegram account {account_id}.")
