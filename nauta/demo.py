"""A small stand-in for a Navidrome server that serves the recorded demo
library (tests/data/demo). The store screenshots use it
(NAUTA_DEMO=<dir>), and the tests run the client, the proxy and mutual
TLS against it. Only the endpoints Nauta calls are implemented, with the
answers shaped like Navidrome's (docs/subsonic-api.md). Covers and audio
are made here: colour gradients and sine tones. DemoMeTube stands in for
the download server and DemoYouTubeMusic for YouTube Music's search of
albums and playlists (docs/downloads.md), in demo_metube.py. No GTK."""
import base64
import colorsys
import hashlib
import io
import json
import math
import ssl
import struct
import threading
import wave
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

PASSWORD = "demo"
# An API key of the demo user's player (Navidrome's keys start with nds_).
API_KEY = "nds_demo"
# Fields Navidrome refuses next to apiKey (error 43; server/subsonic/
# middlewares.go, apiKeyConflicts).
API_KEY_CONFLICTS = ("u", "p", "t", "s", "jwt")
EXTENSIONS = ("formPost", "transcodeOffset", "songLyrics", "apiKeyAuthentication")
# Seconds of audio served for every song, whatever its listed duration.
AUDIO_SECONDS = 20
# Bytes of one served song (16-bit mono WAV at 8 kHz, see DemoServer.audio),
# also the "size" of every song.
AUDIO_BYTES = 44 + AUDIO_SECONDS * 8000 * 2


def _sorted_by(item):
    """The name Navidrome sorts an artist or album by (`sortName`)."""
    return item["name"].lower().removeprefix("the ")


