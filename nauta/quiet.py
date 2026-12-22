"""Offline Mode for a Router (docs/offline.md), and the use without a
server (docs/local-music.md): while silent, no request leaves the app.
The route stays "offline" and every call answers with an error at once,
so the code that handles a missing server handles this too: the outbox
keeps plays and likes, downloads wait, pages read the phone. No
widgets."""
from gi.repository import GLib
from phosh_toolkit.http import NETWORK, HttpError
from phosh_toolkit.router import OFFLINE

MESSAGE = "Offline Mode is on"
NO_SERVER = "No server is set up"


def refusal(message=MESSAGE):
    return HttpError(NETWORK, message)


class Quiet:
    """Put before Router in the base classes."""

    quiet = False
    # Used without a server account: nothing to ask at all.
    serverless = False

    @property
    def silent(self):
        """Whether requests are refused."""
        return self.quiet or self.serverless

    def refusal(self):
        return refusal(NO_SERVER if self.serverless else MESSAGE)

    def set_quiet(self, quiet):
        """Start or end Offline Mode. Ending it looks for the route."""
        if quiet == self.quiet:
            return
        self.quiet = quiet
        if self.silent:
            self._silence()
        else:
            self.error = None
            self.resolve()

    def _silence(self):
        self.error = self.refusal()
        self.base_url = ""
        if self.state == OFFLINE:
            # Offline already: the banner and the pages still need to
            # learn why it is now.
            self.emit("state-changed")
        else:
            self._set_state(OFFLINE)

    def _set_state(self, state):
        # A search that was running when Offline Mode began must not
        # bring a route back.
        if not self.silent or state == OFFLINE:
            super()._set_state(state)

    def _on_found(self, result, error):
        # A route search that was running when Offline Mode began: its
        # answer is thrown away, and whoever waited for it gets the
        # refusal instead of a route.
        if self.silent:
            self._again = False
            result, error = None, self.refusal()
        super()._on_found(result, error)

    def refused(self, done):
        """While silent: done(None, refusal) from the main loop, and True."""
        if not self.silent:
            return False
        error = self.refusal()
        GLib.idle_add(lambda: (done(None, error), GLib.SOURCE_REMOVE)[1],
                      priority=GLib.PRIORITY_DEFAULT)
        return True

    def resolve(self, done=None):
        if self.silent:
            if done is not None:
                done(self.refusal())
            return
        super().resolve(done)

    def call(self, fn, done, *args):
        if not self.refused(done):
            super().call(fn, done, *args)
