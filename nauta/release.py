"""A release that is not an album of the library (a single, an EP, an
album the library lacks): its songs from MusicBrainz, the ones the
library has playable from wherever they are, the others greyed out, and
Add to Library, which finds the release on YouTube Music and sends it to
the user's MeTube (docs/discography.md, docs/downloads.md)."""
from gi.repository import Adw, Gtk, Pango
from phosh_toolkit import tasks
from phosh_toolkit.closing import closed
from phosh_toolkit.connection_form import describe_error

from nauta import actions, text, widgets
from nauta.discography import songs_of, title_key
from nauta.discography_view import PREFIX
from nauta.metube import YOUTUBE_MUSIC
from nauta.musicbrainz import norm
from nauta.pages import header, label, page
from nauta.ytmusic import ALBUMS


def youtube_music_match(results, artist, release):
    """The YouTube Music album, EP or single of this release: the same
    title (editions and featurings aside) with the artist in the line
    under it ("Single • Artist • 2013"). Of several, the first with the
    release's year at the end of that line, if it is of exactly this
    artist and of the first one's kind; without one the first, as YouTube
    Music often gives a reissue's year. None when no result fits."""
    want, who = title_key(release["title"]), norm(artist)
    fitting = [result for result in results or []
               if title_key(result.get("title")) == want
               and who in norm(result.get("subtitle"))]
    if not fitting:
        return None
    year = str(release.get("year") or "")
    lines = [[norm(part) for part in (result.get("subtitle") or "").split("•")]
             for result in fitting]
    for result, line in zip(fitting, lines):
        # The year must prefer neither a namesake ("Someone Else" fits
        # "Someone" too) nor an album's title track single. The kinds are
        # in the system's language, so they are compared with each other.
        if year and line[-1] == year and who in line[1:-1] and line[0] == lines[0][0]:
            return result
    return fitting[0]


def download(window, button, artist, release):
    """Find the release on YouTube Music and send it to MeTube as one
    album; without a download server, set it up first; not found, search
    for it on the Find New Music page."""
    from nauta import find
    title = release["title"]
    query = f"{artist} {title}"
    downloads = window.downloads
    if not downloads.configured:
        window.show_find_music(query)
        return
    button.set_sensitive(False)

    def failed(message):
        button.set_sensitive(True)
        window.toast(message)

    def found(results, error):
        if error is not None:
            failed(f"Can't search YouTube Music: {describe_error(error)}")
            return
        match = youtube_music_match(results, artist, release)
        if match is None:
            failed(f"“{title}” isn't on YouTube Music under this name")
            window.show_find_music(query)
            return
        downloads.browse(match["url"], listed)

    def listed(answer, error):
        if error is not None:
            failed(f"Can't add “{title}”: {describe_error(error)}")
            return
        url, _name, songs = answer
        if not songs:
            failed(f"“{title}” has no songs on YouTube Music")
            return
        find.download(window, button, url, title, songs, label="Adding to Library")
    # Through Downloads: nothing is sent in Offline Mode.
    downloads.search(query, YOUTUBE_MUSIC, ALBUMS, found)


def missing_row(track, number):
    """A song of the release the library doesn't have: greyed out."""
    row = Gtk.ListBoxRow(activatable=False, selectable=False)
    box = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8, margin_start=12,
                  margin_end=12)
    box.add_css_class("dimmed")
    number_label = Gtk.Label(label=str(number), width_chars=2, xalign=1)
    number_label.add_css_class("numeric")
    box.append(number_label)
    labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True,
                     valign=Gtk.Align.CENTER)
    title = Gtk.Label(label=track["title"], xalign=0,
                      ellipsize=Pango.EllipsizeMode.END, max_width_chars=1)
    note = Gtk.Label(label="Not in your library", xalign=0,
                     ellipsize=Pango.EllipsizeMode.END, max_width_chars=1)
    note.add_css_class("caption")
    labels.append(title)
    labels.append(note)
    box.append(labels)
    if track.get("duration"):
        length = Gtk.Label(label=text.duration(track["duration"]))
        length.add_css_class("numeric")
        box.append(length)
    row.set_child(box)
    row.update_property([Gtk.AccessibleProperty.LABEL],
                        [f"{track['title']}, not in your library"])
    return row


def details(release, tracks, have):
    parts = [release["type"], str(release["year"]) if release["year"] else "",
             text.songs(len(tracks))]
    if tracks and have == len(tracks):
        parts.append("All in your library")
    elif have:
        parts.append(f"{have} in your library")
    return " • ".join(p for p in parts if p)


class ReleasePage(Adw.NavigationPage):
    def __init__(self, window, artist, release, library):
        super().__init__(title=release["title"])
        self.window, self.artist = window, artist
        self.release, self.library = release, library
        self.download_button = None
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.load()

    def load(self):
        for child in list(self.stack):
            self.stack.remove(child)
        self.stack.add_named(widgets.loading_page(), "loading")
        self.stack.set_visible_child_name("loading")
        tasks.run(self.window.musicbrainz.tracks, self._on_tracks, self.release["id"])

    def _on_tracks(self, tracks, error):
        if closed(self):
            return
        if error is not None:
            self.stack.add_named(widgets.error_page(
                "Can't Load This", describe_error(error), self.load), "error")
            self.stack.set_visible_child_name("error")
            return
        self.stack.add_named(self.build(tracks), "content")
        self.stack.set_visible_child_name("content")

    def build(self, tracks):
        window = self.window
        pairs = songs_of(tracks, self.library)
        songs = [song for _, song in pairs if song is not None]
        name = self.artist.get("name") or ""
        artist = widgets.artist_link(name, lambda: window.show_artist(self.artist))
        start = None
        if len(songs) < len(tracks):
            self.download_button = Gtk.Button(child=Adw.ButtonContent(
                icon_name="list-add-symbolic", label="Add to Library"))
            self.download_button.add_css_class("pill")
            self.download_button.connect("clicked", lambda b: download(
                window, b, name, self.release))
            start = self.download_button
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        body.append(header(window, PREFIX + self.release["id"], self.release["title"],
                           artist, details(self.release, tracks, len(songs)), songs,
                           start=start, covers=window.release_covers))
        if not tracks:
            body.append(label("MusicBrainz lists no songs for this release",
                              ("dimmed",)))
            return page(body)
        box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        box.add_css_class("boxed-list")
        song_actions = actions.SongActions(window)
        played = 0
        for number, (track, song) in enumerate(pairs, 1):
            if song is None:
                box.append(missing_row(track, number))
                continue
            row = widgets.song_row(song, str(number), with_album=False,
                                   actions=song_actions, index=played, artist=name)
            row.play_index = played
            played += 1
            box.append(row)
        box.connect("row-activated", lambda b, row: window.player.play(
            songs, row.play_index) if hasattr(row, "play_index") else None)
        self.list = box
        body.append(box)
        return page(body)
