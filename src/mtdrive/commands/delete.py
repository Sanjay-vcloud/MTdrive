from argparse import Namespace
from contextlib import aclosing

from ..core.storage import delete_files, preview_deletion
from ..utils.ui import console, print_success


async def delete_command(args: Namespace) -> None:
    """Delete the requested file IDs from the selected storage channel.

    Args:
        args: Parsed file IDs and optional channel ID.

    Returns:
        None after reporting each successful deletion.
    """
    if args.dry_run:
        channel, targets = preview_deletion(args.file_ids, channel_id=args.channel)
        console.print(
            f"Would delete from {channel.name} (ID: {channel.channel_id})", markup=False
        )
        for item in targets:
            console.print(
                f"{item.filename} · {item.file_id} · Documents: {len(item.message_ids)}",
                markup=False,
            )
        return
    async with aclosing(
        delete_files(args.file_ids, channel_id=args.channel)
    ) as deleted:
        async for file_id in deleted:
            print_success(f"Deleted file {file_id}.")
