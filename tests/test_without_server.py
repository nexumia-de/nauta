"""Nauta without a server account (docs/local-music.md#without-a-server):
the choice on the first start, the library from the music folders with no
request and no banner, and a server added later. Needs a display."""
import os

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

from phosh_toolkit import connection_form, router  # noqa: E402
from phosh_toolkit.http import Client  # noqa: E402

from nauta import connection, settings, setup  # noqa: E402
from nauta.actions import SongActions  # noqa: E402
from nauta.demo import PASSWORD  # noqa: E402
from nauta.demo_local import make  # noqa: E402
from nauta.local_merge import MERGED  # noqa: E402
from nauta.main_page import MainPage  # noqa: E402
from nauta.preferences import PreferencesDialog  # noqa: E402
from test_library_ui import all_labels  # noqa: E402

ALBUM_ID = "al-195308cfb6d233b94d9b"      # Low Tide, six songs
pytestmark = pytest.mark.usefixtures("quiet")


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "Card"
    root.mkdir()
    for number, title in ((1, "Nothing"), (2, "Less")):
        make(str(root / f"{number}.flac"), seconds=3, title=title, artist="Zed",
             album="Zero", track_number=number)
    return root


@pytest.fixture
def requests(monkeypatch):
    """Every request of the HTTP clients made from now on, so those of the
    test's window. Windows of earlier tests in the same process may still
    ask their demo servers (covers, the MeTube list)."""
    made, clients = [], []
    create, send = Client.__init__, Client._send

    def created(self, *args, **kwargs):
        clients.append(self)
        create(self, *args, **kwargs)

    # request() and open() both end here.
    def counted(self, *args, **kwargs):
        if any(client is self for client in clients):
            made.append(args)
        return send(self, *args, **kwargs)
    monkeypatch.setattr(Client, "__init__", created)
    monkeypatch.setattr(Client, "_send", counted)
    return made


@pytest.fixture
def start(app, monkeypatch):
    """start(): a window on the settings on disk, as at a start."""
    from nauta.window import Window
    monkeypatch.setattr(router.network, "current_ssids", lambda: None)
    monkeypatch.setattr(connection_form.network, "current_ssids", lambda: None)
    windows = []

    def make_window():
        window = Window(app, connection.Connection(settings.Store(), watch=False))
        windows.append(window)
        window.present()
        return window
    yield make_window
    for window in windows:
        window.player.clear()
        window.destroy()


def chosen(folder=None, **values):
    """The account on disk after Use Without a Server."""
    store = settings.Store()
    account = store.load()
    account.without_server = True
    account.music_folders = [str(folder)] if folder else []
    for name, value in values.items():
        setattr(account, name, value)
    store.save(account)


def albums(window):
    view = window.main.views["albums"]
    run_until(lambda: view.get_visible_child_name() == "content", 30)
    return [e.data for e in view.store]


def descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from descendants(child)
        child = child.get_next_sibling()


def texts(widget):
    return [w.get_title() for w in descendants(widget) if hasattr(w, "get_title")] \
        + [w.get_label() for w in descendants(widget) if hasattr(w, "get_label")]


def test_the_choice_on_the_first_start_is_kept(start):
    window = start()
    page = visible(window)
    assert isinstance(page, setup.SetupPage)
    # Connect needs an address, the second choice does not.
    assert not page.button.get_sensitive()
    assert page.without.get_label() == "Use Without a Server"
    page.without.emit("clicked")
    assert isinstance(visible(window), MainPage)
    assert settings.Store().load().without_server
    window.destroy()

    window = start()
    assert isinstance(visible(window), MainPage)
    assert window.connection.serverless and not window.connection.signed_in


def test_an_account_saved_before_the_choice_existed_shows_setup(start):
    path = settings.config_dir() / "account.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"version": 1, "account": '
                    '{"remote_url": "http://127.0.0.1:9"}}')
    window = start()
    assert isinstance(visible(window), setup.SetupPage)
    assert window.connection.account.remote_url == "http://127.0.0.1:9"


