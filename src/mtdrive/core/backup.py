"""Back up one account without depending on its file index for recovery."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from telethon import TelegramClient, functions, types

from .channel import BACKUP_CHANNEL, create_private_channel, require_active_account
from .db_manager import get_channel, snapshot_databases
from .telegram_client import connect_account


@dataclass(frozen=True)
class BackupResult:
    account_id: int
    channel_id: int
    documents: tuple[str, ...]


async def backup_channel(
    client: TelegramClient, *, create: bool, account_id: int | None = None
) -> types.Channel | None:
    """Find the channel even after local data loss. Never trust a title alone."""
    matches = [
        dialog.entity
        async for dialog in client.iter_dialogs()
        if isinstance(dialog.entity, types.Channel)
        and dialog.entity.title == BACKUP_CHANNEL
        and dialog.entity.broadcast
        and dialog.entity.creator
    ]
    if len(matches) > 1:
        raise RuntimeError(
            f"Multiple owned channels named {BACKUP_CHANNEL}. Rename duplicates."
        )
    if matches:
        channel = matches[0]
    elif not create:
        return None
    else:
        channel = await create_private_channel(
            client, BACKUP_CHANNEL, "Private MTDrive database backups"
        )

    if account_id is not None and get_channel(account_id, channel.id) is not None:
        raise RuntimeError(
            f"{BACKUP_CHANNEL} is registered as file storage. "
            "Keep backups in a separate private channel."
        )

    details = await client(functions.channels.GetFullChannelRequest(channel))
    current = next(
        (
            chat
            for chat in details.chats
            if isinstance(chat, types.Channel) and chat.id == channel.id
        ),
        None,
    )
    if (
        current is None
        or not current.creator
        or not current.broadcast
        or current.title != BACKUP_CHANNEL
        or current.username
        or any(name.active for name in current.usernames or ())
        or details.full_chat.participants_count != 1
        or details.full_chat.linked_chat_id is not None
    ):
        raise RuntimeError(
            f"{BACKUP_CHANNEL} must be private, owned by you, have only one member "
            "and have no linked discussion group."
        )
    return current


async def backup(*, include_global: bool = False) -> BackupResult:
    """Send SQLite documents directly, keeping them out of the file index."""
    account_id = require_active_account()
    with TemporaryDirectory(prefix="mtdrive-backup-") as temp:
        snapshots = snapshot_databases(
            account_id, Path(temp), include_global=include_global
        )
        timestamp = datetime.now(UTC).isoformat(timespec="seconds")
        async with connect_account(account_id=account_id) as client:
            channel = await backup_channel(client, create=True, account_id=account_id)
            for path in snapshots:
                await client.send_file(
                    channel,
                    str(path),
                    caption=f"MTDrive | {path.name} | account {account_id} | {timestamp}",
                    force_document=True,
                    parse_mode=None,
                )
    return BackupResult(account_id, channel.id, tuple(p.name for p in snapshots))
