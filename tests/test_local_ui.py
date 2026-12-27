"""Local music through the real widgets (docs/local-music.md): Music
Folders in Preferences, the songs in the phone's pages next to the
downloads, and playing a file from a folder. Needs a display."""
import os
import threading

import pytest

from conftest import run_until, visible

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

from nauta.demo_local import make  # noqa: E402
from nauta.liked import LikedPage  # noqa: E402
from nauta.local_handover import make_waiting  # noqa: E402
from nauta.local_merge import MERGED  # noqa: E402
from nauta.preferences import PreferencesDialog  # noqa: E402
from test_library_ui import all_labels, window  # noqa: E402,F401
from test_offline_settings_ui import labels  # noqa: E402

pytestmark = pytest.mark.usefixtures("quiet")

LOW_TIDE = "al-195308cfb6d233b94d9b"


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
    # Without the toggle the server's albums are shown, the album only
    # on the phone after them (newest first), once the server's lists are
    # there (read in the background, #134).
    window.main.downloaded.set_active(False)
    run_until(lambda: view.get_visible_child_name() == "content"
              and len(view.store) > 1 and view.store[-1].data.get(MERGED), 15)
    albums = [e.data for e in view.store]
    assert albums[-1]["name"] == "Zero" and albums[-1].get(MERGED)
    assert not any(a.get(MERGED) for a in albums[:-1])


def test_a_servers_album_plays_its_files_and_shows_the_extra_ones(window, tmp_path):
    folder = tmp_path / "Music"
    folder.mkdir()
    make(str(folder / "01.flac"), seconds=3, title="Morning Swell",
         artist="Harbour Lights", album="Low Tide", track_number=1,
         musicbrainz_trackid="rec-lowtide-1")
    make(str(folder / "07.flac"), seconds=3, title="Sea Glass (Demo)",
         artist="Harbour Lights", album="Low Tide", track_number=7)
    add_folder(window, folder)
    window.show_album({"id": LOW_TIDE, "name": "Low Tide"})
    page = visible(window)
    # The page may show the server's six songs first: its lists are read in
    # the background, and the bonus track comes with them (#149).
    run_until(lambda: len(page.album.get("song") or []) == 7, 15)
    assert page.stack.get_visible_child_name() == "content"
    titles = [s["title"] for s in page.album["song"]]
    assert titles[0] == "Morning Swell" and titles[-1] == "Sea Glass (Demo)"
    assert len(titles) == 7
    first = page.album["song"][0]
    assert not first.get("local") and window.offline.downloaded(first["id"])
    assert window.offline.uri(first["id"]).endswith("01.flac")
    # The song stays the server's: plays and likes go there.
    assert first["id"] in window.local.aliases


def test_a_local_id_of_what_the_server_has_opens_the_servers_page(
        window, demo, tmp_path):
    """Online, Go to Album and Go to Artist of a file: the whole album and
    artist, not only what the phone holds of them (#226)."""
    folder = tmp_path / "Music"
    folder.mkdir()
    make(str(folder / "07.flac"), seconds=1, title="Sea Glass (Demo)",
         artist="Harbour Lights", album="Low Tide", track_number=7)
    add_folder(window, folder)
    window.show_album({"id": LOW_TIDE, "name": "Low Tide"})
    run_until(lambda: window.local_online.latest is not None, 15)
    song = next(iter(window.local.songs.values()))
    answers = []
    for method, item_id in (("album", song["albumId"]), ("artist", song["artistId"])):
        window.read(method, lambda *a: answers.append(a), item_id)
        run_until(lambda: answers, 15)
        result, error = answers.pop()
        assert error is None and not result["id"].startswith("local")
        if method == "album":
            assert result["id"] == LOW_TIDE and len(result["song"]) == 7
        else:
            assert {a["id"] for a in result["album"]} == {
                i for i, a in demo.albums.items() if a["artistId"] == result["id"]}
    # Gone from the server since its lists were read: the phone's page.
    window.local_online.latest.album_ids[song["albumId"]] = "al-gone"
    window.read("album", lambda *a: answers.append(a), song["albumId"])
    run_until(lambda: answers, 15)
    result, error = answers.pop()
    assert error is None and [s["id"] for s in result["song"]] == [song["id"]]