def test_the_library_is_the_music_folders_and_nothing_is_asked(
        start, folder, requests):
    # The addresses of an earlier account are still there: not used.
    chosen(folder, remote_url="http://127.0.0.1:9", smart_downloads=True)
    window = start()
    run_until(lambda: window.local.has_songs(), 30)
    run_until(lambda: [a["name"] for a in albums(window)] == ["Zero"], 30)
    main = window.main
    assert not main.banner.get_revealed() and main.title.get_subtitle() == ""
    assert not main.downloaded.get_visible()
    shown = [p.get_name() for p in main.stack.get_pages() if p.get_visible()]
    assert shown == ["albums", "artists", "playlists", "search"]

    # Search, without the row that looks for new music.
    window.show_search("less")
    search = main.views["search"]
    run_until(lambda: search.get_visible_child_name() == "results", 15)
    assert "Less" in texts(search) and "Find New Music" not in texts(search)

    # The artist page has the albums and no parts that need a server.
    artist = next(iter(window.local.artists.values()))
    window.show_artist(artist)
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    assert not {"Popular", "Fans Also Like", "Artist Radio"} & set(texts(page))
    assert page.discography.get_visible()

    # The album plays from the files; its songs lead to album and artist.
    window.show_album(next(iter(window.local.albums.values())))
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    songs = page.album["song"]
    assert [s["title"] for s in songs] == ["Nothing", "Less"]
    assert not page.like.get_visible() and not page.download.get_visible()
    assert "On this phone" not in [w.get_tooltip_text() for w in descendants(page)]
    labels = all_labels(SongActions(window).song_menu(songs[0], 0)[0])
    assert {"Play Next", "Add to Playlist…", "Go to Album", "Go to Artist"} \
        <= set(labels)
    assert "Song Radio" not in labels
    window.player.play(songs, 0)
    window.player.add(songs)
    run_until(lambda: window.player.position > 0.3, 15)
    assert len(window.player.queue) == 4
    window.show_now_playing()
    assert not visible(window).lyrics.get_visible()
    window.player.next()
    run_until(lambda: window.player.song["title"] == "Less"
              and window.player.position > 0.1, 15)
    assert requests == []


def test_songs_are_liked_without_a_server(start, folder, requests):
    chosen(folder, remote_url="http://127.0.0.1:9", smart_downloads=True)
    window = start()
    run_until(lambda: window.local.has_songs(), 30)
    songs = sorted(window.local.songs.values(), key=lambda s: s["track"])

    # The Playlists view has Liked Songs and nothing a server is needed for.
    window.show_view(2)
    view = window.main.views["playlists"]
    run_until(lambda: view.get_visible_child_name() == "content", 15)
    assert "Liked Songs" in texts(view)
    assert "New Playlist…" in texts(view) and "Smart Downloads" not in texts(view)
    window.show_liked()
    page = visible(window)
    run_until(lambda: "Nothing Liked Yet" in texts(page), 15)
    assert not page.downloaded.get_visible()

    # From a song's menu and in Now Playing.
    menu, group = SongActions(window).song_menu(songs[0], 0)
    assert "Add to Liked Songs" in all_labels(menu)
    group.activate_action("like", None)
    run_until(lambda: [s["title"] for s in getattr(page, "songs", ())]
              == ["Nothing"], 15)
    assert "Remove from Liked Songs" in all_labels(
        SongActions(window).song_menu(songs[0], 0)[0])
    window.player.play(songs, 1)
    window.show_now_playing()
    now = visible(window)
    assert now.like.get_visible() and now.like.get_icon_name() == "non-starred-symbolic"
    now.like.emit("clicked")
    assert now.like.get_icon_name() == "starred-symbolic"
    window.nav.pop()
    run_until(lambda: [s["title"] for s in page.songs] == ["Less", "Nothing"], 15)
    # A song of an earlier account's queue is not on the phone.
    assert not {"Add to Liked Songs", "Add to Playlist…"} & set(all_labels(
        SongActions(window).song_menu({"id": "s1", "title": "Far"}, 0)[0]))
    window.destroy()

    window = start()        # kept across a restart
    assert window.favourites.liked(songs[0]) and window.favourites.liked(songs[1])
    assert requests == []


