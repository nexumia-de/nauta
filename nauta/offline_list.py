"""The list of what is on the phone (docs/offline.md), reached from
Preferences → Offline → Downloads: every downloaded collection with the
space removing it frees, and the ones still downloading, waiting or
failing with their progress, pause, retry and reason."""
from gi.repository import Adw, GLib, Gtk, Pango

from nauta import offline as offline_module
from nauta import offline_button, text
from nauta.offline_store import ALBUM, LIKED, PLAYLIST

KINDS = {ALBUM: "Album", PLAYLIST: "Playlist", LIKED: "Liked Songs"}
BY_SIZE, BY_NAME = "size", "name"


def status_text(manager, info):
    """What a collection that is not complete is doing."""
    state = info["state"]
    count = f"{info['done']} of {info['songs']} songs"
    if state == offline_module.FAILING:
        return f"{info['reason'] or 'Some songs can’t be downloaded'} ({count})"
    if state == offline_module.FULL:
        return f"{offline_button.space_text(info['missing'])} ({count})"
    if state == offline_module.PAUSE:
        return f"Paused, {count}"
    if state == offline_module.WAITING:
        return f"{manager.waiting_for}, {count}"
    return f"Downloading, {count}"


def icon_button(icon, label, clicked):
    button = Gtk.Button(icon_name=icon, valign=Gtk.Align.CENTER, tooltip_text=label)
    button.add_css_class("flat")
    button.add_css_class("circular")
    button.set_size_request(44, 44)
    button.update_property([Gtk.AccessibleProperty.LABEL], [label])
    button.connect("clicked", clicked)
    return button


class DownloadedPage(Adw.NavigationPage):
    """`dialog` is the preferences dialog, which shows the toasts."""

    def __init__(self, dialog, window):
        super().__init__(title="Downloaded Music", tag="downloaded")
        self.dialog, self.manager = dialog, window.offline
        self.sort = BY_SIZE
        self._pending = False
        view = Adw.ToolbarView()
        bar = Adw.HeaderBar()
        self.sort_button = Gtk.Button()
        self.sort_button.add_css_class("flat")
        self.sort_button.connect("clicked", self._on_sort)
        bar.pack_end(self.sort_button)
        view.add_top_bar(bar)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.empty = Adw.StatusPage(
            icon_name="folder-download-symbolic", title="Nothing Downloaded",
            description="Use Download to This Phone on an album, a playlist "
                        "or Liked Songs.")
        self.stack = Gtk.Stack()
        scrolled = Gtk.ScrolledWindow(
            child=Adw.Clamp(child=self.body, maximum_size=700, margin_top=12,
                            margin_bottom=24, margin_start=12, margin_end=12),
            hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.stack.add_named(scrolled, "list")
        self.stack.add_named(self.empty, "empty")
        view.set_content(self.stack)
        self.set_child(view)
        offline_button.follow(self.manager, self, lambda page: page.queue_refresh())
        self.refresh()

    def queue_refresh(self):
        """One rebuild for a burst of changes."""
        if not self._pending:
            self._pending = True
            GLib.timeout_add(300, self._refresh_later)

    def _refresh_later(self):
        self._pending = False
        self.refresh()
        return GLib.SOURCE_REMOVE

    def _on_sort(self, *_):
        self.sort = BY_NAME if self.sort == BY_SIZE else BY_SIZE
        self.refresh()

    def refresh(self):
        if self.sort == BY_SIZE:
            self.sort_button.set_icon_name("view-sort-descending-symbolic")
            label = "Sorted by Size. Sort by Name"
        else:
            self.sort_button.set_icon_name("view-sort-ascending-symbolic")
            label = "Sorted by Name. Sort by Size"
        self.sort_button.set_tooltip_text(label)
        self.sort_button.update_property([Gtk.AccessibleProperty.LABEL], [label])
        found = self.manager.collections()
        waiting = [c for c in found if c["state"] != offline_module.FINISHED]
        done = [c for c in found if c["state"] == offline_module.FINISHED]
        if self.sort == BY_SIZE:
            done.sort(key=lambda c: (-c["bytes"], c["name"].lower()))
        else:
            done.sort(key=lambda c: c["name"].lower())
        waiting.sort(key=lambda c: c["name"].lower())
        while (child := self.body.get_first_child()) is not None:
            self.body.remove(child)
        if not found:
            self.stack.set_visible_child_name("empty")
            return
        self.stack.set_visible_child_name("list")
        # Not the sum of the rows: a song two collections hold is in
        # neither row's size.
        total = self.manager.store.total_bytes()
        summary = Gtk.Label(label=f"{text.size(total)} on this phone", xalign=0)
        summary.add_css_class("dimmed")
        self.body.append(summary)
        if waiting:
            self.body.append(self._group("In Progress", waiting))
        if done:
            self.body.append(self._group("Downloaded", done))

    def _group(self, title, items):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        label = Gtk.Label(label=title, xalign=0)
        label.add_css_class("title-4")
        box.append(label)
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        for info in items:
            rows.append(self._row(info))
        box.append(rows)
        return box

    def _row(self, info):
        manager = self.manager
        kind, item_id = info["kind"], info["id"]
        waiting = info["state"] != offline_module.FINISHED
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                      margin_top=6, margin_bottom=6, margin_start=12, margin_end=6)
        line = Gtk.Box(spacing=6)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True,
                        valign=Gtk.Align.CENTER)
        title = Gtk.Label(label=info["name"], xalign=0,
                          ellipsize=Pango.EllipsizeMode.END)
        subtitle = Gtk.Label(
            label=(status_text(manager, info) if waiting else
                   f"{KINDS.get(kind, kind)} · {text.songs(info['songs'])} · "
                   f"{text.size(info['bytes'])}"),
            xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        subtitle.add_css_class("caption")
        subtitle.add_css_class("dimmed")
        texts.append(title)
        texts.append(subtitle)
        line.append(texts)
        if info["state"] in (offline_module.FAILING, offline_module.FULL):
            line.append(icon_button(
                "view-refresh-symbolic", "Retry",
                lambda *_: manager.resume_collection(kind, item_id)))
        elif info["state"] == offline_module.PAUSE:
            line.append(icon_button(
                "media-playback-start-symbolic", "Resume",
                lambda *_: manager.resume_collection(kind, item_id)))
        elif waiting:
            line.append(icon_button(
                "media-playback-pause-symbolic", "Pause",
                lambda *_: manager.pause_collection(kind, item_id)))
        line.append(icon_button("user-trash-symbolic", "Remove from This Phone",
                                lambda *_: self._remove(kind, item_id)))
        box.append(line)
        if waiting:
            bar = Gtk.ProgressBar(fraction=info["done"] / max(1, info["songs"]),
                                  margin_end=6)
            box.append(bar)
        return Gtk.ListBoxRow(child=box, activatable=False, selectable=False)

    def _remove(self, kind, item_id):
        from nauta.offline_preferences import remove_with_undo
        removal = self.manager.remove(kind, item_id)
        if removal is not None:
            remove_with_undo(self.dialog, self.manager, removal)
