import logging

from rich.console import Console
from rich.logging import RichHandler
from rich.text import Text

from .theme import MTDRIVE_THEME

console = Console(theme=MTDRIVE_THEME)

error_console = Console(stderr=True, theme=MTDRIVE_THEME)


def terminal_log_handler() -> RichHandler:
    """Build the shared Rich terminal log handler.

    Returns:
        A Rich handler that renders warnings and errors to stderr.
    """
    return RichHandler(
        level=logging.WARNING,
        console=error_console,
        show_time=False,
        show_path=False,
        markup=False,
    )


def print_error(message: str) -> None:
    """Print an error message to stderr using the shared theme.

    Args:
        message: Plain text to display.

    Returns:
        None.
    """
    error_console.print(Text(message, style="error"))


def print_success(message: str) -> None:
    """Print a successful operation to stdout using the shared theme.

    Args:
        message: Plain text to display.

    Returns:
        None.
    """
    console.print(Text(message, style="success"))
