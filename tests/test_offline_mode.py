"""Offline Mode, the Downloaded filter and playing without the server,
through the real widgets against the demo server (docs/offline.md).
Needs a display."""
import os

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from phosh_toolkit.router import OFFLINE  # noqa: E402

from nauta import offline, offline_sync, settings  # noqa: E402
from nauta.demo_local import make  # noqa: E402
from nauta.offline_store import LIKED, LIKED_ID  # noqa: E402
from test_library_ui import ALBUM, open_album, window  # noqa: E402,F401
from test_local_ui import add_folder  # noqa: E402
from test_offline_ui import children, unmetered  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("quiet")

OTHER = "al-35ec1c7d08e6d8f9336e"       # Salt and Static, never downloaded


def download_album(window, page):
    page.download.emit("clicked")
    run_until(lambda: window.offline.status("album", ALBUM)[0] == offline.FINISHED, 30)
    # Cover and lyrics follow each song.
    run_until(lambda: all(window.offline.extras.lyrics_path(s["id"]).exists()
                          for s in page.album["song"]), 30)


def albums_shown(window):
    view = window.main.views["albums"]
    run_until(lambda: view.get_visible_child_name() == "content")
    return [e.data["name"] for e in view.store]


def test_offline_mode_uses_no_network_and_plays_downloads(window, demo):
    page = open_album(window)
    songs = page.album["song"]
    download_album(window, page)
    window.nav.pop_to_page(window.main)
    assert len(albums_shown(window)) > 1

    window.set_offline_mode(True)
    assert window.connection.state == OFFLINE
    assert settings.Store().load().offline_mode      # kept across restarts
    banner = window.main.banner
    assert banner.get_revealed() and banner.get_button_label() == "Go Online"
    assert banner.get_title() == "Offline Mode · Playing downloads"
    demo.requests.clear()

    # The albums are the downloaded ones, with their covers, and nothing
    # is asked of the server.
    window.main.views["albums"].load()
    assert albums_shown(window) == ["Low Tide"]
    assert not window.main.sort_button.get_visible()
    assert window.main.downloaded.get_active() and not window.main.downloaded.get_sensitive()
    window.show_view(1)
    view = window.main.views["artists"]
    run_until(lambda: view.get_visible_child_name() == "content")
    window.show_view(2)
    view = window.main.views["playlists"]
    run_until(lambda: view.get_visible_child_name() == "content")

    # Search finds what is on the phone, and new music can't be found.
    window.show_search()
    search = window.main.views["search"]
    search.search("morning swell")
    run_until(lambda: search.stack.get_visible_child_name() == "results")
    assert not search.find.get_sensitive()
    assert search.find.get_tooltip_text() == "Not available offline"
    assert not search._find_row.get_sensitive()
    assert search._find_row.get_subtitle() == "Not available offline"

    # The album page, a song from the phone, the lyrics and the cover.
    window.show_album({"id": ALBUM})
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content")
    window.player.play(songs, 0)
    run_until(lambda: window.player.position > 0.3, 15)
    window.show_lyrics()
    lyrics = visible(window)
    run_until(lambda: lyrics.stack.get_visible_child_name() == "lyrics")
    # A cover size never loaded before comes from the cover saved with the song.
    covers = []
    window.covers.load(page.album["coverArt"], 77, covers.append)
    run_until(lambda: covers)
    assert covers[0] is not None
    assert demo.requests == []

    # Turning it off brings the server back.
    window.set_offline_mode(False)
    run_until(lambda: window.connection.state != OFFLINE
              and window.connection.state != "connecting", 15)
    assert not window.connection.account.offline_mode
    assert not window.main.banner.get_revealed()
    window.nav.pop_to_page(window.main)
    window.main.views["albums"].load()
    assert len(albums_shown(window)) > 1


