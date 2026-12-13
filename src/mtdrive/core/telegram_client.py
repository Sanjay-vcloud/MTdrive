import logging
import os
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.types import User

from .account import DATA_DIR, _session_path
from .db_manager import get_active_account, register_account

Login = Callable[[TelegramClient], Awaitable[object]]

logger = logging.getLogger(__name__)


def _get_credentials() -> tuple[int, str]:
    """Read and validate Telegram API credentials from the environment.

    Returns:
        The numeric API ID and API hash.
    """
    load_dotenv()
    api_id = os.getenv("TELEGRAM_API_ID", "")
    api_hash = os.getenv("TELEGRAM_API_HASH", "").strip()
    try:
        numeric_id = int(api_id)
    except ValueError:
        numeric_id = 0
    if numeric_id <= 0 or not api_hash:
        raise ValueError(
            "Set TELEGRAM_API_ID and TELEGRAM_API_HASH in the environment."
        )
    return numeric_id, api_hash


@asynccontextmanager
async def connect_account(
    *,
    login: Login | None = None,
    account_id: int | None = None,
    addacc: bool = False,
) -> AsyncIterator[TelegramClient]:
    """Connect to a saved account or stage a caller-provided sign-in.

    Args:
        login: Authenticate a connected client when no authorized session exists.
        account_id: Explicit account ID, or None to use the active account.
        addacc: Start a new login independently of the active account.

    Yields:
        An authenticated Telegram client, disconnected when the context exits.
    """
    if addacc and account_id is not None:
        raise ValueError("Adding an account cannot be combined with an account ID.")

    api_id, api_hash = _get_credentials()
    expected = (
        None
        if addacc
        else (account_id if account_id is not None else get_active_account())
    )
    saved_path = _session_path(expected) if expected is not None else None
    if login is None and (saved_path is None or not saved_path.is_file()):
        raise RuntimeError("No saved Telegram session is available.")

    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DATA_DIR) as temp_dir:
        staged_path = Path(temp_dir) / "staged.session"
        client = None
        expired_stat = None
        try:
            if saved_path is not None and saved_path.is_file():
                client = TelegramClient(str(saved_path), api_id, api_hash)
                await client.connect()
                if not await client.is_user_authorized():
                    if login is None:
                        raise RuntimeError("The saved Telegram session requires login.")
                    await client.disconnect()
                    client = None
                    expired_stat = saved_path.stat()

            new_login = client is None
            if client is None:
                if login is None:
                    raise RuntimeError("No saved Telegram session is available.")
                client = TelegramClient(str(staged_path), api_id, api_hash)
                await client.connect()
                await login(client)
                user = await _get_user(client, expected)
                target = _session_path(user.id)
                target.parent.mkdir(parents=True, exist_ok=True)
                await client.disconnect()
                staged_path.chmod(0o600)
                if expired_stat is not None:
                    if target.stat() != expired_stat:
                        raise RuntimeError(
                            "The saved session changed during login. Try again."
                        )
                    staged_path.replace(target)
                else:
                    try:
                        target.hardlink_to(staged_path)
                    except FileExistsError:
                        raise RuntimeError(
                            f"Account {user.id} already has a saved session."
                        ) from None
                client = TelegramClient(str(target), api_id, api_hash)
                await client.connect()

            user = await _get_user(client, expected)
            register_account(
                user.id,
                first_name=user.first_name,
                username=user.username,
                is_premium=bool(user.premium),
                new_login=new_login,
            )
            logger.debug("Connected Telegram account %s", user.id)
            yield client
        finally:
            if client is not None:
                await client.disconnect()


async def _get_user(client: TelegramClient, expected: int | None) -> User:
    """Verify that a connected client represents the expected Telegram user.

    Args:
        client: Connected Telegram client.
        expected: Expected Telegram account ID, if known.

    Returns:
        The authenticated Telegram user.
    """
    user = await client.get_me()
    if user is None or user.bot:
        raise RuntimeError("Telegram user authentication is required.")
    if expected is not None and user.id != expected:
        raise RuntimeError(
            f"Expected account {expected}, but authenticated as {user.id}."
        )
    return user
