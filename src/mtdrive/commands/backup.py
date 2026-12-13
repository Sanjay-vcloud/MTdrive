from argparse import Namespace

from ..core.backup import BACKUP_CHANNEL, backup
from ..utils.ui import print_success


async def backup_command(args: Namespace) -> None:
    """Report the databases uploaded to the private backup channel."""
    result = await backup(include_global=args.include_global)
    print_success(
        f"Backed up {', '.join(result.documents)} for account {result.account_id} "
        f"to {BACKUP_CHANNEL} (ID: {result.channel_id})."
    )