def test_a_downloaded_album_with_extra_files_shows_once(window, demo, tmp_path):
    """#226: in the albums offline and with On This Phone, and its page
    lists the download and the file the server lacks."""
    folder = tmp_path / "Card"
    folder.mkdir()
    make(str(folder / "07.flac"), seconds=1, title="Sea Glass (Demo)",
         artist="Harbour Lights", album="Low Tide", track_number=7)
    page = open_album(window)
    download_album(window, page)
    window.nav.pop_to_page(window.main)
    add_folder(window, folder)
    window.main.downloaded.set_active(True)
    run_until(lambda: albums_shown(window) == ["Low Tide"], 15)
    window.set_offline_mode(True)
    window.main.views["albums"].load()
    assert albums_shown(window) == ["Low Tide"]
    window.show_album(window.main.views["albums"].store[0].data)
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content")
    songs = page.album["song"]
    assert len(songs) == 7 and songs[-1]["title"] == "Sea Glass (Demo)"
    assert all(window.offline.playable(s["id"]) for s in songs)


def test_likes_made_offline_are_there_after_a_restart(window, demo):
    """The app starts without the server: a like and an unlike of downloaded
    songs show in Liked Songs and on the star, and still do after another
    such start, while they wait in the outbox (#166)."""
    page = open_album(window)
    liked, unliked = page.album["song"][:2]
    demo.starred -= {s["id"] for s in page.album["song"]}
    demo.starred.add(unliked["id"])
    download_album(window, page)
    found = window.connection.api.starred()
    window.offline.download(LIKED, LIKED_ID, offline_sync.liked(found))
    run_until(lambda: window.offline.status(LIKED, LIKED_ID)[0]
              == offline.FINISHED, 60)

    def start():
        # As in a new process: no answer of the server from before.
        window.favourites.ids, window.favourites.loaded = set(), False
        window.show_library()

    def shown():
        window.show_liked()
        page = visible(window)
        run_until(lambda: page.stack.get_visible_child_name() == "content")
        return {s["id"] for s in page.songs}
    window.set_offline_mode(True)
    start()
    before = shown()
    assert unliked["id"] in before and liked["id"] not in before
    window.favourites.set_liked("song", liked, True)
    window.favourites.set_liked("song", unliked, False)
    after = before - {unliked["id"]} | {liked["id"]}
    for restart in (False, True):
        if restart:
            start()
        assert shown() == after
        assert window.favourites.liked(liked)
        assert not window.favourites.liked(unliked)
    assert unliked["id"] in demo.starred and liked["id"] not in demo.starred

    window.set_offline_mode(False)
    run_until(lambda: liked["id"] in demo.starred
              and unliked["id"] not in demo.starred, 15)


def test_songs_not_on_the_phone_are_greyed_out_and_skipped(window, demo):
    page = open_album(window)          # not downloaded
    window.set_offline_mode(True)
    run_until(lambda: page.list.get_row_at_index(0).has_css_class("dimmed"))
    for row in (page.list.get_row_at_index(i) for i in range(3)):
        assert not row.get_activatable()
        assert row.get_tooltip_text() == "Not downloaded"
    window.player.play(page.album["song"])
    assert window.player.song is None
    assert window.toasts_seen[-1] == "Can't play this song: None of these songs is downloaded"
    assert not [r for r in demo.requests if "/rest/stream" in r[1]]
    # Back online the rows are as before.
    window.set_offline_mode(False)
    run_until(lambda: not page.list.get_row_at_index(0).has_css_class("dimmed"), 15)
    assert page.list.get_row_at_index(0).get_activatable()


def test_the_downloaded_filter_shows_only_what_is_on_the_phone(window, demo):
    page = open_album(window)
    download_album(window, page)
    window.nav.pop_to_page(window.main)
    everything = albums_shown(window)
    assert len(everything) > 1
    toggle = window.main.downloaded
    assert toggle.get_sensitive() and not toggle.get_active()
    # A filter, not the Download action's arrow (#128).
    assert toggle.get_icon_name() != "folder-download-symbolic"
    assert toggle.get_tooltip_text() == "Show Downloaded Only"

    demo.requests.clear()
    toggle.set_active(True)
    assert albums_shown(window) == ["Low Tide"]
    assert not [r for r in demo.requests if "getAlbumList2" in r[1]]
    toggle.set_active(False)
    run_until(lambda: len(albums_shown(window)) == len(everything), 15)

    # Liked Songs and search have the same toggle.
    window.show_liked()
    liked = visible(window)
    run_until(lambda: liked.stack.get_visible_child_name() == "content")
    everyone = len(liked.songs)
    liked.downloaded.set_active(True)
    run_until(lambda: len(liked.songs) < everyone, 15)
    assert all(window.offline.downloaded(s["id"]) for s in liked.songs)
    window.nav.pop()

    window.show_search()
    search = window.main.views["search"]
    window.main.downloaded.set_active(True)
    search.search("a")
    run_until(lambda: search.stack.get_visible_child_name() in ("results", "empty"))
    assert not [r for r in demo.requests if "search3" in r[1]]


