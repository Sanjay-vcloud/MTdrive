import argparse
from pathlib import Path

from . import __version__
from .commands import account, channel
from .commands import queue as queue_commands
from .commands.backup import backup_command
from .commands.configure import configure_command
from .commands.delete import delete_command
from .commands.download import download_command
from .commands.init import init_command
from .commands.interactive import interactive_command
from .commands.ls import ls_command
from .commands.shared import shared_command
from .commands.status import status_command
from .commands.sync import restore_command, sync_command
from .commands.upload import upload_command
from .core.channel import DEFAULT_CHANNEL_NAME
from .core.storage import DEFAULT_WORKERS, FileSort


def positive_int(value: str) -> int:
    """Parse a positive integer argument.

    Args:
        value: Argument text from the command line.

    Returns:
        The parsed integer.
    """
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a positive integer") from None
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    if number > 2**63 - 1:
        raise argparse.ArgumentTypeError("value exceeds the signed 64-bit range")
    return number


def create_parser() -> argparse.ArgumentParser:
    """Define the MTDrive command tree and argument validation.

    Returns:
        The configured argument parser.
    """
    parser = argparse.ArgumentParser(
        prog="mtdrive",
        description="Personal file storage backed by Telegram.",
        epilog="Use mtdrive -i as a shortcut for mtdrive interactive.",
    )

    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser(
        "interactive", help="Open the terminal interface (shortcut: -i)"
    ).set_defaults(handler=interactive_command)

    shared = commands.add_parser("shared", help="Publish or browse read-only shared drives")
    shared.set_defaults(handler=shared_command)
    actions = shared.add_subparsers(dest="shared_action", required=True)
    for action, help_text in {
        "enable": "Publish this channel's file index to all members and enable updates",
        "disable": "Post a disabled marker (does not remove Telegram members or history)",
        "list": "List locally connected and published drives",
        "discover": "Find shared indexes in joined private channels",
        "connect": "Connect a read-only drive and cache its index",
        "refresh": "Verify access and update a connected drive",
        "disconnect": "Remove the local shared index without leaving Telegram",
        "ls": "Browse cached shared files",
        "download": "Download a verified shared file",
        "queue": "Add a shared download to the normal queue",
    }.items():
        command = actions.add_parser(action, help=help_text, description=help_text)
        if action not in ("discover", "list"):
            command.add_argument("channel_id", type=positive_int)
        if action == "ls":
            command.add_argument("--search", default="", help="Filter by filename or file ID")
            command.add_argument("--sort", choices=list(FileSort), default=FileSort.NEWEST)
        if action in ("download", "queue"):
            command.add_argument("file_id")
            command.add_argument("--output", type=Path)
            command.add_argument("--workers", type=positive_int, default=DEFAULT_WORKERS)

    commands.add_parser(
        "configure", help="Set up Telegram API credentials on this device"
    ).set_defaults(handler=configure_command)

    # init command
    init = commands.add_parser("init", help="Set up the default storage channel")
    init.add_argument(
        "--name", default=DEFAULT_CHANNEL_NAME, help="Storage channel title"
    )
    init.set_defaults(handler=init_command)

    backup = commands.add_parser(
        "backup", help="Back up the active account's metadata and queue to Telegram"
    )
    backup.add_argument(
        "--include-global",
        action="store_true",
        help="Also upload the registry of all local accounts to this account's channel",
    )
    backup.set_defaults(handler=backup_command)

    sync = commands.add_parser("sync", help="Merge account metadata across devices")
    sync.set_defaults(handler=sync_command)
    sync.add_argument(
        "--prefer", choices=("local", "remote"),
        help="Resolve conflicting records during two-way sync",
    )
    modes = sync.add_subparsers(dest="mode")
    modes.add_parser("status", help="Compare local and remote metadata")
    modes.add_parser("push", help="Publish pending changes")
    modes.add_parser("pull", help="Apply remote changes and keep pending local changes")
    auto = modes.add_parser("auto", help="Set automatic sync for this account and device")
    auto.add_argument("setting", choices=("on", "off"))

    restore = commands.add_parser(
        "restore", help="Recover the active account's file index"
    )
    selection = restore.add_mutually_exclusive_group()
    selection.add_argument("--list", action="store_true", help="List metadata backups")
    selection.add_argument(
        "--message-id", type=positive_int, help="Backup message ID (default: latest)"
    )
    restore.add_argument(
        "--replace", action="store_true",
        help="Save a safety copy and replace existing metadata",
    )
    restore.set_defaults(handler=restore_command)

    # status command
    commands.add_parser(
        "status", help="Show the active account and other logged-in accounts"
    ).set_defaults(handler=status_command)

    # account and channel commands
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
    channel_commands.add_parser(
        "list", help="List saved storage channels"
    ).set_defaults(handler=channel.list_command)
    create = channel_commands.add_parser("create", help="Create a storage channel")
    create.add_argument("title")
    create.set_defaults(handler=channel.create_command)
    delete = channel_commands.add_parser("delete", help="Delete a storage channel")
    delete.add_argument("channel_id", type=positive_int)
    delete.add_argument(
        "--dry-run", action="store_true", help="Preview local impact without deleting"
    )
    delete.set_defaults(handler=channel.delete_command)
    select = channel_commands.add_parser(
        "set-default", help="Choose an existing channel as the default"
    )
    select.add_argument("channel_id", type=positive_int)
    select.set_defaults(handler=channel.set_default_command)

    # file commands
    files = commands.add_parser("ls", help="List files saved in a storage channel")
    files.add_argument(
        "--channel", type=positive_int, help="Use this channel ID instead of the default"
    )
    files.add_argument(
        "--limit", type=positive_int, help="Maximum number of files to show"
    )
    files.add_argument(
        "--sort", choices=list(FileSort), default=FileSort.NEWEST,
        help="Order before limiting results (name: A-Z, name-desc: Z-A, default: newest)",
    )
    files.set_defaults(handler=ls_command)

    delete_file = commands.add_parser("delete", help="Delete one or more saved files")
    delete_file.add_argument("file_ids", nargs="+", metavar="FILE_ID")
    delete_file.add_argument(
        "--channel", type=positive_int, help="Use this channel ID instead of the default"
    )
    delete_file.add_argument(
        "--dry-run", action="store_true", help="Validate and preview files without deleting"
    )
    delete_file.set_defaults(handler=delete_command)

    # upload and download commands
    upload = commands.add_parser("upload", help="Upload one file")
    upload.add_argument("file_path", type=Path)
    upload.add_argument(
        "--channel", type=positive_int, help="Use this channel ID instead of the default"
    )
    upload.add_argument(
        "--caption", help="File caption (defaults to the generated file ID)"
    )
    upload.set_defaults(handler=upload_command)

    download = commands.add_parser("download", help="Download one file by ID")
    download.add_argument("file_id")
    download.add_argument("--output", type=Path, help="Destination file path")
    download.set_defaults(handler=download_command)

    for name, kind, add_handler in (
        ("uploadqueue", "upload", queue_commands.add_upload_command),
        ("downloadqueue", "download", queue_commands.add_download_command),
        ("queue", None, None),
    ):
        queue = commands.add_parser(
            name, help="Manage pending " + (kind or "file") + " transfers"
        )
        actions = queue.add_subparsers(dest="action", required=True)
        if add_handler is not None:
            add = actions.add_parser("add", help="Save a transfer for later")
            add.set_defaults(handler=add_handler)
            add.add_argument(
                "--workers",
                "--worker",
                type=positive_int,
                default=DEFAULT_WORKERS,
                help="Maximum connections per document (default: %(default)s)",
            )
            if kind == "upload":
                add.add_argument("file_path", type=Path)
                add.add_argument(
                    "--channel",
                    type=positive_int,
                    help="Storage channel ID (defaults to the account's default channel)",
                )
                add.add_argument("--caption", help="Caption for the first document")
            else:
                add.add_argument("file_id")
                add.add_argument("--output", type=Path, help="Destination file path")

        start = actions.add_parser("start", help="Run pending transfers one at a time")
        start.set_defaults(handler=queue_commands.start_command, kind=kind)
        actions.add_parser("list", help="Show pending transfers").set_defaults(
            handler=queue_commands.list_command, kind=kind
        )
        remove = actions.add_parser("remove", help="Remove a pending queue item")
        remove.add_argument("item_id", type=positive_int)
        remove.set_defaults(handler=queue_commands.remove_command, kind=kind)

    for transfer in (upload, download):
        transfer.add_argument(
            "--workers",
            type=positive_int,
            default=DEFAULT_WORKERS,
            help="Maximum TechLabTools connections per document (default: %(default)s)",
        )
    return parser
