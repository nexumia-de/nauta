"""What Nauta played on this phone (docs/smart-downloads.md): the songs
it counted as played (the plays it scrobbles), with the time of each
play, for the last 90 days. Kept per account next to the downloads, for
choosing smart downloads. Pure bookkeeping over one file, no GTK."""
import json
import logging
import os
import time
from pathlib import Path

log = logging.getLogger("nauta.offline")

# Plays older than this are forgotten.
KEEP_DAYS = 90
DAY_MS = 24 * 60 * 60 * 1000
# The fields of a song kept with its plays: what the smart downloads'
# page shows and what the index needs to download it.
FIELDS = ("id", "title", "album", "artist", "albumId", "artistId", "track",
          "discNumber", "year", "coverArt", "duration", "suffix", "size",
          "contentType", "bitRate", "replayGain")


def now_ms():
    return int(time.time() * 1000)


class History:
    """`path` is the history file of one account; `songs` maps a song
    id to {"song": its server fields, "plays": [times in ms]}."""

    def __init__(self, path):
        self.path = Path(path)
        self.songs = {}
        self.load()

    def load(self):
        try:
            data = json.loads(self.path.read_text())
            songs = data["songs"]
            if not isinstance(songs, dict):
                raise ValueError("unknown layout")
            self.songs = {i: e for i, e in songs.items()
                          if isinstance(e, dict) and isinstance(e.get("song"), dict)
                          and isinstance(e.get("plays"), list)}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as e:
            # A broken history only costs the smart downloads their
            # choice until songs are played again.
            log.warning("play history: %s", e)

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"songs": self.songs},
                                            separators=(",", ":")))
            os.replace(temporary, self.path)
        except OSError as e:
            log.warning("play history: %s", e)

    def play(self, song, at=None):
        """A song was played (counted as played, at `at` ms)."""
        self.add([(song, at if at is not None else now_ms())])

    def add(self, plays):
        """Plays [(song, time in ms)], with the file written once."""
        plays = [(song, at) for song, at in plays if song.get("id")]
        if not plays:
            return
        for song, at in plays:
            entry = self.songs.setdefault(song["id"], {"song": {}, "plays": []})
            entry["song"] = {k: song[k] for k in FIELDS if song.get(k) is not None}
            entry["plays"].append(at)
        self.prune()
        self.save()

    def prune(self, now=None):
        """Forget plays older than KEEP_DAYS, and songs left without."""
        oldest = (now if now is not None else now_ms()) - KEEP_DAYS * DAY_MS
        for song_id in list(self.songs):
            plays = [t for t in self.songs[song_id]["plays"]
                     if isinstance(t, int) and t >= oldest]
            if plays:
                self.songs[song_id]["plays"] = plays
            else:
                del self.songs[song_id]

    def last_played(self, song_id):
        """Time in ms of the song's last play on this phone, 0 if none."""
        entry = self.songs.get(song_id)
        return max(entry["plays"]) if entry and entry["plays"] else 0
