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
    for song in handed["likes"]:
        window.favourites.set_liked(favourites.SONG, song, True)
    for song, at in handed["plays"]:
        sender.play(song["id"], at)
        if window.offline is not None:
            window.offline.played(song, at)
    for playlist_id, entries in handed["entries"].items():
        _into_playlist(window, playlist_id, entries)
    if handed["likes"] or handed["entries"]:
        window.playlists_changed()


def _into_playlist(window, playlist_id, handed):
    """Insert the songs where their local entries were; the entries wait
    here again when the playlist can't be read."""
    def read(playlist, error):
        if error is not None or not playlist.get("id"):
            log.info("local: hand-over to playlist %s: %s", playlist_id,
                     error or "no playlist in the answer")
            window.local_state.restore(playlist_id, [e for _a, _s, e in handed])
            return
        for index, song in insertions(playlist.get("entry") or [],
                                      [(a, s) for a, s, _e in handed]):
            window.sender.edit_playlist(
                {**playlist, "changed": None},
                {"op": "insert", "index": index, "song": song},
                lambda error, queued: error and log.info(
                    "local: hand-over to playlist %s: %s", playlist_id, error))
    conn = window.connection
    conn.call(conn.api.playlist, read, playlist_id)
