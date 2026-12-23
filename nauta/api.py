"""The Subsonic API with OpenSubsonic extensions, as Navidrome serves it
(docs/subsonic-api.md). Blocking calls meant for worker threads; see
phosh_toolkit.tasks for running them from the UI. No GTK.

Credentials never go into a URL: every request is a POST with the
parameters, user name and token in a form body (OpenSubsonic extension
"formPost")."""
import hashlib
import json
import secrets
from urllib.parse import urlencode

from phosh_toolkit.http import AUTH, SERVER, Client, HttpError

from nauta import CLIENT_NAME, USER_AGENT

# Subsonic API version Nauta speaks; Navidrome answers 1.16.1.
API_VERSION = "1.16.1"
# Extensions Nauta can't work without.
REQUIRED_EXTENSIONS = ("formPost",)
# The extension that lets a client sign in with an API key instead of
# user name and password (docs/subsonic-api.md).
API_KEY_EXTENSION = "apiKeyAuthentication"
# Subsonic error codes that mean "sign in again" (40 wrong credentials,
# 41 token auth not supported for LDAP users, 44 invalid API key).
AUTH_ERRORS = (40, 41, 44)


class SubsonicError(HttpError):
    """A Subsonic error answer (`status: failed`): the server understood
    the request and said no."""


def extensions(answer):
    """Names of the OpenSubsonic extensions in a probe answer."""
    return {e.get("name") for e in answer.get("openSubsonicExtensions") or []}


def token(password, salt):
    """Subsonic token authentication: md5(password + salt) in hex."""
    return hashlib.md5((password + salt).encode("utf-8")).hexdigest()


