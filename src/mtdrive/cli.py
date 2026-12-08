import argparse
from pathlib import Path

from . import __version__
from .commands import account, channel
from .commands.download import download_command
from .commands.init import init_command
from .commands.status import status_command
from .commands.upload import upload_command
from .core.channel import DEFAULT_CHANNEL_NAME
from .core.storage import DEFAULT_WORKERS


def positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a positive integer") from None
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mtdrive",
        description="Personal file storage backed by Telegram.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="Set up the default storage channel")
    init.add_argument("--name", default=DEFAULT_CHANNEL_NAME, help="Storage channel title")
    init.set_defaults(handler=init_command)
    commands.add_parser("status", help="Show the active account and other logged-in accounts").set_defaults(
        handler=status_command
    )

    accounts = commands.add_parser("account", help="Manage saved Telegram accounts")
    account_commands = accounts.add_subparsers(dest="action", required=True)
    account_commands.add_parser("add", help="Add a Telegram account").set_defaults(
        handler=account.add_command
    )
    switch = account_commands.add_parser("switch", help="Select a saved account")
    switch.add_argument("account_id", type=positive_int)
    switch.set_defaults(handler=account.switch_command)
    logout = account_commands.add_parser("logout", help="Log out of a saved account")
    logout.add_argument("account_id", type=positive_int)
    logout.set_defaults(handler=account.logout_command)

    channels = commands.add_parser("channel", help="Manage storage channels")
    channel_commands = channels.add_subparsers(dest="action", required=True)
    create = channel_commands.add_parser("create", help="Create a storage channel")
    create.add_argument("title")
    create.set_defaults(handler=channel.create_command)
    delete = channel_commands.add_parser("delete", help="Delete a storage channel")
    delete.add_argument("channel_id", type=int)
    delete.set_defaults(handler=channel.delete_command)

    upload = commands.add_parser("upload", help="Upload one file")
    upload.add_argument("file_path", type=Path)
    upload.add_argument("--channel", type=int, help="Use this channel ID instead of the default")
    upload.add_argument("--caption", help="File caption (defaults to the generated file ID)")
    upload.set_defaults(handler=upload_command)

    download = commands.add_parser("download", help="Download one file by ID")
    download.add_argument("file_id")
    download.add_argument("--output", type=Path, help="Destination file path")
    download.set_defaults(handler=download_command)

    for transfer in (upload, download):
        transfer.add_argument("--workers", type=positive_int, default=DEFAULT_WORKERS,
                              help="Parallel transfer connections (default: %(default)s)")
    return parser
