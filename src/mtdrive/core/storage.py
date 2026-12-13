import asyncio
import hashlib
import logging
import os
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from sqlite3 import Row
from tempfile import TemporaryDirectory
from uuid import uuid4

from techlabtools import fast_download
from telethon import errors, types

from . import db_manager
from .channel import (
    Channel,
    channel_summary,
    require_active_account,
    resolve_storage_channel,
)
from .sync import after_change
from .telegram_client import connect_account
from .upload_transport import fast_upload

DEFAULT_WORKERS = 4
CHUNK_SIZE = 2_000_000_000  # 2 GB per Telegram document
BUFFER_SIZE = 1024 * 1024

logger = logging.getLogger(__name__)


class TransferPhase(StrEnum):
    PREPARE = "prepare"
    UPLOAD = "upload"
    WAIT = "wait"
    SAVE = "save"
    CLEANUP = "cleanup"
    DOWNLOAD = "download"
    VERIFY = "verify"


TransferProgress = Callable[[TransferPhase, int, int | None], None]


@dataclass(frozen=True)
class FileSummary:
    file_id: str
    filename: str
    size_bytes: int
    total_parts: int
    created_at: str


def file_totals() -> tuple[int, int]:
    """Count files and bytes indexed for the active account."""
    return db_manager.file_totals(require_active_account())


class FileSort(StrEnum):
    NEWEST = "newest"
    NAME = "name"
    NAME_DESC = "name-desc"
    LARGEST = "largest"
    SMALLEST = "smallest"


def filename_key(name: str) -> tuple[str | int, ...]:
    """Compare text case-insensitively and numeric runs by value."""
    return tuple(
        int(part) if index % 2 else part
        for index, part in enumerate(re.split(r"(\d+)", name.casefold()))
    )


def list_files(
    channel_id: int | None = None, limit: int | None = None, *, sort: str = FileSort.NEWEST
) -> tuple[Channel, list[FileSummary]]:
    """Order the selected channel's files before applying the optional limit."""
    order = FileSort(sort)
    if limit is not None and limit < 1:
        raise ValueError("File limit must be a positive integer.")
    account_id = require_active_account()
    channel = channel_summary(resolve_storage_channel(account_id, channel_id))
    rows = db_manager.list_files(
        account_id, channel.channel_id, limit if order == FileSort.NEWEST else None
    )
    files = [FileSummary(**row) for row in rows]
    order_files(files, order)
    return channel, files[:limit]


def order_files(files: list[FileSummary], sort: str) -> None:
    """Apply a display order to a newest-first personal or shared listing."""
    order = FileSort(sort)
    if order in (FileSort.NAME, FileSort.NAME_DESC):
        files.sort(key=lambda f: filename_key(f.filename), reverse=order == FileSort.NAME_DESC)
    elif order in (FileSort.LARGEST, FileSort.SMALLEST):
        files.sort(key=lambda f: f.size_bytes, reverse=order == FileSort.LARGEST)


def validate_upload_source(source: Path) -> None:
    """Reject unusable inputs before staging or saving a pending job."""
    if not source.is_file():
        raise ValueError(f"File does not exist or is not a regular file: {source}")
    if source.stat().st_size == 0:
        raise ValueError("Telegram cannot upload an empty file.")


async def _stage_upload(
    source: Path, directory: Path
) -> tuple[list[tuple[int, str]], str]:
    """Copy a source file into numbered parts and calculate SHA-256 hashes.

    Args:
        source: Path to the file to stage.
        directory: Temporary directory for numbered part files.

    Returns:
        Ordered (byte count, SHA-256) pairs and the complete file's SHA-256.
    """
    parts: list[tuple[int, str]] = []
    whole = hashlib.sha256()
    with source.open("rb") as reader:
        block = reader.read(min(BUFFER_SIZE, CHUNK_SIZE))
        while block:
            part = hashlib.sha256()
            size = 0
            with (directory / str(len(parts))).open("wb") as writer:
                while block:
                    writer.write(block)
                    whole.update(block)
                    part.update(block)
                    size += len(block)
                    await asyncio.sleep(0)
                    if size == CHUNK_SIZE:
                        break
                    block = reader.read(min(BUFFER_SIZE, CHUNK_SIZE - size))
            parts.append((size, part.hexdigest()))
            if block:
                block = reader.read(min(BUFFER_SIZE, CHUNK_SIZE))

    if not parts:
        raise ValueError("Telegram cannot upload an empty file.")
    return parts, whole.hexdigest()