def test_a_finished_scan_updates_the_phones_view(window, folder):
    window.main.downloaded.set_active(True)
    view = window.main.views["albums"]
    run_until(lambda: view.get_visible_child_name() == "content")
    assert len(view.store) == 0 or "Zero" not in [e.data["name"] for e in view.store]
    add_folder(window, folder)
    run_until(lambda: "Zero" in [e.data["name"] for e in view.store], 15)


# --- what a file only on the phone can do (docs/local-music.md#hand-over) -------

def test_a_local_song_can_be_liked_and_put_in_a_playlist_but_has_no_radio(
        window, folder):
    from nauta.actions import SongActions
    add_folder(window, folder)
    local = next(iter(window.local.songs.values()))
    menu, group = SongActions(window).song_menu(local, 0)
    labels = all_labels(menu)
    assert {"Play Next", "Add to Queue", "Add to Liked Songs",
            "Add to Playlist…"} <= set(labels)
    for gone in ("Song Radio", "Go to Album", "Go to Artist"):
        assert gone not in labels
    assert group.has_action("like") and not group.has_action("radio")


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
    assert "Play Next" in labels and "Add to Playlist…" in labels
    assert not {"Album Radio", "Go to Artist"} & set(labels)


def test_a_local_song_liked_in_now_playing_is_in_liked_songs(window, folder):
    from nauta import offline_button
    add_folder(window, folder)
    album = next(iter(window.local.albums.values()))
    window.show_album({"id": album["id"], "name": album["name"]})
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    assert [s["title"] for s in page.album["song"]] == ["Nothing", "Less"]
    window.player.play(page.album["song"], 0)
    run_until(lambda: window.player.position > 0.2, 15)
    window.show_now_playing()
    now = visible(window)
    assert now.like.get_sensitive()
    now.like.emit("clicked")
    song = window.player.song
    assert window.favourites.liked(song) and window.local_state.liked(song["id"])
    mark = offline_button.mark(window, song["id"])
    assert mark.get_visible() and mark.get_tooltip_text() == "Only on this phone"
    window.show_liked()
    liked = visible(window)
    run_until(lambda: liked.stack.get_visible_child_name() == "content", 15)
    assert "Nothing" in [s["title"] for s in liked.songs]


def test_a_playlist_keeps_local_entries_in_their_place(window, folder):
    from nauta import playlist_edit
    add_folder(window, folder)
    nothing = next(s for s in window.local.songs.values() if s["title"] == "Nothing")
    playlist = {"id": "pl-commute", "name": "Commute"}
    playlist_edit.add_local(window, playlist, [nothing])
    run_until(lambda: window.local_state.count("pl-commute") == 1, 15)
    window.show_playlist(playlist)
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    assert page.songs[-1]["title"] == "Nothing"
    assert "1 song only on this phone" in "\n".join(labels(page))
    # Moved to the top: kept on the phone, the server's order unchanged.
    server = [s["id"] for s in page.songs[:-1]]
    page._moved(len(page.songs) - 1, 0)
    run_until(lambda: page.stack.get_visible_child_name() == "content"
              and page.songs[0]["title"] == "Nothing", 15)
    assert [s["id"] for s in page.songs[1:]] == server
    # Removed with Undo.
    page._remove(0)
    assert window.local_state.count("pl-commute") == 0
    window.undos["Removed “Nothing”"]()
    assert window.local_state.count("pl-commute") == 1


