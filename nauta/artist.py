"""The artist page: popular songs, artist radio, the discography (albums,
singles and EPs, marked when in the library) and similar artists
(docs/library.md, docs/discography.md)."""
from gi.repository import Adw, Gtk

from nauta import actions, favourites, text, widgets
from nauta.discography_view import DiscographySection
from nauta.local_library import is_local
from nauta.local_merge import has_merged
from nauta.pages import LoadingPage, label, page

# Popular songs shown.
TOP = 5
NOT_OFFLINE = "Not available offline"


def unavailable(title):
    """A row that says a part of the page needs the server."""
    box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, sensitive=False,
                      tooltip_text=NOT_OFFLINE)
    box.add_css_class("boxed-list")
    box.append(Adw.ActionRow(title=title, subtitle=NOT_OFFLINE))
    return box


class ArtistPage(LoadingPage):
    def __init__(self, window, artist):
        self.artist = artist
        super().__init__(window, artist.get("name") or "Artist")

    def fetch(self):
        self.window.read("artist", self.latest(self._on_artist), self.artist["id"])

    def _on_artist(self, artist, error):
        """Then the popular songs and similar artists; a server without
        an agent answers those with errors or nothing, which only hides
        the sections."""
        if error is not None:
            self.loaded(None, error)
            return
        if self.window.reader.phone() or is_local(artist["id"]):
            # Popular songs, radio and similar artists need the server.
            self.loaded((artist, None, None), None)
            return
        conn = self.window.connection
        extra = {}

        def got(key, result, error):
            extra[key] = result if error is None else []
            if len(extra) == 2:
                self.loaded((artist, extra["top"], extra["info"]), None)
        got = self.latest(got)
        conn.call(conn.api.top_songs, lambda r, e: got("top", r, e),
                  artist.get("name") or "", TOP)
        conn.call(conn.api.artist_info, lambda r, e: got("info", r, e),
                  artist["id"])

    def merged(self, overlay):
        if is_local(self.artist["id"]) or has_merged(self.artist.get("album")):
            return None
        artist = overlay.artist(self.artist)
        return None if artist is self.artist else \
            (artist, self.top, {"similarArtist": self.similar})

    def build(self, result):
        artist, top, info = result
        offline = top is None
        # Without a server its parts are left out, not shown as missing.
        serverless = self.window.connection.serverless
        self.artist = artist
        self.set_title(artist.get("name") or "Artist")
        window = self.window
        albums = sorted(artist.get("album") or [],
                        key=lambda a: a.get("year") or 0, reverse=True)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        body.append(label(artist.get("name") or "", ("title-1",)))
        body.append(label(text.albums(len(albums)), ("dimmed",)))
        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        self.like = actions.like_button(window, favourites.ARTIST, artist)
        buttons.append(self.like)
        self.radio = Gtk.Button(child=Adw.ButtonContent(
            icon_name="media-playlist-shuffle-symbolic", label="Artist Radio"))
        self.radio.add_css_class("pill")
        self.radio.add_css_class("suggested-action")
        self.radio.connect("clicked", lambda b: actions.start_radio(
            window, artist["id"]))
        buttons.append(self.radio)
        if is_local(artist["id"]):
            self.radio.set_sensitive(False)
            self.radio.set_tooltip_text("Only on this phone, no radio yet")
        elif offline:
            self.radio.set_sensitive(False)
            self.radio.set_tooltip_text(NOT_OFFLINE)
        if not serverless:
            body.append(buttons)
        self.top = top
        if offline and not serverless:
            body.append(widgets.section("Popular", unavailable("Popular Songs")))
        elif top:
            self.top_actions = actions.SongActions(window, artist_id=artist.get("id"))
            self.top_list = widgets.song_list(
                top, lambda i: window.player.play(top, i), covers=window.covers,
                actions=self.top_actions, artist=artist.get("name"))
            body.append(widgets.section("Popular", self.top_list))
        # The library albums, replaced by the whole discography once
        # MusicBrainz answers (docs/discography.md).
        self.discography = DiscographySection(window, artist, albums)
        body.append(self.discography)
        similar = (info or {}).get("similarArtist") or []
        self.similar = similar
        self.similar_rows = []
        if offline and not serverless:
            body.append(widgets.section("Fans Also Like",
                                        unavailable("Similar Artists")))
        elif similar:
            box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            box.add_css_class("boxed-list")
            for other in similar:
                row = widgets.nav_row(other.get("name"),
                                      text.albums(other.get("albumCount")),
                                      covers=window.covers,
                                      cover_id=other.get("coverArt"),
                                      icon="avatar-default-symbolic")
                row.connect("activated", lambda r, a=other: window.show_artist(a))
                self.similar_rows.append(row)
                box.append(row)
            body.append(widgets.section("Fans Also Like", box))
        return page(body)
