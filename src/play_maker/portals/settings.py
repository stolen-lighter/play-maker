from typing import Protocol

from rich.prompt import Prompt
from play_maker.config import ConfigManager
from play_maker.ui.menu import Menu, MenuItem


class Prompter(Protocol):
    """Callable prompting the user for a single line of settings input."""

    def __call__(self, label: str, default: str = ..., password: bool = ...) -> str: ...


def _silent_ask(label: str, default: str = "", password: bool = False) -> str:
    value = Prompt.ask(label, default=default, password=password)
    # Move up 1 line and clear the prompt + typed input from terminal scrollback
    print("\033[1A\033[2K", end="", flush=True)
    return value.strip()


def build_settings_menu(cfg: ConfigManager, prompter: Prompter | None = None) -> Menu:
    """Build the Settings submenu bound to ConfigManager."""
    ask: Prompter = prompter or _silent_ask

    def edit_music_dir() -> None:
        new_dir = ask("Enter new Music Directory", default=cfg.data["music_directory"]).strip()
        if new_dir:
            cfg.data["music_directory"] = new_dir
            cfg.save()

    def edit_csv_dir() -> None:
        new_dir = ask("Enter new CSV Directory", default=cfg.data["csv_directory"]).strip()
        if new_dir:
            cfg.data["csv_directory"] = new_dir
            cfg.save()

    def edit_spotify_creds() -> None:
        client_id = ask("Client ID", default=cfg.data["spotify"]["client_id"]).strip()
        client_secret = ask("Client Secret", password=True).strip()
        redirect_uri = ask("Redirect URI", default=cfg.data["spotify"]["redirect_uri"]).strip()
        if client_id:
            cfg.data["spotify"]["client_id"] = client_id
        if client_secret:
            cfg.data["spotify"]["client_secret"] = client_secret
        if redirect_uri:
            cfg.data["spotify"]["redirect_uri"] = redirect_uri
        cfg.save()

    return Menu(
        title="Settings",
        items=[
            MenuItem(
                label=lambda: f"Music Dir: {cfg.data['music_directory']}",
                task=edit_music_dir,
                interactive_prompt=True,
            ),
            MenuItem(
                label=lambda: f"CSV Dir:   {cfg.data['csv_directory']}",
                task=edit_csv_dir,
                interactive_prompt=True,
            ),
            MenuItem(
                label="Update Spotify Credentials",
                task=edit_spotify_creds,
                interactive_prompt=True,
            ),
            MenuItem("← Back", nav="BACK"),
        ],
    )
