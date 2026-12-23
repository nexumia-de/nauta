"""Dialogs that change playlists (docs/library.md): add songs to one (or
to a new one), rename, delete, save a new order. Afterwards
window.playlists_changed() reloads the Playlists view. The phone's own
playlists (nauta.phone_playlists) are changed on the phone, without a
request."""
from gi.repository import Adw, Gtk

from nauta import phone_playlist_edit, text, widgets
from nauta.local_library import is_local
from nauta.local_state import END
from nauta.offline_button import phone_mark
from nauta.offline_store import PLAYLIST
from nauta.phone_playlist_edit import LATER
from nauta.phone_playlists import is_phone


def editable(window, playlist):
    """Whether the user may change a playlist: not a smart playlist
    (OpenSubsonic "readonly") and their own."""
    owner = playlist.get("owner")
    return not playlist.get("readonly") and \
        (not owner or owner == window.connection.account.user_name)


def playlist_row(window, playlist, subtitle):
    """A row of a list of playlists; the phone's own have the mark, next
    to a server's."""
    phone = is_phone(playlist["id"]) and not window.connection.serverless
    return widgets.nav_row(
        playlist.get("name"), subtitle, covers=window.covers,
        cover_id=playlist.get("coverArt"), icon="view-list-bullet-symbolic",
        mark=phone_mark() if phone else None)


def add_songs(window, playlist, songs):
    """Add songs, the server's and those only on this phone, to a
    playlist of the server or of the phone."""
    playlist = phone_playlist_edit.current(window, playlist)
    if is_phone(playlist["id"]):
        phone_playlist_edit.add(window, playlist, songs)
        return
    server = [s for s in songs if not is_local(s["id"])]

    def done(error, queued):
        if error is not None:
            window.toast(f"Can't add to “{playlist.get('name')}”: {error}")
            return
        window.toast(f"Added to “{playlist.get('name')}”"
                     + (f". {LATER}" if queued is True else ""))
        window.playlists_changed()

    def send():
        if server:
            window.sender.edit_playlist(
                playlist, {"op": "add", "songs": server}, done)
    if len(server) < len(songs):
        # The playlist's last song is read before the server's songs
        # are added after it.
        add_local(window, playlist, songs, toast=not server, then=send)
    else:
        send()


def choose_playlist(window, songs):
    """A dialog listing the user's playlists; tapping one adds the songs."""
    dialog = Adw.Dialog(title="Add to Playlist", content_width=420,
                        content_height=520)
    stack = Gtk.Stack()
    stack.add_named(widgets.loading_page(), "loading")
    view = Adw.ToolbarView(content=stack)
    view.add_top_bar(Adw.HeaderBar())
    dialog.set_child(view)
    conn = window.connection

    def add_to(playlist):
        dialog.close()
        add_songs(window, playlist, songs)

    def loaded(playlists, error):
        if error is not None and window.sender.queue_after(error):
            playlists, error = downloaded_playlists(window), None
        if error is not None:
            stack.add_named(widgets.error_page(
                "Can't Load Playlists", str(error), lambda: (
                    stack.set_visible_child_name("loading"),
                    conn.call(conn.api.playlists, loaded))), "error")
            stack.set_visible_child_name("error")
            return
        box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        box.add_css_class("boxed-list")
        new = widgets.button_row("New Playlist…", "list-add-symbolic")
        new.connect("activated", lambda r: (dialog.close(),
                                            new_playlist(window, songs)))
        box.append(new)
        state = window.local_state
        for playlist in playlists + (state.phone_playlists() if state else []):
            if not editable(window, playlist):
                continue
            row = playlist_row(window, playlist,
                               text.songs(playlist.get("songCount")))
            row.connect("activated", lambda r, p=playlist: add_to(p))
            box.append(row)
        body = Adw.Clamp(child=box, margin_top=12, margin_bottom=12,
                         margin_start=12, margin_end=12)
        stack.add_named(Gtk.ScrolledWindow(
            child=body, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True),
            "list")
        stack.set_visible_child_name("list")
    if conn.serverless:
        loaded([], None)
    else:
        conn.call(conn.api.playlists, loaded)
    dialog.present(window)
    return dialog


def add_local(window, playlist, songs, toast=True, tail=END, read=True,
              then=None):
    """Keep the songs only on this phone as local entries of `playlist`
    (docs/local-music.md#hand-over), each after the server song before it
    in `songs`, else after the playlist's last song (read first); then()
    afterwards."""
    state = window.local_state
    if state is None:
        if then:
            then()
        return

    def add(tail):
        state.add(playlist["id"], songs, tail)
        if toast:
            window.toast(f"Added to “{playlist.get('name')}”, only on this phone")
        window.playlists_changed()
        if then:
            then()
    if not read:
        add(tail)
        return

    def answer(found, error):
        entries = (found or {}).get("entry") or []
        add(END if error is not None else entries[-1]["id"] if entries else None)
    window.read("playlist", answer, playlist["id"])


def downloaded_playlists(window):
    """The playlists on the phone, for choosing one while the server can't
    be reached: what the page showed when they were downloaded."""
    store = window.offline.store if window.offline is not None else None
    found = []
    for record in (store.collections.values() if store else ()):
        if record["kind"] != PLAYLIST:
            continue
        snapshot = store.snapshot(f"{PLAYLIST}:{record['id']}") or {}
        found.append({**{k: v for k, v in snapshot.items() if k != "entry"},
                      "id": record["id"], "name": record["name"],
                      "changed": record.get("changed"),
                      "songCount": len(record["songs"])})
    return found


