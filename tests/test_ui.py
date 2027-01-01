"""The whole flow through the real widgets against the demo server behind
mutual TLS: setup, sign in, albums, an album, playing, Now Playing,
artists, playlists, search and the preferences. Needs a display (CI runs
pytest under xvfb-run)."""
import os

import pytest

from conftest import P12_PASSWORD, run_until

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402
from phosh_toolkit import connection_form, router  # noqa: E402
from phosh_toolkit.http import Client  # noqa: E402

from conftest import visible  # noqa: E402
from nauta import connection, keyring, settings, setup  # noqa: E402
from nauta.demo import PASSWORD  # noqa: E402

# No sound card in CI (conftest.quiet).
pytestmark = pytest.mark.usefixtures("quiet")


def test_setup_sign_in_browse_and_play(app, mtls_demo, pki, trust, monkeypatch):
    from nauta.main_page import MainPage
    from nauta.nowplaying import NowPlayingPage
    from nauta.artist import ArtistPage
    from nauta.pages import AlbumPage, PlaylistPage
    from nauta.preferences import PreferencesDialog
    from nauta.window import Window

    def trusting_client(user_agent):
        client = Client(user_agent)
        client.tls_database = trust
        return client
    monkeypatch.setattr(connection_form, "Client", trusting_client)
    monkeypatch.setattr(router.network, "current_ssids", lambda: {"Home"})
    monkeypatch.setattr(connection_form.network, "current_ssids", lambda: {"Home"})

    conn = connection.Connection(watch=False)
    conn.api.http.tls_database = trust
    window = Window(app, conn)
    window.present()
    page = visible(window)
    assert isinstance(page, setup.SetupPage)
    assert not window.bar.get_reveal_child()

    # First start: only the server group, Connect waits for an address
    # and a menu offers Report a Problem (#71).
    assert page.form.server.get_parent() is not None
    assert page.form.home.get_parent() is None
    assert not page.button.get_sensitive()
    assert page.button.get_ancestor(Gtk.ScrolledWindow) is None

    # Without the certificate the server refuses, and the row is marked.
    page.form.remote.set_text(mtls_demo.url)
    assert page.button.get_sensitive()
    page.button.emit("clicked")
    run_until(lambda: page.button.get_sensitive())
    assert "client certificate" in page.form.server_message.text
    assert page.form.cert_row.has_css_class("error")

    page.form.choose_data((pki / "client.p12").read_bytes(), "client.p12")
    page.form.password.set_text(P12_PASSWORD)
    page.button.emit("clicked")
    run_until(lambda: isinstance(visible(window), setup.SignInPage))

    sign_in = visible(window)
    sign_in.user.set_text("robin")
    sign_in.password.set_text("wrong")
    sign_in.button.emit("clicked")
    run_until(lambda: sign_in.button.get_sensitive() and sign_in.message.text)
    assert "Wrong" in sign_in.message.text
    assert sign_in.password.has_css_class("error")
    # Focus is on the field to fix, not on the user name.
    focus = window.get_focus()
    assert focus is not None and (focus is sign_in.password
                                  or focus.is_ancestor(sign_in.password))
    # The message goes away when the person edits the field.
    sign_in.password.set_text(PASSWORD)
    assert not sign_in.message.text
    # An empty user name says so, marks its row, and the mark goes with
    # the message when the person types.
    sign_in.user.set_text("")
    sign_in.button.emit("clicked")
    assert sign_in.message.text == "Enter your user name"
    assert sign_in.user.has_css_class("error")
    sign_in.user.set_text("robin")
    assert not sign_in.message.text and not sign_in.user.has_css_class("error")
    sign_in.password.set_text(PASSWORD)
    offered = []
    monkeypatch.setattr(window.toasts, "add_toast", offered.append)
    sign_in.button.emit("clicked")
    run_until(lambda: isinstance(visible(window), MainPage))

    account = settings.Store().load()
    assert account.signed_in and account.certificate
    assert account.local_url == "" and account.home_networks == []
    assert keyring.lookup(keyring.PASSWORD) == PASSWORD
    run_until(lambda: conn.state == "remote")
    # The home network is offered after the sign-in instead (#71).
    assert [t.get_button_label() for t in offered] == ["Set Up"]
    shown = []
    monkeypatch.setattr(PreferencesDialog, "present",
                        lambda dialog, parent: shown.append(dialog))
    offered[0].emit("button-clicked")
    assert shown[0].get_visible_page() is shown[0].connection_page

    main = visible(window)
    albums = main.views["albums"]
    run_until(lambda: albums.get_visible_child_name() == "content")
    assert albums.store.get_n_items() == 10

    window.show_album(albums.store.get_item(0).data)
    album = visible(window)
    assert isinstance(album, AlbumPage)
    run_until(lambda: album.stack.get_visible_child_name() == "content")
    album.list.emit("row-activated", album.list.get_row_at_index(1))
    run_until(lambda: window.player.playing and window.player.position > 0.2, 15)
    assert window.player.index == 1 and window.bar.get_reveal_child()
    assert window.bar.title.get_label() == album.album["song"][1]["title"]

    window.show_now_playing()
    now = visible(window)
    assert isinstance(now, NowPlayingPage) and not window.bar.get_reveal_child()
    assert now.title.get_label() == album.album["song"][1]["title"]
    now.play.emit("clicked")
    run_until(lambda: not window.player.playing, 5)
    # Next Up lists the songs after the current one.
    now.queue.list.emit("row-activated", now.queue.list.get_row_at_index(0))
    run_until(lambda: now.title.get_label() == album.album["song"][2]["title"])
    window.nav.pop()
    assert window.bar.get_reveal_child()

    window.show_artist({"id": album.album["artistId"], "name": album.album["artist"]})
    artist = visible(window)
    assert isinstance(artist, ArtistPage)
    run_until(lambda: artist.stack.get_visible_child_name() == "content")

    window.show_view(2)
    assert visible(window) is main
    playlists = main.views["playlists"]
    run_until(lambda: playlists.get_visible_child_name() == "content")
    window.show_playlist({"id": "pl-commute", "name": "Commute"})
    playlist = visible(window)
    assert isinstance(playlist, PlaylistPage)
    run_until(lambda: playlist.stack.get_visible_child_name() == "content")

    window.show_search()
    assert visible(window) is main
    search = main.views["search"]
    assert main.stack.get_visible_child() is search
    focus = window.get_focus()
    assert focus is not None and focus.is_ancestor(search.entry)
    search.search("harbour")
    run_until(lambda: search.stack.get_visible_child_name() == "results")

    dialog = PreferencesDialog(window)
    dialog.present(window)
    assert dialog.form.remote.get_text() == mtls_demo.url
    manager = Adw.StyleManager.get_default()
    dialog.style_row.set_selected(2)
    assert manager.get_color_scheme() == Adw.ColorScheme.FORCE_DARK
    assert settings.Store().load().style == "dark"
    dialog.style_row.set_selected(0)
    dialog.quality_rows["quality_away"].set_selected(3)
    assert settings.Store().load().quality_away == 128
    assert dialog.background_row.get_active()
    dialog.background_row.set_active(False)
    assert settings.Store().load().play_in_background is False
    dialog.close()
    window.player.clear()
    window.destroy()


