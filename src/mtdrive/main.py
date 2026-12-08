import asyncio
import logging
import sys
from asyncio.log import logger

from .cli import create_parser
from .utils import setup_logging

setup_logging()
logger = logging.getLogger(__name__)

def run() -> int:
    args = create_parser().parse_args()
    try:
        asyncio.run(args.handler(args))
    except (NotImplementedError, ValueError, RuntimeError) as error:
        print(f"mtdrive: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