async def upload(
    file_path: Path,
    *,
    channel_id: int | None,
    caption: str | None,
    workers: int,
    progress: TransferProgress | None = None,
    account_id: int | None = None,
    file_id: str | None = None,
) -> str:
    """Upload one file as Telegram documents and save its metadata.

    Args:
        file_path: Local path to a regular, non-empty file.
        channel_id: Saved channel ID, or None to use the account's default.
        caption: Caption for the first part, or None to use the generated file ID.
        workers: Maximum TechLabTools connections per document.
        progress: Optional callback for transfer progress.
        account_id: Explicit account for a queued transfer, otherwise the active account.
        file_id: Reserved file ID for a queued upload, otherwise generated.

    Returns:
        File ID for subsequent downloads.
    """
    if workers < 1:
        raise ValueError("Workers must be a positive integer.")
    file_path = file_path.expanduser()
    validate_upload_source(file_path)

    if account_id is None:
        account_id = require_active_account()
    channel = resolve_storage_channel(account_id, channel_id)

    target = types.InputPeerChannel(channel["channel_id"], channel["access_hash"])
    file_id = file_id or uuid4().hex
    upload_caption = file_id if caption is None else caption

    with TemporaryDirectory(prefix="mtdrive-upload-") as temp:
        directory = Path(temp)
        if progress:
            progress(TransferPhase.PREPARE, 0, None)
        parts, file_hash = await _stage_upload(file_path, directory)
        total = sum(size for size, _ in parts)
        completed = 0
        if progress:
            progress(TransferPhase.UPLOAD, completed, total)
        messages: list[int] = []

        async with connect_account(account_id=account_id) as client:
            try:
                for index, (part_size, _) in enumerate(parts):
                    name = (
                        file_path.name
                        if len(parts) == 1
                        else f"{file_id}.part{index + 1}"
                    )
                    uploaded = await fast_upload(
                        client,
                        str(directory / str(index)),
                        name=name,
                        connection_count=workers,
                        on_wait=(
                            (lambda done, _: progress(TransferPhase.WAIT, completed + done, total))
                            if progress else None
                        ),
                        progress_bar_function=(
                            (
                                lambda done, _: progress(
                                    TransferPhase.UPLOAD, completed + done, total
                                )
                            )
                            if progress
                            else None
                        ),
                    )
                    message = await client.send_file(
                        target,
                        uploaded,
                        caption=upload_caption if index == 0 else "",
                        force_document=True,
                        parse_mode=None,
                    )
                    messages.append(message.id)
                    completed += part_size
                    if progress:
                        progress(TransferPhase.UPLOAD, completed, total)
                if progress:
                    progress(TransferPhase.SAVE, 0, None)
                db_manager.record_file(
                    account_id,
                    file_id=file_id,
                    channel_id=channel["channel_id"],
                    filename=file_path.name,
                    size_bytes=total,
                    caption=upload_caption,
                    parts=[
                        (messages[index], size, checksum)
                        for index, (size, checksum) in enumerate(parts)
                    ],
                    sha256=file_hash,
                )
            except (Exception, asyncio.CancelledError):
                if messages:
                    try:
                        if progress:
                            progress(TransferPhase.CLEANUP, 0, None)
                        await asyncio.wait_for(
                            client.delete_messages(target, messages), timeout=5
                        )
                    except Exception:
                        logger.warning(
                            "Could not clean up uploaded parts for %s.", file_id
                        )
                raise
            await after_change(account_id, client)
            from .shared import after_change as publish_shared
            await publish_shared(account_id, channel["channel_id"], client)

    return file_id


