"""Smart downloads through the real widgets against the demo server
(docs/smart-downloads.md): the preferences, the automatic playlist on
the library, its page, and the plays that feed it. Needs a display."""
import os

import pytest

from conftest import run_until

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

from nauta import offline, settings  # noqa: E402
from nauta.offline_store import SMART, SMART_ID  # noqa: E402
from nauta.smart_page import SmartPage  # noqa: E402
from test_library_ui import window  # noqa: E402,F401
from test_offline_settings_ui import prefs, unmetered  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("quiet")


def smart_songs(window):
    record = window.offline.store.get(SMART, SMART_ID)
    return record["songs"] if record else []


def test_the_switch_keeps_songs_and_the_library_shows_them(window, prefs):
    group = prefs.offline_page.smart
    account = window.connection.account
    assert not group.switch_row.get_active() and not group.size_row.get_sensitive()
    assert group.free_row.get_active()

    window.connection.account.download_on = "any"
    window.offline.update_network()
    group.switch_row.set_active(True)
    assert group.size_row.get_sensitive()
    assert settings.Store().load().smart_downloads
    run_until(lambda: len(smart_songs(window)) > 10 and not window.offline.smart.fetching
              and window.offline.status(SMART, SMART_ID)[0] == offline.FINISHED, 30)

    group.size_row.set_selected(0)              # 50 songs
    assert account.smart_songs == 50 and settings.Store().load().smart_songs == 50

    window.main.show_view(2)
    playlists = window.main.views["playlists"]
    run_until(lambda: getattr(playlists, "smart_row", None) is not None
              and playlists.smart_row.get_root() is not None, 10)
    assert playlists.smart_row.get_subtitle() == f"Automatic · {len(smart_songs(window))} songs"
    playlists.smart_row.emit("activated")
    page = window.nav.get_visible_page()
    assert isinstance(page, SmartPage)
    assert [s["id"] for s in page.songs] == smart_songs(window)

    group.switch_row.set_active(False)
    assert window.offline.store.get(SMART, SMART_ID) is None
    run_until(lambda: page.songs == [], 10)      # the open page follows
    group.free_row.set_active(False)
    assert not settings.Store().load().free_up_space


def test_a_song_played_counts_in_the_history(window, demo):
    song = demo.album_songs("al-195308cfb6d233b94d9b")[0]
    window.player._scrobble(song, True)
    assert window.offline.smart.history.last_played(song["id"]) > 0
