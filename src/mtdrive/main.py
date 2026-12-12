import asyncio
from sqlite3 import Error as DatabaseError

from telethon.errors import RPCError

from .cli import create_parser
from .utils import setup_logging
from .utils.ui import print_error


def run() -> int:
    """Run the selected CLI command and translate expected failures to exit codes.

    Returns:
        Zero on success, one on failure, or 130 on interruption.
    """
    args = create_parser().parse_args()
    try:
        setup_logging()
        asyncio.run(args.handler(args))
    except (
        NotImplementedError,
        ValueError,
        RuntimeError,
        OSError,
        DatabaseError,
        RPCError,
    ) as error:
        print_error(f"mtdrive: {error}")
        return 1
    except KeyboardInterrupt:
        print_error("Interrupted.")
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