def test_setup_menu_and_saved_home_network(app, demo, monkeypatch):
    """Back on the setup page after a sign-out, a saved local address
    stays in sight: it is checked with Connect. The header bar's menu
    reaches Report a Problem and About without an account (#71)."""
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    monkeypatch.setattr(connection_form.network, "current_ssids", lambda: None)
    store = settings.Store()
    account = store.load()
    account.remote_url = demo.url
    account.local_url = "http://127.0.0.1:9"
    account.home_networks = ["Home"]
    store.save(account)
    conn = connection.Connection(store, watch=False)
    window = Window(app, conn)
    window.present()
    page = visible(window)
    assert isinstance(page, setup.SetupPage)
    # No field has the focus: the on-screen keyboard stays closed.
    run_until(lambda: page.get_mapped())
    run_until(lambda: not isinstance(window.get_focus(), Gtk.Editable))
    assert page.form.home.get_parent() is not None
    assert page.button.get_sensitive()
    menu = next(w for w in _descendants(page) if isinstance(w, Gtk.MenuButton))
    model = menu.get_menu_model()
    actions = [model.get_item_attribute_value(i, "action").unpack()
               for i in range(model.get_n_items())]
    assert actions == ["app.report-problem", "app.whats-new", "app.about"]
    assert all(window.get_application().lookup_action(a.split(".")[1])
               for a in actions)
    # A local address alone is enough (an account used only at home).
    page.form.remote.set_text(" ")
    assert page.button.get_sensitive()
    # Enter in an empty address does nothing: Connect is off.
    page.form.local.set_text("")
    assert not page.button.get_sensitive()
    page.form.remote.emit("entry-activated")
    page.form.local.emit("entry-activated")
    assert not page.busy
    window.destroy()


