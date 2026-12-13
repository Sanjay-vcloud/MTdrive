import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .ui.console import terminal_log_handler


def setup_logging(*, terminal: bool = True) -> None:
    """Configure Rich terminal warnings and a rotating diagnostic logfile.

    Returns:
        None.
    """
    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)

    file_handler = RotatingFileHandler(
        log_dir / "mtdrive.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(levelname)s | %(name)s:%(lineno)d | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    handlers = [file_handler]
    if terminal:
        handlers.append(terminal_log_handler())
    logging.basicConfig(level=logging.DEBUG, handlers=handlers, force=True)
