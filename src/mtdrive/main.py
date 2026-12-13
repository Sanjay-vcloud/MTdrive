import asyncio
import sys
from sqlite3 import Error as DatabaseError

from telethon.errors import RPCError

from .cli import create_parser
from .core.channel import NoActiveAccount, NoDefaultChannel
from .utils import setup_logging
from .utils.ui import print_error


def run() -> int:
    """Run the selected CLI command and translate expected failures to exit codes.

    Returns:
        Zero on success, one on failure, or 130 on interruption.
    """
    argv = sys.argv[1:]
    if argv[:1] == ["-i"]:
        argv[0] = "interactive"
    args = create_parser().parse_args(argv)
    try:
        setup_logging(terminal=args.command != "interactive")
        asyncio.run(args.handler(args))
    except (
        NotImplementedError,
        ValueError,
        RuntimeError,
        OSError,
        DatabaseError,
        RPCError,
    ) as error:
        hint = ""
        if isinstance(error, NoActiveAccount):
            hint = " Run 'mtdrive account add' or 'mtdrive account switch'."
        elif isinstance(error, NoDefaultChannel):
            hint = " Run 'mtdrive init', 'mtdrive channel set-default ID' or pass --channel."
        print_error(f"mtdrive: {error}{hint}")
        return 1
    except KeyboardInterrupt:
        print_error("Interrupted.")
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
