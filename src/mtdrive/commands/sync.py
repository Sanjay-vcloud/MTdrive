"""Terminal adapters for account metadata synchronization and recovery."""

from argparse import Namespace

from ..core import sync
from ..utils.ui import console, print_success


async def sync_command(args: Namespace) -> None:
    if args.mode == "auto":
        if args.prefer:
            raise ValueError("Use 'mtdrive sync auto on' or 'mtdrive sync auto off'.")
        sync.set_automatic(args.setting == "on")
        print_success(f"Automatic sync is {args.setting} for this account on this device.")
        return
    result = await sync.synchronize(args.mode or "sync", prefer=args.prefer)
    auto = "on" if result.automatic else "off"
    console.print(f"Revision {result.revision} · Automatic sync {auto}")
    if args.mode == "status":
        console.print(f"Pending outgoing {result.outgoing} · incoming {result.incoming}")
        for conflict in result.conflicts:
            console.print(f"Conflict: {conflict}", markup=False, style="warning")
    else:
        print_success(f"Sent {result.outgoing} · Received {result.incoming}")


async def restore_command(args: Namespace) -> None:
    if args.list:
        if args.replace:
            raise ValueError("Choose either --list or --replace.")
        backups = await sync.list_backups()
        if not backups:
            console.print("No metadata backups.")
        for message_id, date in backups:
            console.print(f"Message {message_id} · {date}", markup=False)
        return
    result = await sync.restore(message_id=args.message_id, replace=args.replace)
    print_success(
        f"Restored {result.channels} channels and {result.files} files "
        f"from message {result.message_id}. Local queue preserved."
    )
    if result.safety_copy:
        console.print(f"Previous metadata saved to {result.safety_copy}", markup=False)
