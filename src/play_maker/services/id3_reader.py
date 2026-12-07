"""Lightweight pure-Python ID3v2 / ID3v1 tag reader for MP3 files."""

from pathlib import Path
from typing import Final

from play_maker.models import Track

_ID3V2_ARTIST_FRAMES: Final[frozenset[str]] = frozenset({"TPE1", "TP1"})
_ID3V2_ALBUM_ARTIST_FRAMES: Final[frozenset[str]] = frozenset({"TPE2", "TP2"})
_ID3V2_TITLE_FRAMES: Final[frozenset[str]] = frozenset({"TIT2", "TT2"})


def _decode_synchsafe(raw: bytes) -> int:
    value = 0
    for byte in raw:
        value = (value << 7) | (byte & 0x7F)
    return value


def _undo_unsynchronisation(data: bytes) -> bytes:
    return data.replace(b"\xff\x00", b"\xff")


def _decode_text_frame(payload: bytes) -> str:
    if not payload:
        return ""
    encoding = payload[0]
    raw_text = payload[1:]

    if encoding == 0:
        text = raw_text.decode("latin-1", errors="replace")
    elif encoding == 1:
        text = raw_text.decode("utf-16", errors="replace")
    elif encoding == 2:
        text = raw_text.decode("utf-16-be", errors="replace")
    elif encoding == 3:
        text = raw_text.decode("utf-8", errors="replace")
    else:
        return ""

    # ID3v2.4 may separate multiple values with NUL; take the first non-empty value.
    for part in text.split("\x00"):
        cleaned = " ".join(part.split()).strip()
        if cleaned:
            return cleaned
    return ""


def _parse_id3v2(data: bytes) -> tuple[str, str, str]:
    """Return (artist, album_artist, title) from an ID3v2 tag header."""
    if len(data) < 10 or data[:3] != b"ID3":
        return ("", "", "")

    version = data[3]
    if version not in (2, 3, 4):
        return ("", "", "")

    flags = data[5]
    tag_size = _decode_synchsafe(data[6:10])
    body = data[10 : 10 + tag_size]

    if version in (3, 4) and (flags & 0x80):
        body = _undo_unsynchronisation(body)

    offset = 0
    if version in (3, 4) and (flags & 0x40) and len(body) >= 4:
        ext_size = _decode_synchsafe(body[:4]) if version == 4 else int.from_bytes(body[:4], "big")
        offset = ext_size if version == 4 else ext_size + 4

    artist = ""
    album_artist = ""
    title = ""
    header_len = 6 if version == 2 else 10

    while offset + header_len <= len(body):
        if body[offset : offset + 1] == b"\x00":
            break

        if version == 2:
            frame_id = body[offset : offset + 3].decode("ascii", errors="ignore")
            frame_size = int.from_bytes(body[offset + 3 : offset + 6], "big")
            frame_flags = 0
        else:
            frame_id = body[offset : offset + 4].decode("ascii", errors="ignore")
            raw_size = body[offset + 4 : offset + 8]
            frame_size = (
                _decode_synchsafe(raw_size) if version == 4 else int.from_bytes(raw_size, "big")
            )
            frame_flags = body[offset + 9]

        offset += header_len
        if frame_size <= 0 or offset + frame_size > len(body):
            break

        frame_data = body[offset : offset + frame_size]
        offset += frame_size

        if version == 4 and (frame_flags & 0x02):
            frame_data = _undo_unsynchronisation(frame_data)

        if frame_id in _ID3V2_ARTIST_FRAMES and not artist:
            artist = _decode_text_frame(frame_data)
        elif frame_id in _ID3V2_ALBUM_ARTIST_FRAMES and not album_artist:
            album_artist = _decode_text_frame(frame_data)
        elif frame_id in _ID3V2_TITLE_FRAMES and not title:
            title = _decode_text_frame(frame_data)

        if artist and title:
            break

    return (artist, album_artist, title)


def _parse_id3v1(tail: bytes) -> tuple[str, str]:
    """Return (artist, title) from a 128-byte ID3v1 tag block."""
    if len(tail) != 128 or tail[:3] != b"TAG":
        return ("", "")

    title = tail[3:33].split(b"\x00", 1)[0].decode("latin-1", errors="replace").strip()
    artist = tail[33:63].split(b"\x00", 1)[0].decode("latin-1", errors="replace").strip()
    return (" ".join(artist.split()), " ".join(title.split()))

def read_mp3_tags(mp3_path: Path) -> Track | None:
    """Read (artist, title) from ID3v2 or ID3v1 tags in an MP3 file, or None if unavailable."""
    max_id3v2_bytes = 10 * 1024 * 1024  # 10 MB safety cap
    try:
        file_size = mp3_path.stat().st_size
        if file_size < 10:
            return None

        with mp3_path.open("rb") as f:
            header = f.read(10)
            artist = ""
            album_artist = ""
            title = ""

            if len(header) == 10 and header[:3] == b"ID3":
                raw_tag_size = _decode_synchsafe(header[6:10])
                safe_tag_size = min(raw_tag_size, file_size - 10, max_id3v2_bytes)
                if safe_tag_size > 0:
                    tag_bytes = header + f.read(safe_tag_size)
                    artist, album_artist, title = _parse_id3v2(tag_bytes)
                    artist = artist or album_artist

            if not (artist and title) and file_size >= 128:
                _ = f.seek(file_size - 128)
                v1_artist, v1_title = _parse_id3v1(f.read(128))
                artist = artist or v1_artist
                title = title or v1_title
    except OSError:
        return None

    if artist and title:
        return Track(artist=artist, title=title)
    return None
