from argparse import Namespace

from ..core.storage import download
from ..utils.ui import print_success, transfer_progress


async def download_command(args: Namespace) -> None:
    """Download and verify one file, then display its path.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    with transfer_progress() as progress:
        output = await download(
            args.file_id, output=args.output, workers=args.workers, progress=progress
        )
    print_success(f"Downloaded to {output}")
