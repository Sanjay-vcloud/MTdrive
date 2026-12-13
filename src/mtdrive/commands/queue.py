"""CLI handlers for persistent transfer queues."""

from argparse import Namespace
from contextlib import aclosing
from pathlib import Path

from ..core import transfer_queue
from ..core.channel import require_active_account
from ..utils.ui import console, print_success, queue_table, transfer_progress


async def add_upload_command(args: Namespace) -> None:
    """Save an upload in the active account's queue.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    item = transfer_queue.add_upload(
        require_active_account(),
        args.file_path,
        channel_id=args.channel,
        workers=args.workers,
        caption=args.caption,
    )
    print_success(f"Queued upload #{item}.")


async def add_download_command(args: Namespace) -> None:
    """Save a download in the active account's queue.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    item = transfer_queue.add_download(
        require_active_account(), args.file_id, output=args.output, workers=args.workers
    )
    print_success(f"Queued download #{item}.")


async def list_command(args: Namespace) -> None:
    """Show the selected pending transfer jobs.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    queue_table(transfer_queue.list_pending(require_active_account(), kind=args.kind))


async def remove_command(args: Namespace) -> None:
    """Remove a pending transfer job.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    transfer_queue.remove_item(require_active_account(), args.item_id, kind=args.kind)
    print_success(f"Removed queue item #{args.item_id}.")


def _job_progress(job: transfer_queue.TransferJob):
    console.print(f"Running {job.kind} #{job.id}", style="heading")
    return transfer_progress()


async def start_command(args: Namespace) -> None:
    """Show progress and results for the selected queue."""
    results = transfer_queue.run_pending(
        require_active_account(), kind=args.kind, progress=_job_progress
    )
    empty = True
    async with aclosing(results):
        async for job, result in results:
            empty = False
            if job.kind == "upload":
                print_success(f"Uploaded {Path(job.path).name}. File ID: {result}")
            else:
                print_success(f"Downloaded to {result}")
    if empty:
        console.print("No pending transfers.")
