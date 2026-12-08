from ..core.storage import upload


async def upload_command(args):
    await upload(
        args.file_path, channel_id=args.channel, caption=args.caption, workers=args.workers
    )
