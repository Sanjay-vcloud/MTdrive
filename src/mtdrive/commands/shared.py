"""Terminal adapter for read-only shared channel indexes."""

from argparse import Namespace

from rich.text import Text

from ..core import shared
from ..core.channel import require_active_account
from ..utils.ui import console, files_table, print_success, transfer_progress


async def shared_command(args: Namespace) -> None:
    action = args.shared_action
    if action in ("discover", "list"):
        drives = await shared.discover() if action == "discover" else shared.connections()
        if not drives:
            console.print("No shared drives found.")
        for drive in drives:
            role = "Publisher" if drive.publishing else "Read only"
            console.print(Text(f"{drive.channel_id}  {drive.name}  {role}  Revision {drive.revision}"))
        return

    channel_id = args.channel_id
    if action in ("enable", "disable"):
        drive = await shared.publish(channel_id, disable=action == "disable")
        print_success(f"Sharing {action}d for {drive.name}. Revision {drive.revision}.")
    elif action in ("connect", "refresh"):
        drive = await shared.refresh(channel_id, connect=action == "connect")
        print_success(f"{drive.name} · {drive.count} files · Revision {drive.revision}")
    elif action == "disconnect":
        shared.disconnect(channel_id)
        print_success("Disconnected locally. Telegram membership is unchanged.")
    elif action == "ls":
        drive, files = shared.list_files(channel_id, search=args.search, sort=args.sort)
        files_table(drive.name, channel_id, files)
    elif action == "queue":
        job = shared.enqueue(require_active_account(), channel_id, args.file_id,
                             output=args.output, workers=args.workers)
        print_success(f"Queued shared download #{job}.")
    elif action == "download":
        with transfer_progress() as progress:
            path = await shared.download(channel_id, args.file_id, output=args.output,
                                         workers=args.workers, progress=progress)
        print_success(f"Downloaded to {path}")
