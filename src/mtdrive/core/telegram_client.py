import asyncio
import logging
import os
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import dotenv_values, find_dotenv
from telethon import TelegramClient
from telethon.types import User

from .account import DATA_DIR, _session_path
from .db_manager import get_active_account, register_account

SESSION_TIMEOUT = 30
Login = Callable[[TelegramClient], Awaitable[object]]

logger = logging.getLogger(__name__)


def _get_credentials() -> tuple[int, str]:
    """Read and validate Telegram API credentials from the environment.

    Returns:
        The numeric API ID and API hash.
    """
    values = dotenv_values(DATA_DIR / ".env")
    values.update(os.environ)
    if "TELEGRAM_API_ID" not in values or "TELEGRAM_API_HASH" not in values:
        values = {**dotenv_values(find_dotenv()), **values}
    api_id = values.get("TELEGRAM_API_ID") or ""
    api_hash = (values.get("TELEGRAM_API_HASH") or "").strip()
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
async def login_step(description: str) -> AsyncIterator[None]:
    """Limit one Telegram request without timing out input from the user."""
    try:
        async with asyncio.timeout(SESSION_TIMEOUT):
            yield
    except TimeoutError as error:
        raise RuntimeError(
            f"Telegram {description} timed out. Check your connection and retry."
        ) from error


async def _stage_login(
    login: Login, api_id: int, api_hash: str,
    expected: int | None = None, expired_stat: os.stat_result | None = None,
) -> User:
    """Publish a session only after its owner has been verified and disconnected."""
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DATA_DIR) as temp_dir:
        staged_path = Path(temp_dir) / "staged.session"
        client = TelegramClient(str(staged_path), api_id, api_hash)
        try:
            async with login_step("connection"):
                await client.connect()
            await login(client)
            async with login_step("account verification"):
                user = await _get_user(client, expected)
        finally:
            async with login_step("disconnect"):
                await client.disconnect()

        target = _session_path(user.id)
        target.parent.mkdir(parents=True, exist_ok=True)
        staged_path.chmod(0o600)
        if expired_stat is not None:
            if target.stat() != expired_stat:
                raise RuntimeError("The saved session changed during login. Try again.")
            staged_path.replace(target)
        else:
            try:
                target.hardlink_to(staged_path)
            except FileExistsError:
                raise RuntimeError(
                    f"Account {user.id} already has a saved session."
                ) from None
        return user


def _register(user: User, *, new_login: bool) -> None:
    register_account(
        user.id, first_name=user.first_name, username=user.username,
        is_premium=bool(user.premium), new_login=new_login,
    )


async def add_session(login: Login) -> User:
    """Save the verified profile without a second connection or identity lookup."""
    user = await _stage_login(login, *_get_credentials())
    _register(user, new_login=True)
    return user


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

    client = None
    expired_stat = None
    try:
        if saved_path is not None and saved_path.is_file():
            client = TelegramClient(str(saved_path), api_id, api_hash)
            user = await _connect_saved(client, expected)
            if user is None:
                if login is None:
                    raise RuntimeError("The saved Telegram session requires login.")
                async with login_step("disconnect"):
                    await client.disconnect()
                client = None
                expired_stat = saved_path.stat()

        new_login = client is None
        if new_login:
            if login is None:
                raise RuntimeError("No saved Telegram session is available.")
            user = await _stage_login(login, api_id, api_hash, expected, expired_stat)
            client = TelegramClient(str(_session_path(user.id)), api_id, api_hash)
            user = await _connect_saved(client, user.id)

        if user is None:
            raise RuntimeError("The saved Telegram session requires login.")
        _register(user, new_login=new_login)
        logger.debug("Connected Telegram account %s", user.id)
        yield client
    finally:
        if client is not None:
            # Cancellation enters this finally block with the interrupt already
            # delivered. Bound cleanup so a stalled disconnect cannot block exit.
            try:
                async with asyncio.timeout(SESSION_TIMEOUT):
                    await client.disconnect()
            except TimeoutError:
                logger.warning("Telegram disconnect timed out.")


async def _connect_saved(client: TelegramClient, expected: int | None) -> User | None:
    """Bound the handshake and identity check, leaving transfers outside the timer."""
    async with login_step("session verification"):
        await client.connect()
        if not await client.is_user_authorized():
            return None
        return await _get_user(client, expected)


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
