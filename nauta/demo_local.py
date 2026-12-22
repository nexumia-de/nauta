"""Music files for the demo and the tests (docs/local-music.md): tagged
sine tones written with GStreamer, so no audio is kept in the
repository. The demo's music folder is made from the recorded list in
tests/data/demo/local.json. No GTK."""
import json
from pathlib import Path

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

from nauta.demo import gradient  # noqa: E402

# Small files: mono at 8 kHz.
CAPS = "audio/x-raw,rate=8000,channels=1"


def make(path, seconds=2, encoder="flacenc", **tags):
    """Write a sine tone to `path` with these tags (names of
    taginject: title, artist, album, album-artist, track-number,
    album-disc-number, date, musicbrainz-trackid, …)."""
    Gst.init(None)
    inject = ""
    if tags:
        text = ",".join(
            f'{k.replace("_", "-")}=\\"{v}\\"' if isinstance(v, str)
            else f'{k.replace("_", "-")}=(uint){v}' for k, v in tags.items())
        inject = f'! taginject tags="{text}" '
    mux = "! id3v2mux" if encoder == "lamemp3enc" else ""
    pipeline = Gst.parse_launch(
        f"audiotestsrc num-buffers={int(seconds * 8000 / 1024)} samplesperbuffer=1024 "
        f"! {CAPS} ! audioconvert {inject}! {encoder} {mux} "
        f"! filesink location=\"{path}\"")
    pipeline.set_state(Gst.State.PLAYING)
    message = pipeline.get_bus().timed_pop_filtered(
        30 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    pipeline.set_state(Gst.State.NULL)
    assert message is not None and message.type == Gst.MessageType.EOS, message
    return path


def make_folder(directory, spec):
    """The music folder of the demo in `directory` from `spec`
    (local.json): {"folders": [{"name", "cover", "files": [{"name",
    "seconds", "tags"}]}]}."""
    directory = Path(directory)
    for folder in json.loads(Path(spec).read_text())["folders"]:
        target = directory / folder["name"]
        target.mkdir(parents=True, exist_ok=True)
        if folder.get("cover"):
            (target / "cover.png").write_bytes(gradient(folder["cover"], 300))
        for file in folder["files"]:
            make(target / file["name"], file["seconds"], **file["tags"])
    return directory
