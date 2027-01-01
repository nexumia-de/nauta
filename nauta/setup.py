"""Connect and sign in: the server address, the client certificate and
the proxy login (docs/connection.md). The connection form
(phosh_toolkit.connection_form) is also the "Connection" page of the
preferences. Its home network group is optional: on a first start it is
left out and offered after the sign-in (#71)."""
from gi.repository import Adw, Gio, GLib, Gtk
from phosh_toolkit.connection_form import ConnectionForm, describe_error
from phosh_toolkit.form_message import FormMessage
from phosh_toolkit.http import AUTH
from phosh_toolkit.route import AddressError
from phosh_toolkit.widgets import weakly

from nauta import NAME, USER_AGENT, connection, settings


def connection_form(window, account):
    return ConnectionForm(
        window, account, settings.certificates(), connection.probe_with,
        USER_AGENT,
        server_description="The address you use to reach Navidrome from anywhere",
        home_description="On these Wi-Fi networks Jukebox talks to the server "
                         "directly. The local address is used only on the "
                         "networks listed here.",
        proxy_basic=True)


def save_error(error):
    """Why RouteLogin.save_form() could not keep the form, for the person."""
    if isinstance(error, AddressError):
        return str(error)
    reason = getattr(error, "strerror", None) or str(error)
    return f"Can't save the connection: {reason}" if reason \
        else "Can't save the connection"


def show_save_error(page, form, error):
    """Under the form on `page` (a page or dialog with a `window`), or as
    the window's toast when it was closed meanwhile."""
    if page.get_parent() is None:
        page.window.toast(save_error(error))
    elif isinstance(error, AddressError):
        # addresses() checks the remote row first and marks the wrong one.
        form.address_message(str(error), not form.remote.has_css_class("error"))
    else:       # the certificate's file could not be written
        form.server_message.show(save_error(error), form.cert_row)


def _bottom_bar(label, other=None):
    """The page's action in a bottom bar, in thumb reach and above the
    on-screen keyboard (rule 10), with `other` (a button) below it.
    Returns (bar, button)."""
    button = Gtk.Button(label=label, hexpand=True)
    button.add_css_class("suggested-action")
    button.add_css_class("nauta-bottom-button")
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=6,
                  margin_bottom=6, margin_start=12, margin_end=12)
    box.append(button)
    if other is not None:
        other.add_css_class("nauta-bottom-button")
        box.append(other)
    return Adw.Clamp(maximum_size=400, child=box), button


def _menu_button():
    """Help for someone who can't get past setup; Preferences need an
    account, so they are not offered here."""
    menu = Gio.Menu()
    menu.append("Report a Problem…", "app.report-problem")
    menu.append("What's New", "app.whats-new")
    menu.append(f"About {NAME}", "app.about")
    button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                            tooltip_text="Main Menu", primary=True)
    button.update_property([Gtk.AccessibleProperty.LABEL], ["Main Menu"])
    return button


def _offer_home_network(window):
    """After the first sign-in: the local address is optional, so it is
    offered here instead of on the setup page."""
    toast = Adw.Toast(title="Add a local address?",
                      button_label="Set Up", timeout=10)

    def set_up(_toast):
        from nauta.preferences import PreferencesDialog
        dialog = PreferencesDialog(window)
        dialog.show_connection()
        dialog.present(window)
    toast.connect("button-clicked", set_up)
    window.toasts.add_toast(toast)
    return toast


class SetupPage(Adw.NavigationPage):
    """First page: where the server is. Only what is needed to get in;
    Connect stays visible in the bottom bar, and below it the use without
    a server. Used without one, this page adds the server."""

    def __init__(self, window):
        super().__init__(title="Connect to Navidrome", tag="setup")
        self.window = window
        self.form = connection_form(window, window.connection.account)
        page = Adw.PreferencesPage()
        intro = Adw.PreferencesGroup()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.append(Gtk.Image(icon_name=window.app_icon, pixel_size=96))
        adding = window.connection.serverless
        title = Gtk.Label(label="Connect to a Server" if adding
                          else "Welcome to Jukebox", wrap=True,
                          justify=Gtk.Justification.CENTER)
        title.add_css_class("title-1")
        box.append(title)
        box.append(Gtk.Label(label="The music on your Navidrome server joins "
                                   "the songs on this phone" if adding else
                                   "Listen to the music on your Navidrome "
                                   "server or on this phone", wrap=True,
                             justify=Gtk.Justification.CENTER))
        intro.add(box)
        page.add(intro)
        page.add(self.form.server)
        # After a sign-out the addresses stay; a saved local address is
        # checked as well, so it stays in sight then.
        account = window.connection.account
        self.addresses = [self.form.remote]
        if account.local_url or account.home_networks:
            page.add(self.form.home)
            # A local address alone is enough to connect (at home).
            self.addresses.append(self.form.local)
        self.without = None
        if not adding:
            self.without = Gtk.Button(label="Use Without a Server")
            self.without.add_css_class("flat")
            self.without.connect("clicked", lambda *_: window.use_without_server())
        bar, self.button = _bottom_bar("Connect", self.without)
        self.button.connect("clicked", self._on_connect)
        view = Adw.ToolbarView(content=page)
        header = Adw.HeaderBar(show_title=False)
        header.pack_end(_menu_button())
        view.add_top_bar(header)
        view.add_bottom_bar(bar)
        self.set_child(view)
        self.busy = False
        for row in self.addresses:
            row.connect("entry-activated", weakly(self._on_connect))
            row.connect("changed", weakly(self._update))
        self._update()
        self.connect("map", lambda *_: GLib.idle_add(self._unfocus))

    def _unfocus(self):
        # GTK gives the first field the focus when the window opens: the
        # on-screen keyboard would cover the page before anyone taps it.
        focus = self.window.get_focus()
        if isinstance(focus, Gtk.Editable) and focus.is_ancestor(self):
            self.window.set_focus(None)
        return GLib.SOURCE_REMOVE

    @property
    def waiting(self):
        """For an answer that needs the fields (phosh_toolkit.closing)."""
        return self.busy

    def _update(self, *_):
        self.button.set_sensitive(not self.busy and any(
            row.get_text().strip() for row in self.addresses))

    def _on_connect(self, *_):
        if not self.button.get_sensitive():
            return

        def done(answers, http):
            self.busy = False
            self._update()
            if answers is None:
                return
            self.window.connection.api.http.certificate = http.certificate
            self.window.connection.api.http.cookies = http.cookies
            self.window.connection.api.http.proxy_auth = http.proxy_auth
            self.window.nav.push(SignInPage(self.window, self.form,
                                            self.form.answer(answers),
                                            self.form.reachable_url(answers)))

        if self.form.check(done):
            self.busy = True
            self._update()


