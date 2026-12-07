"""Search YouTube Music for songs, albums and playlists, from the phone
(docs/downloads.md, docs/decisions/youtube-music-search.md).

MeTube's /browse can't list albums and playlists: yt-dlp's search results
for them are links without a title, and MeTube opens the first of them
instead of listing them. Its song results have the title only, no artist
or album (#67). So Nauta asks YouTube Music's web API itself, only for
these lists. The songs of an album or playlist are then listed, and every
download goes, through MeTube as before.

Request facts from yt-dlp (yt_dlp/extractor/youtube/_base.py, client
"web_music"; _search.py, YoutubeMusicSearchURLIE._SECTIONS; _tab.py,
albums resolved through "urlCanonical"; at 412e7f0, 2026-11-04) and
ytmusicapi (parsers/search.py, an album's playlist id and a song's video
id under the play button, greyed-out songs; at 488dbf3, 2026-11-04). No
code from either.

Albums must reach MeTube as their playlist (…/playlist?list=OLAK5uy_…):
for an album page link (…/browse/MPREb_…) yt-dlp only answers "see this
playlist", which MeTube's /browse doesn't follow (it runs yt-dlp with
extract_flat) and reports as "a single video". This client never sends the
download server's certificate, cookies or proxy login: it has its own
HTTP client. Blocking calls meant for worker threads; no GTK."""
import json
from urllib.parse import parse_qs, quote, urlsplit

from gi.repository import GLib
from phosh_toolkit.http import SERVER, Client, HttpError

from nauta import USER_AGENT

BASE_URL = "https://music.youtube.com"
CLIENT_NAME = "WEB_REMIX"
CLIENT_ID = "67"
CLIENT_VERSION = "1.20260707.12.00"

SONGS = "songs"
ALBUMS = "albums"
PLAYLISTS = "playlists"
# The "params" of a search, one per section of YouTube Music's results.
# Playlists: the featured ones (YouTube Music's own) first, then the
# community playlists.
SECTIONS = {
    SONGS: ("EgWKAQIIAWoKEAoQAxAEEAkQBQ==",),
    ALBUMS: ("EgWKAQIYAWoKEAoQAxAEEAkQBQ==",),
    PLAYLISTS: ("EgeKAQQoADgBagwQAxAJEAQQDhAKEAU==",
                "EgeKAQQoAEABagoQChADEAQQCRAF"),
}
RESULTS = 20
# A song YouTube Music shows greyed out: not playable, so not downloadable.
GREYED_OUT = "MUSIC_ITEM_RENDERER_DISPLAY_POLICY_GREY_OUT"


def language():
    """"de" for a German system; YouTube Music answers in it (the
    "Album • Artist • 2019" line)."""
    for name in GLib.get_language_names():
        code = name.split(".")[0].split("_")[0]
        if code.isalpha() and len(code) == 2:
            return code
    return "en"


def _runs(column):
    runs = (((column or {}).get("musicResponsiveListItemFlexColumnRenderer")
             or {}).get("text") or {}).get("runs") or []
    return [r for r in runs if isinstance(r, dict)]


def _text(column):
    return "".join(r.get("text") or "" for r in _runs(column)).strip()


def playlist_link(playlist_id):
    return f"{BASE_URL}/playlist?list={quote(playlist_id, safe='')}"


def song_url(video_id):
    return f"{BASE_URL}/watch?v={quote(video_id, safe='')}"


def collection_url(browse_id):
    """The URL of a result: a playlist, or an album page that
    YouTubeMusic.playlist_url() turns into the album's playlist."""
    if browse_id.startswith("VL"):
        return playlist_link(browse_id[2:])
    if browse_id.startswith("MPREb_"):
        return f"{BASE_URL}/browse/{browse_id}"
    return ""


def album_browse_id(url):
    """"MPREb_…" for an album page link, else ""."""
    parts = urlsplit(url)
    if parts.hostname in ("music.youtube.com", "www.youtube.com", "youtube.com") \
            and parts.path.startswith("/browse/MPREb_"):
        return parts.path.rsplit("/", 1)[-1]
    return ""


def _play(renderer):
    """What the play button of a search result plays."""
    return ((((renderer.get("overlay") or {})
              .get("musicItemThumbnailOverlayRenderer") or {})
             .get("content") or {}).get("musicPlayButtonRenderer") or {}) \
        .get("playNavigationEndpoint") or {}


def _album_playlist_id(renderer):
    """The album's playlist id under the play button of a search result,
    as ytmusicapi reads it; "" when the answer has none."""
    play = _play(renderer)
    for key in ("watchPlaylistEndpoint", "watchEndpoint"):
        playlist_id = (play.get(key) or {}).get("playlistId")
        if isinstance(playlist_id, str) and playlist_id:
            return playlist_id
    return ""


