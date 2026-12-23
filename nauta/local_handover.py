"""The hand-over (docs/local-music.md#hand-over): what the user did with a
song only on this phone goes to the server once the server has the song.
Likes and plays go through the outbox, playlist entries are put into the
server's playlist after the server song they followed."""
import logging

from nauta import favourites
from nauta.local_state import insertions

log = logging.getLogger("nauta.local")


def hand_over(window, found):
    """`found` {local song id: the server's song}; on the main thread."""
    state = window.local_state
    sender = window.sender
    if state is None or sender is None:
        return
    handed = state.hand_over(found)
    for song, local in handed["likes"]:
        _like(window, state, song, local)
    # All at once: months of use without a server can be thousands.
    if handed["plays"]:
        sender.plays([(song["id"], at) for song, at in handed["plays"]])
        if window.offline is not None:
            window.offline.smart.history.add(handed["plays"])
    for playlist_id in handed["playlists"]:
        _into_playlist(window, state, playlist_id, found)
    if handed["likes"]:
        window.playlists_changed()


def _like(window, state, song, local):
    """Like the server's song; the phone keeps the like when the server
    does not take it."""
    def done(error):
        # A later like or unlike of the song waits in the outbox: that one
        # is what the user wants.
        if error is None or window.local_state is not state \
                or window.sender.outbox.holds_star(favourites.SONG, song["id"]):
            return
        log.info("local: hand-over of a like: %s", error)
        window.favourites.set_liked(favourites.SONG, local, True)
    window.favourites.set_liked(favourites.SONG, song, True, done)


def _into_playlist(window, state, playlist_id, found):
    """Insert the songs where their local entries are. The entries stay
    on the phone until the playlist was read (the app may be closed before
    that), and wait again when the server does not take the song."""
    def read(playlist, error):
        if window.local_state is not state:
            return
        if error is not None or not playlist.get("id"):
            log.info("local: hand-over to playlist %s: %s", playlist_id,
                     error or "no playlist in the answer")
            return
        taken = state.take(playlist_id, found)
        for index, (song, entry) in insertions(
                playlist.get("entry") or [], [(a, (s, e)) for a, s, e in taken]):
            insert(playlist, index, song, entry)

    def insert(playlist, index, song, entry):
        def done(error, queued):
            if window.local_state is not state:
                return
            if error is not None:
                log.info("local: hand-over to playlist %s: %s", playlist_id, error)
                state.restore(playlist_id, entry, song)
            if queued is False:     # else the outbox says when it is sent
                window.playlists_changed()
        window.sender.edit_playlist(
            {**playlist, "changed": None},
            {"op": "insert", "index": index, "song": song}, done)
    conn = window.connection
    conn.call(conn.api.playlist, read, playlist_id)
