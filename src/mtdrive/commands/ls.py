from argparse import Namespace

from ..core.channel import require_active_account, resolve_storage_channel
from ..core.db_manager import list_files
from ..utils.ui import files_table


async def ls_command(args: Namespace) -> None:
    """List files using the selected channel and optional limit.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    account_id = require_active_account()
    channel = resolve_storage_channel(account_id, args.channel)
    files = list_files(account_id, channel["channel_id"], args.limit)
    files_table(channel["name"], channel["channel_id"], files)
