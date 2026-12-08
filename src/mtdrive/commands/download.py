from ..core.storage import download


async def download_command(args):
    await download(args.file_id, output=args.output, workers=args.workers)