async def _assemble_download(
    directory: Path, parts: list[Row], destination: Path
) -> tuple[int, str]:
    """Join downloaded parts after checking their stored sizes and hashes.

    Args:
        directory: Temporary directory containing numbered part files.
        parts: Ordered database rows with part indexes, sizes, and optional hashes.
        destination: Temporary output path for the assembled file.

    Returns:
        Assembled byte count and SHA-256 hash.
    """
    whole = hashlib.sha256()
    total = 0
    with destination.open("wb") as writer:
        for part in parts:
            index = part["part_index"]
            part_hash = hashlib.sha256()
            size = 0
            with (directory / str(index)).open("rb") as reader:
                while block := reader.read(BUFFER_SIZE):
                    writer.write(block)
                    whole.update(block)
                    part_hash.update(block)
                    size += len(block)
                    await asyncio.sleep(0)
            if size != part["size_bytes"] or (
                part["sha256"] is not None and part_hash.hexdigest() != part["sha256"]
            ):
                raise RuntimeError(f"Downloaded part {index + 1} failed verification.")
            total += size
    return total, whole.hexdigest()


def resolve_download_destination(filename: str, output: Path | None) -> Path:
    """Resolve and validate a download destination.

    Args:
        filename: Original filename stored in SQLite.
        output: Explicit destination, or None to use the original basename.

    Returns:
        Destination path with an existing parent and no existing output file.
    """
    if output is None:
        filename = Path(filename).name
        if filename in {"", ".", ".."}:
            raise ValueError(
                "Invalid stored filename. Specify a destination file path."
            )
        output = Path(filename)
    else:
        output = output.expanduser()
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Destination already exists: {output}")
    if not output.parent.is_dir():
        raise ValueError(f"Destination directory does not exist: {output.parent}")
    return output


async def download(
    file_id: str,
    *,
    output: Path | None,
    workers: int,
    progress: TransferProgress | None = None,
    account_id: int | None = None,
) -> Path:
    """Download one file, verify its parts, and reassemble it in order.

    Args:
        file_id: ID returned by upload.
        output: Destination file path, or None to use the original filename.
        workers: Maximum TechLabTools connections per document.
        progress: Optional callback for transfer progress.
        account_id: Explicit account for a queued transfer, otherwise the active account.

    Returns:
        Path to the verified file. An existing destination is never overwritten.
    """
    if workers < 1:
        raise ValueError("Workers must be a positive integer.")
    if account_id is None:
        account_id = require_active_account()
    stored = db_manager.get_file(account_id, file_id)
    if stored is None:
        raise ValueError(f"File {file_id} is not registered for the active account.")
    file, parts = stored
    if (
        file["status"] != "complete"
        or not parts
        or len(parts) != file["total_parts"]
        or any(part["part_index"] != index for index, part in enumerate(parts))
    ):
        raise RuntimeError(f"File {file_id} has incomplete part metadata.")

    channel = db_manager.get_channel(account_id, file["channel_id"])
    if channel is None:
        raise ValueError(
            f"The storage channel for file {file_id} is no longer registered."
        )

    output = resolve_download_destination(file["filename"], output)

    target = types.InputPeerChannel(channel["channel_id"], channel["access_hash"])
    async with connect_account(account_id=account_id) as client:
        return await _receive(client, target, file, parts, output, workers, progress)


