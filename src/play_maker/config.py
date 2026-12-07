from collections.abc import Mapping
import json
import os
import sys
from pathlib import Path
from typing import TypedDict, cast

DEFAULT_CONFIG_TEMPLATE: dict[str, object] = {
        "spotify": {
            "client_id": "<YOUR_CLIENT_ID>",
            "client_secret": "<YOUR_CLIENT_SECRET>",
            "redirect_uri": "http://127.0.0.1:8888/callback",
            },
        "music_directory": "/path/to/your/music",
        "csv_directory": "/path/to/your/csvs",
        }

class ConfigCreatedError(RuntimeError):
    """Raised when no config.json exists and a starter template was just created."""

    def __init__(self, config_path: Path) -> None:
        self.config_path: Path = config_path
        super().__init__(
                f"Created a template config at: {config_path}\n" +
                "Please fill in your Spotify credentials and folder paths, then run play-maker again."
                )


class ConfigValidationError(RuntimeError):
    """Raised when config.json is malformed, missing required keys, or uses placeholders."""

class SpotifyConfig(TypedDict):
    client_id: str
    client_secret: str
    redirect_uri: str

class AppConfig(TypedDict):
    music_directory: str
    csv_directory: str
    spotify: SpotifyConfig

def get_user_log_dir(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return the OS-appropriate default directory for play-maker log files."""
    target_platform = platform or sys.platform
    env_map = env if env is not None else os.environ
    home_dir = home or Path.home()

    if target_platform == "win32":
        local_app_data = env_map.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else home_dir / "AppData" / "Local"
        return base / "play-maker" / "Logs"
    if target_platform == "darwin":
        return home_dir / "Library" / "Logs" / "play-maker"

    xdg_state = env_map.get("XDG_STATE_HOME")
    base = Path(xdg_state) if xdg_state else home_dir / ".local" / "state"
    return base / "play-maker"


class ConfigManager:
    """Resolves, loads, saves play-maker's JSON configuration."""

    def __init__(
            self,
            cwd: Path | None = None,
            user_config_dir: Path | None = None,
            user_log_dir: Path | None = None,
            ) -> None:
        self._cwd: Path | None = cwd
        self._user_config_dir: Path | None = user_config_dir
        self._user_log_dir: Path | None = user_log_dir
        self.base_dir: Path = self._resolve_base_dir()
        self.config_path: Path = self.base_dir / "config.json"
        self.data: AppConfig = self._load_and_validate()

    def _load_and_validate(self) -> AppConfig:
        try:
            raw = cast(object, json.loads(self.config_path.read_text(encoding="utf-8")))
        except json.JSONDecodeError as exc:
            raise ConfigValidationError(
                f"Invalid JSON in config file {self.config_path}: {exc}"
            ) from exc

        if not isinstance(raw, dict):
            raise ConfigValidationError(
                f"Config file {self.config_path} must contain a JSON object."
            )

        raw_dict = cast(dict[str, object], raw)
        music_dir = raw_dict.get("music_directory")
        csv_dir = raw_dict.get("csv_directory")
        spotify = raw_dict.get("spotify")

        if not isinstance(music_dir, str) or not music_dir.strip():
            raise ConfigValidationError(
                f"Config {self.config_path} is missing a non-empty 'music_directory' string."
            )
        if not isinstance(csv_dir, str) or not csv_dir.strip():
            raise ConfigValidationError(
                f"Config {self.config_path} is missing a non-empty 'csv_directory' string."
            )
        if not isinstance(spotify, dict):
            raise ConfigValidationError(
                f"Config {self.config_path} is missing a 'spotify' configuration object."
            )

        sp_dict = cast(dict[str, object], spotify)
        for key in ("client_id", "client_secret", "redirect_uri"):
            val = sp_dict.get(key)
            if not isinstance(val, str):
                raise ConfigValidationError(
                    f"Config {self.config_path} is missing string field 'spotify.{key}'."
                )

        return {
            "music_directory": music_dir.strip(),
            "csv_directory": csv_dir.strip(),
            "spotify": {
                "client_id": cast(str, sp_dict["client_id"]).strip(),
                "client_secret": cast(str, sp_dict["client_secret"]).strip(),
                "redirect_uri": cast(str, sp_dict["redirect_uri"]).strip(),
            },
        }

    def validate_spotify_credentials(self) -> None:
        """Ensure Spotify credentials are non-empty and no longer starter placeholders."""
        sp = self.data["spotify"]
        placeholders = {"<YOUR_CLIENT_ID>", "<YOUR_CLIENT_SECRET>"}
        if (
            not sp["client_id"]
            or not sp["client_secret"]
            or not sp["redirect_uri"]
            or sp["client_id"] in placeholders
            or sp["client_secret"] in placeholders
        ):
            raise ConfigValidationError(
                f"Spotify credentials in {self.config_path} are missing or still placeholders. Update them in config.json or via Settings."
            )

    @property
    def log_dir(self) -> Path:
        """Return the active directory for application log files."""
        return self._user_log_dir or get_user_log_dir()

    @property
    def log_file(self) -> Path:
        """Return the primary rotating log file path."""
        return self.log_dir / "play-maker.log"

    @property
    def music_dir(self) -> Path:
        return Path(self.data["music_directory"]).expanduser()

    @property
    def csv_dir(self) -> Path:
        return Path(self.data["csv_directory"]).expanduser()

    def save(self) -> None:
        _ = self.config_path.write_text(json.dumps(self.data, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def _get_user_config_dir() -> Path:
        if sys.platform == "win32":
            return Path.home() / "AppData" / "Roaming" / "play-maker"
        return Path.home() / ".config" / "play-maker"


    def _resolve_base_dir(self) -> Path:
        cwd = self._cwd or Path.cwd()
        cwd_config = cwd / "config.json"
        if cwd_config.is_file():
            return cwd

        user_dir = self._user_config_dir or self._get_user_config_dir()
        user_config = user_dir / "config.json"
        if user_config.is_file():
            return user_dir

        user_dir.mkdir(parents=True, exist_ok=True)
        _ = user_config.write_text(json.dumps(DEFAULT_CONFIG_TEMPLATE, indent=2) + "\n", encoding="utf-8")
        raise ConfigCreatedError(user_config)
