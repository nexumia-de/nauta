"""The tags of one audio file, read with GStreamer's decodebin
(docs/local-music.md): the runtime has the plug-ins for flac, mp3, m4a,
ogg, opus and wav, so no new module is needed. The file is prerolled, not
played. Blocking, for a worker thread. No GTK."""
import logging
import re

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

log = logging.getLogger("nauta.local")

# Seconds to wait for one file.
TIMEOUT = 8
STRINGS = {"title": Gst.TAG_TITLE, "artist": Gst.TAG_ARTIST,
           "album": Gst.TAG_ALBUM, "album_artist": Gst.TAG_ALBUM_ARTIST,
           "recording_id": "musicbrainz-trackid",
           "album_id": "musicbrainz-albumid",
           "genre": Gst.TAG_GENRE}
# Where taggers write the year an album first came out: comments of flac,
# ogg and opus ("ORIGINALDATE=1994-05-10"), and ID3v2 frames, which
# GStreamer hands on as they are (TXXX: a name, then the value).
ORIGINAL = re.compile(r"original(?:date|year)[=\0]\ufeff?(\d{4})", re.IGNORECASE)
ORIGINAL_FRAMES = (b"TDOR", b"TORY")
ID3_FRAME = "private-id3v2-frame"
ID3_HEADER = 10
ID3_ENCODINGS = {0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}
NUMBERS = {"track": Gst.TAG_TRACK_NUMBER, "disc": Gst.TAG_ALBUM_VOLUME_NUMBER}

Gst.init(None)


def read(path, timeout=TIMEOUT):
    """{title, artist, album, album_artist, track, disc, year, duration
    (seconds), recording_id, album_id, genre, image (bytes of an embedded
    cover)} of the tags the file has, and original_year, 0 when it has
    none (not read from m4a); None when it is not audio that can be
    read."""
    pipeline = Gst.parse_launch(
        "filesrc name=source ! decodebin ! fakesink sync=false")
    pipeline.get_by_name("source").set_property("location", str(path))
    found = {}
    try:
        if pipeline.set_state(Gst.State.PAUSED) == Gst.StateChangeReturn.FAILURE:
            return None
        bus = pipeline.get_bus()
        wanted = (Gst.MessageType.TAG | Gst.MessageType.ASYNC_DONE
                  | Gst.MessageType.ERROR)
        while True:
            message = bus.timed_pop_filtered(timeout * Gst.SECOND, wanted)
            if message is None or message.type == Gst.MessageType.ERROR:
                return None
            if message.type == Gst.MessageType.ASYNC_DONE:
                break
            _merge(found, message.parse_tag())
        ok, nanoseconds = pipeline.query_duration(Gst.Format.TIME)
        if ok and nanoseconds > 0:
            found["duration"] = round(nanoseconds / Gst.SECOND)
        found.setdefault("original_year", 0)
        return found
    finally:
        pipeline.set_state(Gst.State.NULL)


def _merge(found, tags):
    """Keep the first value of each tag (messages may repeat them)."""
    for name, tag in STRINGS.items():
        ok, value = tags.get_string(tag)
        if ok and value and name not in found:
            found[name] = value.strip()
    for name, tag in NUMBERS.items():
        ok, value = tags.get_uint(tag)
        if ok and value and name not in found:
            found[name] = value
    if "year" not in found:
        ok, date = tags.get_date_time(Gst.TAG_DATE_TIME)
        if ok and date is not None and date.has_year():
            found["year"] = date.get_year()
        else:
            ok, date = tags.get_date(Gst.TAG_DATE)
            if ok and date is not None and date.valid():
                found["year"] = date.get_year()
    if "original_year" not in found:
        year = _original_year(tags)
        if year:
            found["original_year"] = year
    if "image" not in found:
        for tag in (Gst.TAG_IMAGE, Gst.TAG_PREVIEW_IMAGE):
            ok, sample = tags.get_sample(tag)
            buffer = sample.get_buffer() if ok and sample is not None else None
            if buffer is not None and buffer.get_size():
                found["image"] = buffer.extract_dup(0, buffer.get_size())
                break


def _original_year(tags):
    """The year the album first came out, None if `tags` do not say."""
    for i in range(tags.get_tag_size(Gst.TAG_EXTENDED_COMMENT)):
        ok, comment = tags.get_string_index(Gst.TAG_EXTENDED_COMMENT, i)
        match = ORIGINAL.match(comment) if ok else None
        if match:
            return int(match[1])
    for i in range(tags.get_tag_size(ID3_FRAME)):
        ok, sample = tags.get_sample_index(ID3_FRAME, i)
        buffer = sample.get_buffer() if ok and sample is not None else None
        if buffer is not None:
            year = _frame_year(buffer.extract_dup(0, buffer.get_size()))
            if year:
                return year
    return None


def _frame_year(frame):
    """The same of one ID3v2 frame (bytes, with its header)."""
    name, body = frame[:4], frame[ID3_HEADER:]
    if not body or name not in (b"TXXX", *ORIGINAL_FRAMES):
        return None
    text = body[1:].decode(ID3_ENCODINGS.get(body[0], "latin-1"), "replace")
    match = ORIGINAL.match(text) if name == b"TXXX" else re.match(r"(\d{4})", text)
    return int(match[1]) if match else None