class Subsonic:
    def __init__(self, http=None):
        self.http = http or Client(USER_AGENT)
        self.base_url = ""      # set by Connection for the current route
        self.user = ""
        self.password = ""
        # Set instead of the password when signed in with an API key;
        # the key goes alone, without u, t or s (error 43 otherwise).
        self.api_key = ""

    # --- plumbing -----------------------------------------------------

    def credentials(self):
        """Form fields that authenticate a request: the API key, or user
        name and token with a fresh salt."""
        common = {"v": API_VERSION, "c": CLIENT_NAME, "f": "json"}
        if self.api_key:
            return {"apiKey": self.api_key, **common}
        salt = secrets.token_hex(8)
        return {"u": self.user, "t": token(self.password, salt), "s": salt,
                **common}

    def form(self, **params):
        """The encoded form body: parameters and credentials. Lists become
        repeated fields."""
        fields = []
        for key, value in params.items():
            if value is None or value == "":
                continue
            values = value if isinstance(value, (list, tuple)) else [value]
            for v in values:
                if isinstance(v, bool):
                    v = "true" if v else "false"
                fields.append((key, str(v)))
        fields += list(self.credentials().items())
        return urlencode(fields).encode()

    def raw(self, method, base=None, timeout=None, **params):
        """POST /rest/<method>; the response object."""
        return self.http.request(
            "POST", f"{base or self.base_url}/rest/{method}",
            {"Accept": "application/json"}, body=self.form(**params),
            content_type="application/x-www-form-urlencoded", timeout=timeout)

    def call(self, method, base=None, timeout=None, **params):
        """The "subsonic-response" object of a successful call."""
        response = self.raw(method, base, timeout, **params)
        return _answer(response.body)

    # --- server -------------------------------------------------------

    def probe(self, url, timeout=None):
        """Ask the server what it is, without credentials
        (getOpenSubsonicExtensions needs none). Returns the response;
        raises HttpError when it is no OpenSubsonic server Nauta can use."""
        response = self.http.request(
            "POST", f"{url}/rest/getOpenSubsonicExtensions",
            {"Accept": "application/json"}, body=b"f=json",
            content_type="application/x-www-form-urlencoded", timeout=timeout)
        answer = _answer(response.body, allow_failed=True)
        if not answer.get("openSubsonic") or \
                not set(REQUIRED_EXTENSIONS) <= extensions(answer):
            raise HttpError(SERVER, "Jukebox needs an OpenSubsonic server such as "
                                    "Navidrome")
        return answer

    def ping(self, base=None):
        return self.call("ping", base)

    def user_info(self, user, base=None):
        """getUser: the signed-in user's details; Navidrome refuses any
        other name (error 50), which tells whether an API key belongs to
        `user`."""
        return self.call("getUser", base, username=user).get("user") or {}

    def scan_status(self):
        """getScanStatus: "scanning" and "lastScan" of the server's scan
        of its music folder."""
        return self.call("getScanStatus").get("scanStatus") or {}

    def start_scan(self):
        """startScan, for admins (error 50 for others); its status."""
        return self.call("startScan").get("scanStatus") or {}

    # --- library ------------------------------------------------------

    def albums(self, kind="newest", size=60, offset=0):
        """getAlbumList2: kind is newest, recent, frequent, random,
        alphabeticalByName, alphabeticalByArtist, starred or highest."""
        answer = self.call("getAlbumList2", type=kind, size=size, offset=offset)
        return (answer.get("albumList2") or {}).get("album") or []

    def artist_index(self):
        """(artists, articles, navidrome): all artists, flattened from
        the A–Z index, the words the server leaves out when it sorts them
        ("The El La"), and whether it says it is Navidrome."""
        whole = self.call("getArtists")
        answer = whole.get("artists") or {}
        out = []
        for index in answer.get("index") or []:
            out += index.get("artist") or []
        return (out, answer.get("ignoredArticles") or "",
                whole.get("type") == "navidrome")

    def artists(self):
        """All artists in the server's order."""
        return self.artist_index()[0]

    def artist(self, artist_id):
        """The artist with its "album" list."""
        return self.call("getArtist", id=artist_id).get("artist") or {}

    def album(self, album_id):
        """The album with its "song" list."""
        return self.call("getAlbum", id=album_id).get("album") or {}

    def playlists(self):
        return (self.call("getPlaylists").get("playlists") or {}).get("playlist") or []

    def playlist(self, playlist_id):
        """The playlist with its "entry" list of songs."""
        return self.call("getPlaylist", id=playlist_id).get("playlist") or {}

    def search(self, query, count=20):
        """{"artist": […], "album": […], "song": […]}"""
        result = self.call("search3", query=query, artistCount=count,
                           albumCount=count, songCount=count * 2)
        found = result.get("searchResult3") or {}
        return {k: found.get(k) or [] for k in ("artist", "album", "song")}

    def cover(self, cover_id, size):
        """Image bytes of a cover, scaled by the server to `size` pixels."""
        response = self.raw("getCoverArt", id=cover_id, size=size)
        if _header(response, "Content-Type").startswith("application/json"):
            _answer(response.body)
            raise HttpError(SERVER, "No cover")
        return response.body

    # --- favourites, discovery, lyrics ---------------------------------

    def star(self, song_ids=(), album_ids=(), artist_ids=(), starred=True):
        """Like (star) or unlike songs, albums and artists."""
        self.call("star" if starred else "unstar", id=list(song_ids),
                  albumId=list(album_ids), artistId=list(artist_ids))

    def starred(self):
        """{"artist": […], "album": […], "song": […]} the user liked."""
        found = self.call("getStarred2").get("starred2") or {}
        return {k: found.get(k) or [] for k in ("artist", "album", "song")}

    def similar_songs(self, item_id, count=50):
        """Songs like a song, album or artist (needs an agent such as
        Last.fm on the server; else empty)."""
        answer = self.call("getSimilarSongs2", id=item_id, count=count)
        return (answer.get("similarSongs2") or {}).get("song") or []

    def top_songs(self, artist_name, count=10):
        """An artist's most popular songs that are in the library."""
        answer = self.call("getTopSongs", artist=artist_name, count=count)
        return (answer.get("topSongs") or {}).get("song") or []

    def artist_info(self, artist_id, count=12):
        """Biography and "similarArtist" (in the library only)."""
        return self.call("getArtistInfo2", id=artist_id, count=count) \
            .get("artistInfo2") or {}

    def lyrics(self, song_id):
        """The song's structured lyrics (OpenSubsonic songLyrics): a list of
        {"synced": bool, "line": [{"start": ms, "value": str}], …}."""
        answer = self.call("getLyricsBySongId", id=song_id)
        return (answer.get("lyricsList") or {}).get("structuredLyrics") or []

    # --- playlists ------------------------------------------------------

    def create_playlist(self, name, song_ids=()):
        """A new playlist; the playlist with its entries."""
        return self.call("createPlaylist", name=name,
                         songId=list(song_ids)).get("playlist") or {}

    def set_playlist_songs(self, playlist_id, song_ids):
        """Replace a playlist's songs (createPlaylist with playlistId), to
        save a new order."""
        return self.call("createPlaylist", playlistId=playlist_id,
                         songId=list(song_ids)).get("playlist") or {}

    def update_playlist(self, playlist_id, name=None, add=(), remove=()):
        """Rename; add song ids at the end; remove songs by index."""
        self.call("updatePlaylist", playlistId=playlist_id, name=name,
                  songIdToAdd=list(add), songIndexToRemove=list(remove))

    def delete_playlist(self, playlist_id):
        self.call("deletePlaylist", id=playlist_id)

    def scrobble(self, song_id, submission):
        """Now playing (submission False) or played (True)."""
        self.call("scrobble", id=song_id, submission=submission)

    def scrobble_many(self, plays):
        """Plays made earlier: (song id, time in ms since the epoch)
        pairs, each song with its own time (Navidrome refuses a different
        number of ids and times)."""
        self.call("scrobble", id=[i for i, _ in plays],
                  time=[t for _, t in plays], submission=True)

    # --- streaming ----------------------------------------------------

    def stream_path(self, song_id, max_bitrate=0, fmt=""):
        """The path of a song's audio for the media proxy; credentials go
        into the body (stream_body). `fmt` "raw" asks for the file as it
        is."""
        query = {"id": song_id}
        if max_bitrate:
            query["maxBitRate"] = max_bitrate
        if fmt:
            query["format"] = fmt
        return "/rest/stream?" + urlencode(query)

    def download_path(self, song_id, fmt="raw", bitrate=0):
        """The path that sends a song for offline use (`download`;
        docs/subsonic-api.md): the original file (format raw) or one the
        server converts to `fmt` at `bitrate` kbit/s. Navidrome answers
        error 50 when its EnableDownloads is off."""
        query = {"id": song_id, "format": fmt}
        if bitrate:
            query["bitrate"] = bitrate
        return "/rest/download?" + urlencode(query)

    def stream_body(self):
        return self.form()


def _header(response, name):
    for key, value in response.headers.items():
        if key.lower() == name.lower():
            return value
    return ""


def _answer(body, allow_failed=False):
    try:
        answer = json.loads(body)["subsonic-response"]
    except (ValueError, KeyError, TypeError):
        raise HttpError(SERVER, "This is not a Subsonic server") from None
    if answer.get("status") == "failed" and not allow_failed:
        error = answer.get("error") or {}
        code = error.get("code")
        message = error.get("message") or "Server error"
        if code in AUTH_ERRORS:
            raise SubsonicError(AUTH, message)
        raise SubsonicError(SERVER, message)
    return answer