def _descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from _descendants(child)
        child = child.get_next_sibling()


def test_server_rejecting_the_password_shows_setup(app, demo, monkeypatch):
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    store = settings.Store()
    account = store.load()
    account.remote_url = demo.url
    account.user_name = "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, "changed on the server")
    conn = connection.Connection(store, watch=False)
    window = Window(app, conn)
    toasts = []
    monkeypatch.setattr(window, "toast", toasts.append)
    window.present()
    run_until(lambda: isinstance(visible(window), setup.SetupPage))
    assert not conn.signed_in
    assert set(toasts) == {"Password refused. Sign in again."}
    window.destroy()


def test_revoked_api_key_names_the_key(app, demo, monkeypatch):
    """A key revoked on the server signs out; the toast says "API key", the
    user never typed a password (#60)."""
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    store = settings.Store()
    account = store.load()
    account.remote_url = demo.url
    account.user_name = "robin"
    account.auth = connection.API_KEY
    store.save(account)
    keyring.store(keyring.API_KEY, "nds_revoked")
    conn = connection.Connection(store, watch=False)
    window = Window(app, conn)
    toasts = []
    monkeypatch.setattr(window, "toast", toasts.append)
    window.present()
    run_until(lambda: isinstance(visible(window), setup.SetupPage))
    assert not conn.signed_in
    assert set(toasts) == {"API key refused. Sign in again."}
    window.destroy()


def test_proxy_login_opens_the_login_page(app, demo, monkeypatch):
    """The router's "proxy-login" signal (the proxy's session ran out)
    opens the toolkit's login page; its cookies are loaded at start."""
    from phosh_toolkit import proxy_login
    from phosh_toolkit.http import origin

    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    proxy_login.CookieJar(keyring.KEYRING).save({origin(demo.url): "s=1"})
    store = settings.Store()
    account = store.load()
    account.remote_url = demo.url
    account.user_name = "robin"
    account.certificate_hosts = ["auth.example.org"]
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    conn = connection.Connection(store, watch=False)
    run_until(lambda: not conn.starting)
    assert conn.api.http.cookies == {origin(demo.url): "s=1"}
    calls = []
    monkeypatch.setattr(proxy_login, "sign_in", lambda *a, **kw: calls.append((a, kw)))
    window = Window(app, conn)
    conn.emit("proxy-login", demo.url + "/login")
    assert calls and calls[0][0][0] is window.nav
    assert calls[0][0][5] == demo.url + "/login"
    # An identity provider on another host gets the certificate (#45).
    assert calls[0][1]["certificate_hosts_extra"] == ["auth.example.org"]
    # A proxy that wants HTTP Basic auth points to the preferences.
    toasts = []
    monkeypatch.setattr(window, "toast", toasts.append)
    calls[0][1]["on_basic"]()
    assert "Proxy Login" in toasts[-1]
    window.player.clear()
    window.destroy()