def test_a_local_song_added_with_a_server_song_stays_before_it(
        window, folder, demo):
    from nauta import playlist_edit
    from test_library_ui import wait_for_list
    add_folder(window, folder)
    nothing = next(s for s in window.local.songs.values() if s["title"] == "Nothing")
    commute = demo._find_playlist("pl-commute")
    last = commute["entries"][-1]
    song = next(s for s in demo.library["songs"] if s["id"] not in commute["entries"])
    dialog = playlist_edit.choose_playlist(window, [nothing, song])
    listbox = wait_for_list(dialog).get_visible_child().get_child() \
        .get_child().get_child()
    row = listbox.get_first_child()
    while "Commute" not in (row.get_title() or ""):
        row = row.get_next_sibling()
    row.emit("activated")
    run_until(lambda: commute["entries"][-1] == song["id"], 15)
    # Read before the server's song was added: local entry, then the song.
    assert [e["after"] for e in window.local_state.entries["pl-commute"]] == [last]


def test_only_local_likes_are_not_an_empty_liked_songs_page(window, folder):
    add_folder(window, folder)
    window.favourites.ids.clear()
    window.favourites.loaded = True
    nothing = next(s for s in window.local.songs.values() if s["title"] == "Nothing")
    window.favourites.set_liked("song", nothing, True)
    page = LikedPage(window)
    shown = "\n".join(labels(page.build({"song": [], "album": [], "artist": []})))
    assert "Nothing" in shown and "Nothing Liked Yet" not in shown


@pytest.fixture
def swell(window, tmp_path):
    """A file of a song the server has too."""
    folder = tmp_path / "Music"
    folder.mkdir()
    make(str(folder / "01.flac"), seconds=3, title="Morning Swell",
         artist="Harbour Lights", album="Low Tide", track_number=1,
         musicbrainz_trackid="rec-lowtide-1")
    add_folder(window, folder)
    return next(iter(window.local.songs.values()))


def test_what_waits_is_handed_over_when_the_server_has_the_song(
        window, demo, swell):
    local = swell
    window.favourites.set_liked("song", local, True)
    window.local_state.play(local, at=1234)
    window.local_state.add("pl-commute", [local], None)
    # A server page read online looks for the waiting song, once the
    # server's lists are there (a page read before does not).
    run_until(lambda: window.local_online.latest is not None, 15)
    window.show_album({"id": LOW_TIDE, "name": "Low Tide"})
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    server_id = page.album["song"][0]["id"]
    run_until(lambda: not window.local_state.pending, 15)
    run_until(lambda: server_id in window.favourites.ids, 15)
    playlist = next(p for p in demo.playlists if p["id"] == "pl-commute")
    run_until(lambda: playlist["entries"][:1] == [server_id], 15)


def on_server(window, demo):
    return next(s for s in demo.library["songs"] if s["title"] == "Morning Swell")


def test_an_open_playlist_shows_the_song_handed_over(window, demo, swell):
    from nauta.local_handover import hand_over
    window.local_state.add("pl-commute", [swell], None)
    song = on_server(window, demo)
    window.show_playlist({"id": "pl-commute", "name": "Commute"})
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    hand_over(window, {swell["id"]: song})
    run_until(lambda: page.songs[0]["id"] == song["id"], 15)


def test_many_plays_are_handed_over_with_one_write(window, demo, swell, monkeypatch):
    """The plays of months without a server: a write for each of them held
    up the window for seconds."""
    from nauta.local_handover import hand_over
    from nauta.outbox import Outbox
    from nauta.play_history import History, now_ms
    song, now, state = on_server(window, demo), now_ms(), window.local_state
    history = window.offline.smart.history
    before = len(history.songs.get(song["id"], {"plays": ()})["plays"])
    for n in range(120):
        state.play(swell, at=now - n)
    kept, writes = [], []
    monkeypatch.setattr(window.sender, "flush", lambda: None)
    monkeypatch.setattr(Outbox, "save", lambda box: kept.append(len(box.entries)))
    monkeypatch.setattr(History, "save", lambda h: writes.append(h))
    hand_over(window, {swell["id"]: song})
    entries = window.sender.outbox.entries
    assert kept == [120] and writes == [history]
    assert {(e["song"], e["time"]) for e in entries} == \
        {(song["id"], now - n) for n in range(120)}
    assert len(history.songs[song["id"]]["plays"]) == before + 120
    assert not state.plays
    monkeypatch.undo()
    window.sender.flush()
    run_until(lambda: not window.sender.outbox.entries, 15)


