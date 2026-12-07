import argparse
from collections.abc import Callable, Sequence
import sys
from typing import cast

from rich.console import Console

from play_maker.config import ConfigCreatedError, ConfigManager, ConfigValidationError
from play_maker.logging_utils import AppFileLogger
from play_maker.portals.main_menu import build_main_menu
from play_maker.portals.settings import build_settings_menu
from play_maker.services.spotify_client import SpotifyClient
from play_maker.state import AppContext
from play_maker.ui.navigator import MenuNavigator


def main(
    argv: Sequence[str] | None = None,
    config_factory: Callable[[], ConfigManager] = ConfigManager,
    client_factory: Callable[..., SpotifyClient] | None = None,
) -> None:
    parser = argparse.ArgumentParser(description="Local MP3 <-> Spotify Playlist Manager")
    _ = parser.add_argument(
            "action",
            nargs="?",
            choices=["export", "upload", "diagnose", "all"],
            help="Optional direct command (omit to launch interactive menu)",
            )
    _ = parser.add_argument(
            "--retry-missing",
            action="store_true",
            help="Retry Spotify lookups for tracks previously cached as missing",
            )

    args = parser.parse_args(argv)
    action = cast(str | None, args.action)

    try:
        cfg = config_factory()
    except (ConfigCreatedError, ConfigValidationError) as exc:
        sys.exit(str(exc))

    ctx = (
        AppContext(config=cfg, client_factory=client_factory)
        if client_factory is not None
        else AppContext(config=cfg)
    )
    ctx.retry_misses = cast(bool, args.retry_missing)

    file_logger = AppFileLogger(cfg.log_file)
    try:
        if action is None:
            console = Console()
            settings_menu = build_settings_menu(cfg)
            main_menu = build_main_menu(ctx, settings_menu=settings_menu)
            navigator = MenuNavigator(main_menu, console=console, log_file_path=cfg.log_file)

            def report_interactive(msg: str) -> None:
                file_logger.log(msg)
                navigator.log(msg)

            ctx.reporter = report_interactive
            navigator.run()
            return

        def report_cli(msg: str) -> None:
            file_logger.log(msg)
            print(msg)

        ctx.reporter = report_cli
        actions: dict[str, Callable[[],None]] = {
                "export": ctx.run_export,
                "upload": ctx.run_upload,
                "diagnose": ctx.run_diagnose,
                "all": ctx.run_all,
                }
        try:
            actions[action]()
        except ConfigValidationError as exc:
            file_logger.log(f"Error: {exc}")
            sys.exit(str(exc))
        except (Exception, SystemExit) as exc:
            file_logger.log(f"Error: {exc}")
            raise
    finally:
        file_logger.close()

if __name__ == "__main__":
    main()