def test_music_goes_on_with_the_window_closed(app, demo, monkeypatch):
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    conn = connection.Connection(store, watch=False)
    window = Window(app, conn)
    window.present()
    quits = []
    monkeypatch.setattr(window, "quit_app", lambda: quits.append(1))
    album = demo.library["albums"][0]["id"]
    window.player.play([s for s in demo.library["songs"] if s["albumId"] == album])
    run_until(lambda: window.player.playing and window._inhibiting, 15)
    # Closing hides the window and holds the app; the music plays on.
    assert window.emit("close-request") is True
    assert not window.get_visible() and window._held and window.player.playing
    # The notification that quits when swiped away (tests/test_background.py),
    # withdrawn when the window is back.
    assert window.notice is None or window.notice.shown
    window.present()
    assert window.notice is None or not window.notice.shown
    assert window.emit("close-request") is True
    window.player.toggle()
    run_until(lambda: not window._inhibiting, 5)
    assert not quits                       # paused: still there
    window.player.stop()
    assert quits == [1]                    # nothing left: quit
    window._held = False
    app.release()
    window.player.clear()
    window.destroy()


def test_closing_quits_without_play_in_background(app, demo, monkeypatch):
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    store = settings.Store()
    account = store.load()
    account.remote_url, account.user_name = demo.url, "robin"
    account.play_in_background = False
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    conn = connection.Connection(store, watch=False)
    window = Window(app, conn)
    window.present()
    album = demo.library["albums"][0]["id"]
    window.player.play([s for s in demo.library["songs"] if s["albumId"] == album])
    run_until(lambda: window.player.playing, 15)
    # Not held: the window closes and the music stops.
    assert window.emit("close-request") is False
    assert not window._held and window.player.media is None
    window.destroy()


def test_find_and_download_new_music(app, demo, mtls_metube, youtube_music, pki, trust,
                                     monkeypatch):
    """From a search without results to MeTube's setup behind mutual TLS,
    a search, a download and its end, the list of downloads and the
    preferences (docs/downloads.md)."""
    from nauta import downloads, find
    from nauta.preferences import PreferencesDialog
    from nauta.window import Window

    def trusting_client(user_agent):
        client = Client(user_agent)
        client.tls_database = trust
        return client
    monkeypatch.setattr(connection_form, "Client", trusting_client)
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    monkeypatch.setattr(downloads, "POLL", 1)
    store = settings.Store()
    account = store.load()
    account.remote_url = demo.url
    account.user_name = "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    conn = connection.Connection(store, watch=False)
    dl = downloads.Downloads(watch=False)
    dl.api.http.tls_database = trust
    dl.youtube_music.base_url = youtube_music.url
    window = Window(app, conn, dl)
    window.present()
    toasts = []
    monkeypatch.setattr(window, "toast", toasts.append)

    window.show_search()
    search = window.main.views["search"]
    search.search("pine smoke")
    run_until(lambda: search.stack.get_visible_child_name() == "empty")
    search.stack.get_child_by_name("empty").get_child().emit("clicked")
    setup_page = visible(window)
    assert isinstance(setup_page, find.DownloadSetupPage)

    setup_page.form.remote.set_text(mtls_metube.url)
    setup_page.form.choose_data((pki / "client.p12").read_bytes(), "client.p12")
    setup_page.form.password.set_text(P12_PASSWORD)
    setup_page.button.emit("clicked")
    run_until(lambda: isinstance(visible(window), find.FindMusicPage))
    page = visible(window)
    # The setup page made way: swiping back returns to the library search.
    assert window.nav.get_previous_page(page) is window.main
    assert settings.DownloadStore().load().certificate
    # The query from the library search was taken along.
    assert page.entry.get_text() == "pine smoke"
    run_until(lambda: page.stack.get_visible_child_name() == "results")
    results = page.stack.get_child_by_name("results")
    box = results.get_child().get_child().get_child()
    row = box.get_row_at_index(0)
    assert row.get_title() == "Pine Smoke"
    # Who sings it and on which album (#67).
    assert row.get_subtitle() == "Juniper Vale • Pine Smoke • 3:05"

    page.source_buttons["youtube"].set_active(True)
    assert settings.DownloadStore().load().source == "youtube"
    run_until(lambda: page.stack.get_visible_child_name() == "results"
              and page.stack.get_child_by_name("results") is not results)
    box = page.stack.get_child_by_name("results").get_child().get_child().get_child()
    row = box.get_row_at_index(0)
    assert row.get_title().startswith("Juniper Vale - Pine Smoke")
    # "Download" means keeping music on the phone; MeTube adds to the
    # library on the server (#68).
    assert row.download.get_icon_name() == "list-add-symbolic"
    assert row.download.get_tooltip_text() == "Add to Library"
    row.download.emit("clicked")
    run_until(lambda: any("Added to Library: “" in t for t in toasts), 20)
    assert row.download.get_icon_name() == "object-select-symbolic"
    assert row.download.get_tooltip_text() == "Adding to Library"
    added = [b for m, p, b in mtls_metube.requests if p == "add"]
    assert added[0]["format"] == "m4a"

    page.search("nothing like this")
    run_until(lambda: page.stack.get_visible_child_name() == "empty")

    window.nav.push(find.DownloadsPage(window))
    downloads_page = visible(window)
    assert downloads_page.get_title() == "Library Requests"
    run_until(lambda: downloads_page.stack.get_visible_child_name() == "list")
    window.nav.pop()
    run_until(lambda: dl._watchers == 0)

    dialog = PreferencesDialog(window)
    dialog.present(window)
    assert dialog.download_form.remote.get_text() == mtls_metube.url
    assert dialog.download_remove.get_visible()
    dialog._on_download_remove_response(None, "remove")
    assert not dl.configured and not settings.DownloadStore().load().remote_url
    assert not dialog.download_remove.get_visible()
    dialog.close()
    window.destroy()


