"""The settings files written for a change that counts already: a file
that can't be written (disk full) never stops what follows the change
(docs/connection.md#a-full-disk). No widgets."""
import logging

from gi.repository import GObject

log = logging.getLogger("nauta.keeping")

# What a Keeping class declares as its signal "not-saved", with the reason
# ("No space left on device"): the change is gone at the next start, and
# the window says so.
NOT_SAVED = (GObject.SignalFlags.RUN_FIRST, None, (str,))


class Keeping:
    """Needs `account`, `store` and the signal "not-saved"."""

    def save(self):
        """Raises OSError: for a caller that takes the change back then."""
        self.store.save(self.account)

    def keep(self):
        """After something the user changed or removed. Returns whether it
        is saved; if not, the user is told, and the file gets it with the
        next save."""
        error = self.try_save()
        if error is not None:
            self.emit("not-saved", error.strerror or str(error))
        return error is None

    def try_save(self):
        """What the user did not change or need not know about: a failure is
        only logged (#255). Returns the OSError or None."""
        try:
            self.save()
        except OSError as e:
            log.warning("%s not saved: %s", type(self.account).__name__,
                        e.strerror)
            return e
        return None
