"""Upload to Server through the real widgets (docs/uploads.md), against
the demo server and the toolkit's WebDAV stand-in, whose files the demo
server "scans". Needs a display."""
import os
import sys
from pathlib import Path

import phosh_toolkit
import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

# The toolkit's own test server, from the same checkout as the package; the
# installed package has none beside it (docs/dev-environment.md, "Tests in
# the shipped runtime").
sys.path.append(os.environ.get("PHOSH_TOOLKIT_TESTS") or
                str(Path(phosh_toolkit.__file__).resolve().parents[2] / "tests/lib"))
from phosh_toolkit.http import AUTH, PROXY_LOGIN, HttpError  # noqa: E402
from webdav_server import WebDavServer  # noqa: E402

from nauta import offline, upload_scan, upload_ui, uploads  # noqa: E402
from nauta.actions import SongActions, collection_menu  # noqa: E402
from nauta.offline_list import DownloadedPage  # noqa: E402
from nauta.preferences import PreferencesDialog  # noqa: E402
from test_library_ui import all_labels, window  # noqa: E402,F401
from test_local_ui import add_folder, folder  # noqa: E402,F401
from test_offline_settings_ui import children, labels  # noqa: E402

pytestmark = pytest.mark.usefixtures("quiet")


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: False)
    monkeypatch.setattr(upload_scan, "POLL", 0.05)
    monkeypatch.setattr(upload_scan, "GRACE", 0.2)


@pytest.fixture
def dav(tmp_path):
    (tmp_path / "server").mkdir()
    server = WebDavServer(tmp_path / "server").start()
    yield server
    server.stop()


@pytest.fixture
def ready(window, dav, folder):  # noqa: F811
    """Signed in, with an upload folder and an album only on the phone."""
    window.connection.account.upload_url = dav.url
    configure(window)
    add_folder(window, folder)
    window.adw_toasts = []
    window.toasts.add_toast = window.adw_toasts.append
    return window


def configure(window):
    """Use the account's upload folder; its login is read in a worker."""
    send = window.uploads.uploader.send
    window.uploads.configure()
    run_until(lambda: window.uploads.uploader.send is not send)


def local_songs(window):
    return sorted(window.local.songs.values(), key=lambda s: s["track"])


def upload_all(window):
    songs = local_songs(window)
    menu, group = collection_menu(window, songs)
    assert "Upload to Server" in all_labels(menu)
    group.activate_action("upload", None)
    return songs


def scan_finds(demo, dav, songs):
    """The demo server's scan: the files in the folder join its library."""
    def scan():
        files = sorted(p.name for p in dav.root.rglob("*.flac"))
        if files and "al-zero" not in demo.albums:
            demo.add({"id": "al-zero", "name": "Zero", "artist": "Zed",
                      "artistId": "ar-zed", "songCount": len(files), "duration": 6,
                      "created": "2026-12-20T12:00:00Z", "playCount": 0,
                      "coverArt": "al-zero"},
                     [{"id": f"tr-{s['track']}", "title": s["title"], "album": "Zero",
                       "artist": "Zed", "track": s["track"], "discNumber": 1,
                       "duration": s["duration"], "albumId": "al-zero",
                       "artistId": "ar-zed", "coverArt": "al-zero", "suffix": "flac",
                       "size": 1} for s in songs])
    demo.on_scan = scan


def test_an_album_goes_to_the_server_with_what_was_kept_for_it(ready, demo, dav):
    window = ready
    songs = local_songs(window)
    first, second = songs
    window.favourites.set_liked("song", first, True)
    window.local_state.play(second, at=1234)
    window.local_state.add("pl-commute", [second], None)
    scan_finds(demo, dav, songs)
    view = window.main.views["albums"]
    run_until(lambda: view.get_visible_child_name() == "content", 15)

    upload_all(window)
    run_until(lambda: demo.scans == 1, 15)
    assert sorted(str(p.relative_to(dav.root)) for p in dav.root.rglob("*.*")) == [
        "Zed/Zero/1-01 Nothing.flac", "Zed/Zero/1-02 Less.flac"]
    assert (dav.root / "Zed/Zero/1-01 Nothing.flac").read_bytes() == \
        Path(first["path"]).read_bytes()
    assert [t.get_title() for t in window.adw_toasts] == ["Uploading 2 songs"]

    # The like, the play and the playlist entry at its place follow.
    run_until(lambda: "tr-1" in demo.starred, 15)
    run_until(lambda: ("tr-2", 1234) in demo.plays, 15)
    playlist = next(p for p in demo.playlists if p["id"] == "pl-commute")
    run_until(lambda: playlist["entries"][:1] == ["tr-2"], 15)
    run_until(lambda: not window.uploads.sent.songs, 15)
    assert not window.local_state.pending and not window.uploads.batches()
    # The album shows once, the server's; its songs still play from the phone.
    run_until(lambda: [e.data["id"] for e in view.store
                       if e.data["name"] == "Zero"] == ["al-zero"], 15)
    window.show_album({"id": "al-zero", "name": "Zero"})
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    run_until(lambda: window.offline.uri("tr-1") is not None, 15)
    assert window.offline.uri("tr-1").endswith("01%20Nothing.flac")
    # And is not offered again.
    assert not window.uploads.offered(songs)