def _video_id(renderer):
    """A song's video id: under its play button (ytmusicapi), else the
    link of its title (yt-dlp); "" when the answer has none."""
    title = (_runs((renderer.get("flexColumns") or [None])[0]) or [{}])[0]
    for endpoint in (_play(renderer), title.get("navigationEndpoint") or {}):
        video_id = (endpoint.get("watchEndpoint") or {}).get("videoId")
        if isinstance(video_id, str) and video_id:
            return video_id
    return ""


def _url(renderer, kind):
    """The link MeTube gets for a result, "" for one it can't download."""
    if kind == SONGS:
        if renderer.get("musicItemRendererDisplayPolicy") == GREYED_OUT:
            return ""
        video_id = _video_id(renderer)
        return song_url(video_id) if video_id else ""
    browse_id = (((renderer.get("navigationEndpoint") or {})
                  .get("browseEndpoint") or {}).get("browseId") or "")
    if browse_id.startswith("MPREb_") and _album_playlist_id(renderer):
        return playlist_link(_album_playlist_id(renderer))
    return collection_url(browse_id)


def parse(answer, kind):
    """[{"url", "title", "subtitle", "kind"}] from a search answer: the
    list items of every music shelf, songs or what opens an album or
    playlist. The subtitle is the line under the title: "Artist • Album
    • 3:12" for a song, "Album • Artist • 2024" for an album."""
    tabs = (((answer or {}).get("contents") or {})
            .get("tabbedSearchResultsRenderer") or {}).get("tabs") or []
    results = []
    for tab in tabs[:1]:
        sections = ((((tab.get("tabRenderer") or {}).get("content") or {})
                     .get("sectionListRenderer") or {}).get("contents") or [])
        for section in sections:
            shelf = section.get("musicShelfRenderer") or {}
            for item in shelf.get("contents") or []:
                renderer = item.get("musicResponsiveListItemRenderer")
                if not renderer:
                    continue
                url = _url(renderer, kind)
                columns = renderer.get("flexColumns") or []
                title = _text(columns[0]) if columns else ""
                if not url or not title:
                    continue
                results.append({
                    "url": url, "title": title, "kind": kind,
                    "subtitle": _text(columns[1]) if len(columns) > 1 else ""})
    return results


class YouTubeMusic:
    def __init__(self, http=None, base_url=None):
        self.http = http or Client(USER_AGENT)
        self.base_url = base_url or BASE_URL

    def _call(self, endpoint, body, timeout):
        body = {
            "context": {"client": {"clientName": CLIENT_NAME,
                                   "clientVersion": CLIENT_VERSION,
                                   "hl": language()}},
            **body}
        response = self.http.request(
            "POST", f"{self.base_url}/youtubei/v1/{endpoint}?prettyPrint=false",
            {"Accept": "application/json",
             "Origin": BASE_URL,
             "X-YouTube-Client-Name": CLIENT_ID,
             "X-YouTube-Client-Version": CLIENT_VERSION},
            body=json.dumps(body).encode(), content_type="application/json",
            timeout=timeout)
        try:
            return json.loads(response.body)
        except ValueError:
            raise HttpError(SERVER, "YouTube Music sent no valid answer") from None

    def _search(self, query, params, timeout):
        return self._call("search", {"query": query, "params": params}, timeout)

    def playlist_url(self, url, timeout=30):
        """`url`, or for an album page link the album's playlist, from the
        page's canonical URL (as yt-dlp resolves albums)."""
        browse_id = album_browse_id(url)
        if not browse_id:
            return url
        answer = self._call("browse", {"browseId": browse_id}, timeout)
        canonical = (((answer or {}).get("microformat") or {})
                     .get("microformatDataRenderer") or {}).get("urlCanonical") or ""
        playlist_id = (parse_qs(urlsplit(canonical).query).get("list") or [""])[0]
        if not playlist_id:
            raise HttpError(SERVER, "YouTube Music didn't say which songs are on this album")
        return playlist_link(playlist_id)

    def search(self, query, kind=ALBUMS, count=RESULTS, timeout=30):
        """Songs, albums or playlists for `query`, at most `count`."""
        query = " ".join(query.split())
        results, seen = [], set()
        for params in SECTIONS[kind]:
            for result in parse(self._search(query, params, timeout), kind):
                if result["url"] not in seen:
                    seen.add(result["url"])
                    results.append(result)
        return results[:count]
