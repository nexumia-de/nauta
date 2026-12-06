"""A stand-in for MusicBrainz's web service and the Cover Art Archive
(nauta.musicbrainz, docs/discography.md), for the tests and the demo
(NAUTA_DEMO): the invented discography of tests/data/demo/musicbrainz.json.
No GTK."""
import json
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from nauta.demo import DemoServer, _Handler, _server


class DemoMusicBrainz(DemoServer):
    """GET /ws/2/artist (search), /ws/2/release-group (browse by artist),
    /ws/2/release (browse by release group); covers are not found (404),
    so the cards show their placeholder."""

    def __init__(self, directory):
        self.data = json.loads((Path(directory) / "musicbrainz.json").read_text())
        self.requests = []
        self.proxy_basic = None
        server = self

        class Handler(_MusicBrainzHandler):
            owner = server

        self.httpd, self.scheme = _server(Handler, None)

    @property
    def base_url(self):
        return self.url + "/ws/2"

    def answer(self, path, query):
        if path == "ws/2/artist":
            words = (query.get("query") or "").replace('"', " ").lower().split()
            words = [w.removeprefix("artist:") for w in words]
            artists = [a for a in self.data["artists"]
                       if all(w in a["name"].lower() for w in words if w)]
            return {"artists": artists}
        if path == "ws/2/release-group":
            groups = self.data["release-groups"].get(query.get("artist"), [])
            offset = int(query.get("offset") or 0)
            limit = int(query.get("limit") or 25)
            return {"release-group-count": len(groups),
                    "release-groups": groups[offset:offset + limit]}
        if path == "ws/2/release":
            return {"releases": self.data["releases"].get(query.get("release-group"), [])}
        return None


class _MusicBrainzHandler(_Handler):
    def _handle(self, raw):
        parts = urlsplit(self.path)
        path = parts.path.strip("/")
        query = dict(parse_qsl(parts.query))
        self.owner.requests.append((path, query))
        answer = self.owner.answer(path, query)
        if answer is None:
            self._send(404, b"Not Found", "text/plain")
        else:
            self._send(200, json.dumps(answer).encode(), "application/json")
