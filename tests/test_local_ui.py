"""Local music through the real widgets (docs/local-music.md): Music
Folders in Preferences, the songs in the phone's pages next to the
downloads, and playing a file from a folder. Needs a display."""
import os

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

from local_files import make  # noqa: E402
from nauta.preferences import PreferencesDialog  # noqa: E402
from test_library_ui import all_labels, window  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("quiet")


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "Card"
    (root / "Zed/Zero").mkdir(parents=True)
    make(str(root / "Zed/Zero/01 Nothing.flac"), seconds=3, title="Nothing",
         artist="Zed", album="Zero", track_number=1)
    make(str(root / "Zed/Zero/02 Less.flac"), seconds=3, title="Less",
         artist="Zed", album="Zero", track_number=2)
    return root


def add_folder(window, folder):
    local = window.local
    local.folders.add(str(folder))
    local.folders_changed()
    run_until(lambda: local.has_songs() and not local.scanning, 60)


def test_music_folders_are_in_the_preferences_and_saved(window, folder):
    dialog = PreferencesDialog(window)
    try:
        group = dialog.music
        assert group is not None and group.get_title() == "Music Folders"
        window.local.folders.add(str(folder))
        group.emit("changed")
        assert window.connection.store.load().music_folders == [str(folder)]
        run_until(lambda: window.local.has_songs(), 60)
    finally:
        dialog.force_close()


def test_the_phones_pages_show_local_music_and_it_plays(window, folder):
    add_folder(window, folder)
    window.main.downloaded.set_active(True)
    view = window.main.views["albums"]
    run_until(lambda: view.get_visible_child_name() == "content")
    assert [e.data["name"] for e in view.store] == ["Zero"]
    assert view.store[0].data["local"]
    # Search finds the songs, and the song plays from its file.
    songs = window.library.search("less")["song"]
    assert [s["title"] for s in songs] == ["Less"]
    window.player.play(songs, 0)
    run_until(lambda: window.player.position > 0.3, 15)
    assert window.player.media is not None
    # Without the toggle the server's albums are shown, not the local ones.
    window.main.downloaded.set_active(False)
    run_until(lambda: view.get_visible_child_name() == "content")
    assert "Zero" not in [e.data["name"] for e in view.store]


def test_a_finished_scan_updates_the_phones_view(window, folder):
    window.main.downloaded.set_active(True)
    view = window.main.views["albums"]
    run_until(lambda: view.get_visible_child_name() == "content")
    assert len(view.store) == 0 or "Zero" not in [e.data["name"] for e in view.store]
    add_folder(window, folder)
    run_until(lambda: "Zero" in [e.data["name"] for e in view.store], 15)


# --- what the server can't do for a file only on the phone ----------------------

def test_a_local_song_has_no_like_playlist_radio_or_server_links(window, folder):
    from nauta.actions import SongActions
    add_folder(window, folder)
    local = next(iter(window.local.songs.values()))
    menu, group = SongActions(window).song_menu(local, 0)
    labels = all_labels(menu)
    assert "Play Next" in labels and "Add to Queue" in labels
    for gone in ("Add to Liked Songs", "Add to Playlist…", "Song Radio",
                 "Go to Album", "Go to Artist"):
        assert gone not in labels
    assert not group.has_action("like") and not group.has_action("radio")
    # A server song still has them.
    server = {"id": "tr-1", "title": "S", "albumId": "al-1", "artistId": "ar-1"}
    menu, group = SongActions(window).song_menu(server, 0)
    assert {"Add to Liked Songs", "Add to Playlist…", "Song Radio"} <= \
        set(all_labels(menu))


def test_a_local_album_page_has_no_like_download_or_radio(window, folder):
    from nauta import actions, favourites
    from nauta.offline_button import album_button
    add_folder(window, folder)
    album = next(iter(window.local.albums.values()))
    songs = [s for s in window.local.songs.values() if s["albumId"] == album["id"]]
    like = actions.like_button(window, favourites.ALBUM, album)
    assert not like.get_sensitive()
    assert like.get_tooltip_text() == "Only on this phone, can't be liked yet"
    assert not album_button(window, album, songs).get_visible()
    menu, _group = actions.collection_menu(window, songs, favourites.ALBUM, album)
    labels = all_labels(menu)
    assert "Play Next" in labels
    assert not {"Add to Playlist…", "Album Radio", "Go to Artist"} & set(labels)


def test_a_local_album_opens_online_from_the_phone_and_now_playing_cant_like(
        window, folder):
    add_folder(window, folder)
    album = next(iter(window.local.albums.values()))
    window.show_album({"id": album["id"], "name": album["name"]})
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    assert [s["title"] for s in page.album["song"]] == ["Nothing", "Less"]
    songs = page.album["song"]
    window.player.play(songs, 0)
    run_until(lambda: window.player.position > 0.2, 15)
    window.show_now_playing()
    now = visible(window)
    assert not now.like.get_sensitive()
    assert now.like.get_tooltip_text() == "Only on this phone, can't be liked yet"
