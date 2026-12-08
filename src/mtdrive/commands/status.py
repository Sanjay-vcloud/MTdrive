from ..core.db_manager import get_account_status
from ..utils.ui import status_panel


async def status_command(args):
    active_id, accounts = get_account_status()
    status_panel(active_id, accounts)
