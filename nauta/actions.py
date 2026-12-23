"""What can be done with a song, or with all songs of an album or a
playlist (docs/library.md): play next, add to the queue, like, add to a
playlist, radio, go to the album or artist. The menus are built when
they open, so "Like" or "Unlike" is current."""
from gi.repository import Gio, GLib, Gtk
from phosh_toolkit.router import OFFLINE

from nauta import favourites, playlist_edit, text, upload_ui
from nauta.local_library import is_local
from nauta.offline_button import follow


def popup(anchor, menu, group, position=Gtk.PositionType.BOTTOM):
    """A popover menu pointing at `anchor`, gone after it closes."""
    popover = Gtk.PopoverMenu.new_from_model(menu)
    popover.insert_action_group("item", group)
    popover.set_parent(anchor)
    popover.set_has_arrow(True)
    popover.set_position(position)
    # GTK does not take the popover off an anchor that is freed, and a
    # popover left there crashes. The song may end while its menu is open:
    # Next Up fills its rows anew.
    gone = anchor.connect("destroy", lambda a: popover.unparent())
    # The menu closes before its action runs, which may take the row away:
    # the idle callback holds the anchor (here it would hold itself).
    popover.connect("closed", lambda p: GLib.idle_add(
        _unparent, p, p.get_parent(), gone))
    popover.popup()
    return popover


def _unparent(popover, anchor, gone):
    if popover.get_parent() is not None:
        anchor.disconnect(gone)
        popover.unparent()
    return GLib.SOURCE_REMOVE


def action_group(actions, window=None, needs_server=()):
    """A Gio.SimpleActionGroup of name → callback; the actions in
    `needs_server` are off while offline."""
    group = Gio.SimpleActionGroup()
    offline = window is not None and window.connection.state == OFFLINE
    for name, callback in actions.items():
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", lambda a, p, cb=callback: cb())
        action.set_enabled(not (offline and name in needs_server))
        group.add_action(action)
    return group


def start_radio(window, item_id, first=None):
    """Play songs like a song, album or artist; `first` (a song) leads."""
    conn = window.connection

    def done(songs, error):
        if error is not None:
            window.toast(f"Can't start the radio: {error}")
            return
        if first is not None:
            songs = [first] + [s for s in songs if s.get("id") != first.get("id")]
        if len(songs) <= (1 if first is not None else 0):
            window.toast("No similar songs. The server finds them with Last.fm "
                         "or another agent.")
            return
        window.player.play(songs)
        window.toast("Radio started")
    conn.call(conn.api.similar_songs, done, item_id)