def test_a_song_the_server_has_is_not_sent(ready, demo, dav):
    """Also when it came to the server after the pages' lists were read."""
    window = ready
    run_until(lambda: window.local_online.latest is not None, 15)
    scan_finds(demo, dav, local_songs(window))
    (dav.root / "x.flac").write_bytes(b"x")
    demo.scanned()
    upload_all(window)
    run_until(lambda: window.adw_toasts, 15)
    assert window.adw_toasts[0].get_title() == "Already on the server"
    assert not window.uploads.uploader.jobs() and "PUT" not in dav.methods()


def test_who_may_not_scan_waits_for_the_servers_next_one(ready, demo, dav):
    window = ready
    demo.admin = False
    songs = upload_all(window)
    run_until(lambda: len(window.uploads.sent.songs) == 2, 15)
    run_until(lambda: not window.uploads._watching and not window.uploads._fresh, 15)
    [batch] = window.uploads.batches()
    assert batch.state == uploads.SENT and demo.scans == 0
    assert not window.uploads.offered(songs)
    # Later the server found them: Refresh Library does the rest.
    scan_finds(demo, dav, songs)
    demo.scanned()
    window.refresh()
    run_until(lambda: not window.uploads.sent.songs, 15)


def test_menus_offer_only_songs_on_this_phone(ready, demo):
    window = ready
    local = local_songs(window)
    server = [demo.songs[i] for i in list(demo.songs)[:3]]
    assert "Upload to Server" not in all_labels(
        SongActions(window).song_menu(server[0], 0)[0])
    assert "Upload to Server" in all_labels(
        SongActions(window).song_menu(local[0], 0)[0])
    assert "Upload 2 songs to Server" in all_labels(
        collection_menu(window, server + local)[0])
    window.local.aliases["tr-9"] = local[0]["id"]     # the server has this one
    assert "Upload 1 song to Server" in all_labels(collection_menu(window, local)[0])


def test_without_an_upload_folder_the_toast_leads_to_it(ready):
    window = ready
    window.connection.account.upload_url = ""
    window.uploads.configure()
    upload_all(window)
    [toast] = window.adw_toasts
    assert toast.get_button_label() == "Set Up"
    assert not window.uploads.uploader.jobs()


def test_uploads_wait_for_an_allowed_network(ready, dav, monkeypatch):
    window = ready
    monkeypatch.setattr(offline.download_network, "metered", lambda monitor=None: True)
    window.offline.update_network()
    upload_all(window)
    run_until(lambda: window.adw_toasts, 15)
    assert window.adw_toasts[0].get_title() == "Waiting for Wi-Fi to upload 2 songs"
    [batch] = window.uploads.batches()
    assert batch.state == uploads.WAITING and "PUT" not in dav.methods()
    # Mobile data allowed for downloads: for uploads as well.
    window.connection.account.download_on = "any"
    window.offline.update_network()
    run_until(lambda: len(window.uploads.sent.songs) == 2, 15)