def test_every_call_is_refused_without_a_server(start, requests):
    chosen(remote_url="http://127.0.0.1:9")
    conn = start().connection
    answers = []
    conn.resolve(answers.append)
    conn.call(conn.api.artists, lambda r, e: answers.append(e))
    run_until(lambda: len(answers) == 2)
    assert {str(e) for e in answers} == {connection_text()}
    with pytest.raises(Exception, match=connection_text()):
        conn.forward("/rest/stream")
    # Offline Mode switched on and off does not look for a server either.
    conn.set_quiet(True)
    conn.set_quiet(False)
    assert conn.state == router.OFFLINE and str(conn.error) == connection_text()
    assert requests == []


def connection_text():
    from nauta.quiet import NO_SERVER
    return NO_SERVER


def test_an_empty_library_says_where_music_comes_from(start, folder):
    chosen()
    window = start()
    view = window.main.views["albums"]
    run_until(lambda: "No Music Yet" in texts(view), 15)
    assert "Music Folders" in texts(view)
    # Songs copied into a folder while the app was in the background are
    # found when it is used again.
    window.local.folders.add(str(folder))
    window.is_active = lambda: True
    window._on_active()
    run_until(lambda: [a["name"] for a in albums(window)] == ["Zero"], 30)


def test_a_playlist_is_made_and_edited_without_a_server(start, folder, requests):
    from nauta import playlist_edit
    chosen(folder, remote_url="http://127.0.0.1:9")
    window = start()
    undos = {}
    window.toast = lambda message, undo=None: undos.update({message: undo})
    run_until(lambda: window.local.has_songs(), 30)
    songs = sorted(window.local.songs.values(), key=lambda s: s["track"])
    window.show_view(2)
    view = window.main.views["playlists"]
    run_until(lambda: "No Playlists" in texts(view), 15)

    # From a song's menu: the dialog has only the phone's playlists.
    menu, _group = SongActions(window).song_menu(songs[0], 0)
    assert "Add to Playlist…" in all_labels(menu)
    alert = playlist_edit.new_playlist(window, songs[:1], window.show_playlist)
    alert.entry.set_text("On the Road")
    alert.emit("response", "ok")
    page = visible(window)
    # Everything is on the phone here: nothing says so.
    assert "1 song · 0 min" in texts(page)
    assert not page.download.get_visible()
    run_until(lambda: "On the Road" in texts(view), 15)
    dialog = playlist_edit.choose_playlist(window, songs[1:])
    row = next(w for w in descendants(dialog) if hasattr(w, "get_title")
               and w.get_title() == "On the Road")
    row.emit("activated")
    assert [s["title"] for s in page.songs] == ["Nothing", "Less"]
    assert "Added to “On the Road”" in undos
    run_until(lambda: "2 songs · 0 min" in texts(page), 15)
    assert "Only on this phone" not in [w.get_tooltip_text() for w in descendants(view)]

    # A new order, a song taken out and put back.
    page._moved(1, 0)
    assert [s["title"] for s in page.songs] == ["Less", "Nothing"]
    page._remove(0)
    assert [s["title"] for s in page.songs] == ["Nothing"]
    undos["Removed “Less”"]()
    assert [s["title"] for s in page.songs] == ["Less", "Nothing"]

    rename = playlist_edit.rename_playlist(window, page.playlist)
    rename.entry.set_text("Home")
    rename.emit("response", "ok")
    assert page.get_title() == "Home"

    # Deleted at once, with Undo.
    playlist_edit.delete_playlist(window, page.playlist, page._deleted)
    assert visible(window) is window.main and not window.local_state.pending
    run_until(lambda: "No Playlists" in texts(view), 15)
    undos["Deleted “Home”"]()
    run_until(lambda: "Home" in texts(view), 15)

    # Kept for the next start.
    again = start()
    kept, = again.local_state.phone_playlists()
    assert (kept["name"], kept["songCount"]) == ("Home", 2)
    assert requests == []


