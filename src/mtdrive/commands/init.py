from argparse import Namespace

from ..core.channel import initialize_storage


async def init_command(args: Namespace) -> None:
    """Initialize or display the default storage channel.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    await initialize_storage(args.name)
