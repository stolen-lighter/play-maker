from pathlib import Path

from play_maker.csv_store import CsvTracklistStore
from play_maker.models import (
    MessageReporter,
    PlaylistTracklist,
    PlaylistUploadResult,
    SpotifyGateway,
    Track,
)
from play_maker.services.spotify_client import SpotifyQuotaExceededError


class PlaylistUploader:
    """Creates private Spotify playlists from local CSV tracklists, syncing existing ones."""

    def __init__(
        self,
        client: SpotifyGateway,
        csv_dir: Path,
        store: CsvTracklistStore | None = None,
        reporter: MessageReporter = print,
    ) -> None:
        self.client: SpotifyGateway = client
        self.csv_dir: Path = csv_dir
        self.store: CsvTracklistStore = store or CsvTracklistStore(csv_dir)
        self._report: MessageReporter = reporter

    def upload_all(self) -> list[PlaylistUploadResult]:
        """Iterate over all CSV files in csv_dir and create or sync each Spotify playlist."""
        if not self.csv_dir.is_dir():
            raise FileNotFoundError(f"No .csv files found in {self.csv_dir}")

        csv_files = self.store.list_csv_files()
        if not csv_files:
            raise FileNotFoundError(f"No .csv files found in {self.csv_dir}")

        results: list[PlaylistUploadResult] = []
        try:
            user_id = self.client.get_current_user_id()
            existing_playlists = self.client.get_user_playlists()

            for csv_path in csv_files:
                tracklist = self.store.read_playlist(csv_path)
                result = self._sync_single(tracklist, csv_path.name, user_id, existing_playlists)
                results.append(result)
                self.client.save_uri_cache()
        except SpotifyQuotaExceededError as exc:
            self._report(f"\n[Aborted] {exc} Progress has been cached.")
        finally:
            self.client.save_uri_cache()

        return results

    def _resolve_uris(self, tracks: list[Track]) -> tuple[list[str], list[Track]]:
        """Resolve Spotify URIs for the given tracks, returning (uris, missing_tracks)."""
        uris: list[str] = []
        missing: list[Track] = []
        for track in tracks:
            if uri := self.client.find_track_uri(track.artist, track.title):
                uris.append(uri)
            else:
                missing.append(track)
        return uris, missing

    def _sync_single(
        self,
        tracklist: PlaylistTracklist,
        csv_filename: str,
        user_id: str,
        existing_playlists: dict[str, str],
    ) -> PlaylistUploadResult:
        """Create a new playlist or append missing tracks to an existing Spotify playlist."""
        self._report(f"\n--- Uploading: {csv_filename} ---")
        existing_id = existing_playlists.get(tracklist.name)

        if existing_id is not None:
            sp_tracks = self.client.get_playlist_tracks(existing_id)
            existing_keys = {Track(artist=a, title=t).normalized_key() for a, t in sp_tracks}
            pending_tracks = [t for t in tracklist.tracks if t.normalized_key() not in existing_keys]

            if not pending_tracks:
                self._report(f"  Playlist '{tracklist.name}' is already up to date.")
                return PlaylistUploadResult(
                    playlist_name=tracklist.name,
                    playlist_id=existing_id,
                    spotify_url="",
                    added_count=0,
                    created=False,
                )

            uris, missing = self._resolve_uris(pending_tracks)
            if uris:
                self.client.add_tracks(existing_id, uris)
            self._report(f"  Synced {len(uris)} new songs to existing playlist '{tracklist.name}'")
            if missing:
                self._report("  Missing: " + ", ".join(f"{t.title} by {t.artist}" for t in missing))
            return PlaylistUploadResult(
                playlist_name=tracklist.name,
                playlist_id=existing_id,
                spotify_url="",
                added_count=len(uris),
                missing_tracks=missing,
                created=False,
            )

        uris, missing = self._resolve_uris(tracklist.tracks)
        if not uris:
            self._report(f"  No matches found in '{csv_filename}'. Skipping.")
            return PlaylistUploadResult(
                playlist_name=tracklist.name,
                playlist_id=None,
                spotify_url="",
                added_count=0,
                missing_tracks=missing,
                created=False,
            )

        playlist_id, spotify_url = self.client.create_private_playlist(
            user_id=user_id,
            name=tracklist.name,
            description=f"Created from {csv_filename}",
        )
        existing_playlists[tracklist.name] = playlist_id
        self.client.add_tracks(playlist_id, uris)

        self._report(f"  Added {len(uris)} songs -> {spotify_url}")
        if missing:
            self._report("  Missing: " + ", ".join(f"{t.title} by {t.artist}" for t in missing))
        return PlaylistUploadResult(
            playlist_name=tracklist.name,
            playlist_id=playlist_id,
            spotify_url=spotify_url,
            added_count=len(uris),
            missing_tracks=missing,
            created=True,
        )
