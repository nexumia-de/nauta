"""Taking songs out of a playlist (docs/library.md), one from its menu or
several that were selected: the server's songs and those only on this
phone in one step, with one toast whose Undo puts all of them back."""
from nauta import text
from nauta.local_state import ENTRY
from nauta.phone_playlist_edit import LATER, current
from nauta.playlist_edit import add_songs


def remove(window, playlist, songs, indexes):
    """Take the songs at `indexes` out of `playlist`; `songs` are all its
    songs as shown, the server's with the local entries between them."""
    state, playlist = window.local_state, current(window, playlist)
    indexes = set(indexes)
    server, local, place = [], [], 0
    for index, song in enumerate(songs):
        if ENTRY in song:
            if index in indexes:
                local.append(song)
            continue
        if index in indexes:
            # The server counts only its own songs.
            server.append({"index": place, "song": song})
        place += 1

    # Gone at once, like the server's on the page. None: handed over to the
    # server meanwhile.
    entries = list(filter(None, (
        state.remove(playlist["id"], song[ENTRY]) for song in local)))

    def done(error, queued):
        if error is not None:
            _restore(window, state, playlist, entries)
            window.toast(f"Can't remove {_what(len(indexes))}: {error}")
            return
        count = len(server) + len(entries)
        if not count:
            window.toast("The playlist changed, nothing was removed")
        else:
            title = songs[min(indexes)].get("title")
            window.toast(
                f"Removed “{title}”" + (f". {LATER}" if queued is True else "")
                if len(indexes) == 1 else
                f"Removed {text.songs(count)}" + (f". {LATER}" if queued is True else ""),
                undo=lambda: _put_back(window, state, playlist, server, entries))
        window.playlists_changed()
    if not server:
        done(None, False)
        return
    window.sender.edit_playlist(playlist, {"op": "remove-songs", "songs": [
        {**p, "song": p["song"]["id"]} for p in server]}, done)


def _restore(window, state, playlist, entries):
    """Put the local `entries` back, unless another account's state is
    there by now."""
    if window.local_state is state:
        # Backwards: each place is the one of when it was taken out.
        for n, entry in reversed(entries):
            state.insert(playlist["id"], n, entry)


def _what(count):
    return "the song" if count == 1 else "the songs"


def _put_back(window, state, playlist, server, entries):
    """Undo. The server's songs are sent as its list with them in it, so it
    needs no conflict check (no `changed`): edits made meanwhile stay."""
    if window.local_state is not state:     # another account
        return
    now = current(window, playlist)
    if now["id"] != playlist["id"]:         # made on the server meanwhile
        add_songs(window, now, [entry["song"] for _, entry in entries])
        return
    _restore(window, state, playlist, entries)
    if not server:
        window.playlists_changed()
        return

    def done(error, queued):
        if error is not None:
            window.toast(f"Can't put {_what(len(server))} back: {error}")
        elif queued is True:
            window.toast(f"Put back. {LATER}")
        window.playlists_changed()
    window.sender.edit_playlist(
        {**playlist, "changed": None}, {"op": "insert-songs", "songs": server}, done)