def test_refresh_library_scans_the_folders_and_asks_nobody(start, folder, requests):
    chosen(folder, remote_url="http://127.0.0.1:9")
    window = start()
    run_until(lambda: [a["name"] for a in albums(window)] == ["Zero"], 30)
    make(str(folder / "3.flac"), seconds=1, title="More", artist="Zed", album="One")
    window.refresh()
    run_until(lambda: {a["name"] for a in albums(window)} == {"One", "Zero"}, 30)
    assert requests == []


def test_a_running_scan_is_not_called_an_empty_library(start, folder, monkeypatch):
    import threading

    from nauta import local_scan
    go = threading.Event()
    scan = local_scan.scan

    def slow(*args, **kwargs):
        go.wait(20)
        return scan(*args, **kwargs)
    monkeypatch.setattr(local_scan, "scan", slow)
    chosen(folder)
    window = start()
    view = window.main.views["albums"]
    run_until(lambda: view.get_visible_child_name() == "content", 15)
    assert "Looking for Music" in texts(view)
    go.set()
    run_until(lambda: [a["name"] for a in albums(window)] == ["Zero"], 30)


def test_a_server_added_later_joins_its_music(start, folder, demo, monkeypatch):
    chosen(folder)
    window = start()
    run_until(lambda: window.local.has_songs(), 30)
    root = window.offline.root
    songs = list(window.local.songs.values())
    window.player.play(songs, 0)
    run_until(lambda: window.player.position > 0.1, 15)
    window.favourites.set_liked("song", songs[0], True)
    window.local_state.play(songs[1], at=5)
    playlist = window.local_state.create("On the Road", songs)

    dialog = PreferencesDialog(window)
    assert dialog.music is not None and not hasattr(dialog, "offline_page")
    dialog.add_server.emit("activated")
    page = visible(window)
    assert isinstance(page, setup.SetupPage) and page.without is None
    # Back keeps the use without a server.
    window.nav.pop()
    assert visible(window) is window.main and window.connection.serverless

    window.show_add_server()
    page = visible(window)
    page.form.remote.set_text(demo.url)
    page.button.emit("clicked")
    run_until(lambda: isinstance(visible(window), setup.SignInPage), 15)
    sign_in = visible(window)
    sign_in.user.set_text("robin")
    sign_in.password.set_text("wrong")
    sign_in.button.emit("clicked")
    run_until(lambda: sign_in.message.text, 15)
    # A refused sign-in changes nothing.
    assert window.connection.serverless and settings.Store().load().without_server
    old = window.main
    sign_in.password.set_text(PASSWORD)
    sign_in.button.emit("clicked")
    run_until(lambda: window.main is not old, 15)

    assert not settings.Store().load().without_server
    # The server's downloads get a directory of their own.
    assert window.offline.root != root
    # The likes and plays came along and wait for the server's songs.
    assert window.favourites.liked(songs[0])
    assert (songs[1]["id"], 5) in [(p["song"]["id"], p["time"])
                                   for p in window.local_state.plays]
    assert not (root / "local-only.json").exists()
    assert playlist["id"] in window.local_state.playlists
    assert window.local_state.count(playlist["id"]) == 2
    run_until(lambda: window.connection.state == "remote", 15)
    # The page may show the server's albums first: its lists are read in the
    # background, and the album only on the phone comes with them (#152).
    run_until(lambda: any(a.get(MERGED) for a in albums(window)), 30)
    found = albums(window)
    assert len(found) > 1 and found[-1]["name"] == "Zero" and found[-1].get(MERGED)
    assert not any(a.get(MERGED) for a in found[:-1])
    pages = window.main.stack.get_pages()
    assert all(p.get_visible() for p in pages)
    assert window.main.downloaded.get_visible()
    # The music went on.
    assert window.player.song["id"] == songs[0]["id"] and window.player.media
    assert not window.downloads.quiet and not window.musicbrainz.quiet


def test_signing_out_offers_the_choice_again(start, folder, demo):
    chosen(folder, without_server=False, remote_url=demo.url)
    window = start()
    done = []
    connection.sign_in(window.connection, demo.url, "robin", PASSWORD,
                       lambda info, error: done.append(error))
    run_until(lambda: done, 15)
    assert done == [None]
    window.connection.resolve()
    window.show_library()
    window.connection.sign_out()
    window.show_setup()
    page = visible(window)
    page.without.emit("clicked")
    # A late refusal of the old account does not end the new use.
    window.connection.unauthorized()
    assert window.main is not None and window.connection.serverless
    assert window.connection.state == router.OFFLINE
    run_until(lambda: window.local.has_songs(), 30)
    run_until(lambda: [a["name"] for a in albums(window)] == ["Zero"], 30)
    assert not window.main.banner.get_revealed()