def test_setup_with_the_proxy_basic_auth(app, demo, monkeypatch):
    """The setup form asks for the proxy's user name and password when the
    proxy challenges, and keeps them for later starts."""
    from phosh_toolkit.http import origin
    from phosh_toolkit.proxy_login import ProxyCredentials

    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    monkeypatch.setattr(connection_form.network, "current_ssids", lambda: None)
    demo.proxy_basic = "phone:s3cret"
    conn = connection.Connection(watch=False)
    window = Window(app, conn)
    page = visible(window)
    page.form.remote.set_text(demo.url)
    page.button.emit("clicked")
    run_until(lambda: page.button.get_sensitive() and page.form.server_message.text)
    assert "Proxy Login" in page.form.server_message.text
    assert page.form.proxy.get_expanded()
    page.form.proxy_user.set_text("phone")
    page.form.proxy_password.set_text("s3cret")
    page.button.emit("clicked")
    run_until(lambda: isinstance(visible(window), setup.SignInPage))
    sign_in = visible(window)
    sign_in.user.set_text("robin")
    sign_in.password.set_text(PASSWORD)
    sign_in.button.emit("clicked")
    run_until(lambda: window.main is not None)
    assert ProxyCredentials(keyring.KEYRING).get(demo.url) == ("phone", "s3cret")
    again = connection.Connection(watch=False)
    run_until(lambda: not again.starting)
    assert origin(demo.url) in again.api.http.proxy_auth
    window.destroy()


def test_sign_in_with_an_api_key(app, demo, monkeypatch):
    """The sign-in page's switch turns the password row into an API key
    row; a wrong key says so, the right one signs in."""
    from nauta.demo import API_KEY
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    monkeypatch.setattr(connection_form.network, "current_ssids", lambda: None)
    conn = connection.Connection(watch=False)
    window = Window(app, conn)
    page = visible(window)
    page.form.remote.set_text(demo.url)
    page.button.emit("clicked")
    run_until(lambda: isinstance(visible(window), setup.SignInPage))
    sign_in = visible(window)
    assert sign_in.password.get_title() == "Password"
    sign_in.use_key.set_active(True)
    assert sign_in.password.get_title() == "API Key"
    sign_in.user.set_text("robin")
    sign_in.password.set_text("nds_wrong")
    sign_in.button.emit("clicked")
    run_until(lambda: sign_in.button.get_sensitive() and sign_in.message.text)
    assert sign_in.message.text == "Wrong API key"
    sign_in.password.set_text(API_KEY + "\n")
    sign_in.button.emit("clicked")
    run_until(lambda: window.main is not None)
    assert keyring.lookup(keyring.API_KEY) == API_KEY
    assert settings.Store().load().auth == connection.API_KEY
    window.destroy()


