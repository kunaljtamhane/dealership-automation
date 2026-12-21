import logging
from datetime import datetime

from src.config import LOGS_DIR


def setup_logger() -> logging.Logger:
    """Configure console and file logging."""

    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("dealership_automation")
    logger.setLevel(logging.INFO)

    if logger.handlers:
        return logger

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")

    log_file = LOGS_DIR / f"run_{timestamp}.log"

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    file_handler = logging.FileHandler(
        log_file,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    logger.addHandler(console_handler)
    logger.addHandler(file_handler)

    logger.propagate = False

    return logger