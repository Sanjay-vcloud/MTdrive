from ..core.channel import initialize_storage


async def init_command(args):
    await initialize_storage(args.name)
