from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
from typing import Final

from play_maker.csv_store import CsvTracklistStore
from play_maker.models import MessageReporter, PlaylistTracklist, Track
from play_maker.services.id3_reader import read_mp3_tags


class LocalExporter:
    """Scans local genre/subgenre MP3 directories and creates corresponding CSV tracklists."""

    _LEADING_NUM_RE: Final[re.Pattern[str]] = re.compile(r"^\d+[\s._-]+")
    _LEADING_TRACK_PREFIX_RE: Final[re.Pattern[str]] = re.compile(r"^\d+\s*-\s*")
    _BRACKET_GROUP_RE: Final[re.Pattern[str]] = re.compile(r"\s*[\(\[]([^)\]]*)[\)\]]")
    _NOISE_TAG_RE: Final[re.Pattern[str]] = re.compile(
        r"^(?:(?:official\s*(?:music\s*)?(?:video|audio|lyric(?:\s*video)?|visualizer))|lyrics?|audio|hd|hq|mv|rip|explicit|clean|free\s*download|\d{2,4}\s*kbps|mp3|flac|wav|aac|m4a|ogg|\d{4}|www\.\S+)$",
        re.IGNORECASE,
    )
    _COUNTRY_CODE_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Z]{2,3}$")

    def __init__(
        self,
        music_dir: Path,
        csv_dir: Path,
        store: CsvTracklistStore | None = None,
        max_workers: int = 4,
        reporter: MessageReporter = print,
    ) -> None:
        self.music_dir: Path = music_dir
        self.csv_dir: Path = csv_dir
        self.store: CsvTracklistStore = store or CsvTracklistStore(csv_dir)
        self.max_workers: int = max(1, max_workers)
        self._report: MessageReporter = reporter

    @classmethod
    def _strip_noise_tags(cls, value: str) -> str:
        def replace_group(match: re.Match[str]) -> str:
            inner = " ".join(match.group(1).split()).strip()
            if not inner:
                return ""
            if cls._COUNTRY_CODE_RE.match(inner) or cls._NOISE_TAG_RE.match(inner):
                return ""
            return match.group(0)

        return cls._BRACKET_GROUP_RE.sub(replace_group, value)

    @classmethod
    def _clean_field(cls, value: str, strip_leading_num: bool = False) -> str:
        cleaned = cls._strip_noise_tags(value)
        if strip_leading_num:
            cleaned = cls._LEADING_NUM_RE.sub("", cleaned)
        return " ".join(cleaned.split()).strip()

    @classmethod
    def parse_filename(cls, stem: str) -> Track | None:
        """Parse an MP3 filename stem ('Artist - Title') into a Track, or None if invalid."""
        normalized = stem
        if match := cls._LEADING_TRACK_PREFIX_RE.match(normalized):
            remainder = normalized[match.end() :]
            if "-" in remainder:
                normalized = remainder

        separator = " - " if " - " in normalized else "-"
        artist, found, title = normalized.partition(separator)
        if not found:
            return None

        clean_artist = cls._clean_field(artist, strip_leading_num=True)
        clean_title = cls._clean_field(title)
        if not (clean_artist and clean_title):
            return None
        return Track(artist=clean_artist, title=clean_title)

    def _discover_targets(self) -> list[tuple[str, Path]]:
        """Return sorted (playlist_name, folder) pairs for all genres and subgenres."""
        targets: list[tuple[str, Path]] = []
        genre_dirs = sorted(
            (p for p in self.music_dir.iterdir() if p.is_dir()),
            key=lambda p: p.name.casefold(),
        )
        for genre_dir in genre_dirs:
            subfolders = sorted(
                (p for p in genre_dir.iterdir() if p.is_dir()),
                key=lambda p: p.name.casefold(),
            )
            if subfolders:
                targets.extend((f"{genre_dir.name}_{sub.name}", sub) for sub in subfolders)
            else:
                targets.append((genre_dir.name, genre_dir))
        return targets

    def _extract_track(self, mp3: Path) -> tuple[Path, Track | None]:
        """Extract Track metadata from ID3 tags first, falling back to filename parsing."""
        return mp3, self.parse_filename(mp3.stem) or read_mp3_tags(mp3)

    def _export_folder(self, playlist_name: str, folder: Path) -> Path | None:
        """Parse MP3 files in a folder in parallel and write them to a CSV file."""
        mp3s = sorted(
            (f for f in folder.iterdir() if f.is_file() and f.suffix.lower() == ".mp3"),
            key=lambda p: p.name.casefold(),
        )
        if not mp3s:
            return None

        if self.max_workers == 1 or len(mp3s) == 1:
            extracted = [self._extract_track(mp3) for mp3 in mp3s]
        else:
            workers = min(self.max_workers, len(mp3s))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                extracted = list(pool.map(self._extract_track, mp3s))

        tracks: list[Track] = []
        for mp3, track in extracted:
            if track is not None:
                tracks.append(track)
            else:
                self._report(f"\t! Skipping (bad format): {mp3.stem}")

        out_file = self.store.write_playlist(PlaylistTracklist(name=playlist_name, tracks=tracks))
        self._report(f"\t--> Wrote {len(tracks)} songs to {out_file.name}")
        return out_file

    def export_all(self) -> list[Path]:
        """Scan music_dir and export all discovered genre/subgenre folders to CSV files."""
        if not self.music_dir.is_dir():
            raise FileNotFoundError(f"Music directory not found: {self.music_dir}")
        self.store.ensure_dir()

        exported: list[Path] = []
        for playlist_name, folder in self._discover_targets():
            self._report(f"Exporting '{playlist_name}' from {folder}")
            if out_file := self._export_folder(playlist_name, folder):
                exported.append(out_file)
        return exported