def test_what_the_server_does_not_take_waits_again(window, demo, swell):
    from nauta.api import SubsonicError
    from nauta.local_handover import hand_over
    state, api = window.local_state, window.connection.api
    song = on_server(window, demo)
    window.favourites.ids.discard(song["id"])
    asked = []

    def refuse(*args, **kwargs):
        asked.append(args)
        raise SubsonicError("no", kind="server")
    window.favourites.set_liked("song", swell, True)
    state.add("pl-commute", [swell], None)
    api.star = api.set_playlist_songs = refuse
    try:
        hand_over(window, {swell["id"]: song})
        # Nothing of the playlist is taken before it was read.
        assert state.count("pl-commute") == 1 and not state.likes
        run_until(lambda: len(asked) == 2 and state.count("pl-commute") == 1
                  and state.liked(swell["id"]), 15)
    finally:
        del api.star, api.set_playlist_songs
    assert not window.favourites.liked(song)


def marks(widget):
    from test_offline_settings_ui import children
    return [w for w in children(widget)
            if w.get_tooltip_text() == "Only on this phone"]


def rows(dialog):
    from test_library_ui import wait_for_list
    row = wait_for_list(dialog).get_visible_child().get_child() \
        .get_child().get_child().get_first_child()
    found = {}
    while row is not None:
        found[row.get_title()] = row
        row = row.get_next_sibling()
    return found


def phone_playlist(window, songs, name="Mix"):
    """A playlist made in the dialog, its page open."""
    from nauta import playlist_edit
    assert "New Playlist…" in rows(playlist_edit.choose_playlist(window, songs))
    alert = playlist_edit.new_playlist(window, songs, window.show_playlist)
    alert.entry.set_text(name)
    alert.emit("response", "ok")


def test_a_playlist_of_only_local_songs_stays_until_the_server_has_one(
        window, demo, swell, folder):
    from nauta.local_handover import hand_over
    window.local.folders.add(str(folder))
    window.local.folders_changed()
    run_until(lambda: len(window.local.songs) == 3, 60)
    by_title = {s["title"]: s for s in window.local.songs.values()}
    before = len(demo.playlists)
    phone_playlist(window, [by_title["Nothing"], swell, by_title["Less"]])
    page = visible(window)
    old = page.playlist["id"]
    assert window.toasts_seen[-1] == "Added to “Mix”, only on this phone"
    # Listed with the mark, next to the server's.
    window.main.views["playlists"].load()
    view = window.main.views["playlists"]
    run_until(lambda: view.get_visible_child_name() == "content", 15)
    assert {"Commute", "Mix"} <= set(labels(view))
    assert len(marks(view)) == 1
    assert len(demo.playlists) == before

    song = on_server(window, demo)
    hand_over(window, {swell["id"]: song})
    run_until(lambda: len(demo.playlists) == before + 1, 15)
    made = demo.playlists[-1]
    assert made["name"] == "Mix" and made["entries"] == [song["id"]]
    # The open page goes on with the server's playlist, the others stay in
    # their place.
    run_until(lambda: page.playlist["id"] == made["id"] and page.server_playlist
              and [s["title"] for s in page.songs]
              == ["Nothing", "Morning Swell", "Less"], 15)
    assert "2 songs only on this phone" in "\n".join(labels(page))
    assert not window.local_state.playlists
    # A dialog opened before finds it too.
    from nauta import playlist_edit
    playlist_edit.rename_playlist(window, {"id": old, "name": "Mix"}) \
        .emit("response", "ok")
    run_until(lambda: not window.sender.outbox.entries and made["name"] == "Mix", 15)


