from argparse import Namespace

from ..core import account


async def add_command(args: Namespace) -> None:
    """Start an interactive login.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    await account.add_account()


async def switch_command(args: Namespace) -> None:
    """Switch to the account specified in the command.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    await account.switch_account(args.account_id)


async def logout_command(args: Namespace) -> None:
    """Log out of the account specified in the command.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    await account.logout_account(args.account_id)
