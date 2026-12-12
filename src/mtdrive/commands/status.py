from argparse import Namespace

from ..core.db_manager import get_account_status
from ..utils.ui import status_panel


async def status_command(args: Namespace) -> None:
    """Display account status from SQLite.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    active_id, accounts = get_account_status()
    status_panel(active_id, accounts)