def test_the_page_of_a_phone_playlist_has_the_cover_of_its_row(window, demo, swell):
    song = {**swell, "coverArt": "local-cover:x"}
    playlist = window.local_state.create("Mix", [swell, song])
    window.show_playlist(playlist)
    shown, = window.local_state.phone_playlists()
    assert shown["coverArt"] == visible(window).playlist["coverArt"] == "local-cover:x"


def test_songs_found_while_the_playlist_is_made_follow(window, demo, folder):
    """Uploads reach the server one after the other."""
    from nauta.local_handover import hand_over
    add_folder(window, folder)
    nothing, less = sorted(window.local.songs.values(), key=lambda s: -len(s["title"]))
    first, second = demo.library["songs"][:2]
    window.local_state.create("Mix", [nothing, less])
    before = len(demo.playlists)
    hand_over(window, {less["id"]: second})
    hand_over(window, {nothing["id"]: first})
    run_until(lambda: len(demo.playlists) == before + 1 and
              demo.playlists[-1]["entries"] == [first["id"], second["id"]], 15)
    run_until(lambda: not window.local_state.pending, 15)
    assert len(demo.playlists) == before + 1


def test_the_page_does_not_empty_the_playlist_just_made(window, demo, swell):
    """A row moved after the server made the playlist, before the page read
    it again: the server's songs are still its songs."""
    from nauta.local_handover import hand_over
    song = on_server(window, demo)
    other = next(s for s in demo.library["songs"] if s["title"] != "Morning Swell")
    state = window.local_state
    playlist = state.create("Mix", [swell])
    window.show_playlist(playlist)
    page = visible(window)
    state.append(playlist["id"], [other])
    page.reload()
    page.fetch = lambda: None       # the answer is still to come
    hand_over(window, {swell["id"]: song})
    run_until(lambda: not state.playlists, 15)
    made = demo.playlists[-1]
    assert made["entries"] == [song["id"], other["id"]]
    page._moved(1, 0)
    run_until(lambda: made["entries"] == [other["id"], song["id"]], 15)


class Held:
    """The server's playlist saves (set_playlist_songs), held until go()
    before they reach the server, or (`answer`) with only the answer held."""

    def __init__(self, window, answer=False):
        self.api, self.answer = window.connection.api, answer
        self.calls, self._go = [], threading.Event()

    def __enter__(self):
        save = self.api.set_playlist_songs

        def held(*args):
            result = save(*args) if self.answer else None
            self.calls.append(args)
            self._go.wait(15)
            return result if self.answer else save(*args)
        self.api.set_playlist_songs = held
        return self

    def go(self):
        self._go.set()

    def __exit__(self, *_):
        self.go()
        del self.api.set_playlist_songs


def no_search(window):
    """The app does not look for the songs on the server itself: the test
    hands them over when it wants to."""
    window.local_online._found = None


def answered(window, playlist_id):
    """Wait until what the pages asked before was answered too."""
    for _ in range(3):
        reads = []
        window.read("playlist", lambda *answer: reads.append(answer), playlist_id)
        run_until(lambda: reads, 15)


def test_a_page_read_during_the_hand_over_keeps_the_song(window, demo, swell):
    """The song left the phone's entries and is on its way into the server's
    playlist (#167): not missing on an open page, nor on one opened now."""
    from nauta.local_handover import hand_over
    no_search(window)
    window.local_state.add("pl-commute", [swell], None)
    song = on_server(window, demo)
    window.show_playlist({"id": "pl-commute", "name": "Commute"})
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    ids = [s["id"] for s in page.songs]
    after = [song["id"], *ids[1:]]
    assert ids[0] == swell["id"]
    with Held(window) as held:
        hand_over(window, {swell["id"]: song})
        run_until(lambda: held.calls, 15)
        page.reload()
        window.show_playlist({"id": "pl-commute", "name": "Commute"})
        opened = visible(window)
        answered(window, "pl-commute")
        # The open page shows the song in its place at once (#193).
        assert [s["id"] for s in page.songs] == after
        assert not hasattr(opened, "songs") or [s["id"] for s in opened.songs] == after
        held.go()
        run_until(lambda: [s["id"] for s in page.songs] == after, 15)
        run_until(lambda: opened.stack.get_visible_child_name() == "content", 15)
        assert [s["id"] for s in opened.songs] == after


