"""Ties the player to a group of the sync service (docs/connect.md#the-follower).
While this device is in a group the player's controls become the
group's commands, and every state the service sends is played: a remote
only shows it, a player loads the song, starts at the scheduled server
time and seeks when it drifts. Leaving goes on with the group's state,
or a guest's own queue as it was (Player.set_aside). No widgets."""
import logging
import random

from gi.repository import GLib
from nauta_sync.state import MAX_QUEUE, clean_songs
from phosh_toolkit import route

from nauta.local_library import is_local

log = logging.getLogger("nauta.sync")

PLAYER, REMOTE = "player", "remote"
# Drift below this is not corrected (seconds); a correction waits this
# long after the last one, so that a seek can settle.
DRIFT = 0.08
COOLDOWN = 3.0
# How often the position is checked and a remote's bar moves (ms).
TICK = 500


def shared(songs, index=0):
    """(songs, index) as other devices can play them: without the songs
    that are only on this device (docs/local-music.md), at most MAX_QUEUE
    from the current one on (songs before it as far as there is room).
    A current song that is only here gives way to the next one."""
    before = [s for s in songs[:index] if not is_local(s.get("id"))]
    after = [s for s in songs[index:] if not is_local(s.get("id"))]
    after = after[:MAX_QUEUE]
    before = before[len(before) - min(len(before), MAX_QUEUE - len(after)):]
    queue = clean_songs(before + after)
    return queue, min(len(before), len(queue) - 1)


