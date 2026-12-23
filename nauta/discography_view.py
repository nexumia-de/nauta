"""The artist's discography on the artist page and on its own page:
albums, and singles with EPs, from MusicBrainz, marked when the library
has them (docs/discography.md). Without MusicBrainz (offline, artist
unknown) the section shows the library albums as before."""
import logging

from gi.repository import Adw, Gtk
from phosh_toolkit import tasks
from phosh_toolkit.images import ImageCache
from phosh_toolkit.widgets import weakly

from nauta import settings, widgets
from nauta.discography import Library, kinds
from nauta.musicbrainz import ALBUM, SINGLE

log = logging.getLogger("nauta")

# Cover ids of releases (not the music server's) start with this.
PREFIX = "mb:"
# Releases shown on the artist page; the rest under "Show All".
SHOWN = 6
TABS = ((ALBUM, "Albums"), (SINGLE, "Singles and EPs"))


class ReleaseCovers:
    """Covers for cards and headers: a release's from the Cover Art
    Archive (cover id "mb:<release group>"), any other from the music
    server. Releases without a cover are not asked for again."""

    def __init__(self, musicbrainz, covers):
        self.musicbrainz = musicbrainz
        self.covers = covers
        self._cache = None
        self._missing = set()

    def load(self, cover_id, size, done):
        if not (cover_id or "").startswith(PREFIX):
            self.covers.load(cover_id, size, done)
            return
        group = cover_id[len(PREFIX):]
        # The archive has 250 and 500 px thumbnails; twice the size for HiDPI.
        pixels = 250 if size * 2 <= 250 else 500
        name = f"{group}-{pixels}"
        if name in self._missing:
            done(None)
            return
        if self._cache is None:
            self._cache = ImageCache(settings.cache_dir() / "releases", tasks.run)

        quiet = self.musicbrainz.quiet

        def loaded(texture):
            # Refused in Offline Mode: asked again once it ends.
            if texture is None and not quiet:
                self._missing.add(name)
            done(texture)
        self._cache.load(name, lambda: self.musicbrainz.cover(group, pixels), loaded)


def card(release, library):
    """A release as the album card shows it, with the library album's
    cover when the library has it (the user's own, and no request)."""
    album = library.album(release)
    cover = album.get("coverArt") if album else None
    return {"name": release["title"], "coverArt": cover or PREFIX + release["id"],
            "release": release}


def entries(releases, library, tab):
    """The cards of a tab: its releases, and under Albums also the
    library albums that are none of them."""
    items = [card(r, library) for r in kinds(releases)[tab]]
    if tab == ALBUM:
        items += library.others(releases)
    return items


def subtitle(library, discography=True):
    """The line under a card: year, type and "In Library" for a release;
    the year for a library album, with "In Library" only next to
    releases (alone it says nothing)."""
    def text(entry):
        release = entry.get("release")
        if release is None:
            parts = [str(entry.get("year") or ""),
                     "In Library" if discography else ""]
        else:
            parts = [str(release["year"]) if release["year"] else "", release["type"]]
            if library.has(release):
                parts.append("In Library")
        return " • ".join(p for p in parts if p)
    return text


def open_entry(window, artist, library, entry):
    """A release the library has as an album opens that album; any other
    release its own page; a library album its album page."""
    release = entry.get("release")
    if release is None:
        window.show_album(entry)
        return
    album = library.album(release)
    if album is not None:
        window.show_album(album)
        return
    from nauta.release import ReleasePage
    window.nav.push(ReleasePage(window, artist, release, library))


def cards(window, artist, library, items, discography=True):
    return widgets.album_box(window.release_covers, items,
                             lambda e: open_entry(window, artist, library, e),
                             subtitle=subtitle(library, discography))


class DiscographySection(Gtk.Box):
    """"Discography" on the artist page. Starts with the library albums
    (heading "Albums"), then asks the music server for their songs and
    MusicBrainz for the releases (both at once), and shows those once
    both are there."""

    def __init__(self, window, artist, albums):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.window = window
        self.artist = artist
        self.albums = albums
        self.library = Library(albums)
        self.releases = None
        self.tab = ALBUM
        self.heading = Gtk.Label(label="Albums", xalign=0)
        self.heading.add_css_class("title-4")
        self.append(self.heading)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.append(self.body)
        if albums:
            self.body.append(cards(window, artist, self.library, albums,
                                   discography=False))
        self.set_visible(bool(albums))
        self.tab_buttons = {}
        self._waiting = 2
        self._found = None
        self._load()

    def _load(self):
        conn = self.window.connection
        ids = [a["id"] for a in self.albums]
        conn.call(lambda: [conn.api.album(i) for i in ids], self._on_library)
        tasks.run(self._releases, self._on_releases)

    def _on_library(self, albums, error):
        if error is None:
            self.library = Library(albums)
        else:
            log.info("discography: library songs: %s", error)
        self._done()

    def _releases(self):
        mb = self.window.musicbrainz
        artist_id = mb.artist_id(self.artist.get("name") or "",
                                 self.artist.get("musicBrainzId") or "")
        return mb.releases(artist_id) if artist_id else []

    def _on_releases(self, releases, error):
        if error is not None:
            log.info("discography: %s", error)
        else:
            self._found = releases
        self._done()

    def _done(self):
        """Shows the discography once the library songs and the releases
        are both there."""
        self._waiting -= 1
        if self._waiting or not self._found:
            return
        releases = self._found
        self.library.know(releases)
        self.releases = releases
        self.heading.set_label("Discography")
        self.show_tab(self.tab)
        self.set_visible(True)

    def show_tab(self, tab):
        self.tab = tab
        for child in list(self.body):
            self.body.remove(child)
        toggles, self.tab_buttons = widgets.linked_toggles(
            TABS, tab, weakly(self.show_tab))
        toggles.set_halign(Gtk.Align.START)
        self.body.append(toggles)
        items = entries(self.releases, self.library, tab)
        if not items:
            empty = Gtk.Label(label="Nothing here", xalign=0)
            empty.add_css_class("dimmed")
            self.body.append(empty)
            return
        self.body.append(cards(self.window, self.artist, self.library, items[:SHOWN]))
        if len(items) > SHOWN:
            more = Gtk.Button(label=f"Show All {len(items)}", halign=Gtk.Align.START)
            more.add_css_class("pill")
            more.connect("clicked", weakly(self._show_all))
            self.body.append(more)
            self.more = more

    def _show_all(self, *_):
        self.window.nav.push(DiscographyPage(
            self.window, self.artist, self.library, self.releases, self.tab))


class DiscographyPage(Adw.NavigationPage):
    """Every release of a tab, on a page of its own."""

    def __init__(self, window, artist, library, releases, tab):
        super().__init__(title=artist.get("name") or "Discography")
        self.window, self.artist = window, artist
        self.library, self.releases = library, releases
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        clamp = Adw.Clamp(child=self.box, maximum_size=1000, margin_top=12,
                          margin_bottom=24, margin_start=12, margin_end=12)
        view = Adw.ToolbarView(content=Gtk.ScrolledWindow(
            child=clamp, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.show_tab(tab)

    def show_tab(self, tab):
        self.tab = tab
        for child in list(self.box):
            self.box.remove(child)
        toggles, self.tab_buttons = widgets.linked_toggles(TABS, tab, self.show_tab)
        self.box.append(toggles)
        self.box.append(cards(self.window, self.artist, self.library,
                              entries(self.releases, self.library, tab)))
