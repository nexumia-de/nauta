"""The Devices dialog (docs/connect.md#the-devices-dialog): where music
plays, the other devices of the account to hand it to, the volume there,
and listening together: start a session (its code, also as a QR code),
join one, see who listens, leave or end it."""
from gi.repository import Adw, GLib, Gtk

from nauta.qr_view import QrView
from nauta.sync.follower import PLAYER, REMOTE
from nauta.sync.join_link import link_for, spaced

TOGETHER = "together"
# Microseconds after moving the volume slider in which it stays put.
SETTLE = 1_000_000


def _row(title, subtitle="", icon=None, activatable=False):
    row = Adw.ActionRow(title=GLib.markup_escape_text(title),
                        subtitle=GLib.markup_escape_text(subtitle),
                        activatable=activatable)
    if icon:
        row.add_prefix(Gtk.Image(icon_name=icon))
    return row


def _pill(label, callback, css="suggested-action"):
    button = Gtk.Button(label=label, halign=Gtk.Align.CENTER)
    button.add_css_class("pill")
    button.add_css_class(css)
    button.connect("clicked", lambda *_: callback())
    return button


class DevicesDialog(Adw.Dialog):
    def __init__(self, window):
        super().__init__(title="Devices", content_width=420, content_height=600)
        self.window = window
        self.link = window.link
        self.follower = window.follower
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        self.page = Adw.PreferencesPage()
        toolbar.set_content(self.page)
        self.set_child(toolbar)
        self._groups = []
        self._shown = None      # what the page shows, without the volume
        self._layout = None     # which groups it has
        self._volume = None
        self._volume_handler = 0
        self._moved = 0         # when the slider was moved last
        self._own_volume = False    # the slider for this device is shown
        self._list = None       # the Play On group and its rows
        self._rows = []
        handler = self.link.connect("changed", lambda *_: self._refresh())
        self.connect("closed", lambda *_: self.link.disconnect(handler))
        self._refresh()

    def _add(self, group):
        self.page.add(group)
        self._groups.append(group)

    def _refresh(self):
        """Show what changed only: a new song on another device must not
        take away the code being typed or the slider being dragged."""
        link = self.link
        shown = (link.configured, link.signed_in, link.problem, link.role,
                 link.host, link.device_name,
                 [(d.get("id"), d.get("name"), d.get("group"),
                   (d.get("status") or {}).get("playing"),
                   (d.get("status") or {}).get("title")) for d in link.devices],
                 {k: v for k, v in (link.group or {}).items() if k != "state"},
                 self._own_volume_shown())
        if shown == self._shown:
            self._show_volume()
            return
        self._shown = shown
        kind = (link.group or {}).get("kind")
        layout = (link.configured, link.signed_in, kind,
                  link.role if kind != TOGETHER else None,
                  self._own_volume_shown(), self._player_id())
        if layout == self._layout and link.signed_in and kind != TOGETHER:
            self._fill_devices()
            self._show_volume()
            return
        self._layout = layout
        for group in self._groups:
            self.page.remove(group)
        self._groups = []
        self._volume = self._list = None
        self._rows = []
        if not link.configured:
            group = Adw.PreferencesGroup(
                description="Play on your other devices and listen together "
                            "with your own Jukebox sync service, which runs "
                            "next to your music server.")
            group.add(_pill("Set Up Sync Service…", self._on_set_up))
            self._add(group)
            return
        if not link.signed_in:
            group = Adw.PreferencesGroup()
            group.add(_row("Not connected", link.problem or "Connecting…",
                           "network-offline-symbolic"))
            self._add(group)
            return
        if kind == TOGETHER:
            self._session()
            return
        self._list = Adw.PreferencesGroup(title="Play On")
        self._add(self._list)
        self._fill_devices()
        if link.role == REMOTE or self._own_volume_shown():
            self._volume_group()
        if link.role != REMOTE:
            self._together()

    # --- play on another device -----------------------------------------

    def _player_id(self):
        """The device that plays for the group, or None."""
        return next((m.get("id") for m in (self.link.group or {}).get("members") or []
                     if m.get("role") == PLAYER), None)

    def _fill_devices(self):
        link, group = self.link, self._list
        for row in self._rows:
            group.remove(row)
        self._rows = []

        def add(row):
            group.add(row)
            self._rows.append(row)
        playing_here = link.role != REMOTE
        this = _row(link.device_name, "This device", "phone-symbolic", activatable=True)
        if playing_here:
            this.add_suffix(Gtk.Image(icon_name="object-select-symbolic"))
        this.connect("activated", lambda *_: self._pick(link.device_id))
        add(this)
        player = self._player_id()
        others = link.others()
        for device in others:
            status = device.get("status") or {}
            if device.get("group") == TOGETHER:
                subtitle = "Listening together"
            elif status.get("playing") and status.get("title"):
                subtitle = f"Playing {status['title']}"
            else:
                subtitle = "Online"
            row = _row(device.get("name") or "Device", subtitle, "computer-symbolic",
                       activatable=device.get("group") != TOGETHER)
            if link.role == REMOTE and device.get("id") == player:
                row.add_suffix(Gtk.Image(icon_name="object-select-symbolic"))
            row.connect("activated", lambda r, d=device["id"]: self._pick(d))
            add(row)
        group.set_description(None if others else
                              "Open Jukebox on another device with the same "
                              "account to play there.")

    def _pick(self, device_id):
        link, player = self.link, self.window.player
        if link.group is not None:
            link.transfer(device_id)
        elif device_id == link.device_id:
            return
        elif player.song is not None:
            state = self.follower.own_state()
            if state["queue"]:      # else: only songs of this device
                link.transfer(device_id, state)
        else:
            link.control(device_id)

    def _own_volume_shown(self):
        """A remote turned this device down: once it plays alone again,
        only this slider turns it up."""
        return self.link.role != REMOTE and (
            self._own_volume or self.window.player.volume < 1)

    def _volume_now(self):
        if self.link.role != REMOTE:
            return self.window.player.volume
        player = self._player_id()
        device = next((d for d in self.link.devices if d.get("id") == player), {})
        return (device.get("status") or {}).get("volume", 1.0)

    def _show_volume(self):
        """The volume as the device says it, unless the slider moved just
        now: the answers to a drag come late and would pull it back."""
        if self._volume is not None and \
                GLib.get_monotonic_time() - self._moved > SETTLE:
            self._volume.handler_block(self._volume_handler)
            self._volume.set_value(self._volume_now())
            self._volume.handler_unblock(self._volume_handler)

    def _on_volume(self, scale):
        self._moved = GLib.get_monotonic_time()
        if self.link.role == REMOTE:
            self.link.set_volume(self._player_id(), scale.get_value())
        else:
            self.window.player.set_volume(scale.get_value())

    def _volume_group(self):
        link = self.link
        self._own_volume = link.role != REMOTE
        name = link.player_name() if link.role == REMOTE else link.device_name
        group = Adw.PreferencesGroup(title=GLib.markup_escape_text(
            f"Volume on {name or 'the device'}"))
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 0.05)
        scale.set_value(self._volume_now())
        scale.set_hexpand(True)
        scale.update_property([Gtk.AccessibleProperty.LABEL], ["Volume"])
        self._volume_handler = scale.connect("value-changed", self._on_volume)
        row = Adw.PreferencesRow(activatable=False)
        box = Gtk.Box(spacing=12, margin_start=12, margin_end=12, margin_top=6,
                      margin_bottom=6)
        box.append(Gtk.Image(icon_name="audio-volume-medium-symbolic"))
        box.append(scale)
        row.set_child(box)
        group.add(row)
        self._volume = scale
        self._add(group)

    # --- listening together ------------------------------------------------

    def _together(self):
        group = Adw.PreferencesGroup(
            title="Listen Together",
            description="Everyone hears the same song on their own device "
                        "and can add songs. Others on your music server join "
                        "with a code.")
        start = _row("Start a Session", "Your queue becomes the shared one",
                     "emoji-people-symbolic", activatable=True)
        start.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        start.connect("activated", lambda *_: self.link.start(self.follower.own_state()))
        group.add(start)
        join = Adw.EntryRow(title="Join with Code", show_apply_button=True)
        join.connect("apply", lambda e: self.link.join(e.get_text().strip()))
        group.add(join)
        self._add(group)

    def _session(self):
        link = self.link
        session = link.group or {}
        code = session.get("code") or ""
        top = Adw.PreferencesGroup(
            title="Listening Together",
            description="Others on your music server scan this with their "
                        "phone's camera or type the code. The host lets them "
                        "in.")
        code_label = Gtk.Label(label=spaced(code), selectable=True,
                               margin_top=12, margin_bottom=12)
        code_label.add_css_class("title-1")
        code_label.update_property([Gtk.AccessibleProperty.LABEL],
                                   [f"Join code {' '.join(code)}"])
        top.add(code_label)
        if code:
            top.add(QrView(link_for(code), "QR code to join this session"))
        self._add(top)
        members = Adw.PreferencesGroup(title="Listening")
        host = session.get("host")
        for member in session.get("members") or []:
            parts = [member.get("user") or ""]
            if member.get("id") == host:
                parts.append("Host")
            if member.get("unavailable"):
                parts.append("Can't play this song")
            if not member.get("online"):
                parts.append("Offline")
            name = member.get("name") or "Device"
            if member.get("id") == link.device_id and member.get("user") == link.user:
                name = f"{name} (You)"
            members.add(_row(name, " · ".join(p for p in parts if p),
                             "avatar-default-symbolic"))
        self._add(members)
        actions = Adw.PreferencesGroup()
        if link.host:
            actions.add(_pill("End Session", self._on_end, "destructive-action"))
        else:
            actions.add(_pill("Leave Session", link.leave, "destructive-action"))
        self._add(actions)

    def _on_end(self):
        """Ending can't be undone: the others go back to their queues."""
        dialog = Adw.AlertDialog(
            heading="End Session?",
            body="Everyone goes back to their own music. You keep the "
                 "shared queue.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("end", "End Session")
        dialog.set_response_appearance("end", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", lambda d, r: r == "end" and self.link.leave())
        dialog.present(self)

    def _on_set_up(self):
        self.close()
        self.window.show_sync_settings()