def test_a_password_left_in_the_keyring_signs_nobody_in(start, demo):
    """The keyring was locked when the choice was made and answers at the
    next start."""
    from nauta import keyring
    keyring.store(keyring.PASSWORD, PASSWORD)
    chosen(user_name="robin", remote_url=demo.url)
    window = start()
    assert window.connection.account.signed_in
    assert not window.connection.signed_in and window.connection.usable


def test_an_earlier_sync_service_shows_no_devices_button(start):
    store = settings.SyncStore()
    sync = store.load()
    sync.remote_url = "http://127.0.0.1:9"
    store.save(sync)
    window = start()
    assert window.bar.devices.get_visible()
    visible(window).without.emit("clicked")
    assert window.link.configured and not window.bar.devices.get_visible()


def test_the_requests_of_the_window_are_counted(start, requests, demo):
    """What the tests with `requests == []` rely on."""
    chosen(without_server=False, user_name="robin", remote_url=demo.url)
    from nauta import keyring
    keyring.store(keyring.PASSWORD, PASSWORD)
    start()
    run_until(lambda: requests, 15)


def test_the_choice_ends_offline_mode(start, requests):
    """Its switch is not offered without a server, and it would hide the
    music of a server added later."""
    chosen(without_server=False, offline_mode=True, remote_url="http://127.0.0.1:9")
    window = start()
    visible(window).without.emit("clicked")
    assert not window.connection.quiet and window.connection.silent
    assert not settings.Store().load().offline_mode
    assert window.connection.state == router.OFFLINE and requests == []


def test_a_folder_added_to_an_empty_library_is_said_to_be_read(
        start, folder, monkeypatch):
    import threading

    from nauta import local_scan
    chosen()
    window = start()
    view = window.main.views["albums"]
    run_until(lambda: "No Music Yet" in texts(view), 15)
    go = threading.Event()
    scan = local_scan.scan

    def slow(*args, **kwargs):
        go.wait(20)
        return scan(*args, **kwargs)
    monkeypatch.setattr(local_scan, "scan", slow)
    dialog = PreferencesDialog(window)
    window.local.folders.add(str(folder))
    dialog.music.emit("changed")
    run_until(lambda: "Looking for Music" in texts(view), 15)
    go.set()
    run_until(lambda: [a["name"] for a in albums(window)] == ["Zero"], 30)


def test_connect_to_a_server_again_goes_back_to_its_page(start):
    chosen()
    window = start()
    window.show_add_server()
    page = visible(window)
    window.nav.push(setup.SignInPage(window, page.form, {}, ""))
    window.show_add_server()        # Ctrl+, over the sign-in page
    assert visible(window) is page
    assert len(window.nav.get_navigation_stack()) == 2


def sign_in_again(window, demo):
    """Preferences → Connect to a Server…, up to the account's library."""
    old = window.main
    window.show_add_server()
    page = visible(window)
    page.form.remote.set_text(demo.url)
    page.button.emit("clicked")
    run_until(lambda: isinstance(visible(window), setup.SignInPage), 15)
    page = visible(window)
    page.user.set_text("robin")
    page.password.set_text(PASSWORD)
    page.button.emit("clicked")
    run_until(lambda: window.main is not old, 15)


