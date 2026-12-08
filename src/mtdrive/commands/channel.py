from ..core import channel


async def create_command(args):
    await channel.create_channel(args.title)


async def delete_command(args):
    await channel.delete_channel(args.channel_id)
