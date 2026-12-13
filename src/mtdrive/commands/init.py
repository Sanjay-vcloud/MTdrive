from argparse import Namespace

from ..core.channel import initialize_storage
from ..utils.ui import init_panel


async def init_command(args: Namespace) -> None:
    """Initialize or display the default storage channel.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    default = await initialize_storage(args.name)
    init_panel(default.name, default.channel_id, title="MTDrive Default Channel")
