"""Cover art, album cards and song rows; spinner, loading and error pages
come from phosh_toolkit."""
from gi.repository import Adw, GLib, GObject, Gtk, Pango
from phosh_toolkit.widgets import (Ratio, error_page, loading_page,  # noqa: F401
                                   spinner)

from nauta import offline_button, text
from nauta.local_merge import MERGED

CARD_WIDTH = 150    # two columns at 360 px


class Entry(GObject.Object):
    """An album, artist, playlist or song (its JSON dict) in a
    Gio.ListStore."""

    def __init__(self, data):
        super().__init__()
        self.data = data


def escape(value):
    return GLib.markup_escape_text(str(value or ""))


class Cover(Gtk.Overlay):
    """Square cover art with a placeholder icon until it loads. With
    `size` it has that fixed size; without, it fills its width."""

    def __init__(self, size=0, natural_width=0, max_height=0,
                 icon="folder-music-symbolic"):
        super().__init__()
        self.size = size
        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.COVER,
                                   can_shrink=True)
        self.placeholder = Gtk.Image(icon_name=icon, css_classes=["dimmed"],
                                     pixel_size=max(16, (size or 96) // 2))
        box = Gtk.Overlay(overflow=Gtk.Overflow.HIDDEN)
        box.add_css_class("nauta-cover")
        if size:
            # Exactly `size`: as an overlay the picture, fetched at twice
            # the size (HiDPI), does not widen a row with room to spare
            # (Next Up beside the player, #73).
            square = Gtk.Box()
            square.set_size_request(size, size)
            box.set_child(square)
            box.add_overlay(self.picture)
            box.set_valign(Gtk.Align.CENTER)
            box.set_halign(Gtk.Align.CENTER)
            self.set_child(box)
        else:
            box.set_child(self.picture)
            self.set_child(Ratio(1, box, natural_width, max_height))
        box.add_overlay(self.placeholder)
        self._key = None

    def show(self, covers, cover_id, size=None, icon=None):
        if icon:
            self.placeholder.set_from_icon_name(icon)
        self.placeholder.set_visible(True)
        self.picture.set_paintable(None)
        self._key = cover_id
        if not cover_id:
            return

        def done(texture, key=cover_id):
            if texture is not None and key == self._key:
                self.picture.set_paintable(texture)
                self.placeholder.set_visible(False)
        covers.load(cover_id, size or self.size or CARD_WIDTH, done)


class AlbumCard(Gtk.Box):
    """Cover with title and artist, for album grids."""

    def __init__(self, covers):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.covers = covers
        self.set_size_request(CARD_WIDTH, -1)
        self.cover = Cover(natural_width=CARD_WIDTH)
        self.append(self.cover)
        self.title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END,
                               max_width_chars=1, hexpand=True)
        self.title.add_css_class("heading")
        self.subtitle = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END,
                                  max_width_chars=1)
        self.subtitle.add_css_class("caption")
        self.subtitle.add_css_class("dimmed")
        self.append(self.title)
        self.append(self.subtitle)

    def set_album(self, album, subtitle=None):
        self.album = album
        self.cover.show(self.covers, album.get("coverArt"), CARD_WIDTH)
        self.title.set_label(album.get("name") or "")
        if subtitle is None:
            subtitle = album.get("artist") or ""
        self.subtitle.set_label(subtitle)
        self.subtitle.set_visible(bool(subtitle))
        self.update_property([Gtk.AccessibleProperty.LABEL],
                             [f"{album.get('name', '')} {subtitle}".strip()])


class AlbumGrid(Gtk.GridView):
    """A recycling grid of album cards for long lists."""

    def __init__(self, covers, store, on_activate):
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", lambda f, li: li.set_child(AlbumCard(covers)))
        factory.connect("bind", lambda f, li: li.get_child().set_album(
            li.get_item().data))
        super().__init__(model=Gtk.NoSelection(model=store), factory=factory,
                         min_columns=2, max_columns=12,
                         single_click_activate=True, margin_start=6,
                         margin_end=6, margin_top=6, margin_bottom=6)
        self.add_css_class("nauta-grid")
        self.connect("activate", lambda grid, pos: on_activate(
            store.get_item(pos).data))


def update_store(store, wanted):
    """Bring a list of entries to `wanted`: the same server items with
    other local ones (MERGED) between them. Only those change, so a long
    list keeps the place it is scrolled to."""
    position = 0
    for old, new in zip(_between([entry.data for entry in store]), _between(wanted)):
        if old != new:
            store.splice(position, len(old), [Entry(data) for data in new])
        position += len(new) + 1


