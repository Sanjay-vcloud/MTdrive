"""Persist and run each account's transfer jobs in insertion order."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from . import db_manager, storage
from .account import account_directory
from .channel import resolve_storage_channel


@contextmanager
def queue_lock(account_id: int) -> Iterator[None]:
    """Hold the account's queue lock until a run or removal finishes.

    Args:
        account_id: ID of the account whose queue is being changed.

    Yields:
        Control with the exclusive queue lock held.
    """
    directory = account_directory(account_id)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # A separate database keeps the runner lock independent of metadata writes.
    with closing(sqlite3.connect(directory / "queue-lock.db", timeout=0)) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                raise RuntimeError(
                    "This account's queue is already running."
                ) from error
            raise
        yield


def add_upload(
    account_id: int,
    source: Path,
    *,
    channel_id: int | None,
    workers: int,
    caption: str | None,
) -> int:
    """Queue a local upload without opening a Telegram connection.

    Args:
        account_id: Owner of the queue.
        source: Local file path.
        channel_id: Storage channel ID, or None to use the current default.
        workers: Maximum TechLabTools connections per document.
        caption: Optional caption for the first Telegram document.

    Returns:
        ID of the new queue item.
    """
    source = source.expanduser().absolute()
    if not source.is_file():
        raise ValueError(f"File does not exist or is not a regular file: {source}")
    channel = resolve_storage_channel(account_id, channel_id)
    return db_manager.enqueue_transfer(
        account_id,
        "upload",
        str(source),
        workers=workers,
        channel_id=channel["channel_id"],
        caption=caption,
        file_id=uuid4().hex,
    )


def add_download(
    account_id: int, file_id: str, *, output: Path | None, workers: int
) -> int:
    """Queue a download and save its absolute destination path.

    Args:
        account_id: Owner of the queue.
        file_id: ID of a file stored by that account.
        output: Output file path, or None to use the stored filename.
        workers: Maximum TechLabTools connections per document.

    Returns:
        ID of the new queue item.
    """
    stored = db_manager.get_file(account_id, file_id)
    if stored is None:
        raise ValueError(f"File {file_id} is not registered for the active account.")
    destination = storage.resolve_download_destination(stored[0]["filename"], output)
    return db_manager.enqueue_transfer(
        account_id,
        "download",
        str(destination.absolute()),
        workers=workers,
        file_id=file_id,
    )


async def run_item(
    account_id: int, job: sqlite3.Row, *, progress: storage.TransferProgress
) -> str:
    """Run one queued transfer using its stored options.

    Args:
        account_id: Owner of the queue and Telegram session.
        job: Database row for the pending transfer.
        progress: Callback for byte counts and transfer phases.

    Returns:
        Uploaded file ID or downloaded file path.
    """
    path = Path(job["path"])
    file_id = job["file_id"]
    if job["kind"] == "upload":
        # A previous run may have committed the upload before removing this job.
        if db_manager.get_file(account_id, file_id) is not None:
            return file_id
        return await storage.upload(
            path,
            channel_id=job["channel_id"],
            caption=job["caption"],
            workers=job["workers"],
            account_id=account_id,
            file_id=file_id,
            progress=progress,
        )

    return str(
        await storage.download(
            file_id,
            output=path,
            workers=job["workers"],
            account_id=account_id,
            progress=progress,
        )
    )