class SongActions:
    """The menu and swipe of song rows in one list. `extras` are
    (label, callback(index)) for this list only (Remove from Playlist,
    Move Up…). `swipe` replaces the swipe's action: (icon, label,
    callback(song, index)). `album_id` and `artist_id` are the album or
    artist of the page the list is on: the menu leaves out Go to Album or
    Go to Artist for them (#73). `remove(songs, indexes)` takes selected
    songs out of an editable playlist (nauta.selection)."""

    def __init__(self, window, extras=(), swipe=None, show_queue=True,
                 album_id=None, artist_id=None, remove=None):
        self.window = window
        self.album_id, self.artist_id = album_id, artist_id
        self.extras = list(extras)
        self.swipe = swipe or ("list-add-symbolic", "Add to Queue",
                               lambda song, index: self.add_to_queue([song]))
        self.show_queue = show_queue
        self.remove = remove
        # Set by widgets.song_list: its songs, and rows(songs, on_activate)
        # makes such a list for selecting. A list without them (the queue)
        # has no Select Songs.
        self.songs, self.rows = (), None

    @property
    def selects(self):
        return self.rows is not None and len(self.songs) > 1

    def select(self, index=None):
        """Open the selection of several songs, with one selected."""
        from nauta.selection import SelectionPage
        self.window.nav.push(SelectionPage(self, index))

    # --- what the actions do --------------------------------------------

    def play_next(self, songs):
        self.window.player.play_next(songs)
        self.window.toast("Plays next" if len(songs) == 1 else
                          f"{len(songs)} songs play next")

    def add_to_queue(self, songs):
        self.window.player.add(songs)
        self.window.toast("Added to the queue" if len(songs) == 1 else
                          f"Added {len(songs)} songs to the queue")

    def _like_saved(self, error):
        if error is not None:
            self.window.toast(f"Can't save this: {error}")

    def like_songs(self, songs, liked):
        """Like or unlike those of several songs that are not yet."""
        done, likes = self._like_saved, self.window.favourites
        # A playlist may have a song twice.
        songs = list({s["id"]: s for s in songs if likes.liked(s) != liked}.values())
        likes.set_all_liked(favourites.SONG, songs, liked, done)
        if liked:
            self.window.toast("Added to Liked Songs" if len(songs) == 1 else
                              f"Added {text.songs(len(songs))} to Liked Songs")
            return
        self.window.toast(
            "Removed from Likes" if len(songs) == 1 else
            f"Removed {len(songs)} from Likes",
            undo=lambda: likes.set_all_liked(favourites.SONG, songs, True, done))

    def toggle_like(self, kind, item):
        done = self._like_saved
        liked = self.window.favourites.toggle(kind, item, done)
        if liked:
            self.window.toast("Added to Liked Songs" if kind == favourites.SONG
                              else "Liked")
            return
        # Short enough to fit beside Undo at 360 px.
        self.window.toast(
            "Removed from Likes",
            undo=lambda: self.window.favourites.set_liked(kind, item, True, done))

    # --- menus ---------------------------------------------------------

    def song_menu(self, song, index):
        """(Gio.Menu, action group) for one song."""
        window = self.window
        actions, menu = {}, Gio.Menu()
        if self.show_queue:
            queue = Gio.Menu()
            queue.append("Play Next", "item.play-next")
            queue.append("Add to Queue", "item.add-to-queue")
            actions["play-next"] = lambda: self.play_next([song])
            actions["add-to-queue"] = lambda: self.add_to_queue([song])
            menu.append_section(None, queue)
        mine = Gio.Menu()
        # A file only on this phone is not on the server: its like and
        # playlist entries wait on the phone (docs/local-music.md#hand-over);
        # no radio. A menu item has no tooltip to say why, so it is left out.
        local = is_local(song["id"])
        # Its album and artist are pages of the phone. (Next to a server's
        # library they are still left out.) Without a server only the
        # phone's songs can be liked and put into playlists: another is of
        # an earlier account's queue.
        serverless = window.connection.serverless
        pages = not local or serverless
        if local or not serverless:
            liked = window.favourites.liked(song)
            mine.append("Remove from Liked Songs" if liked else "Add to Liked Songs",
                        "item.like")
            actions["like"] = lambda: self.toggle_like(favourites.SONG, song)
            mine.append("Add to Playlist…", "item.add-to-playlist")
            actions["add-to-playlist"] = lambda: playlist_edit.choose_playlist(
                window, [song])
        add_upload(window, [song], mine, actions)
        for n, (label, callback) in enumerate(self.extras):
            mine.append(label, f"item.extra-{n}")
            actions[f"extra-{n}"] = lambda cb=callback: cb(index)
        menu.append_section(None, mine)
        go = Gio.Menu()
        needs_server = ["upload"]
        if not local:
            go.append("Song Radio", "item.radio")
            actions["radio"] = lambda: start_radio(window, song["id"], song)
            needs_server.append("radio")
        if song.get("albumId") and song["albumId"] != self.album_id and pages:
            go.append("Go to Album", "item.album")
            actions["album"] = lambda: window.show_album(
                {"id": song["albumId"], "name": song.get("album")})
        if song.get("artistId") and song["artistId"] != self.artist_id and pages:
            go.append("Go to Artist", "item.artist")
            actions["artist"] = lambda: window.show_artist(
                {"id": song["artistId"], "name": song.get("artist")})
        menu.append_section(None, go)
        _add_select(self, menu, actions, index)
        return menu, action_group(actions, window, needs_server)

    def open(self, anchor, song, index):
        return popup(anchor, *self.song_menu(song, index))

    def swiped(self, song, index):
        self.swipe[2](song, index)


