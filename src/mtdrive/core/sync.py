"""Three-way metadata sync over an append-only Telegram revision history."""

import hashlib
import io
import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from telethon import TelegramClient

from . import sync_db
from .account import account_directory
from .backup import backup_channel
from .channel import require_active_account
from .db_manager import snapshot_databases
from .sync_db import Records, State
from .telegram_client import connect_account

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncResult:
    revision: int
    outgoing: int
    incoming: int
    conflicts: tuple[str, ...]
    automatic: bool


class SyncConflict(RuntimeError):
    """An unresolved merge, with the comparison available to callers."""

    def __init__(self, result: SyncResult):
        self.result = result
        super().__init__("Sync conflicts: " + ", ".join(result.conflicts))


SyncObserver = Callable[[int, str, SyncResult | BaseException | None], None]
_observer: ContextVar[SyncObserver | None] = ContextVar("sync_observer", default=None)


@contextmanager
def observe(callback: SyncObserver) -> Iterator[None]:
    """Report sync start (None) and outcome, including nested automatic syncs."""
    token = _observer.set(callback)
    try:
        yield
    finally:
        _observer.reset(token)


def _report(account_id, mode, outcome):
    if callback := _observer.get():
        try:
            callback(account_id, mode, outcome)
        except Exception:
            logger.exception("Sync observer failed")


@dataclass(frozen=True)
class RestoreResult:
    message_id: int
    channels: int
    files: int
    safety_copy: Path | None


def _auto_path(account_id: int) -> Path:
    return account_directory(account_id) / "auto-sync"


def is_automatic() -> bool:
    """Return the current device's preference without contacting Telegram."""
    return _auto_path(require_active_account()).exists()


def set_automatic(enabled: bool) -> None:
    """This device preference stays outside backups and synchronized data."""
    path = _auto_path(require_active_account())
    if enabled:
        path.touch(mode=0o600)
    else:
        path.unlink(missing_ok=True)


async def after_change(account_id: int, client: TelegramClient | None = None) -> None:
    """A failed sync must never undo a successful Telegram operation."""
    try:
        if not _auto_path(account_id).exists():
            return
        await _run(account_id, "sync", None, client)
    except Exception as error:
        logger.warning("Change saved but automatic sync failed: %s", error)


def _prefix(account_id: int) -> str:
    return f"MTDrive sync v1 | {account_id} | "


async def _head(client, channel, account_id, known):
    """Telegram orders messages. The first child of each revision wins a race."""
    prefix = _prefix(account_id)
    head = None
    revision = 0
    seen = {0}
    async for message in client.iter_messages(channel, reverse=True):
        caption = message.raw_text or ""
        if not caption.startswith(prefix):
            continue
        parent, _ = caption[len(prefix):].split(" | ")
        if int(parent) not in seen:
            raise RuntimeError("Incomplete sync history. Check the backup channel.")
        if int(parent) == revision:
            head = message
            revision = message.id
            seen.add(revision)
    if known not in seen:
        raise RuntimeError("Previously synchronized revision is missing.")
    return head


async def _download(client, message) -> Records:
    raw = await client.download_media(message, file=bytes)
    if not raw or hashlib.sha256(raw).hexdigest() != message.raw_text.split(" | ")[-1]:
        raise ValueError("Sync document failed verification.")
    records = json.loads(raw)
    sync_db.validate(records)
    return records


async def _publish(client, channel, account_id, parent, records) -> int:
    raw = json.dumps(records, sort_keys=True, separators=(",", ":")).encode()
    document = io.BytesIO(raw)
    document.name = "mtdrive-sync.json"
    message = await client.send_file(
        channel, document, force_document=True, parse_mode=None,
        caption=f"{_prefix(account_id)}{parent} | {hashlib.sha256(raw).hexdigest()}",
    )
    # A concurrent writer may have sent a document with the same parent first.
    head = await _head(client, channel, account_id, parent)
    if head is None or message.id != head.id:
        raise RuntimeError("Another device published during sync. Retry to merge changes.")
    return message.id


def _merge(
    local: State, remote: Records, prefer: str | None
) -> tuple[Records, int, int, tuple[str, ...]]:
    """A missing key is unknown. Only an explicit tombstone means deleted."""
    merged: Records = {}
    conflicts = []
    missing = object()
    keys = local.records.keys() | remote.keys() | local.baseline.keys()
    for key in sorted(keys):
        base = local.baseline.get(key, missing)
        left = local.records.get(key, missing)
        right = remote.get(key, missing)
        if base is not missing and (left is missing or right is missing):
            raise RuntimeError(f"Missing deletion marker for {key}.")
        if left == right or right == base:
            merged[key] = left
        elif left == base:
            merged[key] = right
        elif base is missing and (left is None or right is None):
            # A new device may be joining with a stale copy of a deleted item.
            merged[key] = None
        elif prefer:
            merged[key] = left if prefer == "local" else right
        else:
            conflicts.append(key)

    # Two independent initializations can nominate different default channels.
    # Preserve both channels, choosing only the preferred default flag.
    defaults = [k for k, row in merged.items() if row and row.get("is_default")]
    if prefer:
        source = local.records if prefer == "local" else remote
        if len(defaults) > 1:
            for key in defaults:
                if not (source.get(key) or {}).get("is_default"):
                    merged[key] = dict(merged[key], is_default=0)
        # A device can add a file while another deletes the entire channel.
        # Only an explicit preference for the deletion can drop that file.
        for key, row in merged.items():
            if row and key.startswith("f:"):
                channel_key = f"c:{row['channel_id']}"
                if not merged.get(channel_key) and source.get(channel_key, missing) is None:
                    merged[key] = None
    if not conflicts:
        try:
            sync_db.validate(merged)
        except ValueError as error:
            conflicts.append(str(error))
    outgoing = sum(remote.get(k, missing) != v for k, v in merged.items())
    incoming = sum(local.records.get(k, missing) != v for k, v in merged.items())
    return merged, outgoing, incoming, tuple(conflicts)