def _between(items):
    """The local items before each server item, and after the last."""
    gaps = [[]]
    for item in items:
        if item.get(MERGED):
            gaps[-1].append(item)
        else:
            gaps.append([])
    return gaps


def album_box(covers, albums, on_activate, subtitle=None):
    """A FlowBox of album cards for short lists (an artist's albums)."""
    flow = Gtk.FlowBox(homogeneous=True, max_children_per_line=12,
                       row_spacing=18, column_spacing=12,
                       selection_mode=Gtk.SelectionMode.NONE,
                       activate_on_single_click=True, valign=Gtk.Align.START)
    flow.set_min_children_per_line(2)
    for album in albums:
        card = AlbumCard(covers)
        card.set_album(album, subtitle(album) if subtitle else None)
        flow.append(card)
    flow.connect("child-activated",
                 lambda f, child: on_activate(child.get_child().album))
    return flow


def song_row(song, prefix, covers=None, with_album=True, actions=None, index=0,
             reorder=None, artist=None, select=None):
    """An activatable row: track number (prefix str) or a small cover
    (covers given), title, artist, duration; the artist only when it is
    not `artist` (text.song_subtitle). With `actions`
    (nauta.actions.SongActions) a "⋮" menu, the same menu on a long
    press or right click, and the swipe (nauta.swipe). With `reorder`
    (nauta.reorder.Reorder) a drag handle at the start. With `select`
    (the window) and no `actions` a check button there, `row.check`
    (nauta.selection)."""
    row = Gtk.ListBoxRow(activatable=True)
    box = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8,
                  margin_start=12 if reorder is None else 0,
                  margin_end=6 if actions is not None else 12)
    if reorder is not None:
        box.append(reorder.handle(row))
    if select is not None:
        # The row takes the tap and says whether it is selected.
        row.check = Gtk.CheckButton(can_target=False, can_focus=False,
                                    valign=Gtk.Align.CENTER,
                                    accessible_role=Gtk.AccessibleRole.PRESENTATION)
        row.check.add_css_class("selection-mode")
        box.append(row.check)
    if covers is not None:
        cover = Cover(size=40)
        cover.show(covers, song.get("coverArt"), 40)
        box.append(cover)
    else:
        number = Gtk.Label(label=prefix, width_chars=2, xalign=1)
        number.add_css_class("dimmed")
        number.add_css_class("numeric")
        box.append(number)
    labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True,
                     valign=Gtk.Align.CENTER)
    title = Gtk.Label(label=song.get("title") or "", xalign=0,
                      ellipsize=Pango.EllipsizeMode.END, max_width_chars=1)
    about = text.song_subtitle(song, with_album, artist)
    subtitle = Gtk.Label(label=about, xalign=0, visible=bool(about),
                         ellipsize=Pango.EllipsizeMode.END, max_width_chars=1)
    subtitle.add_css_class("caption")
    subtitle.add_css_class("dimmed")
    labels.append(title)
    labels.append(subtitle)
    box.append(labels)
    window = select if actions is None else actions.window
    if window is not None:
        # Without a server every song is on the phone: no mark.
        downloaded = None if window.connection.serverless else \
            offline_button.mark(window, song["id"])
        if downloaded is not None:
            box.append(downloaded)
    length = Gtk.Label(label=text.duration(song.get("duration")))
    length.add_css_class("dimmed")
    length.add_css_class("numeric")
    box.append(length)
    row.song = song
    row.title_label = title
    # The index the menu and swipe act on; nauta.reorder keeps it current.
    row.index = index
    if actions is not None:
        offline_button.availability(actions.window, row, song["id"])
    if actions is None:
        row.set_child(box)
    else:
        _add_actions(row, box, song, actions)
    row.update_property([Gtk.AccessibleProperty.LABEL],
                        [", ".join(filter(None, (song.get("title"), about)))])
    return row


