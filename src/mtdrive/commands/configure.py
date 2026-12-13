"""Prompt for the Telegram application credentials used on this device."""

import warnings
from argparse import Namespace
from getpass import GetPassWarning, getpass

from ..core import credentials


async def configure_command(args: Namespace) -> None:
    if credentials.is_configured():
        print("Telegram credentials are already configured.")
        return
    print("Get your Telegram API ID and hash from https://my.telegram.org/apps")
    try:
        api_id = input("Telegram API ID: ").strip()
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            api_hash = getpass("Telegram API hash (hidden): ").strip()
    except (EOFError, GetPassWarning):
        raise RuntimeError("Run mtdrive configure in an interactive terminal.") from None
    path = credentials.save(api_id, api_hash)
    print(f"Saved Telegram credentials to {path}")
