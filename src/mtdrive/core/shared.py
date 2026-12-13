"""Read-only channel indexes. Telegram membership is checked with the reader's session."""

import hashlib
import io
import json
import logging
import re
from pathlib import Path, PureWindowsPath

from telethon import errors, functions, types

from . import db_manager, shared_db, storage
from .channel import BACKUP_CHANNEL, require_active_account, resolve_storage_channel
from .shared_db import Drive
from .telegram_client import connect_account

logger = logging.getLogger(__name__)
TAG = "MTDriveSharedV1"
NAME = "mtdrive_shared.json"
MAX_BYTES = 16 * 1024 * 1024


class Unavailable(RuntimeError):
    """The account is no longer allowed to read this channel's shared index."""


def _eligible(entity, publishing=False):
    return (
        isinstance(entity, types.Channel) and entity.broadcast and not entity.left
        and bool(entity.creator) == publishing and entity.access_hash is not None
        and not entity.username and not any(u.active for u in entity.usernames or ())
        and entity.title != BACKUP_CHANNEL
    )


async def _channel(client, channel_id, publishing=False):
    # Never reuse a publisher's access hash on a different Telegram account.
    async for dialog in client.iter_dialogs():
        entity = dialog.entity
        if not _eligible(entity, publishing) or entity.id != channel_id:
            continue
        details = await client(functions.channels.GetFullChannelRequest(entity))
        for chat in details.chats:
            if (chat.id == channel_id and _eligible(chat, publishing)
                    and not details.full_chat.linked_chat_id):
                return chat
    raise Unavailable("A private broadcast channel and current membership are required.")


async def _latest(client, channel):
    # Recent posts may not have been indexed by Telegram search yet.
    for options in ({"limit": 20}, {"search": TAG, "limit": 20}):
        async for msg in client.iter_messages(channel, **options):
            if ((getattr(msg, "raw_text", "") or "").startswith(TAG + " ")
                    and getattr(getattr(msg, "file", None), "name", None) == NAME
                    and not getattr(msg, "fwd_from", None)):
                return msg
    return None