def test_many_songs_are_written_once(ready, monkeypatch):
    window = ready
    window.connection.account.download_on = "home"      # nothing runs
    window.offline.update_network()
    writes = []
    real = uploads.Queue.save
    monkeypatch.setattr(uploads.Queue, "save",
                        lambda queue: writes.append(len(queue)) or real(queue))
    assert window.uploads.add(local_songs(window)) == 2
    assert window.uploads.add(local_songs(window)) == 0
    assert writes == [2]
    # And they are all in the file.
    saved = uploads.Queue(window.offline.root / "uploads.json",
                          job_type=uploads.UploadJob)
    assert len(saved) == 2
    # Cancel takes them out with one write, Undo brings them back with one.
    [batch] = window.uploads.batches()
    writes.clear()
    cancelled = window.uploads.cancel(batch)
    assert writes == [0]
    window.uploads.undo(cancelled)
    assert writes == [0, 2]
    # So do Pause, Resume and the Undo of a cancelled paused album, which
    # queues the songs and pauses them again.
    writes.clear()
    window.uploads.pause(batch)
    window.uploads.retry(batch)
    assert writes == [2, 2]
    assert [b.state for b in window.uploads.batches()] == [uploads.WAITING]
    window.uploads.pause(batch)
    cancelled = window.uploads.cancel(batch)
    writes.clear()
    window.uploads.undo(cancelled)
    assert writes == [2, 2]
    assert [b.state for b in window.uploads.batches()] == [uploads.PAUSE]


def test_trying_one_album_again_leaves_the_other_paused(ready):
    window = ready
    window.connection.account.download_on = "home"      # nothing runs
    window.offline.update_network()
    uploader = window.uploads.uploader
    uploader.add_many([uploads.UploadJob(i, f"/nowhere/{i}", f"Band/{i}/1 Song.flac", 1)
                       for i in ("one", "two")])
    one, two = window.uploads.batches()
    window.uploads.pause(two)
    uploader._blocked = HttpError(AUTH, "refused")
    window.uploads.retry(one)
    assert uploader.blocked is None
    assert [b.state for b in window.uploads.batches()] == [uploads.WAITING, uploads.PAUSE]


def new_folder(window):
    configure(window)


def proxy_login_renewed(window):
    window.connection.emit("state-changed")


def more_songs(window):
    upload_ui._queue(window.uploads, local_songs(window))


@pytest.mark.parametrize("repair, kind, added", [
    (new_folder, AUTH, []), (proxy_login_renewed, PROXY_LOGIN, []),
    (more_songs, AUTH, [uploads.WAITING])])
@pytest.mark.parametrize("paused", [["two"], ["one", "two"]])
def test_a_repaired_block_leaves_paused_albums_paused(ready, repair, kind, added, paused):
    window = ready
    window.connection.account.download_on = "home"      # nothing runs
    window.offline.update_network()
    uploader = window.uploads.uploader
    uploader.add_many([uploads.UploadJob(i, f"/nowhere/{i}", f"Band/{i}/1 Song.flac", 1)
                       for i in ("one", "two")])
    uploader.pause_many(paused)
    uploader._blocked = HttpError(kind, "refused")
    repair(window)
    assert uploader.blocked is None
    assert [b.state for b in window.uploads.batches()] == [
        uploads.PAUSE if i in paused else uploads.WAITING for i in ("one", "two")] + added


def test_after_the_repair_only_the_album_not_paused_is_sent(ready, dav, tmp_path):
    from phosh_toolkit.http import basic_auth
    window = ready
    dav.auth = basic_auth("robin", "secret")
    source = tmp_path / "song.flac"
    source.write_bytes(b"music")
    uploader = window.uploads.uploader
    uploader.add_many([uploads.UploadJob(i, str(source), f"Band/{i}/1 Song.flac", 5)
                       for i in ("one", "two")])
    uploader.pause("two")
    run_until(lambda: uploader.blocked is not None, 15)
    dav.auth = None
    configure(window)
    run_until(lambda: "one" in window.uploads.sent.songs, 15)
    run_until(lambda: not window.uploads._busy(), 15)
    assert [(j.id, j.state) for j in uploader.jobs()] == [("two", "paused")]
    assert [p.parent.name for p in dav.root.rglob("*.flac")] == ["one"]


def button(widget, tooltip):
    return next(w for w in children(widget)
                if getattr(w, "get_tooltip_text", lambda: None)() == tooltip)


def test_a_song_twice_in_a_playlist_is_sent_once(ready):
    window = ready
    window.connection.account.download_on = "home"      # nothing runs
    window.offline.update_network()
    first, second = local_songs(window)
    menu, _group = collection_menu(window, [first, second, first])
    assert "Upload 2 songs to Server" in all_labels(menu)
    assert window.uploads.add([first, second, first]) == 2
    saved = uploads.Queue(window.offline.root / "uploads.json",
                          job_type=uploads.UploadJob)
    assert len(saved) == 2