def _add_actions(row, box, song, actions):
    from nauta.swipe import SwipeBox
    # Weakly: they are handlers of what is in the row. The widget, not its
    # Python object: PyGObject 3.56 drops that while the row is shown, and
    # menu and swipe would do nothing (#247).
    ref = row.weak_ref()
    more = Gtk.Button(icon_name="view-more-symbolic", tooltip_text="More",
                      valign=Gtk.Align.CENTER)
    more.add_css_class("flat")
    more.update_property([Gtk.AccessibleProperty.LABEL],
                         [f"More for {song.get('title', '')}"])
    more.connect("clicked", lambda b: actions.open(b, song, ref().index))
    box.append(more)
    row.more = more
    press = Gtk.GestureLongPress()
    press.connect("pressed", lambda g, x, y: (
        g.set_state(Gtk.EventSequenceState.CLAIMED), actions.open(more, song, ref().index)))
    click = Gtk.GestureClick(button=3)
    click.connect("pressed", lambda g, n, x, y: actions.open(more, song, ref().index))
    row.add_controller(click)
    icon, label, _ = actions.swipe
    swipe = SwipeBox(box, icon, label, lambda: actions.swiped(song, ref().index))
    # On the swipe's widget, not the row: GTK ends a gesture when another
    # one of the same widget claims the press, but on a parent the long
    # press's timer would go on during the swipe (#192).
    swipe.add_controller(press)
    # GTK does not end a press when its widget leaves the screen (Next Up
    # filled again, the window closed), and a row that something still
    # holds would open its menu there: GTK crashes on a row without a
    # window (#253).
    swipe.connect("unmap", lambda _: press.reset())
    row.set_child(swipe)


def song_list(songs, on_activate, covers=None, numbers=True, with_album=True,
              actions=None, reorder=None, artist=None, select=None):
    """A boxed list of song rows; on_activate(index). `actions`,
    `reorder`, `artist` and `select`: see song_row."""
    box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
    box.add_css_class("boxed-list")
    if reorder is not None:
        reorder.list = box
    if actions is not None:
        actions.songs = songs
        actions.rows = lambda songs, on_activate: song_list(
            songs, on_activate, covers, numbers, with_album, artist=artist,
            select=actions.window)
    for i, song in enumerate(songs):
        prefix = str(song.get("track") or i + 1) if numbers else str(i + 1)
        box.append(song_row(song, prefix, covers, with_album, actions, i, reorder,
                            artist, select))
    box.connect("row-activated", lambda b, row: on_activate(row.get_index()))
    return box


def nav_row(title, subtitle="", icon=None, covers=None, cover_id=None, mark=None):
    """An activatable row that opens a page (artist, playlist); `mark` is
    a small icon before the chevron."""
    row = Adw.ActionRow(title=escape(title), subtitle=escape(subtitle),
                        activatable=True)
    row.set_title_lines(1)
    row.set_subtitle_lines(1)
    if covers is not None:
        cover = Cover(size=40, icon=icon or "folder-music-symbolic")
        cover.show(covers, cover_id, 40)
        row.add_prefix(cover)
    elif icon:
        row.add_prefix(Gtk.Image(icon_name=icon))
    if mark is not None:
        row.add_suffix(mark)
    row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
    return row


def button_row(title, icon):
    """A row that acts (New Playlist…), unlike nav_row without a chevron:
    the "…" says it asks for more (#73)."""
    if hasattr(Adw, "ButtonRow"):       # libadwaita 1.6
        return Adw.ButtonRow(title=title, start_icon_name=icon)
    row = Adw.ActionRow(title=escape(title), activatable=True)
    row.add_prefix(Gtk.Image(icon_name=icon))
    return row


def artist_link(name, on_clicked=None):
    """The artist under an album's title: accent text and a chevron, so a
    touch screen (no hover) shows it opens the artist (#73). Without
    on_clicked (no artist id) plain text that does nothing."""
    content = Gtk.Box(spacing=4)
    label = Gtk.Label(label=name, ellipsize=Pango.EllipsizeMode.END)
    label.add_css_class("heading")
    content.append(label)
    button = Gtk.Button(child=content, halign=Gtk.Align.CENTER)
    button.add_css_class("flat")
    if on_clicked is None:
        button.set_sensitive(False)
        return button
    label.add_css_class("accent")
    content.append(Gtk.Image(icon_name="go-next-symbolic"))
    button.set_tooltip_text(f"Go to {name}")
    button.connect("clicked", lambda b: on_clicked())
    return button


def section(title, child, suffix=None):
    """A titled block; `suffix` (a button) sits at the title's end."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    label = Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END)
    label.add_css_class("title-4")
    if suffix is None:
        box.append(label)
    else:
        label.set_hexpand(True)
        head = Gtk.Box(spacing=6)
        head.append(label)
        head.append(suffix)
        box.append(head)
    box.append(child)
    return box


def linked_toggles(choices, active, toggled):
    """A row of linked toggle buttons, one of them active; returns the box
    and {value: button}."""
    box = Gtk.Box(halign=Gtk.Align.CENTER, homogeneous=True)
    box.add_css_class("linked")
    buttons = {}
    group = None
    for value, name in choices:
        button = Gtk.ToggleButton(label=name, group=group, active=value == active)
        button.connect("toggled", lambda b, v: b.get_active() and toggled(v), value)
        group = group or button
        box.append(button)
        buttons[value] = button
    return box, buttons