def test_a_page_read_while_the_outbox_sends_shows_an_edit_once(window, demo, swell):
    """The server has the edit already, its answer is still to come."""
    no_search(window)
    song = on_server(window, demo)
    window.show_playlist({"id": "pl-commute", "name": "Commute"})
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    before = [s["id"] for s in page.songs]
    after = [song["id"], *before]
    with Held(window, answer=True) as held:
        window.sender.outbox.edit_playlist(
            {**page.playlist, "changed": None}, {"op": "insert", "index": 0, "song": song})
        window.sender.flush()
        run_until(lambda: held.calls, 15)
        page.reload()
        answered(window, "pl-commute")
        assert [s["id"] for s in page.songs] in (before, after)
        held.go()
        run_until(lambda: [s["id"] for s in page.songs] == after, 15)


def test_no_page_waits_for_an_edit_once_offline(window, demo, swell):
    """The connection is lost with an edit on its way: its answer may take
    as long as the request's timeout, the phone's version is there now."""
    from phosh_toolkit import router
    no_search(window)
    song = on_server(window, demo)
    commute = {"id": "pl-commute", "name": "Commute"}
    window.show_playlist(commute)
    page = visible(window)
    run_until(lambda: page.stack.get_visible_child_name() == "content", 15)
    before = [s["id"] for s in page.songs]
    state = window.connection.state

    def add():
        window.sender.edit_playlist(
            {**page.playlist, "changed": None},
            {"op": "insert", "index": 0, "song": song},
            lambda *_: window.playlists_changed())
    with Held(window) as held:
        add()
        run_until(lambda: held.calls, 15)
        window.show_playlist(commute)
        waiting = visible(window)
        assert waiting.stack.get_visible_child_name() == "loading"
        window.connection._set_state(router.OFFLINE)
        window.show_playlist(commute)
        opened = visible(window)
        for new in (waiting, opened):
            run_until(lambda n=new: n.stack.get_visible_child_name() != "loading", 5)
        # A second edit, made offline, shows at once on the open page, with
        # the one on its way.
        add()
        run_until(lambda: [s["id"] for s in page.songs]
                  == [song["id"], song["id"], *before], 5)
        window.connection._set_state(state)
        held.go()
        run_until(lambda: [s["id"] for s in page.songs]
                  == [song["id"], song["id"], *before], 15)


def test_signing_out_while_a_playlist_is_read_drops_its_answer(window):
    """The server refused the login: the window closed the library, and the
    sender with it, before the page gets its answer."""
    window.show_playlist({"id": "pl-commute", "name": "Commute"})
    page = visible(window)
    window.connection.emit("signed-out")
    assert window.sender is None
    page._fetched(page._fetches, None, "refused")
    assert page.stack.get_visible_child_name() == "loading"


def test_a_song_found_while_the_playlist_is_made_keeps_its_place(window, demo, swell):
    """It follows a song the server gets a moment later."""
    from nauta.local_handover import hand_over
    no_search(window)
    song = on_server(window, demo)
    first, second = [s for s in demo.library["songs"] if s["id"] != song["id"]][:2]
    state, api = window.local_state, window.connection.api
    playlist, before = state.create("Mix", [first]), len(demo.playlists)
    make, make_now = api.create_playlist, threading.Event()
    api.create_playlist = lambda *args: make_now.wait(15) and make(*args)
    try:
        with Held(window) as held:
            make_waiting(window)
            state.append(playlist["id"], [second, swell])
            hand_over(window, {swell["id"]: song})
            make_now.set()
            run_until(lambda: held.calls, 15)
            answered(window, demo.playlists[-1]["id"])
            held.go()
            run_until(lambda: len(demo.playlists[before]["entries"]) == 3, 15)
    finally:
        make_now.set()
        del api.create_playlist
    assert demo.playlists[before]["entries"] == [first["id"], second["id"], song["id"]]


