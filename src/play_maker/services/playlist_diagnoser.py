
"""Diagnostic tool comparing local CSV tracklists against live Spotify playlists."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from play_maker.csv_store import CsvTracklistStore
from play_maker.models import (
    DiagnosisReport,
    MessageReporter,
    PlaylistDiagnosis,
    PlaylistTracklist,
    SpotifyGateway,
    Track,
)


class PlaylistDiagnoser:
    """Checks for missing tracks, intra-playlist duplicates, and cross-playlist duplicates."""

    def __init__(
        self,
        client: SpotifyGateway,
        csv_dir: Path,
        store: CsvTracklistStore | None = None,
        max_workers: int = 4,
        reporter: MessageReporter = print,
    ) -> None:
        """Initialize the diagnoser with a SpotifyGateway, CSV directory, and optional store."""
        self.client: SpotifyGateway = client
        self.csv_dir: Path = csv_dir
        self.store: CsvTracklistStore = store or CsvTracklistStore(csv_dir)
        self.max_workers: int = max(1, max_workers)
        self._report: MessageReporter = reporter

    def _fetch_playlist_tracks(
        self,
        matched_playlists: list[tuple[str, str]],
    ) -> dict[str, list[Track]]:
        """Fetch tracks for all matched playlists, optionally in parallel."""
        if not matched_playlists:
            return {}

        def fetch_one(item: tuple[str, str]) -> tuple[str, list[Track]]:
            name, playlist_id = item
            raw_tracks = self.client.get_playlist_tracks(playlist_id)
            return name, [Track(artist=a, title=t) for a, t in raw_tracks]

        if self.max_workers == 1 or len(matched_playlists) == 1:
            return dict(fetch_one(item) for item in matched_playlists)

        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(matched_playlists))) as pool:
            return dict(pool.map(fetch_one, matched_playlists))

    @staticmethod
    def _diagnose_single(
        local: PlaylistTracklist,
        sp_tracks: list[Track],
    ) -> tuple[PlaylistDiagnosis, dict[tuple[str, str], Track]]:
        """Compare one local playlist against its Spotify counterpart."""
        local_by_key: dict[tuple[str, str], Track] = {}
        for track in local.tracks:
            _ = local_by_key.setdefault(track.normalized_key(), track)

        sp_by_key: dict[tuple[str, str], Track] = {}
        counts: Counter[tuple[str, str]] = Counter()
        for track in sp_tracks:
            key = track.normalized_key()
            _ = sp_by_key.setdefault(key, track)
            counts[key] += 1

        missing_keys = sorted(set(local_by_key) - set(sp_by_key))
        missing_tracks = [local_by_key[k] for k in missing_keys]

        dupe_keys = sorted(k for k, count in counts.items() if count > 1)
        intra_duplicates = [(sp_by_key[k], counts[k]) for k in dupe_keys]

        diagnosis = PlaylistDiagnosis(
            name=local.name,
            found_on_spotify=True,
            missing_tracks=missing_tracks,
            intra_duplicates=intra_duplicates,
        )
        return diagnosis, sp_by_key

    def diagnose(self) -> DiagnosisReport:
        """Compare local CSVs with Spotify playlists and return a structured DiagnosisReport."""
        csv_files = self.store.list_csv_files()
        local_tracklists = [self.store.read_playlist(csv_path) for csv_path in csv_files]
        spotify_playlists = self.client.get_user_playlists()

        matched = [
            (tl.name, spotify_playlists[tl.name])
            for tl in local_tracklists
            if tl.name in spotify_playlists
        ]
        sp_tracks_by_name = self._fetch_playlist_tracks(matched)

        playlist_diagnoses: list[PlaylistDiagnosis] = []
        track_locations: defaultdict[tuple[str, str], list[str]] = defaultdict(list)
        display_tracks: dict[tuple[str, str], Track] = {}

        for tl in local_tracklists:
            if tl.name not in sp_tracks_by_name:
                playlist_diagnoses.append(PlaylistDiagnosis(name=tl.name, found_on_spotify=False))
                continue

            diagnosis, sp_by_key = self._diagnose_single(tl, sp_tracks_by_name[tl.name])
            playlist_diagnoses.append(diagnosis)
            for key, track in sp_by_key.items():
                _ = display_tracks.setdefault(key, track)
                track_locations[key].append(tl.name)

        cross_duplicates = [
            (display_tracks[key], playlist_names)
            for key, playlist_names in sorted(track_locations.items())
            if len(playlist_names) > 1
        ]
        return DiagnosisReport(
            total_local_playlists=len(local_tracklists),
            playlists=playlist_diagnoses,
            cross_duplicates=cross_duplicates,
        )




    def run(self) -> DiagnosisReport:
        """Run the playlist diagnosis and write the report to playlist_diagnosis.txt."""
        self.store.ensure_dir()
        report = self.diagnose()
        report_path = self.csv_dir / "playlist_diagnosis.txt"
        _ = report_path.write_text(report.format_text(), encoding="utf-8")
        self._report(f"\nDiagnosis complete. Report saved to: {report_path}")
        return report
