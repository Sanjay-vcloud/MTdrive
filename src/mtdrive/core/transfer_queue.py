"""Persist and run each account's transfer jobs in insertion order."""

import sqlite3
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractContextManager, closing, contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from . import db_manager, storage
from .account import account_directory
from .channel import resolve_storage_channel


@dataclass(frozen=True)
class TransferJob:
    id: int
    kind: str
    path: str
    workers: int
    file_id: str
    channel_id: int | None
    caption: str | None
    drive_id: int | None = None
    digest: str | None = None


def list_pending(account_id: int, *, kind: str | None = None) -> list[TransferJob]:
    """Return a snapshot of pending transfers in insertion order."""
    rows = db_manager.list_transfers(account_id, kind=kind)
    return [TransferJob(**row) for row in rows]


def remove_item(account_id: int, item_id: int, *, kind: str | None = None) -> None:
    """Remove a matching job unless the queue is busy."""
    with queue_lock(account_id):
        if not db_manager.remove_transfer(account_id, item_id, kind=kind):
            raise ValueError(f"Queue item #{item_id} was not found.")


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
    storage.validate_upload_source(source)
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
    account_id: int, job: TransferJob, *, progress: storage.TransferProgress | None = None
) -> str:
    """Run one queued transfer using its stored options.

    Args:
        account_id: Owner of the queue and Telegram session.
        job: Pending transfer.
        progress: Callback for byte counts and transfer phases.

    Returns:
        Uploaded file ID or downloaded file path.
    """
    path = Path(job.path)
    file_id = job.file_id
    if job.drive_id is not None:
        from . import shared

        return str(await shared.download(
            job.drive_id, file_id, output=path, workers=job.workers,
            progress=progress, account_id=account_id, digest=job.digest,
        ))
    if job.kind == "upload":
        # A previous run may have committed the upload before removing this job.
        if db_manager.get_file(account_id, file_id) is not None:
            return file_id
        return await storage.upload(
            path,
            channel_id=job.channel_id,
            caption=job.caption,
            workers=job.workers,
            account_id=account_id,
            file_id=file_id,
            progress=progress,
        )

    return str(
        await storage.download(
            file_id,
            output=path,
            workers=job.workers,
            account_id=account_id,
            progress=progress,
        )
    )


JobProgress = Callable[[TransferJob], AbstractContextManager[storage.TransferProgress]]


async def run_pending(
    account_id: int,
    *,
    kind: str | None = None,
    progress: JobProgress | None = None,
    item_ids: set[int] | None = None,
) -> AsyncIterator[tuple[TransferJob, str]]:
    """Yield committed results in queue order, optionally for specific pending IDs.

    Validate the full selection under the queue lock before running any job.
    Close the iterator if stopping early to release the lock.
    """
    with queue_lock(account_id):
        jobs = list_pending(account_id, kind=kind)
        if item_ids is not None:
            jobs = [job for job in jobs if job.id in item_ids]
            if len(jobs) != len(item_ids):
                raise ValueError("The selected jobs are no longer pending.")
        for job in jobs:
            try:
                result = None
                reporter = progress(job) if progress else nullcontext()
                with reporter as report:
                    result = await run_item(account_id, job, progress=report)
                # A reporter may suppress an exception. Never drop an unfinished job.
                if result is None:
                    raise RuntimeError("Transfer did not finish.")
            except Exception as error:
                raise RuntimeError(
                    f"Queue item #{job.id} remains pending: {error}"
                ) from error

            db_manager.remove_transfer(account_id, job.id, kind=kind)
            yield job, result
