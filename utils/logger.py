import logging
import os
import sys
from datetime import datetime


class ColoredFormatter(logging.Formatter):
    """Custom formatter to add color and readable structure to console logs."""

    GREY = "\x1b[38;20m"
    BLUE = "\x1b[34;20m"
    GREEN = "\x1b[32;20m"
    YELLOW = "\x1b[33;20m"
    RED = "\x1b[31;20m"
    BOLD_RED = "\x1b[31;1m"
    CYAN = "\x1b[36;20m"
    RESET = "\x1b[0m"

    FORMATS = {
        logging.DEBUG: GREY + "[%(asctime)s] [%(levelname)s] (%(name)s) %(message)s" + RESET,
        logging.INFO: CYAN + "[%(asctime)s]" + RESET + " %(message)s",
        logging.WARNING: YELLOW + "[%(asctime)s] [WARN] %(message)s" + RESET,
        logging.ERROR: RED + "[%(asctime)s] [ERROR] %(message)s" + RESET,
        logging.CRITICAL: BOLD_RED + "[%(asctime)s] [CRITICAL] %(message)s" + RESET,
    }

    def format(self, record):
        log_fmt = self.FORMATS.get(record.levelno, "[%(asctime)s] [%(levelname)s] %(message)s")
        formatter = logging.Formatter(log_fmt, datefmt="%Y-%m-%d %H:%M:%S")
        return formatter.format(record)


def setup_logger(name: str = "kite_trader", log_to_file: bool = True) -> logging.Logger:
    """Configures and returns a logger instance writing to console and daily log file."""
    logger = logging.getLogger(name)
    if logger.hasHandlers():
        return logger

    logger.setLevel(logging.INFO)

    # Console Handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(ColoredFormatter())
    logger.addHandler(console_handler)

    # File Handler
    if log_to_file:
        log_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "logs")
        os.makedirs(log_dir, exist_ok=True)
        today = datetime.now().strftime("%Y-%m-%d")
        file_path = os.path.join(log_dir, f"trader_{today}.log")

        file_handler = logging.FileHandler(file_path, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_formatter = logging.Formatter(
            "[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        file_handler.setFormatter(file_formatter)
        logger.addHandler(file_handler)

    return logger
