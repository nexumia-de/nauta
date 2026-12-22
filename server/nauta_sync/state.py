"""The state of a group, kept by the service: the queue, the current
song, its position, play or pause and the server time `at` from which
the position counts (docs/connect.md#the-state). Commands change it;
starts and seeks are scheduled LEAD seconds ahead so that every device
starts together. No I/O."""
import math

# Seconds between a command and the moment devices play.
LEAD = 0.4
# "Previous" goes to the song before only in its first seconds.
RESTART_AFTER = 3
MAX_QUEUE = 2000
MAX_TEXT = 500
# What a queue entry may carry: the song id and what a remote shows.
# Never a URL or a credential.
SONG_FIELDS = {"id": str, "title": str, "artist": str, "artistId": str,
               "album": str, "albumId": str, "coverArt": str,
               "duration": (int, float), "track": int, "year": int}


def clean_song(song):
    """The allowed fields of a song, or None without a usable id."""
    if not isinstance(song, dict):
        return None
    out = {}
    for name, kind in SONG_FIELDS.items():
        value = song.get(name)
        if isinstance(value, bool) or not isinstance(value, kind):
            continue
        if isinstance(value, str):
            value = value[:MAX_TEXT]
        out[name] = value
    return out if out.get("id") else None


def clean_songs(songs):
    if not isinstance(songs, list):
        return []
    cleaned = (clean_song(s) for s in songs[:MAX_QUEUE])
    return [s for s in cleaned if s is not None]


def _number(value, default=0.0):
    """A finite number (JSON may carry NaN and Infinity), or default."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    try:
        value = float(value)
    except OverflowError:
        return default
    return value if math.isfinite(value) else default


class State:
    def __init__(self, queue=(), index=-1, position=0.0, playing=False, at=0.0):
        self.queue = list(queue)
        self.index = index if 0 <= index < len(self.queue) else \
            (0 if self.queue else -1)
        self.position = max(0.0, position)
        self.playing = playing and self.index >= 0
        self.at = at
        self.rev = 0

    @classmethod
    def parse(cls, data, now):
        """From a device's message: {queue, index, position, playing};
        playing starts LEAD seconds from `now`."""
        if not isinstance(data, dict):
            data = {}
        queue = clean_songs(data.get("queue"))
        index = data.get("index")
        index = index if isinstance(index, int) and not isinstance(index, bool) else 0
        return cls(queue, index, _number(data.get("position")),
                   data.get("playing") is True, now + LEAD)

    def position_at(self, now):
        if not self.playing or now <= self.at:
            return self.position
        return self.position + now - self.at

    def as_json(self):
        return {"queue": self.queue, "index": self.index,
                "position": self.position, "playing": self.playing,
                "at": self.at, "rev": self.rev}

    def paused_copy(self, now):
        """The state as it is now, paused (for a device that goes on alone)."""
        state = State(self.queue, self.index, self.position_at(now), False, now)
        state.rev = self.rev
        return state

    # --- commands ----------------------------------------------------

    def apply(self, action, args, now):
        """Apply a command; True when the state changed."""
        handler = getattr(self, f"_do_{action}", None)
        if handler is None:
            return False
        changed = handler(args, now)
        if changed:
            self.rev += 1
        return changed

    def _start(self, index, position, playing, now):
        self.index = index
        self.position = max(0.0, position)
        self.playing = playing and index >= 0
        self.at = now + LEAD

    def _do_play(self, args, now):
        if self.playing or self.index < 0:
            return False
        self._start(self.index, self.position, True, now)
        return True

    def _do_pause(self, args, now):
        if not self.playing:
            return False
        self.position = self.position_at(now)
        self.at = now
        self.playing = False
        return True

    def _do_seek(self, args, now):
        if self.index < 0:
            return False
        self._start(self.index, _number(args.get("position")), self.playing, now)
        return True

    def _do_jump(self, args, now):
        index = args.get("index")
        if not isinstance(index, int) or not 0 <= index < len(self.queue):
            return False
        self._start(index, 0, True, now)
        return True

    def _do_next(self, args, now):
        if self.index < 0:
            return False
        if self.index + 1 < len(self.queue):
            self._start(self.index + 1, 0, self.playing, now)
        else:
            self._start(self.index, 0, False, now)
        return True

    def _do_ended(self, args, now):
        """A device finished the song at `index`: the next one plays, once
        however many devices say so."""
        if args.get("index") != self.index or not self.playing:
            return False
        if self.index + 1 < len(self.queue):
            self._start(self.index + 1, 0, True, now)
        else:
            self._start(self.index, 0, False, now)
        return True

    def _do_previous(self, args, now):
        if self.index < 0:
            return False
        if self.position_at(now) > RESTART_AFTER or self.index == 0:
            self._start(self.index, 0, self.playing, now)
        else:
            self._start(self.index - 1, 0, self.playing, now)
        return True

    def _do_add(self, args, now):
        songs = clean_songs(args.get("songs"))
        songs = songs[:MAX_QUEUE - len(self.queue)]
        if not songs:
            return False
        if self.index < 0:
            self.queue = songs
            self._start(0, 0, True, now)
            return True
        at = self.index + 1 if args.get("next") is True else len(self.queue)
        self.queue[at:at] = songs
        return True

    def _do_replace(self, args, now):
        """A new queue, as when a remote starts an album."""
        songs = clean_songs(args.get("songs"))
        if not songs:
            return False
        index = args.get("index")
        index = index if isinstance(index, int) and 0 <= index < len(songs) else 0
        self.queue = songs
        self._start(index, 0, True, now)
        return True

    def _do_remove(self, args, now):
        index = args.get("index")
        if not isinstance(index, int) or not 0 <= index < len(self.queue):
            return False
        self.queue.pop(index)
        if index < self.index:
            self.index -= 1
        elif index == self.index:
            if not self.queue:
                self._start(-1, 0, False, now)
            elif self.index >= len(self.queue):
                self._start(len(self.queue) - 1, 0, False, now)
            else:
                self._start(self.index, 0, self.playing, now)
        return True

    def _do_move(self, args, now):
        index, to = args.get("index"), args.get("to")
        n = len(self.queue)
        if not (isinstance(index, int) and isinstance(to, int)
                and 0 <= index < n and 0 <= to < n) or index == to:
            return False
        current = self.index
        song = self.queue.pop(index)
        self.queue.insert(to, song)
        if index == current:
            self.index = to
        elif index < current <= to:
            self.index -= 1
        elif to <= current < index:
            self.index += 1
        return True

    def _do_clear_upcoming(self, args, now):
        if self.index < 0 or self.index + 1 >= len(self.queue):
            return False
        del self.queue[self.index + 1:]
        return True
