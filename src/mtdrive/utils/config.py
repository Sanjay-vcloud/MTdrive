import logging
import logging.config
from pathlib import Path

from .ui import error_console

"""
This module sets up the logging configuration for the mtdrive application.
it configures both console and file logging, with different formats and levels for each.
The console logging uses the RichHandler for enhanced output, while the file logging uses a RotatingFileHandler to manage log file size and backups. The logs are stored in a "logs" directory,
which is created if it does not exist. The logging configuration is applied to the root logger, allowing all log messages from the application to be captured and formatted according to the specified settings.
"""
def setup_logging():

    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)

    logging.config.dictConfig({

        "version": 1,

        "disable_existing_loggers": False,

        "formatters": {

            "standard": {
                "format": (
                    "%(asctime)s | "
                    "%(levelname)s | "
                    "%(name)s:%(lineno)d | "
                    "%(message)s"
                ),
                "datefmt": "%Y-%m-%d %H:%M:%S"
            },

            "rich": {
                "format": "%(message)s"
            }
        },

        "handlers": {

            "console": {
                "class": "rich.logging.RichHandler",
                "level": "INFO",
                "formatter": "rich",
                "console": error_console,
                "show_time": True,
                "show_level": True,
                "show_path": False,
                "rich_tracebacks": True,
                "markup": False,
                "log_time_format": "[%H:%M:%S]",
            },

            "file": {
                "class": "logging.handlers.RotatingFileHandler",
                "filename": "logs/mtdrive.log",
                "maxBytes": 5 * 1024 * 1024,
                "backupCount": 3,
                "encoding": "utf-8",
                "level": "DEBUG",
                "formatter": "standard",
            }
        },

        "root": {
            "level": "DEBUG",
            "handlers": ["console", "file"]
        }
    })