def test_playing_song_follows_the_route(app, demo, monkeypatch):
    """When the route changes (Wi-Fi gone), the media proxy cuts the
    running stream so the player reconnects through the new address."""
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    store = settings.Store()
    account = store.load()
    account.remote_url = demo.url
    account.user_name = "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    conn = connection.Connection(store, watch=False)
    window = Window(app, conn)
    calls = []
    monkeypatch.setattr(window.proxy, "reroute", lambda: calls.append(1))
    run_until(lambda: conn.base_url == demo.url)
    assert calls == []          # the first route is no change
    conn.base_url = "http://127.0.0.1:9"
    conn.emit("state-changed")
    assert calls == [1]
    window.player.clear()
    window.destroy()


def _rows(page, name):
    """The rows of a list page's scrolled list (results or songs)."""
    child = page.stack.get_child_by_name(name).get_child().get_child()
    box = child if isinstance(child, Gtk.ListBox) else child.get_last_child()
    rows, row = [], box.get_first_child()
    while row is not None:
        rows.append(row)
        row = row.get_next_sibling()
    return rows


def test_find_albums_and_playlists(app, demo, metube, youtube_music, monkeypatch):
    """The Songs, Albums and Playlists filters, an album downloaded as a
    whole, one song of a playlist, and a pasted link (docs/downloads.md)."""
    from nauta import downloads, find
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    monkeypatch.setattr(downloads, "POLL", 1)
    store = settings.Store()
    account = store.load()
    account.remote_url = demo.url
    account.user_name = "robin"
    store.save(account)
    keyring.store(keyring.PASSWORD, PASSWORD)
    dl_store = settings.DownloadStore()
    dl_account = dl_store.load()
    dl_account.remote_url = metube.url
    dl_store.save(dl_account)
    dl = downloads.Downloads(dl_store, watch=False)
    dl.youtube_music.base_url = youtube_music.url
    window = Window(app, connection.Connection(store, watch=False), dl)
    window.present()
    toasts = []
    monkeypatch.setattr(window, "toast", toasts.append)

    window.show_find_music("harbour")
    page = visible(window)
    assert isinstance(page, find.FindMusicPage)
    assert page.kinds.get_reveal_child()
    run_until(lambda: page.stack.get_visible_child_name() == "results")
    rows = _rows(page, "results")
    assert [(r.get_title(), r.get_subtitle()) for r in rows[:2]] == [
        ("Northern Tide", "Harbour Lights • Saltwater Letters • 3:48"),
        ("Lanterns on the Pier", "Harbour Lights • Saltwater Letters • 4:12")]
    assert "Harbour Lights • Live at the Pier • 5:26" in [r.get_subtitle() for r in rows]

    page.kind_buttons["albums"].set_active(True)
    assert settings.DownloadStore().load().kind == "albums"
    run_until(lambda: page.stack.get_visible_child_name() == "results"
              and _rows(page, "results")[0].get_title() == "Saltwater Letters")
    album = _rows(page, "results")[0]
    assert album.get_subtitle() == "Album • Harbour Lights • 2024"
    album.emit("activated")
    collection = visible(window)
    assert isinstance(collection, find.CollectionPage)
    assert window.nav.get_previous_page(collection) is page
    run_until(lambda: collection.stack.get_visible_child_name() == "songs")
    assert [r.get_title() for r in collection.rows] == [
        "Northern Tide", "Lanterns on the Pier", "Saltwater Letters"]
    assert collection.download_all.get_label() == "Add All to Library"
    collection.download_all.emit("clicked")
    run_until(lambda: any("Added to Library: “Saltwater Letters”" in t for t in toasts), 20)
    assert collection.download_all.get_label() == "Adding to Library"
    added = [b for m, p, b in metube.requests if p == "add"]
    assert [b["url"] for b in added] == [
        "https://music.youtube.com/playlist?list=OLAK5uy_demoHarbour01"]
    assert not collection.download_all.get_sensitive()
    assert all(not r.download.get_sensitive() for r in collection.rows)
    window.nav.pop()

    # An album whose search result has no playlist id: its album page is
    # resolved on YouTube Music, MeTube only ever gets the playlist.
    page.search("okafor")
    run_until(lambda: page.stack.get_visible_child_name() == "results"
              and _rows(page, "results")[0].get_title() == "Glass Orchard")
    _rows(page, "results")[0].emit("activated")
    collection = visible(window)
    run_until(lambda: collection.stack.get_visible_child_name() == "songs")
    assert [r.get_title() for r in collection.rows] == ["Glass Orchard", "Slow Satellite"]
    collection.download_all.emit("clicked")
    run_until(lambda: any("Added to Library: “Glass Orchard”" in t for t in toasts), 20)
    playlist = "https://music.youtube.com/playlist?list=OLAK5uy_demoOkafor001"
    assert [b["url"] for m, p, b in metube.requests if p in ("browse", "add")][-2:] == \
        [playlist, playlist]
    assert not [b for m, p, b in metube.requests if "MPREb_" in str(b.get("url"))]
    window.nav.pop()

    page.entry.set_text("harbour")
    page.kind_buttons["playlists"].set_active(True)
    run_until(lambda: page.stack.get_visible_child_name() == "results"
              and _rows(page, "results")[0].get_title() == "Coastal Evenings")
    _rows(page, "results")[0].emit("activated")
    collection = visible(window)
    run_until(lambda: collection.stack.get_visible_child_name() == "songs")
    collection.rows[1].download.emit("clicked")
    run_until(lambda: any("Added to Library: “Pine Smoke”" in t for t in toasts), 20)
    added = [b for m, p, b in metube.requests if p == "add"]
    assert added[-1]["url"] == "https://music.youtube.com/watch?v=demo0000005"
    assert collection.download_all.get_sensitive()
    window.nav.pop()

    # YouTube searches videos only: no filters there.
    page.source_buttons["youtube"].set_active(True)
    assert not page.kinds.get_reveal_child() and page.kind == "songs"
    page.source_buttons["youtube-music"].set_active(True)

    # A pasted link opens its album or playlist.
    page.search("https://music.youtube.com/playlist?list=PLdemoCoastal00001&si=x")
    collection = visible(window)
    assert isinstance(collection, find.CollectionPage)
    run_until(lambda: collection.get_title() == "Coastal Evenings")
    assert len(collection.rows) == 6
    window.nav.pop()
    page.search("https://music.youtube.com/browse/MPREb_demoHarbour01")
    collection = visible(window)
    run_until(lambda: collection.stack.get_visible_child_name() == "songs")
    assert collection.get_title() == "Saltwater Letters"
    assert collection.url == "https://music.youtube.com/playlist?list=OLAK5uy_demoHarbour01"
    window.nav.pop()

    # A pasted song link is the only result, ready to download (#42).
    page.search("https://music.youtube.com/watch?v=demo0000005&si=share")
    assert visible(window) is page
    run_until(lambda: page.stack.get_visible_child_name() == "results")
    box = page.stack.get_child_by_name("results").get_child().get_child().get_child()
    row = box.get_row_at_index(0)
    assert box.get_row_at_index(1) is None
    assert row.get_subtitle() == "https://music.youtube.com/watch?v=demo0000005"
    row.download.emit("clicked")
    run_until(lambda: row.download.get_icon_name() == "object-select-symbolic")
    added = [b for m, p, b in metube.requests if p == "add"]
    assert added[-1]["url"] == "https://music.youtube.com/watch?v=demo0000005"
    window.destroy()
