from argparse import Namespace

from telethon import TelegramClient

from ..core import account
from ..utils.ui import print_success


async def _login(client: TelegramClient) -> None:
    """Use Telethon's terminal prompts for phone, verification code and 2FA."""
    try:
        await client.start()
    except EOFError:
        raise RuntimeError("Login requires interactive input.") from None


async def add_command(args: Namespace) -> None:
    """Start an interactive login.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    name, account_id = await account.add_account(_login)
    print_success(f"Logged in as {name} (ID: {account_id})")


async def switch_command(args: Namespace) -> None:
    """Switch to the account specified in the command.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    await account.switch_account(args.account_id)
    print_success(f"Switched to Telegram account {args.account_id}.")


async def logout_command(args: Namespace) -> None:
    """Log out of the account specified in the command.

    Args:
        args: Parsed command arguments.

    Returns:
        None.
    """
    await account.logout_account(args.account_id)
    print_success(f"Logged out of Telegram account {args.account_id}.")
