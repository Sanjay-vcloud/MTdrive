from argparse import Namespace
from contextlib import aclosing

from ..core.storage import delete_files
from ..utils.ui import print_success


async def delete_command(args: Namespace) -> None:
    """Delete the requested file IDs from the selected storage channel.

    Args:
        args: Parsed file IDs and optional channel ID.

    Returns:
        None after reporting each successful deletion.
    """
    async with aclosing(
        delete_files(args.file_ids, channel_id=args.channel)
    ) as deleted:
        async for file_id in deleted:
            print_success(f"Deleted file {file_id}.")
