from collections.abc import Callable, Iterator, Mapping
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import threading
import time
from typing import Final, Protocol, cast

import spotipy
from spotipy.exceptions import SpotifyException
from spotipy.oauth2 import SpotifyOAuth

from play_maker.config import SpotifyConfig
from play_maker.models import MessageReporter, Track


JsonDict = dict[str, object]


class SpotipyProtocol(Protocol):
    """Typed subset of spotipy.Spotify methods used by SpotifyClient."""

    def next(self, result: JsonDict) -> JsonDict | None: ...

    def search(self, q: str, limit: int = ..., type: str = ...) -> JsonDict: ...

    def current_user(self) -> JsonDict: ...

    def current_user_playlists(self) -> JsonDict: ...

    def playlist_items(self, playlist_id: str) -> JsonDict: ...

    def user_playlist_create(
        self,
        user: str,
        name: str,
        public: bool = ...,
        description: str = ...,
    ) -> JsonDict: ...

    def playlist_add_items(self, playlist_id: str, items: list[str]) -> object: ...


class SpotifyQuotaExceededError(RuntimeError):
    """Raised when the Spotify Development Mode quota bucket is exhausted."""


class RateLimiter:
    """Thread-safe minimum-interval rate limiter using elapsed monotonic time."""

    def __init__(
        self,
        min_interval: float,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.min_interval: float = max(0.0, min_interval)
        self._clock: Callable[[], float] = clock
        self._sleeper: Callable[[float], None] = sleeper
        self._lock: threading.Lock = threading.Lock()
        self._last_call_at: float | None = None

    def wait(self) -> None:
        """Sleep only the remaining time needed to satisfy min_interval since the last call."""
        with self._lock:
            if self.min_interval > 0.0 and self._last_call_at is not None:
                elapsed = self._clock() - self._last_call_at
                remaining = self.min_interval - elapsed
                if remaining > 0.0:
                    self._sleeper(remaining)
            self._last_call_at = self._clock()


class TrackUriCache:
    """JSON-backed cache for resolved Spotify track URIs with dirty tracking."""

    def __init__(self, path: Path) -> None:
        self.path: Path = path
        self._data: dict[str, str | None] = self._load()
        self.dirty: bool = False

    @property
    def data(self) -> dict[str, str | None]:
        """Return the underlying URI cache mapping."""
        return self._data

    def _load(self) -> dict[str, str | None]:
        if not self.path.exists():
            return {}
        with self.path.open(encoding="utf-8") as f:
            return cast(dict[str, str | None], json.load(f))

    @staticmethod
    def make_key(artist: str, track: str) -> str:
        """Build the canonical cache key for an (artist, track) pair."""
        return Track(artist=artist.strip(), title=track.strip()).uri_cache_key()

    def contains(self, artist: str, track: str) -> bool:
        """Return True if this (artist, track) lookup is already cached (hit or miss)."""
        return self.make_key(artist, track) in self._data

    def get(self, artist: str, track: str) -> str | None:
        """Return the cached URI (or None if cached as missing)."""
        return self._data.get(self.make_key(artist, track))

    def set(self, artist: str, track: str, uri: str | None) -> None:
        """Store a resolved URI (or None) and mark the cache dirty if changed."""
        key = self.make_key(artist, track)
        if key not in self._data or self._data[key] != uri:
            self._data[key] = uri
            self.dirty = True

    def save(self) -> bool:
        """Persist cache to disk only if modified. Returns True if written."""
        if not self.dirty:
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as f:
            json.dump(self._data, f, indent=2, ensure_ascii=False)
        self.dirty = False
        return True


class SpotifyClient:
    """Concrete SpotifyGateway backed by spotipy, RateLimiter, and TrackUriCache."""

    SCOPES: Final[str] = "playlist-modify-private playlist-read-private playlist-read-collaborative"
    _FEAT_RE: Final[re.Pattern[str]] = re.compile(
        r"\s*[\(\[]?\b(?:feat\.?|ft\.?|featuring)\b[^)\]]*[\)\]]?",
        re.IGNORECASE,
    )
    _NON_ALNUM_RE: Final[re.Pattern[str]] = re.compile(r"[^\w\s]")

    def __init__(
        self,
        spotify_config: SpotifyConfig | Mapping[str, str],
        cache_dir: Path,
        search_delay: float = 0.2,
        sp_client: SpotipyProtocol | None = None,
        rate_limiter: RateLimiter | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        reporter: MessageReporter = print,
        retry_misses: bool = False,
    ) -> None:
        self.search_delay: float = search_delay
        self.retry_misses: bool = retry_misses
        self._sleeper: Callable[[float], None] = sleeper
        self._report: MessageReporter = reporter
        self._rate_limiter: RateLimiter = rate_limiter or RateLimiter(search_delay, sleeper=sleeper)
        self.uri_cache_path: Path = cache_dir / "track_uri_cache.json"
        self._cache: TrackUriCache = TrackUriCache(self.uri_cache_path)
        self._cached_user_id: str | None = None

        if sp_client is not None:
            self.sp: SpotipyProtocol = sp_client
        else:
            raw_sp = spotipy.Spotify(
                auth_manager=SpotifyOAuth(
                    client_id=spotify_config["client_id"],
                    client_secret=spotify_config["client_secret"],
                    redirect_uri=spotify_config["redirect_uri"],
                    scope=self.SCOPES,
                    cache_path=str(cache_dir / ".spotipy-cache"),
                ),
                retries=0,
                status_retries=0,
            )
            self.sp = cast(SpotipyProtocol, cast(object, raw_sp))

    @property
    def _uri_cache(self) -> dict[str, str | None]:
        """Expose underlying cache mapping for compatibility/inspection."""
        return self._cache.data

    def save_uri_cache(self) -> None:
        """Persist track URI cache if new entries were recorded."""
        _ = self._cache.save()

    def _call_with_rate_limit[**P, R](
        self,
        func: Callable[P, R],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> R:
        """Execute a Spotipy call, handling rolling 429s and failing fast on quota exhaustion."""
        while True:
            try:
                self._rate_limiter.wait()
                return func(*args, **kwargs)
            except SpotifyException as exc:
                if exc.http_status != 429:
                    raise

                raw_msg: object = exc.msg
                if "QUOTA_EXCEEDED" in str(raw_msg):
                    raise SpotifyQuotaExceededError(
                        "Spotify Development Mode quota exceeded. Wait before retrying."
                    ) from exc

                headers = cast(Mapping[str, str] | None, exc.headers) or {}
                retry_after = int(headers.get("Retry-After", 5)) + 1
                self._report(f"  [Rate Limit] 429 received. Sleeping {retry_after}s...")
                self._sleeper(retry_after)

    @staticmethod
    def _as_dict_list(value: object) -> list[JsonDict]:
        if not isinstance(value, list):
            return []
        raw_list = cast(list[object], value)
        return [cast(JsonDict, item) for item in raw_list if isinstance(item, dict)]

    def paginate(self, initial_page: JsonDict) -> Iterator[JsonDict]:
        """Yield individual items across all pages of a Spotipy paginated response."""
        results: JsonDict | None = initial_page
        while results is not None:
            yield from self._as_dict_list(results.get("items"))
            next_url = results.get("next")
            results = (
                self._call_with_rate_limit(self.sp.next, results)
                if next_url
                else None
            )

    @classmethod
    def _normalize_for_match(cls, value: str) -> str:
        cleaned = cls._FEAT_RE.sub("", value.casefold())
        cleaned = cleaned.replace("&", " and ")
        cleaned = cls._NON_ALNUM_RE.sub(" ", cleaned)
        return " ".join(cleaned.split()).strip()

    @classmethod
    def _score_candidate(
        cls,
        target_artist: str,
        target_title: str,
        item: JsonDict,
    ) -> float | None:
        raw_name = item.get("name")
        if not isinstance(raw_name, str):
            return None

        artists = cls._as_dict_list(item.get("artists"))
        cand_artists = [
            cls._normalize_for_match(cast(str, artist["name"]))
            for artist in artists
            if isinstance(artist.get("name"), str)
        ]
        if not cand_artists:
            return None

        norm_target_artist = cls._normalize_for_match(target_artist)
        norm_target_title = cls._normalize_for_match(target_title)
        norm_cand_title = cls._normalize_for_match(raw_name)

        title_score = SequenceMatcher(None, norm_target_title, norm_cand_title).ratio()
        artist_score = max(
            SequenceMatcher(None, norm_target_artist, cand_artist).ratio()
            for cand_artist in cand_artists
        )

        if title_score < 0.72 or artist_score < 0.65:
            return None
        return (0.55 * title_score) + (0.45 * artist_score)

    def find_track_uri(self, artist: str, track: str) -> str | None:
        """Search Spotify with local caching, similarity scoring, and fallback matching."""
        clean_artist = artist.strip()
        clean_track = track.strip()
        if self._cache.contains(clean_artist, clean_track):
            cached = self._cache.get(clean_artist, clean_track)
            if cached is not None or not self.retry_misses:
                return cached

        for query in (f"track:{clean_track} artist:{clean_artist}", f"{clean_track} {clean_artist}"):
            response = self._call_with_rate_limit(self.sp.search, q=query, limit=5, type="track")
            raw_tracks = response.get("tracks")
            tracks_block = cast(JsonDict, raw_tracks) if isinstance(raw_tracks, dict) else {}
            items = self._as_dict_list(tracks_block.get("items"))

            best_uri: str | None = None
            best_score = -1.0
            for item in items:
                raw_uri = item.get("uri")
                if not isinstance(raw_uri, str):
                    continue
                score = self._score_candidate(clean_artist, clean_track, item)
                if score is not None and score > best_score:
                    best_score = score
                    best_uri = raw_uri

            if best_uri is not None:
                self._cache.set(clean_artist, clean_track, best_uri)
                return best_uri

        self._cache.set(clean_artist, clean_track, None)
        return None

    def get_current_user_id(self) -> str:
        """Return the authenticated Spotify user's ID."""
        if self._cached_user_id is None:
            user = self._call_with_rate_limit(self.sp.current_user)
            self._cached_user_id = cast(str, user["id"])
        return self._cached_user_id

    def get_user_playlists(self) -> dict[str, str]:
        """Return {playlist_name: playlist_id} for playlists owned by or collaborative with the user."""
        current_user_id = self.get_current_user_id()
        first_page = self._call_with_rate_limit(self.sp.current_user_playlists)

        playlists: dict[str, str] = {}
        owned_flags: dict[str, bool] = {}
        warned_duplicates: set[str] = set()

        for playlist in self.paginate(first_page):
            raw_name = playlist.get("name")
            raw_id = playlist.get("id")
            if not (isinstance(raw_name, str) and isinstance(raw_id, str)):
                continue

            raw_owner = playlist.get("owner")
            owner_dict = cast(JsonDict, raw_owner) if isinstance(raw_owner, dict) else None
            owner_id = (
                cast(str, owner_dict["id"])
                if owner_dict is not None and isinstance(owner_dict.get("id"), str)
                else None
            )
            is_owner = owner_id is None or owner_id == current_user_id
            is_collab = bool(playlist.get("collaborative"))
            if not (is_owner or is_collab):
                continue

            if raw_name not in playlists:
                playlists[raw_name] = raw_id
                owned_flags[raw_name] = is_owner
                continue

            if is_owner and not owned_flags[raw_name]:
                playlists[raw_name] = raw_id
                owned_flags[raw_name] = True

            if raw_name not in warned_duplicates:
                warned_duplicates.add(raw_name)
                self._report(
                    f"  [Warning] Multiple playlists named '{raw_name}' found; using {playlists[raw_name]}."
                )

        return playlists

    def get_playlist_tracks(self, playlist_id: str) -> list[tuple[str, str]]:
        """Return a list of (primary_artist, track_name) tuples for a playlist."""
        first_page = self._call_with_rate_limit(self.sp.playlist_items, playlist_id)
        tracks: list[tuple[str, str]] = []

        for item in self.paginate(first_page):
            raw_track = item.get("track")
            if not isinstance(raw_track, dict):
                continue
            track = cast(JsonDict, raw_track)
            artists = self._as_dict_list(track.get("artists"))
            primary_artist = (
                cast(str, artists[0]["name"])
                if artists and isinstance(artists[0].get("name"), str)
                else "Unknown"
            )
            raw_name = track.get("name")
            track_name = raw_name if isinstance(raw_name, str) else ""
            tracks.append((primary_artist.strip(), track_name.strip()))

        return tracks

    def create_private_playlist(self, user_id: str, name: str, description: str) -> tuple[str, str]:
        """Create a private playlist via POST /v1/me/playlists and return (playlist_id, spotify_url)."""
        payload: dict[str, object] = {
            "name": name,
            "public": False,
            "description": description,
        }
        raw_sp = cast(object, self.sp)
        post_fn = getattr(raw_sp, "_post", None)
        if callable(post_fn):
            playlist = cast(
                JsonDict,
                self._call_with_rate_limit(post_fn, "me/playlists", payload=payload),
            )
        else:
            playlist = self._call_with_rate_limit(
                self.sp.user_playlist_create,
                user=user_id,
                name=name,
                public=False,
                description=description,
            )

        playlist_id = cast(str, playlist["id"])
        raw_urls = playlist.get("external_urls")
        external_urls = cast(dict[str, str], raw_urls) if isinstance(raw_urls, dict) else {}
        return playlist_id, external_urls.get("spotify", "")

    def add_tracks(self, playlist_id: str, track_uris: list[str]) -> None:
        """Add track URIs to a playlist in batches of 100."""
        for i in range(0, len(track_uris), 100):
            _ = self._call_with_rate_limit(
                self.sp.playlist_add_items, playlist_id, track_uris[i : i + 100]
            )
