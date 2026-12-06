"""The automatic playlist Smart Downloads (docs/smart-downloads.md): the
songs the app keeps on the phone from what the user plays. Shown, played
and queued like a playlist, never edited."""
from gi.repository import Adw, Gtk

from nauta import actions, text, widgets
from nauta.offline_button import follow
from nauta.pages import LoadingPage, header, label, page
from nauta.smart import NAME

ICON = "document-open-recent-symbolic"


def subtitle(count):
    return f"Automatic · {text.songs(count)}"


class SmartPage(LoadingPage):
    def __init__(self, window):
        self._shown = None
        super().__init__(window, NAME, "smart")
        if window.offline is not None:
            follow(window.offline, self, SmartPage._on_changed)

    def fetch(self):
        offline = self.window.offline
        self.loaded(offline.smart.songs() if offline is not None else [], None)

    def build(self, songs):
        window = self.window
        self.songs = songs
        self._shown = [s["id"] for s in songs]
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        total = sum(s.get("duration") or 0 for s in songs)
        top = header(window, None, NAME, None,
                     f"{subtitle(len(songs))} · {text.total(total)}", songs, icon=ICON)
        top.append(label("Chosen by the app from what you play recently and "
                         "often, and kept up to date. Change it in "
                         "Preferences → Offline.",
                         ("caption", "dimmed", "dim-label")))
        body.append(top)
        if songs:
            self.list = widgets.song_list(
                songs, lambda i: window.player.play(songs, i), covers=window.covers,
                actions=actions.SongActions(window))
            body.append(self.list)
        else:
            body.append(Adw.StatusPage(
                icon_name=ICON, title="Nothing Kept Yet",
                description="Songs you play, songs played most on the server "
                            "and liked songs come here when a network for "
                            "downloads is there"))
        return page(body)

    def _on_changed(self):
        offline = self.window.offline
        now = [s["id"] for s in offline.smart.songs()] if offline else []
        if now != self._shown:
            self.reload()
