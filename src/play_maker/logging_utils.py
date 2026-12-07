import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


class AppFileLogger:
    """Writes timestamped task messages to a rotating OS-specific log file."""

    def __init__(
        self,
        log_file: Path,
        max_bytes: int = 2_000_000,
        backup_count: int = 3,
    ) -> None:
        self.log_file: Path = log_file
        self.log_file.parent.mkdir(parents=True, exist_ok=True)

        self._handler: RotatingFileHandler = RotatingFileHandler(
            self.log_file,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        self._handler.setFormatter(
            logging.Formatter("%(asctime)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
        )

        self._logger: logging.Logger = logging.getLogger(f"play_maker.file.{id(self)}")
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False
        self._logger.addHandler(self._handler)

    def log(self, message: str) -> None:
        """Write each line of message to the log file."""
        lines = message.splitlines()
        if not lines:
            self._logger.info("")
            return
        for line in lines:
            self._logger.info("%s", line)

    def close(self) -> None:
        """Flush and close the underlying file handler."""
        self._logger.removeHandler(self._handler)
        self._handler.close()
