"""What becomes of a closed page's widgets (#153). Needs a display."""
import gc
import os
import threading
import time

import pytest

from conftest import run_until

if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    pytest.skip("needs a display", allow_module_level=True)

from test_library_ui import window  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("quiet")


def test_closed_widgets_are_never_freed_on_a_worker(window):  # noqa: F811
    """Python's cycle collector runs on the thread that allocates. It
    alone frees the library's views after Sign Out, and on a worker that
    can crash GTK while the main thread draws. What this does not show:
    the crash itself."""
    view = window.main.views["albums"]
    run_until(lambda: view.get_visible_child_name() == "content")
    freed, kept = [], []
    view.weak_ref(lambda: freed.append(threading.current_thread()))
    del view
    window.connection.sign_out()
    window.show_setup()
    # The main loop lets go of the views first.
    settled = time.monotonic() + 0.5
    run_until(lambda: time.monotonic() > settled)
    # Far more than what makes Python look at all objects by itself.
    worker = threading.Thread(
        target=lambda: kept.extend([] for _ in range(300_000)))
    worker.start()
    worker.join()
    assert worker not in freed
    # The main thread does free them.
    run_until(lambda: (gc.collect(), freed)[1])
    assert freed == [threading.main_thread()]
