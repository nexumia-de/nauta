"""Opening a join link (docs/connect.md#the-join-link): the app asks
first, since any web page can open one, then asks the host, who still
lets this device in. A link that started the app waits for the sync
service."""
from gi.repository import Adw, GLib

from nauta.sync.join_link import code_in, spaced

# Seconds to wait for the sync service after Join.
WAIT = 30


class JoinLinks:
    def __init__(self, window):
        self.window = window
        self.link = window.link
        self.dialog = None
        self._code = None       # joined once the link is signed in
        self._timer = 0
        self._handler = self.link.connect("changed", self._on_changed)

    def open(self, uri):
        window, link, code = self.window, self.link, code_in(uri)
        if code is None:
            window.toast("Jukebox can't open this link")
        elif not window.connection.signed_in:
            window.toast("Sign in to your music server to join")
        elif not link.configured:
            window.show_devices()       # says what is missing, and sets it up
        elif window.connection.account.offline_mode:
            window.toast("Turn off Offline Mode to join")
        elif (link.group or {}).get("code") == code:
            window.show_devices()       # in it already
        else:
            self._ask(code)

    def _ask(self, code):
        if self.dialog is not None:     # the same code scanned twice
            self.dialog.force_close()
        dialog = self.dialog = Adw.AlertDialog(
            heading="Join Listening Session?",
            body=f"The host of session {spaced(code)} sees your name and "
                 "lets you in. Your own queue is back when you leave.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("join", "Join")
        dialog.set_response_appearance("join", Adw.ResponseAppearance.SUGGESTED)
        dialog.connect("response", self._on_response, code)
        dialog.present(self.window)

    def _on_response(self, dialog, response, code):
        if self.dialog is dialog:
            self.dialog = None
        if response != "join":
            return
        self._stop_waiting()
        if self.link.signed_in:
            self.link.join(code)
            return
        self._code = code
        self._timer = GLib.timeout_add_seconds(WAIT, self._on_too_long)
        self.window.toast("Connecting to the sync service…")

    def _on_changed(self, link):
        if self._code is None:
            return
        if not self.window.connection.signed_in:
            self._stop_waiting()        # the next account didn't ask to join
        elif link.signed_in:
            code = self._code
            self._stop_waiting()
            link.join(code)

    def _on_too_long(self):
        self._timer = 0
        self._stop_waiting()
        self.window.toast(f"Can't join: {self.link.problem or 'no connection'}")
        return GLib.SOURCE_REMOVE

    def _stop_waiting(self):
        self._code = None
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def close(self):
        self._stop_waiting()
        if self._handler:
            self.link.disconnect(self._handler)
            self._handler = 0
