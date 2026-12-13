from argparse import Namespace

from ..core import channel, storage
from ..utils.ui import channels_table, console, init_panel, print_success


async def list_command(args: Namespace) -> None:
    """Show the active account's storage channels.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    channels_table(channel.list_channels())


async def create_command(args: Namespace) -> None:
    """Create a channel using the supplied title.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    created = await channel.create_channel(args.title)
    init_panel(created.name, created.channel_id, title="MTDrive Channel Created")


async def delete_command(args: Namespace) -> None:
    """Delete the specified saved channel.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    if args.dry_run:
        selected, files = storage.list_files(args.channel_id)
        label = "default channel" if selected.is_default else "channel"
        console.print(
            f"Would delete Telegram {label} {selected.name} (ID: {selected.channel_id}) "
            f"and all its messages. Locally indexed files: {len(files)}.",
            markup=False,
        )
        return
    await channel.delete_channel(args.channel_id)
    print_success(f"Deleted channel {args.channel_id}.")


async def set_default_command(args: Namespace) -> None:
    """Choose an existing channel for future storage operations."""
    await channel.set_default_channel(args.channel_id)
    print_success(f"Default channel set to {args.channel_id}.")
