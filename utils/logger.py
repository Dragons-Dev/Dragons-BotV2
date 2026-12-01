import logging
from datetime import datetime as dt
from pathlib import Path

from colorama import Fore, Style

from config import log_level

FMT = "{levelname[0]} | [{asctime}] | [{name}] | [{module}:{lineno}] | {message}"
DATE_FMT = "%Y-%m-%d %H:%M:%S"

FORMATS: dict[int, str] = {
    logging.DEBUG: (
        Fore.WHITE
        + Style.BRIGHT
        + "{levelname[0]}"
        + Style.RESET_ALL
        + Fore.WHITE
        + " | "
        + "[{asctime},{msecs:n}]"
        + " | "
        + Style.BRIGHT
        + "[{name}]"
        + Style.RESET_ALL
        + Fore.WHITE
        + " | "
        + "[{module}:{lineno}]"
        + " | "
        + "{message}"
        + Style.RESET_ALL
    ),
    logging.INFO: (
        Fore.GREEN
        + Style.BRIGHT
        + "{levelname[0]}"
        + Style.RESET_ALL
        + Fore.GREEN
        + " | "
        + "[{asctime},{msecs:n}]"
        + " | "
        + Style.BRIGHT
        + "[{name}]"
        + Style.RESET_ALL
        + Fore.GREEN
        + " | "
        + "[{module}:{lineno}]"
        + " | "
        + "{message}"
        + Style.RESET_ALL
    ),
    logging.WARNING: (
        Fore.YELLOW
        + Style.BRIGHT
        + "{levelname[0]}"
        + Style.RESET_ALL
        + Fore.YELLOW
        + " | "
        + "[{asctime},{msecs:n}]"
        + " | "
        + Style.BRIGHT
        + "[{name}]"
        + Style.RESET_ALL
        + Fore.YELLOW
        + " | "
        + "[{module}:{lineno}]"
        + " | "
        + "{message}"
        + Style.RESET_ALL
    ),
    logging.ERROR: (
        Fore.RED
        + Style.BRIGHT
        + "{levelname[0]}"
        + Style.RESET_ALL
        + Fore.RED
        + " | "
        + "[{asctime},{msecs:n}]"
        + " | "
        + Style.BRIGHT
        + "[{name}]"
        + Style.RESET_ALL
        + Fore.RED
        + " | "
        + "[{module}:{lineno}]"
        + " | "
        + "{message}"
        + Style.RESET_ALL
    ),
    logging.CRITICAL: (
        Fore.RED
        + Style.BRIGHT
        + "{levelname[0]}"
        + " | "
        + "[{asctime},{msecs:n}]"
        + " | "
        + Style.BRIGHT
        + "[{name}]"
        + " | "
        + "[{module}:{lineno}]"
        + " | "
        + "{message}"
        + Style.RESET_ALL
    ),
}

_LEVEL_FORMATTERS: dict[int, logging.Formatter] = {
    level: logging.Formatter(fmt, style="{", datefmt=DATE_FMT) for level, fmt in FORMATS.items()
}
_DEFAULT_FORMATTER = logging.Formatter(FMT, style="{", datefmt=DATE_FMT)

_SHARED_FILE_HANDLERS: dict[Path, logging.FileHandler] = {}
_CONSOLE_HANDLER: logging.StreamHandler | None = None


class CustomFormatter(logging.Formatter):
    """A custom formatter for the console logger with cached per-level formatters."""

    def format(self, record: logging.LogRecord) -> str:
        formatter = _LEVEL_FORMATTERS.get(record.levelno, _DEFAULT_FORMATTER)
        return formatter.format(record)


def rem_log(active_log_file: Path | str | None = None, log_dir: Path | str = "logs", max_files: int = 7) -> None:
    """Remove oldest log files in `log_dir` when more than `max_files` exist, preserving `active_log_file`."""
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    all_files = [p for p in log_path.iterdir() if p.is_file()]
    if len(all_files) <= max_files:
        return

    active_resolved = Path(active_log_file).resolve() if active_log_file is not None else None
    removable = [p for p in all_files if active_resolved is None or p.resolve() != active_resolved]
    removable.sort(key=lambda p: (p.stat().st_mtime, p.name))

    to_remove = len(all_files) - max_files
    for file_path in removable[:to_remove]:
        try:
            file_path.unlink()
        except OSError:
            pass


def _get_shared_file_handler(log_file: Path) -> logging.FileHandler:
    resolved = log_file.resolve()
    handler = _SHARED_FILE_HANDLERS.get(resolved)
    if handler is not None:
        return handler

    rem_log(active_log_file=log_file, log_dir=log_file.parent)
    handler = logging.FileHandler(log_file, mode="a", encoding="utf-8")
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(logging.Formatter(FMT, style="{", datefmt=DATE_FMT))
    _SHARED_FILE_HANDLERS[resolved] = handler
    return handler


def _get_shared_console_handler() -> logging.StreamHandler:
    global _CONSOLE_HANDLER
    if _CONSOLE_HANDLER is None:
        _CONSOLE_HANDLER = logging.StreamHandler()
        _CONSOLE_HANDLER.setLevel(log_level)
        _CONSOLE_HANDLER.setFormatter(CustomFormatter())
    return _CONSOLE_HANDLER


def close_shared_file_handlers() -> None:
    """Close and clear all cached shared file handlers."""
    for handler in list(_SHARED_FILE_HANDLERS.values()):
        try:
            handler.close()
        except Exception:
            pass
    _SHARED_FILE_HANDLERS.clear()


class CustomLogger(logging.Logger):
    """A custom file and console logger sharing a single UTF-8 FileHandler per log file."""

    def __init__(self, name: str, start_stamp: dt, *, log_dir: Path | str = "logs"):
        super().__init__(name=name)
        self.start_stamp = start_stamp
        log_file = Path(log_dir) / f"{self.start_stamp.strftime('%Y-%m-%d_%H+%M')}.log"
        file_handler = _get_shared_file_handler(log_file)
        if file_handler not in self.handlers:
            self.addHandler(file_handler)
        console_handler = _get_shared_console_handler()
        if console_handler not in self.handlers:
            self.addHandler(console_handler)


if __name__ == "__main__":
    log = CustomLogger(start_stamp=dt.now(), name="hey")
    log.debug("Debug")
    log.info("Info")
    log.warning("Warning")
    log.error("Error")
    log.critical("Critical")
    close_shared_file_handlers()