def _valid_hash(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def _decode(raw: bytes, channel_id: int) -> list[dict]:
    if len(raw) > MAX_BYTES:
        raise ValueError("Shared index is too large.")
    try:
        data = json.loads(raw)
    except (RecursionError, UnicodeError, ValueError) as exc:
        raise ValueError("Invalid shared index JSON.") from exc
    if (not isinstance(data, dict) or set(data) != {"channel_id", "files"}
            or type(data["channel_id"]) is not int or data["channel_id"] != channel_id
            or not isinstance(data["files"], list)):
        raise ValueError("Invalid shared drive or channel ID.")
    ids, messages = set(), set()
    for file in data["files"]:
        if not isinstance(file, dict) or set(file) != {
            "file_id", "filename", "size_bytes", "sha256", "created_at", "total_parts", "parts"
        }:
            raise ValueError("Invalid shared file record.")
        name, key = file["filename"], file["file_id"]
        if (not isinstance(name, str) or not name.isprintable() or name in ("", ".", "..")
                or any(c in name for c in ("/", "\\", ":")) or PureWindowsPath(name).is_reserved()
                or not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", key)
                or key in ids or not _valid_hash(file["sha256"])
                or not isinstance(file["created_at"], str) or not file["created_at"].isprintable()
                or type(file["size_bytes"]) is not int or type(file["total_parts"]) is not int
                or not isinstance(file["parts"], list) or not file["parts"]
                or len(file["parts"]) != file["total_parts"]):
            raise ValueError("Unsafe filename, duplicate ID or incomplete shared file metadata.")
        ids.add(key)
        total = 0
        for i, part in enumerate(file["parts"]):
            if (not isinstance(part, dict) or set(part) != {"part_index", "message_id", "size_bytes", "sha256"}
                    or type(part["part_index"]) is not int or part["part_index"] != i
                    or type(part["message_id"]) is not int or not 0 < part["message_id"] < 2**31
                    or part["message_id"] in messages or type(part["size_bytes"]) is not int
                    or not 0 < part["size_bytes"] <= 2_000_000_000 or not _valid_hash(part["sha256"])):
                raise ValueError("Invalid shared document parts or missing SHA-256.")
            messages.add(part["message_id"])
            total += part["size_bytes"]
        if total != file["size_bytes"]:
            raise ValueError("Shared file size mismatch.")
    return data["files"]


def connections() -> list[Drive]:
    return shared_db.drives(require_active_account())


async def _publish(owner, channel_id, client, *, disable=False, automatic=False):
    resolve_storage_channel(owner, channel_id)
    previous = shared_db.read(owner, channel_id)
    channel = await _channel(client, channel_id, publishing=True)
    if automatic:
        latest = await _latest(client, channel)
        if not previous or not previous[0].publishing:
            return
        if (not latest or latest.id != previous[0].revision
                or latest.raw_text != TAG + " " + previous[1].hex()):
            shared_db.forget(owner, channel_id)
            raise RuntimeError("Sharing changed elsewhere. Check the drive before enabling again.")
    files = [] if disable else shared_db.export_files(owner, channel_id)
    raw = json.dumps({"channel_id": channel_id, "files": files}, separators=(",", ":")).encode()
    _decode(raw, channel_id)
    digest = hashlib.sha256(raw).digest()
    if automatic and previous[1] == digest:
        return previous[0]
    document = io.BytesIO(raw)
    document.name = NAME
    caption = TAG + " " + ("off" if disable else digest.hex())
    msg = await client.send_file(channel, document, caption=caption, force_document=True, parse_mode=None)
    drive = Drive(channel_id, channel.title, msg.id, len(files), True)
    if disable:
        shared_db.forget(owner, channel_id)
    else:
        shared_db.save(owner, drive, digest, previous[0].revision if previous else None)
    return drive


async def publish(channel_id: int, *, disable: bool = False) -> Drive:
    owner = require_active_account()
    resolve_storage_channel(owner, channel_id)
    async with connect_account(account_id=owner) as client:
        return await _publish(owner, channel_id, client, disable=disable)


async def after_change(owner, channel_id, client):
    """Never roll back a successful upload or deletion if publication fails."""
    try:
        current = shared_db.read(owner, channel_id)
        if current and current[0].publishing:
            await _publish(owner, channel_id, client, automatic=True)
    except Exception as exc:
        logger.warning("Shared index update failed for channel %s: %s", channel_id, exc)


async def discover() -> list[Drive]:
    owner = require_active_account()
    found = []
    async with connect_account(account_id=owner) as client:
        async for dialog in client.iter_dialogs():
            channel = dialog.entity
            if not _eligible(channel) or db_manager.get_channel(owner, channel.id):
                continue
            try:
                msg = await _latest(client, channel)
            except errors.ChannelPrivateError:
                continue
            if msg and re.fullmatch(TAG + " [0-9a-f]{64}", msg.raw_text):
                found.append(Drive(channel.id, channel.title, msg.id, 0))
    return found


async def _refresh(owner, channel_id, client, *, connect=False):
    previous = shared_db.read(owner, channel_id)
    if db_manager.get_channel(owner, channel_id) or (previous and previous[0].publishing):
        raise ValueError("Personal channels cannot be connected as shared drives.")
    if not previous and not connect:
        raise ValueError("Connect this shared drive first.")
    try:
        channel = await _channel(client, channel_id)
        msg = await _latest(client, channel)
        if not msg or msg.raw_text == TAG + " off":
            raise Unavailable("This channel is no longer shared.")
        if previous and msg.id < previous[0].revision:
            raise ValueError("Shared revision went backwards.")
        if not msg.document or not 0 < getattr(msg.document, "size", 0) <= MAX_BYTES:
            raise ValueError("Invalid shared index size.")
        if previous and previous[0].revision == msg.id:
            raw = previous[1]
        else:
            raw = await client.download_media(msg, file=bytes)
        if (not isinstance(raw, bytes) or len(raw) != msg.document.size
                or msg.raw_text != TAG + " " + hashlib.sha256(raw).hexdigest()):
            raise ValueError("Shared index checksum mismatch.")
        files = _decode(raw, channel_id)
        drive = Drive(channel_id, channel.title, msg.id, len(files))
        if not previous or previous[0] != drive:
            shared_db.save(owner, drive, raw, previous[0].revision if previous else None)
        return drive, channel, files
    except (Unavailable, errors.ChannelPrivateError, errors.UserNotParticipantError) as exc:
        shared_db.forget(owner, channel_id)
        raise Unavailable("Shared drive unavailable. Check membership and sharing.") from exc


async def refresh(channel_id: int, *, connect=False) -> Drive:
    owner = require_active_account()
    async with connect_account(account_id=owner) as client:
        drive, _, _ = await _refresh(owner, channel_id, client, connect=connect)
        return drive


async def refresh_all(owner: int) -> None:
    members = [d for d in shared_db.drives(owner) if not d.publishing]
    if not members:
        return
    async with connect_account(account_id=owner) as client:
        for drive in members:
            try:
                await _refresh(owner, drive.channel_id, client)
            except (ValueError, RuntimeError, OSError, errors.RPCError) as exc:
                logger.warning("Could not refresh %s: %s", drive.name, exc)


def disconnect(channel_id: int):
    owner = require_active_account()
    _cached(owner, channel_id)
    shared_db.forget(owner, channel_id)


def _cached(owner, channel_id):
    saved = shared_db.read(owner, channel_id)
    if not saved or saved[0].publishing:
        raise ValueError("Connect this shared drive first.")
    return saved[0], _decode(saved[1], channel_id)


def list_files(channel_id: int, *, search="", sort="newest") -> tuple[Drive, list[storage.FileSummary]]:
    drive, files = _cached(require_active_account(), channel_id)
    term = search.casefold()
    rows = [storage.FileSummary(f["file_id"], f["filename"], f["size_bytes"], f["total_parts"], f["created_at"])
            for f in files if term in f["filename"].casefold() or term in f["file_id"].casefold()]
    storage.order_files(rows, sort)
    return drive, rows


def _find(files, file_id):
    for file in files:
        if file["file_id"] == file_id:
            return file
    raise ValueError("File is unavailable in this shared drive.")


def enqueue(owner, channel_id, file_id, *, output: Path | None, workers: int) -> int:
    if owner != require_active_account() or workers < 1:
        raise ValueError("Check the active account and worker count.")
    file = _find(_cached(owner, channel_id)[1], file_id)
    dest = storage.resolve_download_destination(file["filename"], output)
    return db_manager.enqueue_transfer(owner, "download", str(dest.absolute()), workers=workers,
                                       file_id=file_id, shared=(channel_id, file["sha256"]))


async def download(channel_id, file_id, *, output: Path | None, workers: int,
                   progress=None, account_id=None, digest=None) -> Path:
    owner = require_active_account() if account_id is None else account_id
    if workers < 1:
        raise ValueError("Workers must be positive.")
    cached = _find(_cached(owner, channel_id)[1], file_id)
    async with connect_account(account_id=owner) as client:
        _, channel, files = await _refresh(owner, channel_id, client)
        file = _find(files, file_id)
        if file["sha256"] != (digest or cached["sha256"]):
            raise ValueError("The shared file changed. Review it before downloading again.")
        dest = storage.resolve_download_destination(file["filename"], output)
        return await storage._receive(client, channel, file, file["parts"], dest, workers, progress)
