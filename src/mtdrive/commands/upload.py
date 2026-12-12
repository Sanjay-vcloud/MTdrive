from argparse import Namespace

from ..core.storage import upload
from ..utils.ui import print_success, transfer_progress


async def upload_command(args: Namespace) -> None:
    """Upload one file and show its download ID.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    with transfer_progress() as progress:
        file_id = await upload(
            args.file_path,
            channel_id=args.channel,
            caption=args.caption,
            workers=args.workers,
            progress=progress,
        )
    print_success(f"Uploaded file. File ID: {file_id}")