@pytest.fixture
def left(start, demo, tmp_path, monkeypatch):
    """The use without a server after signing out of an account that
    downloaded an album into a music folder: (window, the album's files as
    local songs, the server's songs)."""
    from nauta import offline, offline_sync
    from nauta.offline_store import ALBUM
    monkeypatch.setattr(offline.download_network, "metered",
                        lambda monitor=None: False)
    card = tmp_path / "card"
    card.mkdir()
    chosen(card, without_server=False, remote_url=demo.url,
           download_folder=str(card))
    window = start()
    done = []
    connection.sign_in(window.connection, demo.url, "robin", PASSWORD,
                       lambda info, error: done.append(error))
    run_until(lambda: done, 15)
    window.connection.resolve()
    window.show_library()
    album = window.connection.api.album(ALBUM_ID)
    window.offline.download(ALBUM, album["id"], offline_sync.album(album))
    run_until(lambda: window.offline.status(ALBUM, album["id"])[0]
              == offline.FINISHED, 30)
    paths = {str(window.offline.path(s["id"])): s for s in album["song"]}
    window.connection.sign_out()
    window.show_setup()
    visible(window).without.emit("clicked")
    run_until(lambda: len(window.local.songs) == len(paths), 30)
    files = {paths[f["path"]]["id"]: f for f in window.local.songs.values()}
    return window, [files[s["id"]] for s in album["song"]], album["song"]


def test_likes_and_plays_of_the_accounts_downloads_reach_the_server(
        left, demo):
    window, files, songs = left
    demo.starred.discard(songs[0]["id"])
    window.favourites.set_liked("song", files[0], True)
    window.local_state.play(files[1], at=5)
    window.local_state.create("On the Road", files[:2])
    sign_in_again(window, demo)
    run_until(lambda: songs[0]["id"] in demo.starred, 15)
    run_until(lambda: (songs[1]["id"], True) in demo.scrobbles, 15)
    run_until(lambda: any(p["name"] == "On the Road" for p in demo.playlists), 15)
    made = next(p for p in demo.playlists if p["name"] == "On the Road")
    assert made["entries"] == [s["id"] for s in songs[:2]]
    # Nothing is left that has no file behind it.
    run_until(lambda: not window.local_state.playlists, 15)
    state = window.local_state
    assert not (state.likes or state.plays or state.entries)
    assert window.favourites.liked(songs[0])


def test_they_wait_for_the_server_when_it_is_away(left, demo):
    """Offline at the next start: the likes and plays wait in the outbox,
    the playlist on the phone, now with the server's songs."""
    window, files, songs = left
    demo.starred.discard(songs[0]["id"])
    window.favourites.set_liked("song", files[0], True)
    window.local_state.play(files[1], at=5)
    playlist = window.local_state.create("On the Road", files[:2])
    window.connection.set_quiet(True)
    window.connection.account.without_server = False
    window.connection.account.user_name = "robin"
    window.connection.api.user = "robin"
    window.connection.api.password = PASSWORD
    window.show_library()
    state = window.local_state
    run_until(lambda: not state.pending, 15)
    assert window.favourites.liked(songs[0])
    kept = [e["song"] for e in state.entries[playlist["id"]]]
    assert [(s["id"], s["title"], s["albumId"]) for s in kept] == \
        [(s["id"], s["title"], ALBUM_ID) for s in songs[:2]]
    assert songs[0]["id"] not in demo.starred and not demo.scrobbles

    window.connection.set_quiet(False)
    run_until(lambda: songs[0]["id"] in demo.starred
              and (songs[1]["id"], True) in demo.scrobbles
              and any(p["name"] == "On the Road" for p in demo.playlists), 15)
    run_until(lambda: not state.playlists, 15)


def test_a_sync_before_the_likes_answer_does_not_strand_them(left, demo):
    """The sync takes a song out of the downloads (gone from its playlist on
    another device) before the server's likes are there: what was done with
    it is still handed over."""
    from nauta.offline_store import ALBUM
    window, files, songs = left
    demo.starred.discard(songs[0]["id"])
    window.favourites.set_liked("song", files[0], True)
    window.local_state.play(files[1], at=5)
    load, held = window.favourites.load, []
    window.favourites.load = held.append
    sign_in_again(window, demo)
    window.favourites.load = load
    window.offline.store.remove_collection(ALBUM, ALBUM_ID)
    assert not window.offline.store.own_files()
    load(held[0])
    run_until(lambda: songs[0]["id"] in demo.starred, 15)
    run_until(lambda: (songs[1]["id"], True) in demo.scrobbles, 15)
    assert not window.local_state.pending
