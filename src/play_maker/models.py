from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

MessageReporter = Callable[[str], None]

@dataclass(frozen=True, slots=True)
class Track:
    """Single musical track with artist and title."""

    artist: str
    title: str

    def normalized_key(self) -> tuple[str, str]:
        """Return a case-folded (artist, title) tuple for comparisons."""
        return (self.artist.casefold(), self.title.casefold())

    def uri_cache_key(self) -> str:
        """Return the canonical key used in track_uri_cache.json."""
        return f"{self.artist.lower()}::{self.title.lower()}"

    def display(self) -> str:
        """Return a human-readable 'Artist - Title' string."""
        return f"{self.artist} - {self.title}"

@dataclass(frozen=True, slots=True)
class PlaylistTracklist:
    """Represents a named playlist and its ordered list of tracks."""

    name: str
    tracks: list[Track]

@dataclass(frozen=True, slots=True)
class PlaylistUploadResult:
    """Outcome summary for uploading or syncing a single playlist CSV."""

    playlist_name: str
    playlist_id: str | None
    spotify_url: str
    added_count: int
    missing_tracks: list[Track] = field(default_factory=list)
    created: bool = False

@dataclass(frozen=True, slots=True)
class PlaylistDiagnosis:
    """Diagnostic findings for a single local CSV playlist vs Spotify."""

    name: str
    found_on_spotify: bool
    missing_tracks: list[Track] = field(default_factory=list)
    intra_duplicates: list[tuple[Track, int]] = field(default_factory=list)

@dataclass(frozen=True, slots=True)
class DiagnosisReport:
    """Aggregated diagnosis report across all local playlists."""

    total_local_playlists: int
    playlists: list[PlaylistDiagnosis] = field(default_factory=list)
    cross_duplicates: list[tuple[Track, list[str]]] = field(default_factory=list)

    def format_text(self) -> str:
        """Render the diagnosis report as a human-readable plain text document."""
        lines: list[str] = [f"Found {self.total_local_playlists} local playlists to diagnose."]

        for pl in self.playlists:
            lines.append(f"\n--- Diagnosing Playlist: {pl.name} ---")
            if not pl.found_on_spotify:
                lines.append(f"\t- Playlist '{pl.name}' not found on Spotify.")
                continue

            if pl.missing_tracks:
                lines.append(" - Missing from Spotify:")
                for track in pl.missing_tracks:
                    lines.append(f"\t- {track.display()}")
            else:
                lines.append(" - No missing songs.")

            if pl.intra_duplicates:
                lines.append(" - Duplicate songs within playlist:")
                for track, count in pl.intra_duplicates:
                    lines.append(f"\t- '{track.display()}' ({count}x)")
            else:
                lines.append(" - No intra-playlist duplicates.")

        lines.append("\n--- Cross-Playlist Duplicates ---")
        if self.cross_duplicates:
            for track, playlist_names in self.cross_duplicates:
                lines.append(f"\t- '{track.display()}' found in: {', '.join(playlist_names)}")
        else:
            lines.append(" - None found.")

        return "\n".join(lines) + "\n"

class SpotifyGateway(Protocol):
    """Abstraction over Spotify API operations used by playlist services."""

    def get_current_user_id(self) -> str: ...

    def get_user_playlists(self) -> dict[str, str]: ...

    def get_playlist_tracks(self, playlist_id: str) -> list[tuple[str, str]]: ...

    def find_track_uri(self, artist: str, track: str) -> str | None: ...

    def create_private_playlist(self, user_id: str, name: str, description: str) -> tuple[str, str]: ...

    def add_tracks(self, playlist_id: str, track_uris: list[str]) -> None: ...

    def save_uri_cache(self) -> None: ...
