"""The uploaded songs the server's library does not show yet
(docs/uploads.md), kept across restarts. Pure bookkeeping over one file
per account, no GTK."""
import json
import logging
import os
from pathlib import Path

log = logging.getLogger("nauta.uploads")


class Sent:
    """`songs` {local song id: its path in the upload folder}, in the
    order sent."""

    def __init__(self, path):
        self.path = Path(path)
        self.songs = {}
        # The ids for worker threads: replaced, never changed.
        self.ids = frozenset()
        try:
            songs = json.loads(self.path.read_text())["songs"]
            self.songs = {i: t for i, t in songs.items() if isinstance(t, str)}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            # It only costs the list its "waiting for the server" rows.
            log.warning("uploaded songs: %s", e)
        self.ids = frozenset(self.songs)

    def add(self, song_id, target):
        self.songs[song_id] = target
        self._save()

    def remove(self, song_ids):
        """Forget these songs; {id: target} of those that were here."""
        gone = {i: self.songs.pop(i) for i in list(song_ids) if i in self.songs}
        if gone:
            self._save()
        return gone

    def _save(self):
        self.ids = frozenset(self.songs)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"songs": self.songs},
                                            separators=(",", ":")))
            os.replace(temporary, self.path)
        except OSError as e:
            log.warning("uploaded songs: %s", e)
