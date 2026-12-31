"""Look up public YouTube Music metadata. Only the browser handles playback.

Run separately so the assistant can time out the entire lookup (including an album's
second request) and the library's locale changes stay in this process.
"""

import re
import sys
from collections.abc import Iterable
from typing import Any

from ytmusicapi import YTMusic

from voiceassist.core.text import by_name

_VIDEO = re.compile(r"[\w-]{11}", re.ASCII)
_PLAYLIST = re.compile(r"[\w-]{1,128}", re.ASCII)


def _first_track(tracks: Iterable[dict[str, Any]], artist: str = "") -> str:
    """Skip unavailable tracks and, for artist requests, unrelated search hits."""
    for track in tracks:
        video = track.get("videoId")
        if not isinstance(video, str) or not _VIDEO.fullmatch(video):
            continue
        if not track.get("isAvailable", True):
            continue
        if not artist or by_name(artist, track.get("artists") or [], lambda a: a["name"]):
            return video
    return ""


def _album(music: YTMusic, query: str) -> str:
    results = music.search(query, filter="albums", limit=5)
    # The albums filter also returns singles.
    for item in results:
        if item.get("type") == "Single" or not item.get("browseId"):
            continue
        album = music.get_album(item["browseId"])
        playlist = album.get("audioPlaylistId") or item.get("playlistId")
        video = _first_track(album["tracks"])
        if video and isinstance(playlist, str) and _PLAYLIST.fullmatch(playlist):
            return f"{video}&list={playlist}"
        break
    return ""


def find(music: YTMusic, kind: str, query: str) -> str:
    """The video ID, with the playlist for an album, or nothing if there's no match."""
    if kind == "album":
        return _album(music, query)
    artist = query if kind == "artist" else ""
    video = _first_track(music.search(query, filter="songs", limit=10), artist)
    if artist and not video:
        # Whisper can split a name in the wrong place. Try one spelling suggestion,
        # still checking the credits against the name we heard.
        suggestions = music.get_search_suggestions(query)
        if suggestions and suggestions[0].casefold() != query.casefold():
            return _first_track(music.search(suggestions[0], filter="songs", limit=10), artist)
    return video


if __name__ == "__main__":
    sys.stdout.write(find(YTMusic(), sys.argv[1], sys.stdin.read()))