def test_a_song_added_while_the_playlist_is_made_stays(window, demo, swell):
    """Two of the server's songs added one after the other on a slow
    connection: the open page keeps the second until the server has it."""
    from nauta import playlist_edit
    first, second = [s for s in demo.library["songs"]
                     if s["title"] != "Morning Swell"][:2]
    playlist = window.local_state.create("Mix", [swell])
    window.show_playlist(playlist)
    page = visible(window)
    api, before = window.connection.api, len(demo.playlists)
    make, save = api.create_playlist, api.set_playlist_songs
    make_now, save_now = threading.Event(), threading.Event()
    api.create_playlist = lambda *args: make_now.wait(15) and make(*args)
    api.set_playlist_songs = lambda *args: save_now.wait(15) and save(*args)
    titles = ["Morning Swell", first["title"], second["title"]]
    reads = []
    try:
        playlist_edit.add_songs(window, playlist, [first])
        playlist_edit.add_songs(window, playlist, [second])
        # The server is there: nothing waits for it.
        assert window.toasts_seen[-1] == "Added to “Mix”"
        make_now.set()
        run_until(lambda: len(demo.playlists) == before + 1
                  and not window.local_state.playlists, 15)
        made = demo.playlists[-1]
        # The server has only the first song yet: the page does not read
        # that version.
        window.read("playlist", lambda *answer: reads.append(answer), made["id"])
        run_until(lambda: reads, 15)
        assert len(reads[0][0]["entry"]) == 1
        assert [s["title"] for s in page.songs] == titles
        save_now.set()
        # The app may have found the file's song on the server by now and
        # put it before them.
        run_until(lambda: made["entries"][-2:] == [first["id"], second["id"]], 15)
        run_until(lambda: page.server_playlist is not None, 15)
        assert [s["title"] for s in page.songs] == titles
    finally:
        make_now.set()
        save_now.set()
        del api.create_playlist, api.set_playlist_songs


def test_a_server_song_makes_the_playlist_when_the_server_is_there(
        window, demo, swell):
    from phosh_toolkit import router

    from nauta import playlist_edit
    song = next(s for s in demo.library["songs"] if s["title"] != "Morning Swell")
    playlist = window.local_state.create("Mix", [swell])
    before = len(demo.playlists)
    state, window.connection.state = window.connection.state, router.OFFLINE
    playlist_edit.add_songs(window, playlist, [song])
    assert window.toasts_seen[-1].startswith("Added to “Mix”. ")
    assert window.local_state.count(playlist["id"]) == 2
    window.connection._set_state(state)
    run_until(lambda: len(demo.playlists) == before + 1, 15)
    run_until(lambda: not window.local_state.playlists, 15)
    made = demo.playlists[-1]
    assert made["entries"] == [song["id"]]
    assert window.local_state.count(made["id"]) == 1


def test_a_playlist_the_server_refuses_stays_on_the_phone(window, demo, swell):
    from nauta.api import SubsonicError
    song = on_server(window, demo)

    def refuse(*args):
        raise SubsonicError("server", "no")
    window.connection.api.create_playlist = refuse
    try:
        phone_playlist(window, [swell, song])
        run_until(lambda: "make it: no" in "".join(window.toasts_seen), 15)
    finally:
        del window.connection.api.create_playlist
    playlist, = window.local_state.phone_playlists()
    assert playlist["songCount"] == 2
