"""An artist's discography from MusicBrainz, and release covers from the
Cover Art Archive (docs/discography.md).

The music server only knows the songs in the library. The artist page
also lists what the artist released, as streaming apps do: albums, EPs
and singles from MusicBrainz's web service, which needs no account. The
songs of a release carry MusicBrainz recording ids, the same ids that
taggers write into the files and the music server reports as a song's
`musicBrainzId`, so a song of the library is found on every release it
is on.

API facts from MusicBrainz's web service documentation (ws/2: search,
browse, `fmt=json`, `inc=recordings`) and its rate limit of one request
per second per client with a meaningful User-Agent; covers from the
Cover Art Archive's API (`/release-group/<mbid>/front-250`, a redirect
to the image). No code from either.

This client has its own HTTP connection: none of the music or download
server's certificate, cookies or proxy login go to MusicBrainz.
Blocking calls meant for worker threads; no GTK."""
import json
import threading
import time
from urllib.parse import quote, urlencode

from phosh_toolkit.http import SERVER, Client, HttpError

from nauta import USER_AGENT
from nauta.quiet import refusal

BASE_URL = "https://musicbrainz.org/ws/2"
COVER_URL = "https://coverartarchive.org"

ALBUM = "Album"
EP = "EP"
SINGLE = "Single"
TYPES = (ALBUM, EP, SINGLE)
# Release groups per browse request (MusicBrainz's maximum).
PAGE = 100
# At most this many release groups of one artist (orchestras and
# prolific producers have thousands).
LIMIT = 500
# Releases of a group looked at to choose the one whose songs are shown.
RELEASES = 25
# Seconds between two requests (MusicBrainz allows one per second).
INTERVAL = 1.1
# An artist found by name must score at least this in the search.
SCORE = 90
# Seconds to wait before asking again when MusicBrainz answers 503.
BUSY_WAITS = (2, 5)


def norm(value):
    """Lower case letters and digits only, for comparing names."""
    return "".join(c for c in (value or "").casefold() if c.isalnum())


def _year(date):
    head = (date or "")[:4]
    return int(head) if head.isdigit() else 0


def parse_groups(answer):
    """[{"id", "title", "type", "date", "year"}] from a release group
    browse answer: albums, EPs and singles only, without compilations,
    live recordings, remixes and the like (secondary types), as the
    artist pages of streaming apps show them."""
    groups = []
    for group in (answer or {}).get("release-groups") or []:
        kind = group.get("primary-type")
        if kind not in TYPES or group.get("secondary-types"):
            continue
        if not group.get("id") or not group.get("title"):
            continue
        date = group.get("first-release-date") or ""
        groups.append({"id": group["id"], "title": group["title"], "type": kind,
                       "date": date, "year": _year(date)})
    return groups


def choose_release(releases):
    """The release whose songs a release group shows: the earliest
    official one, as MusicBrainz's own release group page lists first."""
    candidates = [r for r in releases or [] if r.get("media")]
    official = [r for r in candidates if r.get("status") == "Official"]
    candidates = official or candidates
    if not candidates:
        return None
    return min(candidates, key=lambda r: (r.get("date") or "9999", r.get("id") or ""))


def parse_tracks(release):
    """[{"title", "recording", "duration", "disc", "track"}] of a release:
    every medium in order."""
    tracks = []
    for medium in (release or {}).get("media") or []:
        for track in medium.get("tracks") or []:
            recording = track.get("recording") or {}
            length = track.get("length") or recording.get("length") or 0
            tracks.append({
                "title": track.get("title") or recording.get("title") or "",
                "recording": recording.get("id") or "",
                "duration": round(length / 1000) if length else 0,
                "disc": medium.get("position") or 1,
                "track": track.get("position") or len(tracks) + 1})
    return tracks


def best_artist(answer, name):
    """The id of the artist called `name` (or with that alias) in a
    search answer, the best scored first; "" when none fits."""
    want = norm(name)
    for artist in (answer or {}).get("artists") or []:
        if (artist.get("score") or 0) < SCORE:
            continue
        names = [artist.get("name")] + [a.get("name") for a in artist.get("aliases") or []]
        if want and any(norm(n) == want for n in names):
            return artist.get("id") or ""
    return ""


class MusicBrainz:
    """Artists, release groups and their songs, kept in memory for the
    session (a discography seldom changes)."""

    def __init__(self, http=None, base_url=None, cover_url=None, interval=INTERVAL):
        self.http = http or Client(USER_AGENT)
        self.interval = interval
        self.base_url = base_url or BASE_URL
        self.cover_url = cover_url or COVER_URL
        # Offline Mode (docs/offline.md): every call raises the refusal
        # and nothing is sent. Set by the window.
        self.quiet = False
        self._lock = threading.Lock()
        self._last = 0.0
        self._artists = {}
        self._groups = {}
        self._tracks = {}

    def _get(self, path, timeout=30, **params):
        params["fmt"] = "json"
        url = f"{self.base_url}/{path}?{urlencode(params)}"
        for attempt in range(len(BUSY_WAITS) + 1):
            try:
                response = self._request(url, timeout)
                break
            except HttpError as e:
                # 503: MusicBrainz is busy or the client was too fast.
                if e.status != 503 or attempt == len(BUSY_WAITS):
                    raise
                time.sleep(BUSY_WAITS[attempt])
        try:
            return json.loads(response.body)
        except ValueError:
            raise HttpError(SERVER, "MusicBrainz sent no valid answer") from None

    def _request(self, url, timeout):
        """One request, at least `interval` seconds after the one before."""
        if self.quiet:
            raise refusal()
        with self._lock:
            wait = self._last + self.interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                return self.http.request("GET", url, {"Accept": "application/json"},
                                         timeout=timeout)
            finally:
                self._last = time.monotonic()

    def artist_id(self, name, known=""):
        """`known` (the music server's musicBrainzId of the artist), else
        the artist found by name; "" when MusicBrainz has none that fits."""
        if known:
            return known
        key = norm(name)
        if not key:
            return ""
        if key not in self._artists:
            query = 'artist:"' + name.replace('"', " ") + '"'
            self._artists[key] = best_artist(
                self._get("artist", query=query, limit=5), name)
        return self._artists[key]

    def releases(self, artist_id):
        """The artist's albums, EPs and singles, newest first."""
        if artist_id not in self._groups:
            groups, offset = [], 0
            while offset < LIMIT:
                answer = self._get("release-group", artist=artist_id,
                                   type="album|ep|single", limit=PAGE, offset=offset)
                page = (answer or {}).get("release-groups") or []
                groups += parse_groups(answer)
                offset += len(page)
                if not page or offset >= (answer.get("release-group-count") or 0):
                    break
            groups.sort(key=lambda g: (g["date"] or "0000", g["title"]), reverse=True)
            self._groups[artist_id] = groups
        return self._groups[artist_id]

    def tracks(self, group_id):
        """The songs of a release group (of its earliest official release)."""
        if group_id not in self._tracks:
            answer = self._get("release", **{"release-group": group_id},
                               inc="recordings", limit=RELEASES)
            self._tracks[group_id] = parse_tracks(
                choose_release((answer or {}).get("releases")))
        return self._tracks[group_id]

    def cover(self, group_id, size=250, timeout=30):
        """The front cover of a release group (250 or 500 px), as bytes."""
        if self.quiet:
            raise refusal()
        response = self.http.request(
            "GET", f"{self.cover_url}/release-group/{quote(group_id, safe='')}/front-{size}",
            {"Accept": "image/*"}, timeout=timeout)
        return response.body
