"""The bar at the bottom of the window while something plays: cover,
title, artist, where it plays (docs/connect.md), play/pause, next, the
devices button and a thin progress line; tapping it opens Now Playing
(docs/playback.md)."""
from gi.repository import Gtk, Pango

from nauta import widgets

BAR_COVER = 40
TOUCH = 44      # the smallest touch target, in both directions (#151)


def button(icon, tooltip, callback, css=("flat",)):
    button = Gtk.Button(icon_name=icon, tooltip_text=tooltip,
                        valign=Gtk.Align.CENTER)
    button.set_size_request(TOUCH, TOUCH)
    button.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    for name in css:
        button.add_css_class(name)
    button.connect("clicked", lambda *_: callback())
    return button


def set_play_icon(button, playing):
    label = "Pause" if playing else "Play"
    button.set_icon_name("media-playback-pause-symbolic" if playing
                         else "media-playback-start-symbolic")
    button.set_tooltip_text(label)
    button.update_property([Gtk.AccessibleProperty.LABEL], [label])


class PlayerBar(Gtk.Revealer):
    """Cover, title and artist, play/pause and next. Tapping it opens Now
    Playing. Hidden while the queue is empty."""

    def __init__(self, window):
        super().__init__(transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        self.window = window
        player = window.player
        box = Gtk.Box(spacing=12, margin_start=12, margin_end=6, margin_top=4,
                      margin_bottom=4)
        self.cover = widgets.Cover(size=BAR_COVER)
        box.append(self.cover)
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True,
                         valign=Gtk.Align.CENTER)
        self.title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END,
                               max_width_chars=1)
        self.title.add_css_class("heading")
        self.artist = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END,
                                max_width_chars=1)
        self.artist.add_css_class("caption")
        # "Playing on Legion Go", "Listening together · 3".
        self.where = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END,
                               max_width_chars=1, visible=False)
        self.where.add_css_class("caption")
        self.where.add_css_class("accent")
        labels.append(self.title)
        labels.append(self.artist)
        labels.append(self.where)
        box.append(labels)
        self.play = button("media-playback-start-symbolic", "Play", player.toggle)
        # Side by side without gaps, so the title keeps its room at 360 px.
        buttons = Gtk.Box()
        buttons.append(self.play)
        buttons.append(button("media-skip-forward-symbolic", "Next",
                              player.next))
        self.devices = button("audio-speakers-symbolic", "Devices", window.show_devices)
        buttons.append(self.devices)
        box.append(buttons)
        self.progress = Gtk.ProgressBar()
        self.progress.add_css_class("nauta-bar-progress")
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.append(self.progress)
        outer.append(box)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_: window.show_now_playing())
        labels.add_controller(click)
        cover_click = Gtk.GestureClick()
        cover_click.connect("released", lambda *_: window.show_now_playing())
        self.cover.add_controller(cover_click)
        outer.add_css_class("toolbar")
        self.set_child(outer)
        player.connect("song-changed", self._on_song)
        player.connect("state-changed", self._on_state)
        window.link.connect("changed", lambda *_: self._on_link())
        self._on_song(player)
        self._on_link()

    def _on_song(self, player):
        song = player.song
        self.set_reveal_child(song is not None and not self.window.now_playing_shown())
        if song is None:
            return
        self.title.set_label(song.get("title") or "")
        self.artist.set_label(song.get("artist") or "")
        self.cover.show(self.window.covers, song.get("coverArt"), BAR_COVER)
        self._on_state(player)

    def _on_state(self, player):
        set_play_icon(self.play, player.playing)
        duration = player.duration
        self.progress.set_fraction(min(1, player.position / duration) if duration else 0)

    def _on_link(self):
        show_where(self.window, self.where, self.devices)


def show_where(window, label, devices):
    """The line with where the music plays and the Devices button, here
    and on Now Playing."""
    label.set_label(where(window.link))
    label.set_visible(bool(label.get_label()))
    # The sync service of an earlier account may still be set up.
    devices.set_visible(window.link.configured
                        and not window.connection.serverless)


def where(link):
    """Where the music plays, when not only here."""
    group = link.group or {}
    if group.get("kind") == "together":
        online = [m for m in group.get("members") or [] if m.get("online")]
        return f"Listening together · {len(online)}"
    if link.role == "remote":
        return f"Playing on {link.player_name() or 'another device'}"
    return ""