def test_offline_mode_asks_and_sends_nothing(ready, dav):
    """Upload All stays in Preferences; the server is not asked."""
    window = ready
    run_until(lambda: window.local_online.latest is not None, 15)
    window.set_offline_mode(True)
    dialog = PreferencesDialog(window)
    toasts = []
    dialog.add_toast = toasts.append
    try:
        dialog.uploads.upload.emit("activated")
        run_until(lambda: toasts, 15)
        assert toasts[0].get_title().endswith("upload: Offline Mode is on")
        assert not window.uploads.uploader.jobs() and not dav.methods()
        assert dialog.uploads.upload.get_sensitive()
    finally:
        dialog.force_close()


def test_the_list_shows_why_and_tries_again(ready, dav):
    window = ready
    dav.read_only = True
    upload_all(window)
    run_until(lambda: [b.state for b in window.uploads.batches()] == [uploads.FAILING]
              and all(j.state == "failed" for j in window.uploads.uploader.jobs()), 15)
    dialog = PreferencesDialog(window)
    try:
        assert dialog.uploads.state.get_visible()
        page = DownloadedPage(dialog, window)
        assert page.get_title() == "Downloads and Uploads"
        assert "Uploads" in labels(page) and "Zero" in labels(page)
        # (An older PyGObject writes the status by its name.)
        assert any(x.startswith("Server error ") and x.endswith(" (0 of 2 songs)")
                   for x in labels(page))
        dav.read_only = False
        button(page, "Try Again").emit("clicked")
        run_until(lambda: len(window.uploads.sent.songs) == 2, 15)
        run_until(lambda: "2 songs uploaded, waiting for the server's scan"
                  in labels(page), 15)
    finally:
        dialog.force_close()


def test_an_upload_is_cancelled_and_brought_back(ready, dav):
    window = ready
    window.connection.account.download_on = "home"      # nothing runs
    window.offline.update_network()
    upload_all(window)
    run_until(lambda: len(window.uploads.uploader.jobs()) == 2, 15)
    [batch] = window.uploads.batches()
    window.uploads.pause(batch)
    cancelled = window.uploads.cancel(batch)
    assert not window.uploads.uploader.jobs()
    window.uploads.undo(cancelled)
    assert [b.state for b in window.uploads.batches()] == [uploads.PAUSE]


def test_a_refused_login_stops_the_uploads_until_it_is_repaired(ready, dav):
    from phosh_toolkit.http import basic_auth
    window = ready
    dav.auth = basic_auth("robin", "secret")
    upload_all(window)
    run_until(lambda: "Uploads are paused: The upload folder refused the login"
              in window.toasts_seen, 15)
    dialog = PreferencesDialog(window)
    try:
        form = dialog.upload_form
        assert form.address.get_text() == dav.url
        form.user.set_text("robin")
        form.password.set_text("secret")
        dialog.save.emit("clicked")
        run_until(lambda: len(window.uploads.sent.songs) == 2, 20)
        assert window.connection.store.load().upload_url == dav.url
        assert "secret" not in window.connection.store.path.read_text()
    finally:
        dialog.force_close()


def test_preferences_upload_all_and_refuse_a_bad_address(ready, dav):
    window = ready
    dialog = PreferencesDialog(window)
    try:
        assert not dialog.uploads.set_up.get_visible()
        dialog.uploads.upload.emit("activated")
        run_until(lambda: len(window.uploads.sent.songs) == 2, 15)
        run_until(lambda: dialog.uploads.state.get_visible() and
                  dialog.uploads.state.get_subtitle() == "2 of 2 songs on the server", 15)
        dialog.upload_form.address.set_text("ftp://example.org/music")
        dialog.save.emit("clicked")
        assert dialog.save.get_sensitive()      # nothing was asked or saved
        assert window.connection.account.upload_url == dav.url
    finally:
        dialog.force_close()


def test_uploads_go_on_after_a_restart(ready, dav):
    window = ready
    window.connection.account.download_on = "home"
    window.offline.update_network()
    upload_all(window)
    run_until(lambda: len(window.uploads.uploader.jobs()) == 2, 15)
    window.connection.account.download_on = "any"
    window.show_library()       # another Uploads on the same files
    run_until(lambda: len(window.uploads.sent.songs) == 2, 15)
