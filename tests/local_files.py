"""Tagged audio files for the tests of the local music (made with
GStreamer, so no binary test data is kept)."""
import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

Gst.init(None)


def make(path, seconds=2, encoder="flacenc", **tags):
    """Write a sine tone to `path` with these tags (names of
    taginject: title, artist, album, album-artist, track-number,
    album-disc-number, date, musicbrainz-trackid, …)."""
    inject = ""
    if tags:
        text = ",".join(
            f'{k.replace("_", "-")}=\\"{v}\\"' if isinstance(v, str)
            else f'{k.replace("_", "-")}=(uint){v}' for k, v in tags.items())
        inject = f'! taginject tags="{text}" '
    mux = "! id3v2mux" if encoder == "lamemp3enc" else ""
    pipeline = Gst.parse_launch(
        f"audiotestsrc num-buffers={int(seconds * 44100 / 1024)} samplesperbuffer=1024 "
        f"! audioconvert {inject}! {encoder} {mux} ! filesink location=\"{path}\"")
    pipeline.set_state(Gst.State.PLAYING)
    message = pipeline.get_bus().timed_pop_filtered(
        30 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    pipeline.set_state(Gst.State.NULL)
    assert message is not None and message.type == Gst.MessageType.EOS, message
    return path
