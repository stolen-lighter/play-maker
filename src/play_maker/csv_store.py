import csv
from pathlib import Path
from play_maker.models import PlaylistTracklist, Track

class CsvTracklistStore:
    """Reads and writes standardized playlist CSV files in a target directory."""

    CSV_HEADER: tuple[str, str] = ("Artist Name", "Track_name")

    def __init__(self, csv_dir: Path) -> None:
        self.csv_dir: Path = csv_dir

    def ensure_dir(self) -> None:
        """Verify that the configured CSV directory exists."""
        if not self.csv_dir.is_dir():
            raise FileNotFoundError(f"CSV directory not found: {self.csv_dir}")

    def list_csv_files(self) -> list[Path]:
        """Return all CSV files in csv_dir sorted deterministically by name."""
        self.ensure_dir()
        return sorted(self.csv_dir.glob("*.csv"))

    def read_playlist(self, csv_path: Path) -> PlaylistTracklist:
        """Read a single CSV file into a PlaylistTracklist."""
        tracks: list[Track] = []
        with csv_path.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                artist = (row.get(self.CSV_HEADER[0]) or "").strip()
                title = (row.get(self.CSV_HEADER[1]) or "").strip()
                if artist and title:
                    tracks.append(Track(artist=artist, title=title))
        return PlaylistTracklist(name=csv_path.stem, tracks=tracks)

    def write_playlist(self, tracklist: PlaylistTracklist) -> Path:
        """Write a PlaylistTracklist to <csv_dir>/<name>.csv and return the path."""
        self.ensure_dir()
        out_file = self.csv_dir / f"{tracklist.name}.csv"
        with out_file.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(self.CSV_HEADER)
            writer.writerows((t.artist, t.title) for t in tracklist.tracks)
        return out_file
