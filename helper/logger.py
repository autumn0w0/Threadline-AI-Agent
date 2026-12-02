"""
Per-module loggers: coloured console output plus a daily-rotated file in logs/.

    from helper.logger import get_logger
    logger = get_logger(__name__)      # -> logs/<module name>.log
"""
import inspect
import logging
import os
from logging.handlers import TimedRotatingFileHandler

from colorlog import ColoredFormatter
from dotenv import load_dotenv

load_dotenv()

BASE_LOG_DIR = os.getenv("BASE_LOG_DIR", "logs")
DEFAULT_NAME = "threadline"
LOG_FORMAT = "%(levelname)s - %(filename)s:%(lineno)d - %(message)s"
FILE_LOG_FORMAT = "%(asctime)s - %(levelname)s - [%(filename)s:%(lineno)d - %(funcName)s()] - %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
LOG_COLORS = {"DEBUG": "blue", "INFO": "green", "WARNING": "yellow", "ERROR": "red", "CRITICAL": "bold_red"}

_initialized_loggers: set[str] = set()


class CustomTimedRotatingFileHandler(TimedRotatingFileHandler):
    """Rotated files keep the .log extension: 'file.log.2024-11-21' -> 'file.2024-11-21.log'."""

    def rotation_filename(self, default_name):
        dir_name, base_name = os.path.split(default_name)
        parts = base_name.split(".")
        if len(parts) >= 3:  # ['filename', 'log', '2024-11-21']
            return os.path.join(dir_name, f"{parts[0]}.{'.'.join(parts[2:])}.log")
        return default_name


def setup_logger(logger_name=DEFAULT_NAME, log_file=None, log_level=logging.INFO, color=True, backup_count=5):
    """A logger with a console handler and a file handler that rotates daily at midnight."""
    if logger_name in _initialized_loggers:
        return logging.getLogger(logger_name)

    logger = logging.getLogger(logger_name)
    logger.setLevel(log_level)
    logger.propagate = False
    logger.handlers = []

    console_handler = logging.StreamHandler()
    if color:
        console_handler.setFormatter(ColoredFormatter("%(log_color)s" + LOG_FORMAT, datefmt=DATE_FORMAT,
                                                      log_colors=LOG_COLORS))
    else:
        console_handler.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT))
    logger.addHandler(console_handler)

    log_file = log_file or os.path.join(BASE_LOG_DIR, f"{logger_name}.log")
    os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)
    file_handler = CustomTimedRotatingFileHandler(log_file, when="midnight", interval=1,
                                                  backupCount=backup_count, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(FILE_LOG_FORMAT, datefmt=DATE_FORMAT))
    logger.addHandler(file_handler)

    _initialized_loggers.add(logger_name)
    return logger


def get_logger(name=None, log_file=None, log_level=logging.INFO, color=True, backup_count=5):
    """Get or create a logger; name defaults to the calling module's name."""
    if name is None:
        module = inspect.getmodule(inspect.stack()[1][0])
        name = module.__name__ if module else DEFAULT_NAME
    return setup_logger(name, log_file=log_file, log_level=log_level, color=color, backup_count=backup_count)
