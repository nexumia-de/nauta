"""What the dialogs and pages do with a playlist kept on this phone
(docs/local-music.md#phone-playlists): add songs, make, rename, delete.
Nothing is asked of the server, except to make the playlist there once it
has one of its songs."""
from nauta.local_handover import make_on_server
from nauta.local_library import is_local

LATER = "It is sent when the server can be reached again."


def current(window, playlist):
    """`playlist`, or the server's it became since it was shown."""
    state = window.local_state
    return playlist if state is None else state.current(playlist)


def add(window, playlist, songs):
    """Add songs, the server's too, at the end."""
    state = window.local_state
    if playlist["id"] not in state.playlists:
        window.toast(f"“{playlist.get('name')}” was deleted")
        return
    state.append(playlist["id"], songs)
    window.playlists_changed()
    _keep_or_make(window, playlist, songs)


def _keep_or_make(window, playlist, songs, done=None):
    """`songs` were added to a playlist of the phone: with one of the
    server among them it is made there. Says where it is;
    done(playlist)."""
    name = playlist["name"]

    def answer(made, error):
        if error is not None:
            window.toast(f"“{name}” stays on this phone, the server can't "
                         f"make it: {error}")
        elif made is None and not window.local_state.is_making(playlist["id"]):
            window.toast(f"Added to “{name}”. {LATER}")
        else:
            window.toast(f"Added to “{name}”")
        if done:
            done(made or playlist)
    if all(is_local(s["id"]) for s in songs):
        where = "" if window.connection.serverless else ", only on this phone"
        window.toast(f"Added to “{name}”{where}" if songs else f"Made “{name}”")
        if done:
            done(playlist)
    else:
        make_on_server(window, playlist["id"], done=answer)


def create(window, name, songs, done=None):
    """Make a playlist; done(playlist)."""
    playlist = window.local_state.create(name, songs)
    window.playlists_changed()
    _keep_or_make(window, playlist, songs, done)


def rename(window, playlist, name):
    if playlist["id"] in window.local_state.playlists:
        window.local_state.rename(playlist["id"], name)
    window.playlists_changed()


def delete(window, playlist, done=None):
    """Delete at once, with Undo; done() first: the playlist's page is gone
    before the pages reload."""
    state = window.local_state
    if playlist["id"] in state.playlists:
        deleted = state.delete(playlist["id"])

        def undo():
            if window.local_state is not state:     # another account
                return
            state.undelete(deleted)
            window.playlists_changed()
        window.toast(f"Deleted “{playlist.get('name')}”", undo=undo)
    if done:
        done()
    window.playlists_changed()
