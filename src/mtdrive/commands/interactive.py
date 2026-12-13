"""Load the optional UI only when explicitly requested."""

import sys
from argparse import Namespace


async def interactive_command(args: Namespace) -> None:
    try:
        from ..tui.app import MTDrive
    except ModuleNotFoundError as exc:
        if (exc.name or "").partition(".")[0] != "textual":
            raise
        raise RuntimeError(
            "Install the tui extra or run 'uv run --extra tui mtdrive interactive'."
        ) from None

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise RuntimeError("Interactive mode requires a terminal for input and output.")
    await MTDrive().run_async()
