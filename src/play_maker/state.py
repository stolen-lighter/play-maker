from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from play_maker.config import ConfigManager, SpotifyConfig
from play_maker.csv_store import CsvTracklistStore
from play_maker.models import MessageReporter
from play_maker.services.local_exporter import LocalExporter
from play_maker.services.playlist_diagnoser import PlaylistDiagnoser
from play_maker.services.playlist_uploader import PlaylistUploader
from play_maker.services.spotify_client import SpotifyClient

def _default_client_factory(
        spotify_cfg: SpotifyConfig,
        cache_dir: Path,
        reporter: MessageReporter = print,
        ) -> SpotifyClient:
    return SpotifyClient(spotify_cfg, cache_dir, reporter=reporter)

@dataclass
class AppContext:
    """Centralizes lazy client initialization and service creation across CLI and TUI"""

    config: ConfigManager
    client_factory: Callable[..., SpotifyClient] = _default_client_factory
    reporter: MessageReporter = print
    retry_misses: bool = False
    _spotify: SpotifyClient | None = field(default=None, init=False, repr=False)
    _spotify_snapshot: tuple[str, str, str] | None = field(default=None, init=False, repr=False)

    def _emit(self,message: str) -> None:
        """Delegate progress output to the current reporter"""
        self.reporter(message)

    @property
    def spotify(self) -> SpotifyClient:
        """Return a cached SpotifyClient, refreshing automatically if credentials change."""
        self.config.validate_spotify_credentials()
        sp_cfg = self.config.data["spotify"]
        snapshot = (
                sp_cfg["client_id"],
                sp_cfg["client_secret"],
                sp_cfg["redirect_uri"],
                )
        if self._spotify is None or self._spotify_snapshot != snapshot:
            try:
                self._spotify = self.client_factory(sp_cfg, self.config.base_dir, self._emit)
            except TypeError:
                self._spotify = self.client_factory(sp_cfg, self.config.base_dir)
            self._spotify_snapshot = snapshot
        self._spotify.retry_misses = self.retry_misses
        return self._spotify

    @property
    def csv_store(self) -> CsvTracklistStore:
        """Return a CsvTracklistStore bound to the current configured CSV directory"""
        return CsvTracklistStore(self.config.csv_dir)

    def exporter(self) -> LocalExporter:
        """Create a LocalExporter using current directory settings."""
        return LocalExporter(
                self.config.music_dir,
                self.config.csv_dir,
                store=self.csv_store,
                reporter=self._emit,
                )

    def uploader(self) -> PlaylistUploader:
        """Create a PlaylistUploader using the shared SpotifyClient and current CSV directory."""
        return PlaylistUploader(
                self.spotify,
                self.config.csv_dir,
                store=self.csv_store,
                reporter=self._emit,
                )

    def diagnoser(self) -> PlaylistDiagnoser:
        """Create a PlaylistDiagnoser using the shared SpotifyClient and current CSV directory."""
        return PlaylistDiagnoser(
                self.spotify,
                self.config.csv_dir,
                store=self.csv_store,
                reporter=self._emit,
                )

    def run_export(self) -> None:
        _ = self.exporter().export_all()

    def run_upload(self) -> None:
        _ = self.uploader().upload_all()

    def run_diagnose(self) -> None:
        _ = self.diagnoser().run()

    def run_all(self) -> None:

        _ = self.exporter().export_all()
        _ = self.uploader().upload_all()
        _ = self.diagnoser().run()
