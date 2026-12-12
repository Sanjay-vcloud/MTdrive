from sqlite3 import Row

from telethon import errors, functions, types

from ..utils.ui import channels_table, console, init_panel
from . import db_manager
from .telegram_client import connect_account

DEFAULT_CHANNEL_NAME = "mtdrive"


def require_active_account() -> int:
    """Require an account selection before a storage operation.

    Returns:
        The active Telegram account ID.
    """
    account_id = db_manager.get_active_account()
    if account_id is None:
        raise RuntimeError(
            "No active account. Run 'mtdrive account add' or 'mtdrive account switch'."
        )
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
            raise ValueError(
                "No default channel. Run 'mtdrive init' or pass --channel."
            )
    else:
        channel = db_manager.get_channel(account_id, channel_id)
        if channel is None:
            raise ValueError(
                f"Channel {channel_id} is not registered for the active account."
            )
    return channel


def list_channels() -> None:
    """Display the active account's saved channels.

    Returns:
        None.
    """
    channels_table(db_manager.list_channels(require_active_account()))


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

    async with connect_account(account_id=account_id, interactive=False) as client:
        try:
            updates = await client(
                functions.channels.CreateChannelRequest(
                    title=title, about="File storage for MTDrive", broadcast=True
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

        db_manager.save_channel(
            account_id,
            channel.id,
            channel.title,
            channel.access_hash,
            make_default=make_default,
        )
    return channel.title, channel.id


async def initialize_storage(name: str) -> None:
    """Show the saved default channel or create one.

    Args:
        name: Title to use when creating the default channel.

    Returns:
        None.
    """
    account_id = require_active_account()
    default = db_manager.get_default_channel(account_id)
    if default is None:
        await _create_channel(account_id, name, make_default=True)
        default = db_manager.get_default_channel(account_id)
        if default is None:
            raise RuntimeError(
                "The default channel changed during initialization. Run 'mtdrive init' again."
            )
    init_panel(default["name"], default["channel_id"], title="MTDrive Default Channel")


async def create_channel(title: str) -> None:
    """Create and display a private storage channel.

    Args:
        title: Channel title.

    Returns:
        None.
    """
    name, channel_id = await _create_channel(require_active_account(), title)
    init_panel(name, channel_id, title="MTDrive Channel Created")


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
    async with connect_account(account_id=account_id, interactive=False) as client:
        try:
            await client(functions.channels.DeleteChannelRequest(target))
        except errors.RPCError as error:
            raise RuntimeError(
                f"Telegram could not delete channel {channel_id}: {error}"
            ) from error
        db_manager.delete_channel(account_id, channel_id)

    console.print(f"Deleted channel {channel_id}.", style="success")