class DemoServer:
    def __init__(self, directory, tls=None):
        """tls: (server cert file, key file, CA file for client
        certificates) for HTTPS that requires a client certificate."""
        self.library = json.loads((Path(directory) / "library.json").read_text())
        for item in self.library["albums"] + self.library["artists"]:
            item["sortName"] = _sorted_by(item)
        self.albums = {a["id"]: a for a in self.library["albums"]}
        for song in self.library["songs"]:
            song["size"] = AUDIO_BYTES
            # Played albums: their first songs most (Navidrome's
            # `playCount`, for smart downloads).
            played = self.albums[song["albumId"]]["playCount"] - 3 * (song["track"] - 1)
            if played > 0:
                song["playCount"] = played
        self.songs = {s["id"]: s for s in self.library["songs"]}
        self.artists = {a["id"]: a for a in self.library["artists"]}
        self.requests = []     # (method, path, form) seen
        self.scrobbles = []    # (song id, submission)
        self.plays = []        # (song id, time in ms or None) of each submission
        # Navidrome's EnableDownloads; off: `download` answers error 50.
        self.downloads_enabled = True
        # An Opus transcoding is set up; off: a request for it gets the
        # original file, as Navidrome does for a format it has none for.
        self.opus = True
        # Changed by star/unstar and the playlist calls, like a server.
        self.starred = set(self.library.get("starred", []))
        self.playlists = [dict(p, entries=list(p["entries"]))
                          for p in self.library["playlists"]]
        self._next_playlist = 1
        # The scan of the music folder (getScanStatus); startScan is for
        # admins only and calls on_scan(), which may add() an album.
        self.scan = {"scanning": False, "lastScan": "2026-11-01T12:00:00Z"}
        self.scans = 0
        self.admin = True
        self.on_scan = None
        # "user:password": like Pangolin's header authentication, refuse
        # requests without this HTTP Basic auth (401 with a challenge).
        self.proxy_basic = None
        self._audio = {}
        self._covers = {}
        server = self

        class Handler(_Handler):
            owner = server

        self.httpd, self.scheme = _server(Handler, tls)

    @property
    def url(self):
        host, port = self.httpd.server_address
        return f"{self.scheme}://{host}:{port}"

    def start(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True,
                         name="nauta-demo").start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    # --- answers -------------------------------------------------------

    def response(self, **content):
        server = self.library["server"]
        return {"subsonic-response": dict(
            status="ok", version="1.16.1", type=server["type"],
            serverVersion=server["serverVersion"], openSubsonic=True, **content)}

    def error(self, code, message):
        answer = self.response(error={"code": code, "message": message})
        answer["subsonic-response"]["status"] = "failed"
        return answer

    def album_songs(self, album_id):
        return [s for s in self.library["songs"] if s["albumId"] == album_id]

    def scanned(self):
        """A scan of the music folder is over, asked for or not."""
        if self.on_scan is not None:
            self.on_scan()
        self.scans += 1
        self.scan = {"scanning": False,
                     "lastScan": f"2026-11-02T12:{self.scans:02d}:00Z"}

    def add(self, album, songs):
        """An album a scan found."""
        album.setdefault("sortName", _sorted_by(album))
        self.library["albums"].append(album)
        self.albums[album["id"]] = album
        for song in songs:
            self.library["songs"].append(song)
            self.songs[song["id"]] = song

    def answer(self, method, form, lists=None):
        """(JSON answer) or (bytes, content type) for /rest/<method>.
        `lists` holds every value of repeated fields (id=…&id=…)."""
        lists = lists or {}
        lib = self.library
        if method == "getOpenSubsonicExtensions":
            return self.response(openSubsonicExtensions=[
                {"name": name, "versions": [1]} for name in EXTENSIONS])
        if "apiKey" in form:
            if any(name in form for name in API_KEY_CONFLICTS):
                return self.error(43, "Multiple conflicting authentication "
                                      "mechanisms provided")
            if form["apiKey"] != API_KEY:
                return self.error(44, "Invalid API key")
        else:
            user, token, salt = form.get("u"), form.get("t"), form.get("s")
            expected = hashlib.md5((PASSWORD + (salt or "")).encode()).hexdigest()
            if user != lib["user"] or token != expected:
                return self.error(40, "Wrong username or password")
        if method == "ping":
            return self.response()
        if method == "getUser":
            # Only the signed-in user's own name (Navidrome's GetUser).
            if form.get("username", "").lower() != lib["user"].lower():
                return self.error(50, "User is not authorized for the given operation")
            return self.response(user={"username": lib["user"],
                                       "scrobblingEnabled": True})
        if method == "getScanStatus":
            return self.response(scanStatus=dict(self.scan))
        if method == "startScan":
            if not self.admin:
                return self.error(50, "User is not authorized for the given operation")
            self.scanned()
            return self.response(scanStatus=dict(self.scan))
        if method == "getUsers":
            # Navidrome lists only the signed-in user (the sync service
            # learns the user name this way, docs/connect.md).
            return self.response(users={"user": [{"username": lib["user"]}]})
        if method == "getAlbumList2":
            albums = [self._starred(a) for a in lib["albums"]]
            kind = form.get("type", "newest")
            if kind == "starred":
                albums = [a for a in albums if a["id"] in self.starred]
            elif kind == "recent":
                albums = [a for a in albums if a["playCount"]]
            if kind == "random":
                albums.sort(key=lambda a: hashlib.sha1(a["id"].encode()).digest())
            elif kind == "newest":
                albums.sort(key=lambda a: a["created"], reverse=True)
            elif kind == "frequent":
                albums.sort(key=lambda a: a["playCount"], reverse=True)
            elif kind == "alphabeticalByArtist":
                albums.sort(key=lambda a: (_sorted_by({"name": a["artist"]}), a["sortName"]))
            else:
                albums.sort(key=lambda a: a["sortName"])
            offset, size = int(form.get("offset", 0)), int(form.get("size", 10))
            return self.response(albumList2={"album": albums[offset:offset + size]})
        if method == "getArtists":
            index = {}
            for artist in sorted(lib["artists"], key=lambda a: a["sortName"]):
                index.setdefault(artist["sortName"][0].upper(), []).append(artist)
            return self.response(artists={"ignoredArticles": "The", "index": [
                {"name": k, "artist": v} for k, v in index.items()]})
        if method == "getArtist":
            artist = self.artists.get(form.get("id"))
            if artist is None:
                return self.error(70, "Artist not found")
            albums = [a for a in lib["albums"] if a["artistId"] == artist["id"]]
            return self.response(artist=self._starred(dict(artist, album=albums)))
        if method == "getAlbum":
            album = self.albums.get(form.get("id"))
            if album is None:
                return self.error(70, "Album not found")
            return self.response(album=self._starred(dict(
                album, song=[self._starred(s) for s in self.album_songs(album["id"])])))
        if method == "getPlaylists":
            return self.response(playlists={"playlist": [
                self._playlist(p, False) for p in self.playlists]})
        if method == "getPlaylist":
            playlist = self._find_playlist(form.get("id"))
            if playlist is None:
                return self.error(70, "Playlist not found")
            return self.response(playlist=self._playlist(playlist, True))
        answer = self._edit(method, form, lists)
        if answer is not None:
            return answer
        if method == "search3":
            query = (form.get("query") or "").lower().strip('"')

            def hit(*texts):
                return any(query in (t or "").lower() for t in texts)
            return self.response(searchResult3={
                "artist": [a for a in lib["artists"] if hit(a["name"])],
                "album": [a for a in lib["albums"] if hit(a["name"], a["artist"])],
                "song": [self._starred(s) for s in lib["songs"]
                         if hit(s["title"])][:40]})
        if method == "scrobble":
            ids, times = lists.get("id") or [form.get("id")], lists.get("time", [])
            if not ids[0]:
                return self.error(10, "missing parameter: 'id'")
            if times and len(times) != len(ids):
                return self.error(0, f"Wrong number of timestamps: {len(times)}, "
                                     f"should be {len(ids)}")
            submission = form.get("submission", "true") == "true"
            for n, song_id in enumerate(ids[:1] if not submission else ids):
                self.scrobbles.append((song_id, submission))
                if submission:
                    self.plays.append((song_id, int(times[n]) if times else None))
            return self.response()
        if method == "getCoverArt":
            size = min(int(form.get("size") or 300), 600)
            return self.cover(form.get("id", ""), size), "image/png"
        if method in ("stream", "download"):
            if method == "download" and not self.downloads_enabled:
                return self.error(50, "downloads are disabled")
            if form.get("id") not in self.songs:
                return self.error(70, "Song not found")
            codec, rate = form.get("format") or "raw", int(
                form.get("bitrate") or form.get("maxBitRate") or 0)
            if codec == "raw" or not rate or codec == "opus" and not self.opus:
                return self.audio(form["id"]), "audio/wav"
            # A conversion: the size its bitrate gives, no `Range`.
            data = self.audio(form["id"])[:rate * 125 * AUDIO_SECONDS]
            return data, ("audio/ogg" if codec == "opus" else "audio/mpeg"), False
        return self.error(0, f"Not in the demo: {method}")

    # --- likes, playlists, discovery and lyrics -------------------------

    def _edit(self, method, form, lists):
        """The calls that change or find more than the library: likes,
        playlists, similar songs and artists, top songs, lyrics. None for
        other methods."""
        lib = self.library
        if method in ("star", "unstar"):
            ids = lists.get("id", []) + lists.get("albumId", []) + \
                lists.get("artistId", [])
            if not ids:
                return self.error(10, "Required id parameter is missing")
            for i in ids:
                (self.starred.add if method == "star" else self.starred.discard)(i)
            return self.response()
        if method == "getStarred2":
            return self.response(starred2={
                "artist": [self._starred(a) for a in lib["artists"]
                           if a["id"] in self.starred],
                "album": [self._starred(a) for a in lib["albums"]
                          if a["id"] in self.starred],
                "song": [self._starred(s) for s in lib["songs"]
                         if s["id"] in self.starred]})
        if method == "createPlaylist":
            ids = lists.get("songId", [])
            if form.get("playlistId"):
                playlist = self._find_playlist(form["playlistId"])
                if playlist is None:
                    return self.error(70, "playlist not found")
                playlist["entries"] = list(ids)
                self._touch(playlist)
            elif form.get("name"):
                playlist = {"id": f"pl-new-{self._next_playlist}",
                            "name": form["name"], "owner": lib["user"],
                            "public": False, "entries": list(ids)}
                self._next_playlist += 1
                self.playlists.append(playlist)
            else:
                return self.error(0, "required parameter name is missing")
            return self.response(playlist=self._playlist(playlist, True))
        if method == "updatePlaylist":
            playlist = self._find_playlist(form.get("playlistId"))
            if playlist is None:
                return self.error(70, "playlist not found")
            if "name" in form:
                playlist["name"] = form["name"]
            remove = {int(i) for i in lists.get("songIndexToRemove", [])}
            playlist["entries"] = [e for i, e in enumerate(playlist["entries"])
                                   if i not in remove] + lists.get("songIdToAdd", [])
            self._touch(playlist)
            return self.response()
        if method == "deletePlaylist":
            playlist = self._find_playlist(form.get("id"))
            if playlist is None:
                return self.error(70, "playlist not found")
            self.playlists.remove(playlist)
            return self.response()
        if method == "getSimilarSongs2":
            return self.response(similarSongs2={"song": self._similar_songs(
                form.get("id"), int(form.get("count") or 50))})
        if method == "getTopSongs":
            artist = next((a for a in lib["artists"]
                           if a["name"] == form.get("artist")), None)
            songs = [] if artist is None else sorted(
                (s for s in lib["songs"] if s["artistId"] == artist["id"]),
                key=lambda s: hashlib.sha1(s["id"].encode()).digest())
            return self.response(topSongs={"song": [
                self._starred(s) for s in songs[:int(form.get("count") or 50)]]})
        if method == "getArtistInfo2":
            similar = lib.get("similar", {}).get(form.get("id"), [])
            return self.response(artistInfo2={"similarArtist": [
                self._starred(self.artists[i]) for i in similar]})
        if method == "getLyricsBySongId":
            if form.get("id") not in self.songs:
                return self.error(70, "Song not found")
            lyrics = lib.get("lyrics", {}).get(form["id"])
            song = self.songs[form["id"]]
            structured = [] if lyrics is None else [{
                "displayArtist": song["artist"], "displayTitle": song["title"],
                "lang": "eng", "synced": lyrics["synced"],
                "line": [{"start": start, "value": value} if lyrics["synced"]
                         else {"value": value} for start, value in lyrics["lines"]]}]
            return self.response(lyricsList={"structuredLyrics": structured}
                                 if structured else {})
        return None

    def _similar_songs(self, item_id, count):
        """Songs of the similar artists of a song's, album's or artist's
        artist, never the item's own songs."""
        lib = self.library
        artist_id = (self.songs.get(item_id) or self.albums.get(item_id)
                     or {}).get("artistId") or item_id
        if artist_id not in self.artists:
            return []
        others = set(lib.get("similar", {}).get(artist_id, []))
        songs = [s for s in lib["songs"] if s["artistId"] in others]
        songs.sort(key=lambda s: hashlib.sha1(s["id"].encode()).digest())
        return [self._starred(s) for s in songs[:count]]

    def _starred(self, item):
        """The item with "starred" when it is liked, like Navidrome."""
        item = {k: v for k, v in item.items() if k != "starred"}
        if item["id"] in self.starred:
            item["starred"] = "2026-11-01T12:00:00Z"
        return item

    def _touch(self, playlist):
        """A playlist was changed: a later "changed" time, as Navidrome's."""
        playlist["rev"] = playlist.get("rev", 0) + 1

    def _find_playlist(self, playlist_id):
        return next((p for p in self.playlists if p["id"] == playlist_id), None)

    def _playlist(self, playlist, entries):
        songs = [self._starred(self.songs[i]) for i in playlist["entries"]]
        out = {"id": playlist["id"], "name": playlist["name"],
               "owner": playlist["owner"], "public": playlist["public"],
               "songCount": len(songs), "readonly": False,
               "changed": "2026-11-01T12:{:02d}:{:02d}Z".format(
                   *divmod(playlist.get("rev", 0), 60)),
               "duration": sum(s["duration"] for s in songs)}
        if songs:
            out["coverArt"] = songs[0]["coverArt"]
        if entries:
            out["entry"] = songs
        return out

    def cover(self, cover_id, size):
        """A PNG gradient in colours derived from the id."""
        key = (cover_id, size)
        if key not in self._covers:
            self._covers[key] = gradient(cover_id, size)
        return self._covers[key]

    def audio(self, song_id):
        """A WAV sine tone; its pitch depends on the song."""
        if song_id not in self._audio:
            rate = 8000
            pitch = 220 + hashlib.sha1(song_id.encode()).digest()[0]
            out = io.BytesIO()
            with wave.open(out, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(b"".join(
                    struct.pack("<h", int(6000 * math.sin(2 * math.pi * pitch * n / rate)))
                    for n in range(AUDIO_SECONDS * rate)))
            self._audio[song_id] = out.getvalue()
        return self._audio[song_id]


def gradient(cover_id, size):
    """A square PNG gradient in colours derived from `cover_id`."""
    digest = hashlib.sha1(cover_id.encode()).digest()
    hue = digest[0] / 255
    top = colorsys.hsv_to_rgb(hue, 0.55, 0.85)
    bottom = colorsys.hsv_to_rgb((hue + 0.12) % 1, 0.75, 0.45)
    rows = []
    for y in range(size):
        f = y / max(1, size - 1)
        rgb = bytes(int(255 * (a + (b - a) * f)) for a, b in zip(top, bottom))
        rows.append(b"\x00" + rgb * size)
    return _png(size, size, b"".join(rows))


def _server(handler, tls):
    """A threading HTTP server on 127.0.0.1, with tls (cert, key, CA)
    HTTPS that requires a client certificate."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    if not tls:
        return httpd, "http"
    cert, key, ca = tls
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    context.load_verify_locations(ca)
    context.verify_mode = ssl.CERT_REQUIRED
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    return httpd, "https"


def _png(width, height, raw):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


class _Handler(BaseHTTPRequestHandler):
    owner = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        self._handle(b"")

    def do_HEAD(self):
        self._handle(b"")

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self._handle(self.rfile.read(length))

    def _proxy_refuses(self):
        """Like Pangolin with header authentication: 401 without the
        right HTTP Basic auth. The header goes on to the server."""
        basic = self.owner.proxy_basic
        if basic and self.headers.get("Authorization") != \
                "Basic " + base64.b64encode(basic.encode()).decode():
            self._send(401, b"Unauthorized", "text/plain",
                       [("WWW-Authenticate", 'Basic realm="pangolin"')])
            return True
        return False

    def _handle(self, body):
        if self._proxy_refuses():
            return
        parts = urlsplit(self.path)
        # Like Navidrome's postFormToQueryParams: query and body together.
        pairs = parse_qsl(parts.query) + parse_qsl(body.decode("utf-8", "replace"))
        form = dict(pairs)
        lists = {}
        for key, value in pairs:
            lists.setdefault(key, []).append(value)
        method = parts.path.rsplit("/", 1)[-1].removesuffix(".view")
        self.owner.requests.append((self.command, self.path, form))
        if not parts.path.startswith("/rest/"):
            self._send(404, b"not found", "text/plain")
            return
        answer = self.owner.answer(method, form, lists)
        if isinstance(answer, tuple):
            self._send_media(*answer)
        else:
            self._send(200, json.dumps(answer).encode(), "application/json")

    def _send(self, status, data, content_type, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _send_media(self, data, content_type, ranged=True):
        spec = self.headers.get("Range")
        if not ranged:
            self._send(200, data, content_type, [("Accept-Ranges", "none")])
        elif spec and spec.startswith("bytes="):
            first, _, last = spec[6:].partition("-")
            start = int(first or 0)
            end = min(int(last), len(data) - 1) if last else len(data) - 1
            self._send(206, data[start:end + 1], content_type,
                       [("Accept-Ranges", "bytes"),
                        ("Content-Range", f"bytes {start}-{end}/{len(data)}")])
        else:
            self._send(200, data, content_type, [("Accept-Ranges", "bytes")])


# The MeTube and YouTube Music stand-ins live in demo_metube.py.
from nauta.demo_metube import DemoMeTube, DemoYouTubeMusic  # noqa: E402,F401
