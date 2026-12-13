from argparse import Namespace

from ..core.storage import list_files
from ..utils.ui import files_table


async def ls_command(args: Namespace) -> None:
    """List files using the selected channel and optional limit.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    channel, files = list_files(args.channel, args.limit, sort=args.sort)
    files_table(channel.name, channel.channel_id, files)