async def _receive(client, target, file, parts, output, workers, progress) -> Path:
    """Verify documents before publishing either personal or shared downloads."""
    file_id = file["file_id"]
    with TemporaryDirectory(prefix=".mtdrive-download-", dir=output.parent) as temp:
        directory = Path(temp)

        total = file["size_bytes"]
        completed = 0
        if progress:
            progress(TransferPhase.DOWNLOAD, completed, total)
        for part in parts:
            message_id = part["message_id"]
            message = await client.get_messages(target, ids=message_id)
            if message is None or message.document is None:
                raise RuntimeError(f"Telegram document {message_id} is missing.")
            if isinstance(getattr(message.document, "size", None), int) and message.document.size != part["size_bytes"]:
                raise RuntimeError(f"Telegram document {message_id} has an unexpected size.")
            await fast_download(
                client,
                message,
                download_folder=str(directory),
                name=str(part["part_index"]),
                connection_count=workers,
                progress_bar_function=(
                    (
                        lambda done, _: progress(
                            TransferPhase.DOWNLOAD, completed + done, total
                        )
                    )
                    if progress
                    else None
                ),
            )
            completed += part["size_bytes"]
            if progress:
                progress(TransferPhase.DOWNLOAD, completed, total)
        if progress:
            progress(TransferPhase.VERIFY, 0, None)
        assembled = directory / "assembled"
        size, checksum = await _assemble_download(directory, parts, assembled)
        if size != file["size_bytes"] or (
            file["sha256"] is not None and checksum != file["sha256"]
        ):
            raise RuntimeError(f"Downloaded file {file_id} failed verification.")
        os.link(assembled, output)

    return output


@dataclass(frozen=True)
class DeletionTarget:
    file_id: str
    filename: str
    message_ids: tuple[int, ...]


def _deletion_targets(
    account_id: int, selected_id: int, file_ids: list[str]
) -> list[DeletionTarget]:
    """Validate the entire selection before any Telegram deletion."""
    targets = []
    for file_id in dict.fromkeys(file_ids):
        stored = db_manager.get_file(account_id, file_id)
        if stored is None or stored[0]["channel_id"] != selected_id:
            raise ValueError(f"File {file_id} was not found in channel {selected_id}.")
        file, parts = stored
        if (
            not parts or len(parts) != file["total_parts"]
            or any(part["part_index"] != i for i, part in enumerate(parts))
        ):
            raise RuntimeError(f"File {file_id} has incomplete part metadata.")
        targets.append(DeletionTarget(
            file_id, file["filename"], tuple(part["message_id"] for part in parts)
        ))
    return targets


def preview_deletion(
    file_ids: list[str], *, channel_id: int | None = None
) -> tuple[Channel, list[DeletionTarget]]:
    """Inspect a file deletion using only local metadata."""
    account_id = require_active_account()
    channel = channel_summary(resolve_storage_channel(account_id, channel_id))
    return channel, _deletion_targets(account_id, channel.channel_id, file_ids)


async def delete_files(
    file_ids: list[str], *, channel_id: int | None
) -> AsyncIterator[str]:
    """Delete each requested file's Telegram documents and local metadata.

    Args:
        file_ids: Stored file IDs. Repeated IDs are handled once.
        channel_id: Saved channel ID, or None to use the account's default.

    Yields:
        The ID of each file after its Telegram documents and metadata are removed.
    """
    account_id = require_active_account()
    channel = resolve_storage_channel(account_id, channel_id)
    selected_id = channel["channel_id"]
    targets = _deletion_targets(account_id, selected_id, file_ids)
    if not targets:
        return

    target = types.InputPeerChannel(selected_id, channel["access_hash"])
    async with connect_account(account_id=account_id) as client:
        for item in targets:
            file_id = item.file_id
            try:
                await client.delete_messages(target, list(item.message_ids))
            except errors.RPCError as error:
                raise RuntimeError(
                    f"Telegram could not delete file {file_id}: {error}"
                ) from error
            db_manager.delete_file(account_id, selected_id, file_id)
            await after_change(account_id, client)
            from .shared import after_change as publish_shared
            await publish_shared(account_id, selected_id, client)
            yield file_id