def _name_dialog(window, heading, response_label, name, on_name):
    """An alert dialog asking for a playlist name."""
    dialog = Adw.AlertDialog(heading=heading)
    entry = Gtk.Entry(text=name, activates_default=True,
                      placeholder_text="Playlist name")
    entry.update_property([Gtk.AccessibleProperty.LABEL], ["Playlist name"])
    dialog.set_extra_child(entry)
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("ok", response_label)
    dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("ok")
    dialog.set_close_response("cancel")

    def changed(*_):
        dialog.set_response_enabled("ok", bool(entry.get_text().strip()))
    entry.connect("changed", changed)
    changed()
    dialog.connect("response", lambda d, r: r == "ok" and on_name(
        entry.get_text().strip()))
    dialog.present(window)
    entry.grab_focus()
    dialog.entry = entry
    return dialog


def new_playlist(window, songs=(), done=None):
    """Ask for a name and make a playlist with `songs`: on the phone when
    one of them is only there or there is no server, then on the server if
    it has one of them (docs/local-music.md#phone-playlists);
    done(playlist)."""
    songs = list(songs)

    def make(name):
        if window.local_state is not None and (
                window.connection.serverless
                or any(is_local(s["id"]) for s in songs)):
            phone_playlist_edit.create(window, name, songs, done)
            return

        def answer(playlist, error, queued):
            if error is not None:
                window.toast(f"Can't make the playlist: {error}")
                return
            if queued:
                window.toast(f"“{name}” is made when the server can be reached again")
                return
            window.toast(f"Added to “{name}”" if songs else f"Made “{name}”")
            window.playlists_changed()
            if done:
                done(playlist)
        window.sender.create_playlist(name, songs, answer)
    return _name_dialog(window, "New Playlist", "Create", "", make)


def rename_playlist(window, playlist, done=None):
    def rename(name):
        now = phone_playlist_edit.current(window, playlist)
        if is_phone(now["id"]):
            phone_playlist_edit.rename(window, now, name)
            if done:
                done(name)
            return

        def answer(error, queued):
            if error is not None:
                window.toast(f"Can't rename the playlist: {error}")
                return
            if queued is True:
                window.toast(f"Renamed. {LATER}")
            window.playlists_changed()
            if done:
                done(name)
        window.sender.edit_playlist(now, {"op": "rename", "name": name}, answer)
    return _name_dialog(window, "Rename Playlist", "Rename",
                        playlist.get("name") or "", rename)


def delete_playlist(window, playlist, done=None):
    """Ask, then delete. A playlist of the phone goes at once, with
    Undo."""
    playlist = phone_playlist_edit.current(window, playlist)
    if is_phone(playlist["id"]):
        phone_playlist_edit.delete(window, playlist, done)
        return None
    conn = window.connection
    dialog = Adw.AlertDialog(
        heading="Delete Playlist?",
        body=f"“{playlist.get('name')}” is deleted on the server. The songs "
             "stay in the library.")
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("delete", "Delete")
    dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
    dialog.set_close_response("cancel")

    def answer(result, error):
        if error is not None:
            window.toast(f"Can't delete the playlist: {error}")
            return
        window.toast(f"Deleted “{playlist.get('name')}”")
        if done:
            done()      # first: its page is gone before the pages reload
        window.playlists_changed()
    dialog.connect("response", lambda d, r: r == "delete" and conn.call(
        lambda: conn.api.delete_playlist(playlist["id"]), answer))
    dialog.present(window)
    return dialog


def save_order(window, playlist, songs, done=None):
    """Save a playlist's songs in a new order; done() after the answer,
    also after an error, so a page shows the server's order again."""
    def answer(error, queued):
        if error is not None:
            window.toast(f"Can't save the order: {error}")
        elif queued is True:
            window.toast(f"Order saved. {LATER}")
        if done:
            done()
    window.sender.edit_playlist(
        playlist, {"op": "order", "songs": [s["id"] for s in songs]}, answer)


def remove_song(window, playlist, index, song, done=None):
    """Take the song at `index` out of a playlist; the toast's Undo puts
    it back there."""
    def answer(error, queued):
        if error is not None:
            window.toast(f"Can't remove the song: {error}")
            return
        window.toast(f"Removed “{song.get('title')}”" + (f". {LATER}" if queued is True else ""),
                     undo=lambda: insert_song(window, playlist, index, song))
        window.playlists_changed()
        if done:
            done()
    window.sender.edit_playlist(
        playlist, {"op": "remove", "index": index, "song": song["id"]}, answer)


def insert_song(window, playlist, index, song):
    """Put a removed song back at `index`. Sent as the server's list with
    the song in it, so it needs no conflict check (no `changed`): edits
    made meanwhile stay."""
    def answer(error, queued):
        if error is not None:
            window.toast(f"Can't put the song back: {error}")
            return
        if queued is True:
            window.toast(f"Put back. {LATER}")
        window.playlists_changed()
    window.sender.edit_playlist(
        {**playlist, "changed": None},
        {"op": "insert", "index": index, "song": song}, answer)
