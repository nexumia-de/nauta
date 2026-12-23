"""The hand-over (docs/local-music.md#hand-over): what the user did with a
song only on this phone goes to the server once the server has the song.
Likes and plays go through the outbox, playlist entries are put into the
server's playlist after the server song they followed, and a playlist of
the phone is made on the server."""
import logging

from nauta import favourites
from nauta.local_library import song_id
from nauta.local_state import insertions
from nauta.outbox_sender import BEHIND
from nauta.phone_playlists import is_phone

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
        if is_phone(playlist_id):
            make_on_server(window, playlist_id, found)
        else:
            _into_playlist(window, state, playlist_id, found)
    if handed["likes"]:
        window.playlists_changed()


def own_downloads(window):
    """{local song id: the server's song} of what waits for the account's
    own downloads. In a music folder they were ordinary local songs in the
    use without a server. The scan leaves them out here, so Online.hand_over
    never finds them; the index of the downloads knows their songs."""
    state, offline = window.local_state, window.offline
    if state is None or offline is None or not state.pending:
        return {}
    own = {song_id(path): i for path, i in offline.store.own_files().items()}
    ids = {i: own[i] for i in state.pending if i in own}
    songs = offline.store.described(ids.values())
    return {local: songs[i] for local, i in ids.items()}


def hand_over_downloads(window, state, found):
    """Hand over `found` (own_downloads()) of `state`, unless another
    account's is there by now."""
    if not found or window.local_state is not state:
        return
    if state.on_server(found):
        window.playlists_changed()
        make_waiting(window)
    hand_over(window, found)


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
            if queued is not BEHIND:    # else the outbox says when it is sent
                window.playlists_changed()
        window.sender.edit_playlist(
            {**playlist, "changed": None},
            {"op": "insert", "index": index, "song": song}, done)
    conn = window.connection
    # After the edits on their way: the places are those of the list with
    # them.
    window.sender.when_settled(
        playlist_id, lambda: conn.call(conn.api.playlist, read, playlist_id))


def make_waiting(window):
    """The server can be reached (again): make the phone's playlists that
    got a song of the server meanwhile."""
    if window.local_state is not None and window.sender is not None:
        for playlist_id in window.local_state.waiting():
            make_on_server(window, playlist_id)


def make_on_server(window, playlist_id, found=None, done=None):
    """Make a playlist of the phone on the server with the songs the server
    has (its own, and those of `found`). done(playlist, error): the
    server's playlist, or None while it waits on the phone, with the
    server's error if it answered one."""
    state, sender, conn = window.local_state, window.sender, window.connection
    done = done or (lambda playlist, error: None)
    if sender.offline:
        done(None, None)
        return
    songs = state.start_making(playlist_id, found or {})
    if songs is None:
        done(None, None)
        return
    name = state.playlists[playlist_id]["name"]
    ids = [s["id"] for s in songs.values()]

    def answer(playlist, error):
        if window.local_state is not state:
            return
        late = state.making_ended(playlist_id)
        if error is None and not playlist.get("id"):
            error = "no playlist in the answer"
        if error is not None:
            log.info("local: making playlist %s: %s", playlist_id, error)
            done(None, None if sender.queue_after(error) else error)
            return
        now = state.made(playlist_id, playlist["id"], songs)
        if now is None:     # deleted here meanwhile
            conn.call(lambda: conn.api.delete_playlist(playlist["id"]),
                      lambda result, error: window.playlists_changed())
            return
        made = {"id": playlist["id"], "name": now[0]}
        behind = _catch_up(window, made, name, ids, now)
        if late:
            _into_playlist(window, state, made["id"], late)
        for page in window.nav.get_navigation_stack():
            if hasattr(page, "made_on_server"):
                page.made_on_server(playlist_id, made, songs)
        if not behind:
            window.playlists_changed()
        elif window.main is not None:
            # An open page shows the later changes already; it reads the
            # playlist once the server has them, else it would lack them
            # and the next move of a row would take them out.
            window.main.playlists_changed()
        done(made, None)
    conn.call(lambda: conn.api.create_playlist(name, ids), answer)


def _catch_up(window, made, name, ids, now):
    """Send what was changed while the playlist was being made; whether
    there was something. The pages reload when it is sent."""
    sender = window.sender

    def done(error, queued):
        if error is not None:
            log.info("local: edits of playlist %s: %s", made["id"], error)
        if queued is not BEHIND:    # else the outbox says when it is sent
            window.playlists_changed()
    if now[0] != name:
        sender.edit_playlist(made, {"op": "rename", "name": now[0]}, done)
    if now[1] != ids:
        sender.edit_playlist(made, {"op": "order", "songs": now[1]}, done)
    return now[0] != name or now[1] != ids
