from ..core import account


async def add_command(args):
    await account.add_account()


async def switch_command(args):
    await account.switch_account(args.account_id)


async def logout_command(args):
    await account.logout_account(args.account_id)
