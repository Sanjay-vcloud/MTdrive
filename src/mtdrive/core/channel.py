from dataclasses import dataclass
from sqlite3 import Row

from telethon import TelegramClient, errors, functions, types

from . import db_manager
from .telegram_client import connect_account

DEFAULT_CHANNEL_NAME = "mtdrive"
BACKUP_CHANNEL = "backup_mtdrive"


@dataclass(frozen=True)
class Channel:
    name: str
    channel_id: int
    is_default: bool


class NoActiveAccount(RuntimeError):
    pass


class NoDefaultChannel(ValueError):
    pass


def require_active_account() -> int:
    """Require an account selection before a storage operation.

    Returns:
        The active Telegram account ID.
    """
    account_id = db_manager.get_active_account()
    if account_id is None:
        raise NoActiveAccount("No active account.")
    return account_id


def resolve_storage_channel(account_id: int, channel_id: int | None) -> Row:
    """Look up the explicit or default storage channel.

    Args:
        account_id: Channel owner.
        channel_id: Saved channel ID, or None to use the default.

    Returns:
        The selected channel row.
    """
    if channel_id is None:
        channel = db_manager.get_default_channel(account_id)
        if channel is None:
            raise NoDefaultChannel("No default channel.")
    else:
        channel = db_manager.get_channel(account_id, channel_id)
        if channel is None:
            raise ValueError(
                f"Channel {channel_id} is not registered for the active account."
            )
    return channel


def channel_summary(row: Row) -> Channel:
    """Convert a channel row to a Channel dataclass."""
    return Channel(row["name"], row["channel_id"], bool(row["is_default"]))


def list_channels() -> list[Channel]:
    """Return the active account's saved channels."""
    rows = db_manager.list_channels(require_active_account())
    return [channel_summary(row) for row in rows]


async def create_private_channel(
    client: TelegramClient, title: str, about: str
) -> types.Channel:
    """Create a broadcast channel without registering it as file storage."""
    try:
        updates = await client(
            functions.channels.CreateChannelRequest(
                title=title, about=about, broadcast=True
            )
        )
    except errors.RPCError as error:
        raise RuntimeError(
            f"Telegram could not create the channel: {error}"
        ) from error

    channel = next(
        (
            chat
            for chat in getattr(updates, "chats", ())
            if isinstance(chat, types.Channel)
        ),
        None,
    )
    if channel is None or channel.access_hash is None:
        raise RuntimeError(
            "Telegram did not return the new channel's storage details."
        )
    return channel


async def _create_channel(
    account_id: int, title: str, *, make_default: bool = False
) -> tuple[str, int]:
    """Create a private Telegram channel and register it locally.

    Args:
        account_id: Telegram account that owns the channel.
        title: Channel title.
        make_default: Select this channel if there is no default.

    Returns:
        The channel title and ID.
    """
    title = title.strip()
    if not title:
        raise ValueError("Channel name cannot be empty.")
    if title == BACKUP_CHANNEL:
        raise ValueError(f"{BACKUP_CHANNEL} is reserved for backup and sync.")

    async with connect_account(account_id=account_id) as client:
        channel = await create_private_channel(client, title, "File storage for MTDrive")
        db_manager.save_channel(
            account_id,
            channel.id,
            channel.title,
            channel.access_hash,
            make_default=make_default,
        )
        from .sync import after_change

        await after_change(account_id, client)
    return channel.title, channel.id


async def initialize_storage(name: str = DEFAULT_CHANNEL_NAME) -> Channel:
    """Return the saved default channel or create one.

    Args:
        name: Title to use when creating the default channel.

    Returns:
        The default channel.
    """
    account_id = require_active_account()
    default = db_manager.get_default_channel(account_id)
    if default is None:
        await _create_channel(account_id, name, make_default=True)
        default = db_manager.get_default_channel(account_id)
        if default is None:
            raise RuntimeError(
                "The default channel changed during initialization. Retry initialization."
            )
    return channel_summary(default)


async def create_channel(title: str) -> Channel:
    """Create and return a private storage channel."""
    name, channel_id = await _create_channel(require_active_account(), title)
    return Channel(name, channel_id, False)


async def set_default_channel(channel_id: int) -> None:
    """Switch the default without moving files or changing queued destinations."""
    from .sync import after_change

    account_id = require_active_account()
    db_manager.set_default_channel(account_id, channel_id)
    await after_change(account_id)


async def delete_channel(channel_id: int) -> None:
    """Delete a registered Telegram channel and its local metadata.

    Args:
        channel_id: Saved channel ID.

    Returns:
        None.
    """
    account_id = require_active_account()
    channel = db_manager.get_channel(account_id, channel_id)
    if channel is None:
        raise ValueError(
            f"Channel {channel_id} is not registered for the active account."
        )

    target = types.InputChannel(channel_id, channel["access_hash"])
    async with connect_account(account_id=account_id) as client:
        try:
            await client(functions.channels.DeleteChannelRequest(target))
        except errors.RPCError as error:
            raise RuntimeError(
                f"Telegram could not delete channel {channel_id}: {error}"
            ) from error
        db_manager.delete_channel(account_id, channel_id)
        from . import shared_db
        shared_db.forget(account_id, channel_id)
        from .sync import after_change

        await after_change(account_id, client)