async def synchronize(mode: str = "sync", *, prefer: str | None = None) -> SyncResult:
    """Compare, push, pull or merge records for the active account."""
    if mode not in {"sync", "push", "pull", "status"}:
        raise ValueError("Unknown sync mode.")
    if prefer not in (None, "local", "remote") or (prefer and mode != "sync"):
        raise ValueError("Conflict preference requires two-way sync.")
    return await _run(require_active_account(), mode, prefer)


async def _run(account_id, mode, prefer, client=None) -> SyncResult:
    _report(account_id, mode, None)
    try:
        if client is None:
            async with connect_account(account_id=account_id) as connection:
                result = await _sync(account_id, connection, mode, prefer)
        else:
            result = await _sync(account_id, client, mode, prefer)
    except BaseException as exc:
        _report(account_id, mode, exc)
        raise
    _report(account_id, mode, result)
    return result


async def _sync(account_id, client, mode, prefer):
    local = sync_db.read_local(account_id)
    sync_db.validate(local.records)
    channel = await backup_channel(
        client,
        account_id=account_id if mode in {"push", "sync"} else None,
        create=mode in {"push", "sync"} and not local.revision,
    )
    if local.revision and (not channel or channel.id != local.channel_id):
        raise RuntimeError("The original sync channel is missing or changed.")
    head = await _head(client, channel, account_id, local.revision) if channel else None
    revision = head.id if head else 0
    if mode == "pull" and not head:
        raise RuntimeError("No synchronized metadata is available.")
    remote = await _download(client, head) if head else {}
    if revision == local.revision and local.baseline != remote:
        raise RuntimeError("The previous sync document changed unexpectedly.")
    merged, outgoing, incoming, conflicts = _merge(local, remote, prefer)
    automatic = _auto_path(account_id).exists()
    if mode == "status":
        return SyncResult(revision, outgoing, incoming, conflicts, automatic)
    if conflicts:
        raise SyncConflict(SyncResult(revision, outgoing, incoming, conflicts, automatic))
    if mode == "push" and incoming:
        raise RuntimeError("Remote changes pending. Pull or merge before pushing.")
    if mode != "pull" and (outgoing or not head):
        revision = await _publish(client, channel, account_id, revision, merged)
        remote = merged
    new = State(merged, remote, revision, channel.id)
    if new != local:
        sync_db.apply(account_id, local, new)
        if incoming:
            from . import shared

            # Only notify publishers for channels whose files changed on pull.
            touched = {
                record["channel_id"]
                for key in local.records.keys() | merged.keys()
                if key.startswith("f:") and local.records.get(key) != merged.get(key)
                for record in (local.records.get(key), merged.get(key))
                if record and merged.get(f"c:{record['channel_id']}")
            }
            for channel_id in touched:
                await shared.after_change(account_id, channel_id, client)
    return SyncResult(revision, 0 if mode == "pull" else outgoing, incoming, (), automatic)


async def _backups(client, account_id):
    channel = await backup_channel(client, create=False)
    if channel:
        prefix = f"MTDrive | metadata.db | account {account_id} | "
        async for message in client.iter_messages(channel):
            if message.document and (message.raw_text or "").startswith(prefix):
                yield message, message.raw_text[len(prefix):]


async def list_backups() -> list[tuple[int, str]]:
    account_id = require_active_account()
    async with connect_account(account_id=account_id) as client:
        return [(m.id, date) async for m, date in _backups(client, account_id)]


async def restore(*, message_id: int | None = None, replace: bool = False) -> RestoreResult:
    """Recover the account's file index while preserving this device's queue."""
    account_id = require_active_account()
    local = sync_db.read_local(account_id)
    if (local.records or local.revision) and not replace:
        raise ValueError("Existing metadata requires explicit replacement.")
    async with connect_account(account_id=account_id) as client:
        async for message, _ in _backups(client, account_id):
            if message_id is None or message.id == message_id:
                break
        else:
            raise ValueError("No matching metadata backup for this account.")
        with TemporaryDirectory() as temp:
            path = Path(temp) / "metadata.db"
            if not await client.download_media(message, file=str(path)):
                raise ValueError("Could not download the metadata backup.")
            restored = sync_db.read_backup(path)
            sync_db.validate(restored.records)
            sync_db.validate(restored.baseline)
    safety = None
    if local.records or local.revision:
        folder = Path(mkdtemp(prefix="before-restore-", dir=account_directory(account_id)))
        safety = snapshot_databases(account_id, folder)[0]
    sync_db.apply(account_id, local, restored)
    channels = sum(k.startswith("c:") and v is not None for k, v in restored.records.items())
    files = sum(k.startswith("f:") and v is not None for k, v in restored.records.items())
    return RestoreResult(message.id, channels, files, safety)
