"""Pages pushed onto the navigation view: an album and a playlist.
Every one closes with the swipe back. Search is a view of the main page
(search_view.py). The artist page is in artist.py, Liked Songs in
liked.py."""
from gi.repository import Adw, GLib, Gtk, Pango
from phosh_toolkit.router import OFFLINE

from nauta import (actions, favourites, offline_button, playlist_edit,
                   playlist_remove, reorder, text, widgets)
from nauta.closing import closed
from nauta.local_library import is_local
from nauta.local_merge import has_merged
from nauta.local_state import ENTRY
from nauta.offline_store import ALBUM, PLAYLIST
from nauta.outbox import apply
from nauta.phone_playlists import is_phone

COVER = 200


def page(child):
    """A scrolled, clamped page body."""
    clamp = Adw.Clamp(child=child, maximum_size=900, margin_top=12,
                      margin_bottom=24, margin_start=12, margin_end=12)
    return Gtk.ScrolledWindow(child=clamp, hscrollbar_policy=Gtk.PolicyType.NEVER,
                              vexpand=True)


def keep_scroll(scrolled, value):
    """Scroll a new page body to `value` once its size is known."""
    adjustment = scrolled.get_vadjustment()
    scrolled.place = value      # for scrolled_to() until then

    def changed(adjustment):
        if adjustment.get_page_size() > 0:
            adjustment.disconnect(handler)
            adjustment.set_value(value)
    handler = adjustment.connect("changed", changed)


def scrolled_to(scrolled):
    """Where a page body is scrolled to, or will be once its size is
    known."""
    adjustment = scrolled.get_vadjustment()
    return adjustment.get_value() if adjustment.get_page_size() > 0 \
        else getattr(scrolled, "place", 0.0)


def label(value, css=(), wrap=True):
    label = Gtk.Label(label=value, wrap=wrap, xalign=0.5,
                      justify=Gtk.Justification.CENTER,
                      wrap_mode=Pango.WrapMode.WORD_CHAR)
    if isinstance(css, str):
        raise TypeError("css takes a tuple of class names, not a string")
    for name in css:
        label.add_css_class(name)
    return label


class LoadingPage(Adw.NavigationPage):
    """A page that loads its content through the connection."""

    def __init__(self, window, title):
        # No tag: AdwNavigationView refuses to push a page whose tag is
        # already on the stack, and these pages repeat (artist, album,
        # artist again; issue #85).
        super().__init__(title=title)
        self.window = window
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        view = Adw.ToolbarView(content=self.stack)
        self.header_bar = Adw.HeaderBar()
        view.add_top_bar(self.header_bar)
        self.set_child(view)
        self.reload()

    def reload(self):
        if closed(self):
            return
        self._fetch_id = getattr(self, "_fetch_id", 0) + 1
        for child in list(self.stack):
            self.stack.remove(child)
        self.stack.add_named(widgets.loading_page(), "loading")
        self.stack.set_visible_child_name("loading")
        self.fetch()

    def latest(self, callback):
        """`callback` for an answer of this fetch: dropped once a reload
        asked again (the source may have changed between server and
        phone, and the older answer may come last)."""
        fetch_id = self._fetch_id

        def answer(*args):
            if fetch_id == self._fetch_id:
                callback(*args)
        return answer

    def loaded(self, result, error):
        if closed(self):
            return
        # An answer to an earlier fetch may come after a reload.
        for name in ("content", "error"):
            old = self.stack.get_child_by_name(name)
            if old is not None:
                self.stack.remove(old)
        if error is not None:
            self.stack.add_named(widgets.error_page(
                "Can't Load This", str(error), self.reload), "error")
            self.stack.set_visible_child_name("error")
            return
        self.stack.add_named(self.build(result), "content")
        self.stack.set_visible_child_name("content")

    def merge_local(self, overlay):
        """The server's lists came after this page did: show it again
        with the local songs (`overlay`, nauta.local_merge)."""
        shown = self.stack.get_visible_child_name()
        if self.window.reader.phone():
            return
        if shown == "loading":
            self.reload()       # its answer may be without them
        elif shown == "content":
            result = self.merged(overlay)
            if result is not None:
                place = self.stack.get_child_by_name("content").get_vadjustment().get_value()
                self.loaded(result, None)
                keep_scroll(self.stack.get_child_by_name("content"), place)

    def merged(self, overlay):
        """What loaded() shows with the local songs, or None when they
        change nothing here."""
        return None


