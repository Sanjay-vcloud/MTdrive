"""CLI handlers for persistent transfer queues."""

from argparse import Namespace
from pathlib import Path

from ..core import db_manager, transfer_queue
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
    queue_table(db_manager.list_transfers(require_active_account(), kind=args.kind))


async def remove_command(args: Namespace) -> None:
    """Remove a pending transfer job.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    account_id = require_active_account()
    with transfer_queue.queue_lock(account_id):
        if not db_manager.remove_transfer(account_id, args.item_id, kind=args.kind):
            raise ValueError(f"Queue item #{args.item_id} was not found.")
    print_success(f"Removed queue item #{args.item_id}.")


async def start_command(args: Namespace) -> None:
    """Run pending jobs in order, stopping at the first failure or interruption.

    Args:
        args: Parsed command arguments, including the optional transfer kind.

    Returns:
        None after all selected jobs finish.
    """
    account_id = require_active_account()
    with transfer_queue.queue_lock(account_id):
        jobs = db_manager.list_transfers(account_id, kind=args.kind)
        if not jobs:
            console.print("No pending transfers.")
            return

        for job in jobs:
            item_id = job["id"]
            path = Path(job["path"])
            console.print(f"Running {job['kind']} #{item_id}", style="heading")
            try:
                with transfer_progress() as progress:
                    result = await transfer_queue.run_item(
                        account_id, job, progress=progress
                    )
            except Exception as error:
                raise RuntimeError(
                    f"Queue item #{item_id} remains pending: {error}"
                ) from error

            db_manager.remove_transfer(account_id, item_id, kind=args.kind)
            if job["kind"] == "upload":
                print_success(f"Uploaded {path.name}. File ID: {result}")
            else:
                print_success(f"Downloaded to {result}")
