"""Offline Mode for a Router (docs/offline.md): while quiet, no request
leaves the app. The route stays "offline" and every call answers with an
error at once, so the code that handles a missing server handles this
too: the outbox keeps plays and likes, downloads wait, pages read the
phone. No widgets."""
from gi.repository import GLib
from phosh_toolkit.http import NETWORK, HttpError
from phosh_toolkit.router import OFFLINE

MESSAGE = "Offline Mode is on"


def refusal():
    return HttpError(NETWORK, MESSAGE)


class Quiet:
    """Put before Router in the base classes."""

    quiet = False

    def set_quiet(self, quiet):
        """Start or end Offline Mode. Ending it looks for the route."""
        if quiet == self.quiet:
            return
        self.quiet = quiet
        if quiet:
            self.error = refusal()
            self.base_url = ""
            if self.state == OFFLINE:
                # Offline already: the banner and the pages still need
                # to learn that it is Offline Mode now.
                self.emit("state-changed")
            else:
                self._set_state(OFFLINE)
        else:
            self.error = None
            self.resolve()

    def _set_state(self, state):
        # A search that was running when Offline Mode began must not
        # bring a route back.
        if not self.quiet or state == OFFLINE:
            super()._set_state(state)

    def _on_found(self, result, error):
        # A route search that was running when Offline Mode began: its
        # answer is thrown away, and whoever waited for it gets the
        # refusal instead of a route.
        if self.quiet:
            self._again = False
            result, error = None, refusal()
        super()._on_found(result, error)

    def refused(self, done):
        """While quiet: done(None, refusal) from the main loop, and True."""
        if not self.quiet:
            return False
        error = refusal()
        GLib.idle_add(lambda: (done(None, error), GLib.SOURCE_REMOVE)[1],
                      priority=GLib.PRIORITY_DEFAULT)
        return True

    def resolve(self, done=None):
        if self.quiet:
            if done is not None:
                done(refusal())
            return
        super().resolve(done)

    def call(self, fn, done, *args):
        if not self.refused(done):
            super().call(fn, done, *args)