class Follower:
    def __init__(self, player, link, toast=None):
        self.player = player
        self.link = link
        self.toast = toast or (lambda message: None)
        self.role = None
        self.group = None
        self.host = False
        self.state = None
        self._loaded = None         # (index, song id) loaded for the group
        self._failed = None         # (index, song id) that can't play here
        self._corrected = 0.0
        self._tick = 0
        self._start_timer = 0
        self._waiting = None        # media whose "prepared" we wait for
        link.connect("group", self._on_group)
        link.connect("left", self._on_left)
        link.connect("share", self._on_share)
        link.connect("volume", lambda l, value: player.set_volume(value))
        link.connect("changed", lambda *_: self._send_status())
        player.connect("song-changed", lambda *_: self._send_status())
        player.connect("state-changed", lambda *_: self._send_status())
        player.connect("error", self._on_player_error)
        player.connection.connect("state-changed", self._on_route)

    # --- what the player asks ------------------------------------------

    @property
    def elsewhere(self):
        """Another device plays; this one is the remote."""
        return self.role == REMOTE

    @property
    def playing(self):
        return bool(self.state and self.state.get("playing"))

    @property
    def position(self):
        return self._expected() if self.state else 0

    @property
    def may_edit(self):
        """Remove, move and replace songs: in a listening session only
        the host may."""
        return self.host or (self.group or {}).get("kind") != "together"

    def handle(self, name, *args):
        """A control of the player while in a group: a command."""
        command = self.link.command
        if name == "toggle":
            command("pause" if self.playing else "play")
        elif name in ("pause", "next", "previous", "clear_upcoming"):
            command(name)
        elif name == "stop":
            command("pause")
        elif name in ("shuffle", "repeat"):
            self.toast("Shuffle and repeat work only while this device plays alone")
            self.player.emit("queue-changed")       # the buttons go back
        elif name == "seek":
            command("seek", position=max(0, args[0]))
        elif name == "play_index":
            command("jump", index=args[0])
        elif name in ("remove", "move"):
            command(name, index=args[0], **({"to": args[1]} if name == "move" else {}))
            if not self.may_edit:
                self.player.emit("queue-changed")   # a dragged row goes back
        elif name in ("add", "play_next"):
            songs = self._share(args[0])[0]
            if songs:
                command("add", songs=songs, next=name == "play_next")
        elif name == "play":
            self._play(*args)
        return True

    def _play(self, songs, start, shuffle):
        songs = list(songs)
        if shuffle:
            # As Player.play(): only a chosen song comes first.
            first = songs.pop(start) if 0 < start < len(songs) else None
            random.shuffle(songs)
            songs = ([first] if first is not None else []) + songs
            start = 0
        if not self.may_edit:
            # Guests add to the shared queue; only the host replaces it.
            songs, _ = self._share(songs[start:])
            if songs:
                self.link.command("add", songs=songs)
                self.toast("Added to the shared queue")
            return
        songs, index = self._share(songs, start)
        if songs:
            self.link.command("replace", songs=songs, index=index)

    def _share(self, songs, index=0):
        """shared(), and a word about songs that stay here."""
        songs = list(songs)
        if any(is_local(s.get("id")) for s in songs):
            self.toast("Songs that are only on this device can't be shared")
        return shared(songs, index)

    def ended(self, index):
        self.link.command("ended", index=index)

    # --- the group ---------------------------------------------------------

    def own_state(self):
        """This device's queue for the service."""
        p = self.player
        queue, index = self._share(p.queue, max(0, p.index))
        same = p.song is not None and not is_local(p.song.get("id"))
        position = p.position if p.media is not None else p.resume_at
        return {"queue": queue, "index": index,
                "position": position if same else 0, "playing": p.playing}

    def _on_group(self, link, group, role, host):
        p = self.player
        if self.role is None and group.get("kind") == "together" and not host \
                and p.set_aside is None and p.queue:
            p.set_aside = (list(p.queue), p.index,
                           p.position if p.media is not None else p.resume_at)
        before = self.state or {}
        if self._loaded is None and p.media is not None and p.song is not None:
            # Playing already (a device a remote took over): keep it going.
            self._loaded = (p.index, p.song.get("id"))
        self.group, self.role, self.host = group, role, host
        self.state = group.get("state") or {}
        if self.state.get("at") != before.get("at"):
            # A command (play, seek, …): followed at once, and a song that
            # couldn't play gets another try.
            self._corrected = 0.0
            if self.state.get("playing"):
                self._failed = None
        self.player.remote = self
        self._show_queue()
        if role == PLAYER:
            self._follow()
        else:
            self._loaded = None
            self.player._release()
            self.player.emit("state-changed")
        self._run_tick()

    def _show_queue(self):
        p = self.player
        queue = self.state.get("queue") or []
        index = self.state.get("index", -1)
        ids, song = [s.get("id") for s in p.queue], p.song
        old = p.index, song and song.get("id")
        # Songs known here stay the same objects, with all their fields.
        known = {s.get("id"): s for s in p.queue}
        p.queue = [known.get(s.get("id"), s) for s in queue]
        p.index = index if 0 <= index < len(queue) else -1
        p._unshuffled, p.shuffled = None, False
        new = p.index, p.song and p.song.get("id")
        if (p.index, [s.get("id") for s in p.queue]) != (old[0], ids):
            p.emit("queue-changed")
        if new != old:
            p.emit("song-changed")

    def _follow(self):
        p, song = self.player, self.player.song
        if song is None:
            self._loaded = None
            p._release()
            p.emit("state-changed")
            return
        wanted = (p.index, song["id"])
        if wanted == self._failed:
            return      # said so already
        self._failed = None
        if not p.available(song):
            self._loaded, self._failed = None, wanted
            p._release()
            self.link.unavailable(song["id"])
            self.toast("Can't play this song here")
            p.emit("state-changed")
            return
        fresh = self._loaded != wanted or p.media is None
        if fresh:
            self._loaded = wanted
            p.resume_at = 0
            p._load(p.index)
        self._align(force=True, fresh=fresh)

    def _on_player_error(self, player, message):
        """The stream of the group's song failed (the window shows why)."""
        song = player.song
        if self.role == PLAYER and song is not None and player.media is None \
                and self._failed is None:
            self._loaded, self._failed = None, (player.index, song["id"])
            self.link.unavailable(song["id"])

    def _on_route(self, connection):
        """The music server can be reached again: try the song again."""
        if self.role == PLAYER and self._failed is not None \
                and connection.state in (route.LOCAL, route.REMOTE):
            self._failed = None
            self._follow()

    def _on_prepared(self, media, _pspec):
        if not media.is_prepared():
            return
        media.disconnect_by_func(self._on_prepared)
        self._waiting = None
        if media is self.player.media and self.role == PLAYER and self.state is not None:
            self._corrected = 0.0       # no cooldown for the first seek
            self._align(force=True)

    def _expected(self):
        """Where the group is now, in seconds."""
        state, now = self.state, self.link.clock.now()
        position = state.get("position") or 0
        if state.get("playing") and now > state.get("at", 0):
            position += now - state["at"]
        song = self.player.song or {}
        duration = song.get("duration") or 0
        return min(position, duration) if duration else position

    def _align(self, force=False, fresh=False):
        """Play, pause or seek so that this device is where the group is."""
        media = self.player.media
        if media is None or self.role != PLAYER:
            return
        if not media.is_prepared() and self._waiting is not media:
            # A seek before the stream is ready is lost: align again once
            # it is, or it would play from the start.
            self._waiting = media
            media.connect("notify::prepared", self._on_prepared)
        if self._start_timer:
            GLib.source_remove(self._start_timer)
            self._start_timer = 0
        now = self.link.clock.now()
        if not self.state.get("playing"):
            if media.get_playing():
                media.set_playing(False)
            if force and media.is_prepared():
                media.seek(int(self._expected() * 1_000_000))
            self.player.emit("state-changed")
            return
        wait = self.state.get("at", 0) - now
        if wait > 0 and media.get_playing() and not fresh:
            return      # it plays already; corrected once the time has come
        if wait > 0:
            # A scheduled start: ready and paused until the moment.
            if media.get_playing():
                media.set_playing(False)
            if media.is_prepared():
                media.seek(int((self.state.get("position") or 0) * 1_000_000))
            self._start_timer = GLib.timeout_add(int(wait * 1000), self._on_start)
            return
        if not media.get_playing():
            if media.is_prepared():
                media.seek(int(self._expected() * 1_000_000))
            media.set_playing(True)
            self._corrected = now
            self.player.emit("state-changed")
            return
        if not media.is_prepared() or now - self._corrected < COOLDOWN:
            return
        drift = media.position_now() / 1_000_000 - self._expected()
        if abs(drift) > DRIFT:
            log.debug("drift %.3f s, seeking", drift)
            media.seek(int(self._expected() * 1_000_000))
            self._corrected = now

    def _on_start(self):
        self._start_timer = 0
        media = self.player.media
        if media is not None and self.role == PLAYER and self.state.get("playing"):
            media.set_playing(True)
            self._corrected = self.link.clock.now()
            self.player.emit("state-changed")
        return GLib.SOURCE_REMOVE

    def _run_tick(self):
        if not self._tick and self.role is not None:
            self._tick = GLib.timeout_add(TICK, self._on_tick)

    def _on_tick(self):
        if self.role is None:
            self._tick = 0
            return GLib.SOURCE_REMOVE
        if self.role == PLAYER:
            self._align()
        elif self.playing:
            self.player.emit("state-changed")       # the bar moves
        return GLib.SOURCE_CONTINUE

    # --- leaving -----------------------------------------------------------

    def _on_left(self, link, reason, state):
        role, last = self.role, self.state
        self.role, self.group, self.host = None, None, False
        self.player.remote = None
        if self._start_timer:
            GLib.source_remove(self._start_timer)
            self._start_timer = 0
        p = self.player
        self._failed = None
        if reason == "offline":
            # Maybe back soon: a player goes on, a remote stops showing
            # (an emptied queue: signed out).
            if role == REMOTE and last and p.queue:
                self._continue(last, playing=False)
            self._loaded = None
            return
        own, p.set_aside = p.set_aside, None
        if reason == "lost" and own is None:
            return      # back too late, and it goes on alone already
        if own is not None and reason in ("left", "ended", "gone", "lost"):
            if reason == "lost":
                self.toast("The listening session went on without this device")
            songs, index, position = own
            p._release()
            p.restore(songs, index, position)
            p.emit("state-changed")
            self._loaded = None
            return
        if state is not None:
            self._continue(state, playing=state.get("playing") is True)
        else:
            p._release()
            p.emit("state-changed")
        self._loaded = None

    def _continue(self, state, playing):
        """Go on alone from the group's state."""
        p = self.player
        self.state = state
        index = state.get("index", -1)
        queue = state.get("queue") or []
        if not 0 <= index < len(queue):
            p._release()
            p.clear()
            return
        position = self._expected()
        same = p.media is not None and self._loaded == (index, queue[index].get("id"))
        if playing and same:
            if not p.media.get_playing():
                p.media.set_playing(True)
            p.emit("state-changed")
            return
        p._release()
        p.restore(queue, index, position)
        if playing:
            p.toggle()
        p.emit("state-changed")

    # --- this device for the others --------------------------------------

    def _on_share(self, link, remote_id):
        """A remote wants to control this device: hand it our state."""
        if self.role is None:
            song = self.player.song
            only_here = song is not None and is_local(song.get("id"))
            link.adopt(remote_id, None if only_here else self.own_state())

    def _send_status(self):
        p = self.player
        song = p.song if self.role != REMOTE else None
        playing = bool(p.media and p.media.get_playing())
        self.link.status(playing, (song or {}).get("title") or "", p.volume)