class SignInPage(Adw.NavigationPage):
    def __init__(self, window, form, info, url):
        super().__init__(title="Sign In", tag="sign-in")
        self.window, self.form, self.info, self.url = window, form, info, url
        page = Adw.PreferencesPage()
        server = " ".join(p for p in (info.get("type", "").capitalize(),
                                      info.get("serverVersion", "")) if p)
        group = Adw.PreferencesGroup(
            title="Your Account",
            description=GLib.markup_escape_text(server or "Subsonic server"))
        self.user = Adw.EntryRow(title="User Name",
                                 text=window.connection.account.user_name)
        self.password = Adw.PasswordEntryRow(title="Password")
        # An API key instead of the password (OpenSubsonic
        # apiKeyAuthentication, docs/connection.md).
        self.use_key = Adw.SwitchRow(
            title="Sign In With an API Key",
            subtitle=GLib.markup_escape_text(
                "Create one in Navidrome under Players & API keys"),
            active=window.connection.account.auth == connection.API_KEY)
        self.use_key.connect("notify::active", self._on_use_key)
        group.add(self.user)
        group.add(self.password)
        group.add(self.use_key)
        page.add(group)
        # The reason a sign-in failed, wrapped under the group (a toast is
        # cut off at 360 px and goes away while the person retypes).
        self.message = FormMessage(group)
        for row in (self.user, self.password):
            row.connect("changed", lambda *_: self.message.clear())
        self._on_use_key()
        bar, self.button = _bottom_bar("Sign In")
        self.button.connect("clicked", self._on_sign_in)
        self.password.connect("entry-activated", self._on_sign_in)
        self.user.connect("entry-activated", lambda *_: self.password.grab_focus())
        view = Adw.ToolbarView(content=page)
        view.add_top_bar(Adw.HeaderBar())
        view.add_bottom_bar(bar)
        self.set_child(view)
        self.connect("shown", lambda *_: self.user.grab_focus())

    @property
    def waiting(self):
        """For the answer that saves the account (phosh_toolkit.closing)."""
        return not self.button.get_sensitive()

    @property
    def auth(self):
        return connection.API_KEY if self.use_key.get_active() else connection.PASSWORD

    def _on_use_key(self, *_):
        self.password.set_title("API Key" if self.use_key.get_active() else "Password")
        self.password.remove_css_class("error")
        self.message.clear()

    def _on_sign_in(self, *_):
        user = self.user.get_text().strip()
        if not user:
            self.message.show("Enter your user name", self.user)
            self.user.grab_focus()
            return
        conn = self.window.connection
        auth = self.auth
        self.button.set_sensitive(False)

        def done(info, error):
            self.button.set_sensitive(True)
            if isinstance(error, (OSError, AddressError)):  # from keep()
                self.message.show(save_error(error))
                return
            if error is not None:
                if auth == connection.API_KEY and getattr(error, "kind", None) == AUTH:
                    text = "Wrong API key"
                else:
                    text = describe_error(error)
                self.message.show(text, self.password)
                # The field to fix, its text selected to retype it.
                self.password.grab_focus()
                self.password.select_region(0, -1)
                return
            conn.resolve()
            self.window.show_library()
            if not conn.account.local_url:
                _offer_home_network(self.window)

        def keep(kept):
            """The address, certificate and proxy login, once the server
            has accepted the user."""
            conn.save_form(self.form, kept)

        secret = self.password.get_text()
        if auth == connection.API_KEY:
            secret = secret.strip()     # pasted keys often bring a newline
        connection.sign_in(conn, self.url, user, secret, done, auth, keep)