def _add_select(helper, menu, actions, index=None):
    """Select Songs, for a list with more than one."""
    if helper is not None and helper.selects:
        section = Gio.Menu()
        section.append("Select Songs", "item.select")
        actions["select"] = lambda: helper.select(index)
        menu.append_section(None, section)


def add_upload(window, songs, menu, actions):
    """Upload to Server for those of `songs` only on this phone
    (docs/uploads.md)."""
    item = upload_ui.menu_item(window, songs)
    if item is not None:
        label, actions["upload"] = item
        menu.append(label, "item.upload")


def collection_menu(window, songs, kind=None, item=None, extras=(), select=None):
    """(Gio.Menu, group) for all songs of an album or a playlist: queue,
    add to a playlist, radio; liking the album (kind ALBUM); extras are
    (label, callback) (Rename, Delete…); `select` are the SongActions of
    the list for Select Songs."""
    helper = SongActions(window)
    actions, menu = {}, Gio.Menu()
    queue = Gio.Menu()
    queue.append("Play Next", "item.play-next")
    queue.append("Add to Queue", "item.add-to-queue")
    actions["play-next"] = lambda: helper.play_next(songs)
    actions["add-to-queue"] = lambda: helper.add_to_queue(songs)
    menu.append_section(None, queue)
    mine = Gio.Menu()
    # Songs only on this phone go into playlists as local entries; they
    # start no radio (docs/local-music.md).
    local = any(is_local(s["id"]) for s in songs) or (
        item is not None and is_local(item.get("id")))
    if songs:
        mine.append("Add to Playlist…", "item.add-to-playlist")
        actions["add-to-playlist"] = lambda: playlist_edit.choose_playlist(window, songs)
    add_upload(window, songs, mine, actions)
    if item is not None and kind == favourites.ALBUM and not local:
        mine.append("Album Radio", "item.radio")
        actions["radio"] = lambda: start_radio(window, item["id"])
    for n, (label, callback) in enumerate(extras):
        mine.append(label, f"item.extra-{n}")
        actions[f"extra-{n}"] = callback
    menu.append_section(None, mine)
    if item is not None and kind == favourites.ALBUM and item.get("artistId") \
            and (not local or window.connection.serverless):
        go = Gio.Menu()
        go.append("Go to Artist", "item.artist")
        actions["artist"] = lambda: window.show_artist(
            {"id": item["artistId"], "name": item.get("artist")})
        menu.append_section(None, go)
    _add_select(select, menu, actions)
    return menu, action_group(actions, window, ("radio", "upload"))


def menu_button(build, tooltip="More"):
    """A "⋮" button whose menu build() makes when it is clicked."""
    button = Gtk.Button(icon_name="view-more-symbolic", tooltip_text=tooltip,
                        valign=Gtk.Align.CENTER)
    button.set_size_request(44, 44)
    button.add_css_class("flat")
    button.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    button.connect("clicked", lambda b: popup(b, *build()))
    return button


def like_button(window, kind, item):
    """A heart toggle for a song, album or artist, kept current."""
    button = Gtk.Button(valign=Gtk.Align.CENTER)
    button.set_size_request(44, 44)
    button.add_css_class("flat")
    button.add_css_class("circular")
    helper = SongActions(window)

    def update(button):
        liked = window.favourites.liked(item)
        label = "Remove from Likes" if liked else "Like"
        button.set_icon_name("starred-symbolic" if liked else "non-starred-symbolic")
        button.set_tooltip_text(label)
        button.update_property([Gtk.AccessibleProperty.LABEL], [label])
        if liked:
            button.add_css_class("accent")
        else:
            button.remove_css_class("accent")
    # Weakly: the likes outlive the page.
    for signal in ("changed", "loaded"):
        follow(window.favourites, button, update, signal)
    button.connect("clicked", lambda b: helper.toggle_like(kind, item))
    update(button)
    if is_local(item.get("id")) and kind != favourites.SONG:
        # An album or artist only on this phone: the server has nothing
        # to like; a song's like waits on the phone.
        button.set_sensitive(False)
        button.set_tooltip_text("Only on this phone, can't be liked yet")
        button.update_property([Gtk.AccessibleProperty.LABEL], ["Like"])
    button.set_visible(not window.connection.serverless)
    return button
