"""The request for one song file of an offline download (docs/offline.md):
`download` with the original file, `stream` as the fallback where the
server has downloads switched off. It runs in the download engine's
worker threads and goes through the account's connection (current
route, client certificate, credentials in the POST body); the engine
never sees any of that. No GTK."""
import json
import logging
import threading

from phosh_toolkit.http import AUTH, NETWORK, SERVER, HttpError

from nauta.api import AUTH_ERRORS
from nauta.offline_quality import RAW

log = logging.getLogger("nauta.offline")

# Subsonic error 50: the user is not authorized for the call. Navidrome
# sends it with the text "downloads are disabled" when EnableDownloads is
# off (server/subsonic/stream.go).
NOT_AUTHORIZED = 50
FORM = "application/x-www-form-urlencoded"


class Source:
    """Opens song requests. `streaming` becomes true when the server
    refused `download`; every later song then comes through `stream`.
    `formats` says per song id what to ask for, (codec, kbit/s); a song
    without an entry is the original file."""

    def __init__(self, connection, on_streaming=None):
        self.connection = connection
        self.on_streaming = on_streaming
        self.streaming = False
        self.formats = {}
        # Two workers may meet the refusal at once; the user is told once.
        self._switch = threading.Lock()

    def open(self, job, headers, cancellable=None):
        """(status, headers, input stream) for the song with id `job.id`.
        Cancelling `cancellable` ends the wait for the headers at once
        (stop, pause, cancel, network off)."""
        api = self.connection.api
        base = api.base_url
        if not base:
            raise HttpError(NETWORK, "Not connected")
        codec, bitrate = self.formats.get(job.id, (RAW, 0))
        if not self.streaming:
            answer = self._request(
                api, base, api.download_path(job.id, codec, bitrate), headers,
                cancellable)
            if answer is not None:
                return answer
            with self._switch:
                told, self.streaming = self.streaming, True
            if not told:
                log.info("downloads are disabled on the server, using stream")
                if self.on_streaming:
                    self.on_streaming()
        answer = self._request(
            api, base, api.stream_path(job.id, bitrate, codec), headers,
            cancellable)
        if answer is None:
            raise HttpError(SERVER, "The server doesn't allow this song to be saved")
        return answer

    def probe(self, song_id, bitrate):
        """"opus" when the server converts to Opus, else "mp3": the
        answer's Content-Type tells (Navidrome sends the original file
        for a format it has no transcoding for). Blocking; HttpError
        when it can't be told."""
        api = self.connection.api
        base = api.base_url
        if not base:
            raise HttpError(NETWORK, "Not connected")
        paths = [api.stream_path(song_id, bitrate, "opus")] if self.streaming \
            else [api.download_path(song_id, "opus", bitrate),
                  api.stream_path(song_id, bitrate, "opus")]
        for path in paths:
            answer = self._request(api, base, path, {})
            if answer is None:
                continue
            _status, received, stream = answer
            stream.close(None)
            kind = _content_type(received)
            return "opus" if "ogg" in kind or "opus" in kind else "mp3"
        raise HttpError(SERVER, "The server doesn't allow this song to be saved")

    def _request(self, api, base, path, headers, cancellable=None):
        """The answer, or None when the server said the call is not
        allowed (error 50: downloads are off)."""
        status, received, stream = api.http.open(
            "POST", base + path, headers, api.stream_body(), FORM,
            cancellable=cancellable)
        if "json" not in _content_type(received):
            return status, received, stream
        # A Subsonic answer instead of music: an error.
        try:
            body = _read(stream, 64 * 1024)
        finally:
            stream.close(None)
        try:
            error = json.loads(body)["subsonic-response"].get("error") or {}
        except (ValueError, KeyError, TypeError, AttributeError):
            raise HttpError(SERVER, "This is not a Subsonic server") from None
        if error.get("code") == NOT_AUTHORIZED:
            return None
        message = error.get("message") or "Server error"
        raise HttpError(AUTH if error.get("code") in AUTH_ERRORS else SERVER,
                        message)


def _content_type(headers):
    for name, value in headers.items():
        if name.lower() == "content-type":
            return value.lower()
    return ""


def _read(stream, limit):
    """Up to `limit` bytes: one read may return only a part."""
    parts, size = [], 0
    while size < limit:
        data = stream.read_bytes(limit - size, None).get_data()
        if not data:
            break
        parts.append(data)
        size += len(data)
    return b"".join(parts)
