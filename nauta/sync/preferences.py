"""Preferences → Devices (docs/connect.md#setting-it-up): this device's
name and the sync service's addresses. The service is reached with the
music server's client certificate, proxy login and home networks, so
nothing else is asked."""
from gi.repository import Adw, GLib, Gtk
from phosh_toolkit import route
from phosh_toolkit.connection_form import describe_error
from phosh_toolkit.router import probe_addresses
from phosh_toolkit.widgets import weakly

from nauta.offline_button import follow
from nauta.setup import save_error


class DevicesPage(Adw.PreferencesPage):
    def __init__(self, window, toast):
        super().__init__(title="Devices", icon_name="audio-speakers-symbolic")
        self.window = window
        self.link = window.link
        self.toast = toast
        account = self.link.account

        device = Adw.PreferencesGroup(
            title="This Device",
            description="How your other devices and the people you listen "
                        "with see this one.")
        self.name = Adw.EntryRow(title="Device Name", text=self.link.device_name,
                                 show_apply_button=True)
        self.name.connect("apply", weakly(self._on_name))
        device.add(self.name)
        self.add(device)

        service = Adw.PreferencesGroup(
            title="Sync Service",
            description="Your own Jukebox sync service, next to your music "
                        "server, lets you play on your other devices and "
                        "listen together. Jukebox reaches it with the music "
                        "server's certificate, proxy login and home networks.")
        self.remote = Adw.EntryRow(title="Sync Service Address", text=account.remote_url,
                                   input_purpose=Gtk.InputPurpose.URL)
        self.local = Adw.EntryRow(title="Local Address (Optional)", text=account.local_url,
                                  input_purpose=Gtk.InputPurpose.URL)
        service.add(self.remote)
        service.add(self.local)
        self.status = Adw.ActionRow(title="Status")
        service.add(self.status)
        self.add(service)

        actions = Adw.PreferencesGroup()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      halign=Gtk.Align.CENTER)
        self.save = Gtk.Button(label="Save and Connect")
        self.save.add_css_class("pill")
        self.save.add_css_class("suggested-action")
        self.save.connect("clicked", weakly(self._on_save))
        box.append(self.save)
        self.forget = Gtk.Button(label="Remove Sync Service")
        self.forget.add_css_class("pill")
        self.forget.add_css_class("destructive-action")
        self.forget.connect("clicked", weakly(self._on_forget))
        box.append(self.forget)
        actions.add(box)
        self.add(actions)

        follow(self.link, self, DevicesPage._refresh)
        self._refresh()

    def _refresh(self):
        link = self.link
        if not link.configured:
            text = "Not set up"
        elif link.signed_in:
            text = f"Connected as {link.user}"
        else:
            text = link.problem or "Connecting…"
        self.status.set_subtitle(GLib.markup_escape_text(text))
        self.forget.set_visible(link.configured)

    def _on_name(self, row):
        kept = self.link.rename(row.get_text())
        row.set_text(self.link.device_name)
        if kept:
            self.toast("Saved")

    def _addresses(self):
        out = []
        for row, required in ((self.remote, True), (self.local, False)):
            text = row.get_text().strip()
            row.remove_css_class("error")
            if not text and not required:
                out.append("")
                continue
            try:
                out.append(route.normalize(text))
            except route.AddressError as e:
                row.add_css_class("error")
                self.toast(str(e))
                return None
        return out

    def _on_save(self, *_):
        addresses = self._addresses()
        if addresses is None:
            return
        remote, local = addresses
        link = self.link
        before = link.account.remote_url, link.account.local_url
        link.account.remote_url, link.account.local_url = remote, local
        link.load_login()
        self.save.set_sensitive(False)

        def done(answers, error):
            self.save.set_sensitive(True)
            if error is None:
                try:
                    link.save()
                except OSError as e:    # disk full
                    error = e
            if error is not None:
                link.account.remote_url, link.account.local_url = before
                link.load_login()
                self.toast(save_error(error) if isinstance(error, OSError)
                           else describe_error(error))
                return
            link.reconnect()
            self.toast("Saved")
        probe_addresses(link.probe, remote, local, done)

    def _on_forget(self, *_):
        kept = self.link.forget()
        self.remote.set_text("")
        self.local.set_text("")
        if kept:
            self.toast("Sync service removed")
