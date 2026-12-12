from argparse import Namespace

from ..core import channel


async def list_command(args: Namespace) -> None:
    """Show the active account's storage channels.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    channel.list_channels()


async def create_command(args: Namespace) -> None:
    """Create a channel using the supplied title.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    await channel.create_channel(args.title)


async def delete_command(args: Namespace) -> None:
    """Delete the specified saved channel.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    await channel.delete_channel(args.channel_id)
