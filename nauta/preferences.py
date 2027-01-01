"""Preferences: style and streaming quality, the connection (the setup
form) and the account, the MeTube server (New Music, docs/downloads.md)
and the sync service for other devices (docs/connect.md)."""
import copy

from gi.repository import Adw, GLib, Gtk
from phosh_toolkit.closing import closed
from phosh_toolkit.folder_group import FolderGroup
from phosh_toolkit.style import style_row
from phosh_toolkit.widgets import weakly

from nauta import loudness, settings
from nauta.find import download_form, format_row
from nauta.offline_list import DownloadedPage
from nauta.offline_preferences import offline_page
from nauta.setup import connection_form, show_save_error
from nauta.sync.preferences import DevicesPage
from nauta.upload_ui import folder_form, upload_all_group, valid
from nauta.widgets import button_row


class PreferencesDialog(Adw.PreferencesDialog):
    def __init__(self, window):
        super().__init__(title="Preferences")
        self.window = window
        self.save = self.download_save = None   # not without a server
        account = window.connection.account

        general = Adw.PreferencesPage(title="General",
                                      icon_name="preferences-system-symbolic")
        appearance = Adw.PreferencesGroup(title="Appearance")
        self.style_row = style_row(account.style, self._on_style)
        appearance.add(self.style_row)
        general.add(appearance)
        serverless = window.connection.serverless
        quality = Adw.PreferencesGroup(
            title="Streaming Quality",
            description="Above this bitrate the server converts songs. "
                        "Original plays the file as it is.")
        names = Gtk.StringList.new([name for _, name in settings.QUALITIES])
        values = [value for value, _ in settings.QUALITIES]
        self.quality_rows = {}
        for attr, title in (("quality_home", "At Home"), ("quality_away", "Away")):
            row = Adw.ComboRow(title=title, model=names)
            current = getattr(account, attr)
            row.set_selected(values.index(current) if current in values else 0)
            row.connect("notify::selected", self._on_quality, attr, values)
            quality.add(row)
            self.quality_rows[attr] = row
        if not serverless:      # nothing is streamed
            general.add(quality)
        playback = Adw.PreferencesGroup(title="Playback")
        modes = [value for value, _ in loudness.MODES]
        self.loudness_row = Adw.ComboRow(
            title="Volume Normalization",
            subtitle="Uses ReplayGain tags",
            model=Gtk.StringList.new([name for _, name in loudness.MODES]))
        self.loudness_row.set_selected(modes.index(account.replay_gain)
                                       if account.replay_gain in modes else 0)
        self.loudness_row.connect("notify::selected", self._on_loudness, modes)
        playback.add(self.loudness_row)
        self.background_row = Adw.SwitchRow(
            title="Play in Background",
            subtitle="Music goes on when the window is closed. Swipe away "
                     "the notification to quit.",
            active=account.play_in_background)
        self.background_row.connect("notify::active", self._on_background)
        playback.add(self.background_row)
        general.add(playback)
        self.music = self._music_group()
        if self.music is not None:
            general.add(self.music)
        self.uploads = None
        if window.uploads is not None:
            self.uploads = upload_all_group(self, window)
            general.add(self.uploads)
        self.add(general)
        if serverless:
            # The other pages are about the server and its downloads.
            general.add(self._server_group())
            return

        self.connection_page = connection_page = Adw.PreferencesPage(
            title="Connection", icon_name="network-server-symbolic")
        self.form = connection_form(window, account)
        self.upload_form = folder_form(window, account)
        for group in (*self.form.groups, *self.upload_form.groups):
            connection_page.add(group)
        actions = Adw.PreferencesGroup()
        self.save = Gtk.Button(label="Save and Reconnect", halign=Gtk.Align.CENTER)
        self.save.add_css_class("pill")
        self.save.add_css_class("suggested-action")
        self.save.connect("clicked", self._on_save)
        actions.add(self.save)
        connection_page.add(actions)
        account_group = Adw.PreferencesGroup(title="Account")
        server = " ".join(p for p in (account.server_type.capitalize(),
                                      account.server_version) if p)
        user = Adw.ActionRow(
            title=GLib.markup_escape_text(account.user_name or "Not signed in"),
            subtitle=GLib.markup_escape_text(server))
        user.add_prefix(Gtk.Image(icon_name="avatar-default-symbolic"))
        sign_out = Gtk.Button(label="Sign Out", valign=Gtk.Align.CENTER)
        sign_out.add_css_class("destructive-action")
        sign_out.connect("clicked", self._on_sign_out)
        user.add_suffix(sign_out)
        account_group.add(user)
        connection_page.add(account_group)
        self.add(connection_page)
        mode = Adw.PreferencesGroup(
            title="Offline Mode",
            description="Jukebox uses no network at all and plays only the "
                        "music downloaded to this phone, until you turn it "
                        "off. Plays and likes are sent afterwards.")
        self.offline_row = Adw.SwitchRow(
            title="Offline Mode", active=account.offline_mode)
        self.offline_row.connect("notify::active", self._on_offline)
        mode.add(self.offline_row)
        self.offline_page = offline_page(self, window, first=mode)
        self.add(self.offline_page)
        self.downloads_page = self._downloads_page()
        self.add(self.downloads_page)
        self.devices_page = DevicesPage(window, self.toast)
        self.add(self.devices_page)

    @property
    def waiting(self):
        """For an answer that saves a form (phosh_toolkit.closing)."""
        return any(not button.get_sensitive()
                   for button in (self.save, self.download_save)
                   if button is not None)

    def _music_group(self):
        """Music Folders (docs/local-music.md): ~/Music and the folders
        the user added; the songs in them join the library."""
        local = self.window.local
        if local is None:
            return None
        group = FolderGroup(
            local.folders, "Music Folders",
            "Songs in these folders are your library"
            if self.window.connection.serverless else
            "Songs in these folders appear in the library with the "
            "music of your server.")
        changed = weakly(self._on_folders)
        group.connect("changed", lambda g: changed(local))
        return group

    def _server_group(self):
        """Used without a server: the way to add one later."""
        group = Adw.PreferencesGroup(
            title="Server",
            description="The music on a Navidrome server joins the songs on "
                        "this phone")
        self.add_server = button_row("Connect to a Server…",
                                     "network-server-symbolic")
        self.add_server.connect("activated", self._on_add_server)
        group.add(self.add_server)
        return group

    def _on_add_server(self, *_):
        self.close()
        self.window.show_add_server()

    def _on_folders(self, local):
        local.folders_changed()
        self.window.connection.keep()
        if self.window.main is not None:
            self.window.main.phone_scanned()

    def show_connection(self):
        """Open on Connection (the home network, offered after the first
        sign-in)."""
        self.set_visible_page(self.connection_page)

    def show_offline(self, downloaded=False):
        """Open on Offline, or on its list of downloaded music."""
        self.set_visible_page(self.offline_page)
        if downloaded:
            self.push_subpage(DownloadedPage(self, self.window))

    def _on_loudness(self, row, pspec, modes):
        account = self.window.connection.account
        account.replay_gain = modes[row.get_selected()]
        self.window.connection.keep()

    def _on_offline(self, row, pspec):
        self.window.set_offline_mode(row.get_active())

    def _on_background(self, row, pspec):
        self.window.connection.account.play_in_background = row.get_active()
        self.window.connection.keep()

    def _downloads_page(self):
        """MeTube: where it is and what it makes."""
        dl = self.window.downloads
        page = Adw.PreferencesPage(title="New Music",
                                   icon_name="system-search-symbolic")
        options = Adw.PreferencesGroup(
            title="MeTube",
            description="Find New Music searches YouTube Music and adds "
                        "songs to your library with your own MeTube server.")
        options.add(format_row(dl.account, self._on_format))
        page.add(options)
        self.download_form = download_form(self.window, dl.account)
        for group in self.download_form.groups:
            page.add(group)
        actions = Adw.PreferencesGroup()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      halign=Gtk.Align.CENTER)
        self.download_save = Gtk.Button(label="Save and Connect")
        self.download_save.add_css_class("pill")
        self.download_save.add_css_class("suggested-action")
        self.download_save.connect("clicked", self._on_download_save)
        box.append(self.download_save)
        self.download_remove = Gtk.Button(label="Remove MeTube Server")
        self.download_remove.add_css_class("pill")
        self.download_remove.add_css_class("destructive-action")
        self.download_remove.set_visible(dl.configured)
        self.download_remove.connect("clicked", self._on_download_remove)
        box.append(self.download_remove)
        actions.add(box)
        page.add(actions)
        return page

    def toast(self, message):
        self.add_toast(Adw.Toast(title=GLib.markup_escape_text(message)))

    def _on_style(self, style):
        self.window.connection.account.style = style
        self.window.connection.keep()

    def _on_quality(self, row, pspec, attr, values):
        setattr(self.window.connection.account, attr, values[row.get_selected()])
        self.window.connection.keep()

    def _on_format(self, value):
        dl = self.window.downloads
        dl.account.audio_format = value
        dl.keep()

    def _on_download_save(self, *_):
        dl = self.window.downloads

        def done(answers, http):
            if closed(self):    # the proxy's login came through late
                return
            if answers is None:
                busy(False)
                return
            dl.save_form(self.download_form, saved)

        def saved(error):
            if error is None:
                dl.reconnect()
            if closed(self):
                return
            busy(False)
            if error is not None:
                show_save_error(self, self.download_form, error)
                return
            self.download_remove.set_visible(True)
            self.toast("Saved")

        def busy(saving):
            self.download_save.set_sensitive(not saving)
            # Removed now, the server would be back once it is saved.
            self.download_remove.set_sensitive(not saving)

        if self.download_form.check(done):
            busy(True)

    def _on_download_remove(self, *_):
        dialog = Adw.AlertDialog(
            heading="Remove MeTube Server?",
            body="Jukebox forgets MeTube's addresses, certificate and proxy "
                 "login. Songs already added stay in your library.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", self._on_download_remove_response)
        dialog.present(self)

    def _on_download_remove_response(self, dialog, response):
        if response != "remove":
            return
        kept = self.window.downloads.forget()
        # A fresh, empty form.
        self.remove(self.downloads_page)
        self.downloads_page = self._downloads_page()
        self.add(self.downloads_page)
        self.set_visible_page(self.downloads_page)
        if kept:
            self.toast("MeTube server removed")

    def _on_save(self, *_):
        conn = self.window.connection

        if not valid(self.upload_form):
            return

        def done(answers, http):
            if closed(self):    # the proxy's login came through late
                return
            # The upload folder may have been edited meanwhile.
            if answers is None or not valid(self.upload_form):
                self.save.set_sensitive(True)
                return
            # The account changes once the login is kept: the new folder
            # never gets the old login.
            folder = copy.copy(conn.account)
            self.upload_form.apply(folder, lambda e: folder_kept(folder, e))

        def folder_kept(folder, error):
            if error is None:
                try:
                    conn.change_account(
                        upload_url=folder.upload_url,
                        upload_login_named=folder.upload_login_named)
                except OSError as e:
                    error = e
            if error is not None:
                ended(error)        # the uploads go on as before
                return
            conn.save_form(self.form, saved)

        def saved(error):
            if error is None:
                conn.reconnect()
            # The upload folder is kept also when the connection is not.
            if self.window.uploads is not None:
                self.window.uploads.configure()
            ended(error)

        def ended(error):
            if closed(self):
                return
            self.save.set_sensitive(True)
            if error is not None:
                show_save_error(self, self.form, error)
                return
            self.toast("Saved")

        if self.form.check(done):
            self.save.set_sensitive(False)

    def _on_sign_out(self, *_):
        dialog = Adw.AlertDialog(
            heading="Sign Out?",
            body="Jukebox forgets your password and stops playing. The server "
                 "address and certificate stay.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("sign-out", "Sign Out")
        dialog.set_response_appearance("sign-out", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", self._on_sign_out_response)
        dialog.present(self)

    def _on_sign_out_response(self, dialog, response):
        if response != "sign-out":
            return
        self.window.player.clear()
        self.window.connection.sign_out()
        self.close()
        self.window.show_setup()