def header(window, cover_id, title, subtitle_widget, details, songs,
           start=None, end=None, icon="folder-music-symbolic", note=None,
           covers=None):
    """Cover, title, artist, details and Play / Shuffle buttons, with
    `start` and `end` widgets in a row below them (like and download
    buttons, "⋮" menu) and a `note` under that (a download that waits for
    space). `covers` loads the cover (default: the music server's)."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    cover = widgets.Cover(size=COVER, icon=icon)
    cover.set_halign(Gtk.Align.CENTER)
    cover.show(covers or window.covers, cover_id, COVER)
    box.append(cover)
    title_label = label(title, ("title-2",))
    title_label.set_margin_top(12)
    box.append(title_label)
    if subtitle_widget is not None:
        box.append(subtitle_widget)
    if details:
        box.append(label(details, ("caption", "dimmed")))
    # Equal pills whose labels ellipsize rather than widen the page past
    # a 360 px phone screen (#66).
    buttons = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, margin_top=12,
                      homogeneous=True)
    play = Gtk.Button(child=Adw.ButtonContent(icon_name="media-playback-start-symbolic",
                                              label="Play", can_shrink=True))
    play.add_css_class("pill")
    play.add_css_class("suggested-action")
    play.connect("clicked", lambda *_: window.player.play(songs))
    shuffle = Gtk.Button(child=Adw.ButtonContent(
        icon_name="media-playlist-shuffle-symbolic", label="Shuffle", can_shrink=True))
    shuffle.add_css_class("pill")
    shuffle.connect("clicked", lambda *_: window.player.play(songs, shuffle=True))
    for button in (play, shuffle):
        button.set_sensitive(bool(songs))
        buttons.append(button)
    box.append(buttons)
    # Like, download and the menu in a row of their own: next to Play and
    # Shuffle they do not fit a 360 px screen.
    if start is not None or end is not None:
        more = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        for widget in (start, end):
            if widget is not None:
                more.append(widget)
        box.append(more)
    if note is not None:
        box.append(note)
    box.play_button, box.shuffle_button = play, shuffle
    return box


class AlbumPage(LoadingPage):
    def __init__(self, window, album):
        self.album = album
        super().__init__(window, album.get("name") or "Album")

    def fetch(self):
        self.window.read("album", self.latest(self.loaded), self.album["id"])

    def merged(self, overlay):
        if is_local(self.album["id"]) or has_merged(self.album.get("song")):
            return None
        album = overlay.album(self.album)
        return None if album is self.album else album

    def build(self, album):
        self.album = album
        self.set_title(album.get("name") or "Album")
        songs = album.get("song") or []
        artist = widgets.artist_link(
            album.get("artist") or "Unknown Artist",
            (lambda: self.window.show_artist(
                {"id": album["artistId"], "name": album.get("artist")}))
            if album.get("artistId") else None)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        window = self.window
        self.menu = actions.menu_button(lambda: actions.collection_menu(
            window, songs, favourites.ALBUM, album, select=self.song_actions))
        self.like = actions.like_button(window, favourites.ALBUM, album)
        self.download = offline_button.album_button(window, album, songs)
        start = Gtk.Box(spacing=8)
        start.append(self.like)
        start.append(self.download)
        self.header = header(window, album.get("coverArt"), album.get("name") or "",
                             artist, text.album_details(album), songs,
                             start, self.menu,
                             note=offline_button.space_note(window, ALBUM, album["id"]))
        body.append(self.header)
        self.song_actions = actions.SongActions(window, album_id=album.get("id"))
        if songs:
            self.list = widgets.song_list(
                songs, lambda i: window.player.play(songs, i), with_album=False,
                actions=self.song_actions, artist=album.get("artist"))
            body.append(self.list)
        return page(body)


def _changed(playlist, name, songs):
    """`playlist` with another name and other songs."""
    def length(entries):
        return sum(s.get("duration") or 0 for s in entries)
    duration = (playlist.get("duration") or 0) \
        + length(songs) - length(playlist.get("entry") or [])
    return {**playlist, "name": name, "entry": songs, "songCount": len(songs),
            "duration": max(duration, 0)}


def _outdate(playlist):
    """Forget the `changed` of `playlist`: it is from before an edit of the
    user's own, which must not count as somebody else's (docs/outbox.md).
    In place: an open Rename dialog and the Download button have the same
    dict."""
    playlist["changed"] = None


def _places(songs):
    """What tells two lists of rows apart."""
    return [(s.get("id"), s.get(ENTRY)) for s in songs]


class PlaylistPage(LoadingPage):
    def __init__(self, window, playlist):
        self.playlist = playlist
        # The playlist as the server has it, as far as known: its last
        # answer and the edits it took since, without those it lacks.
        self.server_playlist = None
        self._edit_shown = 0    # the idle source of edited()
        self._scroll = 0.0      # where the songs were scrolled to
        self.reorder = None
        self._held = None       # a version that came during a drag
        # Only the answer to the latest fetch is shown.
        self._fetches = 0
        super().__init__(window, playlist.get("name") or "Playlist")

    def reload(self):
        """After an edit the songs, with the edit, stay on screen until
        the new version is there; both keep the place they were scrolled
        to."""
        if closed(self):
            return
        content = self.stack.get_child_by_name("content")
        if content is None:
            super().reload()
            return
        if self.window.connection.state != OFFLINE:
            self._show_edits()  # offline, fetch() shows them at once
        self._fetch_id += 1
        self.fetch()

    def loaded(self, result, error):
        if closed(self):
            return
        if self.reorder is not None and self.reorder.row is not None:
            # Not under the finger: shown when the drag ends.
            self._held = (result, error)
            return
        content = self.stack.get_child_by_name("content")
        self._scroll = 0.0 if error is not None or content is None \
            else scrolled_to(content)
        super().loaded(result, error)

    def edited(self):
        """The user edited the playlist, or the server refused an edit:
        show it before the next frame, once for several edits in a row."""
        if not self._edit_shown:
            self._edit_shown = GLib.idle_add(
                self._show_edits, priority=GLib.PRIORITY_HIGH_IDLE)

    def _show_edits(self):
        """The songs with the user's edits, without asking the server;
        nothing happens when they are on screen already."""
        if self._edit_shown:
            GLib.source_remove(self._edit_shown)
            self._edit_shown = 0
        if closed(self) or self.window.sender is None or self.server_playlist is None \
                or self.stack.get_visible_child_name() != "content":
            return
        playlist = self._with_edits(self.server_playlist)
        dragging = self.reorder is not None and self.reorder.row is not None
        if dragging or playlist.get("name") != self.playlist.get("name") \
                or _places(self._with_local(playlist)) != _places(self.songs):
            self.loaded(playlist, None)

    def edit_saved(self, op):
        """The server took the edit: it is part of its version now, whose
        `changed` is not known until the page has read it."""
        if self.server_playlist is not None:
            self.server_playlist = _changed(self.server_playlist, *apply(
                op, self.server_playlist.get("name") or "",
                self.server_playlist.get("entry") or []))
        held = self._held[0] if self._held is not None else None
        for playlist in (self.server_playlist, self.playlist, held):
            if playlist is not None:
                _outdate(playlist)

    def reconnected(self):
        """The server is there again: read the playlist when that was not
        possible after an edit, or a change by another device would go
        unnoticed as long as the page is open."""
        if self.server_playlist is not None and self.window.sender is not None \
                and not self.server_playlist.get("changed"):
            self.reload()

    def _with_local(self, playlist):
        """Its songs with those only on this phone in their place
        (docs/local-music.md#hand-over)."""
        server, state = playlist.get("entry") or [], self.window.local_state
        return list(server) if state is None else state.merged(playlist["id"], server)

    def merged(self, overlay):
        # The songs that are a file are noted; the list stays as it is.
        overlay.playlist(self.playlist)

    def _drag_ended(self, moved):
        held, self._held = self._held, None
        # After a move, the save fetches a newer version anyway.
        if held is not None and not moved:
            self.loaded(*held)

    def fetch(self):
        self._fetches += 1
        if is_phone(self.playlist["id"]):
            self._fetch_phone()
            return
        # Not while an edit is on its way: the version read could lack a
        # song handed over to the server, which left the phone's entries
        # (#167), or have an edit that the outbox still holds.
        fetch = self._fetches
        self.window.sender.when_settled(
            self.playlist["id"], lambda: fetch == self._fetches and self._read())

    def _read(self):
        if self.window.sender.offline and self.server_playlist is not None:
            # The server can't be asked: what it last said, with the edits.
            self.loaded(self._with_edits(self.server_playlist), None)
            return
        fetch = self._fetches
        self.window.read("playlist",
                         lambda playlist, error: self._fetched(fetch, playlist, error),
                         self.playlist["id"])

    def _fetch_phone(self):
        """A playlist of the phone (docs/local-music.md#phone-playlists):
        build() adds its songs."""
        kept = next((p for p in self.window.local_state.phone_playlists()
                     if p["id"] == self.playlist["id"]), None)
        self.loaded(kept and {k: kept[k] for k in ("id", "name", "coverArt")},
                    None if kept else "This playlist was deleted")

    def made_on_server(self, playlist_id, made, songs):
        """The phone's playlist `playlist_id` is the server's `made` now;
        `songs` {entry key: server song} are its songs there. Until the
        reload the songs shown are edited as the server's."""
        if self.playlist["id"] != playlist_id:
            return
        self.playlist, self._held = made, None
        songs_shown = getattr(self, "songs", [])
        songs_shown[:] = [
            songs.get(s[ENTRY]) or (s if is_local(s["id"]) else
                                    {k: v for k, v in s.items() if k != ENTRY})
            for s in songs_shown]

    def _fetched(self, fetch, playlist, error):
        sender = self.window.sender
        if fetch != self._fetches or sender is None:    # None: signed out
            return
        if sender.on_its_way(self.playlist["id"]) and (
                not sender.offline or self.server_playlist is not None):
            self.fetch()        # an edit began meanwhile
            return
        if error is None:
            self.server_playlist = playlist
            playlist = self._with_edits(playlist)
        self.loaded(playlist, error)

    def _with_edits(self, playlist):
        """The playlist with the edits the server does not have yet."""
        return _changed(playlist, *self.window.sender.edited(playlist))

    def build(self, playlist):
        self.playlist = playlist
        self.set_title(playlist.get("name") or "Playlist")
        window = self.window
        # A copy: a move changes it in place, so the header's Play and
        # the menus play the order shown.
        server = list(playlist.get("entry") or [])
        self.songs = songs = self._with_local(playlist)
        duration = (playlist.get("duration") or 0) + sum(
            s.get("duration") or 0 for s in songs if ENTRY in s)
        details = f"{text.songs(len(songs))} · {text.total(duration)}"
        only_here = len(songs) - len(server)
        phone = is_phone(playlist["id"])
        if phone and not window.connection.serverless:
            details = f"{details}\nOnly on this phone"
        elif only_here and not phone:
            details = f"{details}\n{text.songs(only_here)} only on this phone"
        if playlist.get("comment"):
            details = f"{playlist['comment']}\n{details}"
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.editable = playlist_edit.editable(window, playlist)
        extras = []
        if self.editable:
            extras = [("Rename…", lambda: playlist_edit.rename_playlist(
                          window, playlist)),
                      # The phone's goes at once, with Undo.
                      ("Delete Playlist" if phone else "Delete Playlist…", lambda: playlist_edit.delete_playlist(
                          window, playlist, self._deleted))]
        self.menu = actions.menu_button(lambda: actions.collection_menu(
            window, songs, extras=extras, select=self.song_actions))
        self.download = offline_button.playlist_button(window, playlist, server)
        body.append(header(window, playlist.get("coverArt"),
                           playlist.get("name") or "", None, details, songs,
                           start=self.download, end=self.menu,
                           note=offline_button.space_note(
                               window, PLAYLIST, playlist["id"])))
        self.reorder = self.song_actions = None
        if songs:
            song_extras = []
            if self.editable:
                song_extras = [("Remove from Playlist", self._remove),
                               ("Move to Top", lambda i: self._move(i, 0)),
                               ("Move Up", lambda i: self._move(i, i - 1)),
                               ("Move Down", lambda i: self._move(i, i + 1)),
                               ("Move to Bottom",
                                lambda i: self._move(i, len(self.songs) - 1))]
                self.reorder = reorder.Reorder(self._moved, self._drag_ended)
            self.song_actions = actions.SongActions(
                window, song_extras,
                remove=self._remove_songs if self.editable else None)
            self.list = widgets.song_list(
                songs, lambda i: window.player.play(self.songs, i),
                covers=window.covers,
                actions=self.song_actions, reorder=self.reorder)
            body.append(self.list)
        else:
            body.append(Adw.StatusPage(
                icon_name="view-list-bullet-symbolic", title="No Songs",
                description="Add songs with “Add to Playlist…” in a song's menu"))
        scrolled = page(body)
        if self._scroll:
            keep_scroll(scrolled, self._scroll)
            self._scroll = 0.0
        return scrolled

    def _deleted(self):
        if self.get_parent() is not None:
            self.window.nav.pop_to_page(self.window.main)

    def _remove(self, index):
        self._remove_songs(self.songs, [index])

    def _remove_songs(self, songs, indexes):
        """Those at `indexes` of `songs`: the page's, or as they were when
        the user began to select them."""
        playlist_remove.remove(self.window, self.playlist, songs, indexes)

    def _move(self, index, to):
        """The menu's Move Up…: the row moves at once, then it is saved."""
        self.reorder.move(index, to)

    def _moved(self, index, to):
        """A row was moved (dragged or from its menu): save the order once;
        the page then shows the server's order, also after an error."""
        self.songs.insert(to, self.songs.pop(index))
        songs = list(self.songs)
        if any(ENTRY in s for s in songs):
            # The local entries keep their place on the phone.
            songs = self.window.local_state.set_order(self.playlist["id"], songs)
        if is_phone(self.playlist["id"]):
            self.reload()
            return
        playlist_edit.save_order(self.window, self.playlist, songs, self.reload)

