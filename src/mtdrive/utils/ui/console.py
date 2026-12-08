from rich.console import Console
from .theme import MTDRIVE_THEME

console = Console(theme=MTDRIVE_THEME)

error_console = Console(stderr=True, theme=MTDRIVE_THEME)