def test_the_connection_lost_shows_the_phone_with_a_banner(window, demo):
    page = open_album(window)
    download_album(window, page)
    window.nav.pop_to_page(window.main)
    # Neither address answers.
    window.connection.state = "connecting"
    window.connection.error = None
    window.connection._set_state(OFFLINE)
    assert window.main.banner.get_title() == "Offline · Playing downloads"
    assert window.main.banner.get_button_label() == "Try Again"
    window.main.views["albums"].load()
    assert albums_shown(window) == ["Low Tide"]
    # Offline Mode turned on now: the banner says so.
    window.set_offline_mode(True)
    assert window.main.banner.get_title() == "Offline Mode · Playing downloads"
    toggle = window.main.downloaded
    assert toggle.get_active() and not toggle.get_sensitive()
    assert toggle.get_tooltip_text() == "Show Downloaded Only"
    assert window.main.banner.get_button_label() == "Go Online"


def test_offline_mode_stops_youtube_music_searches(window, demo, monkeypatch):
    from nauta.metube import YOUTUBE_MUSIC
    asked, answers = [], []
    dl = window.downloads
    monkeypatch.setattr(dl.youtube_music, "search", lambda *a: asked.append(a))
    monkeypatch.setattr(dl.youtube_music, "playlist_url", lambda *a: asked.append(a))
    window.set_offline_mode(True)
    dl.search("tide", YOUTUBE_MUSIC, "albums", lambda r, e: answers.append(e))
    dl.browse("https://music.youtube.com/browse/x", lambda r, e: answers.append(e))
    run_until(lambda: len(answers) == 2)
    assert all(e is not None and e.kind == "network" for e in answers)
    assert asked == []


def test_the_phone_lists_every_album_past_one_page(window, demo, monkeypatch):
    from nauta import library
    page = open_album(window)
    download_album(window, page)
    window.nav.pop_to_page(window.main)
    window.show_album({"id": OTHER})
    other = visible(window)
    run_until(lambda: other.stack.get_visible_child_name() == "content")
    other.download.emit("clicked")
    run_until(lambda: window.offline.status("album", OTHER)[0] == offline.FINISHED, 30)
    window.nav.pop_to_page(window.main)
    monkeypatch.setattr(library, "PAGE", 1)
    window.main.downloaded.set_active(True)
    run_until(lambda: len(albums_shown(window)) == 2, 15)


def test_an_older_answer_never_replaces_a_newer_one(window, monkeypatch):
    asked = []
    monkeypatch.setattr(window, "read", lambda method, done, *a, **k: asked.append(done))
    view = window.main.views["artists"]
    view.load()
    view.load()
    asked[-1]([{"id": "ar-new", "name": "New"}], None)
    asked[-2]([{"id": "ar-old", "name": "Old"}], None)
    assert len(list(view)) == 2         # loading and one content
    window.show_album({"id": ALBUM})
    album = visible(window)
    album.reload()
    asked[-1]({"id": ALBUM, "name": "New", "song": []}, None)
    asked[-2]({"id": ALBUM, "name": "Old", "song": []}, None)
    assert album.album["name"] == "New"
    # A search answered after the entry was cleared stays away.
    window.show_search()
    search = window.main.views["search"]
    search.search("tide")
    search.search("")
    asked[-1]({"song": [], "album": [], "artist": []}, None)
    assert search.stack.get_visible_child_name() == "start"


def test_an_artist_page_offline_says_what_needs_the_server(window, demo):
    from nauta.artist import NOT_OFFLINE
    page = open_album(window)
    download_album(window, page)
    window.set_offline_mode(True)
    window.show_artist({"id": page.album["artistId"]})
    artist = visible(window)
    run_until(lambda: artist.stack.get_visible_child_name() == "content")
    assert not artist.radio.get_sensitive()
    assert artist.radio.get_tooltip_text() == NOT_OFFLINE
    assert [w for w in children(artist) if w.get_tooltip_text() == NOT_OFFLINE]
