"""A keyring that forgets at once and for good. Removing a secret from a
locked keyring may wait for its unlock prompt, which would freeze the
window on the main thread (#244), and the keyring may refuse it (#250):
docs/connection.md#the-keyrings-prompt. No GTK."""
import logging
import threading

from phosh_toolkit import tasks
from phosh_toolkit.keyring import Keyring, KeyringUnavailable

log = logging.getLogger("nauta.forgetting")


class ForgettingKeyring(Keyring):
    """forget() works from the main thread: the secrets count as gone from
    then on, whatever the keyring still has, and a worker removes them. A
    store() after it, e.g. of the next sign-in, is never undone by a
    removal that comes late.

    What the keyring refused to remove stays forgotten after a restart
    (`leftovers`, a leftovers.Leftovers) and is tried again once the
    keyring has answered something else: then it is unlocked, or does not
    prompt for a removal. `others` are keyrings to try along with it."""

    def __init__(self, *args, leftovers, others=(), **kwargs):
        super().__init__(*args, **kwargs)
        self._leftovers = leftovers
        self._others = others
        # {kind: lock}: its removal and a store() take turns.
        self._turns = {}
        # hold(): store() does not make these valid yet.
        self._held = set()
        # The keyring did not say whether it has these.
        self._unread = set()
        # Forgotten and neither removed nor stored again: never read, and
        # a worker may remove them.
        self._forgotten = self._noted()

    def _noted(self):
        return set() if self._test_mode() \
            else self._leftovers.load(self.schema_name)

    def _note(self, add=(), remove=()):
        """For the next start. Raises OSError."""
        if not self._test_mode():
            self._leftovers.change(self.schema_name, add, remove)

    def _try_note(self, add=(), remove=()):
        try:
            self._note(add, remove)
        except OSError as e:
            log.warning("leftovers not saved: %s", e.strerror)

    # --- forgetting --------------------------------------------------

    def forget(self, *kinds):
        self.forget_later(*kinds)
        tasks.run(self._remove, None, kinds)

    def forget_later(self, *kinds):
        """forget() without asking the keyring now, which might prompt."""
        self._forgotten.update(kinds)
        self._try_note(add=kinds)

    def clear(self, kind):
        """Made up for like forget() when it is refused, unless the secret
        could not be read either: the connection form clears what it did
        not get to see, which nobody asked for."""
        with self._turn(kind):
            gone = self._clear(kind)
            if not gone and kind not in self._unread:
                self.forget_later(kind)
            return gone

    def _turn(self, kind):
        return self._turns.setdefault(kind, threading.Lock())

    def _remove(self, kinds, wait=True):
        for kind in kinds:
            turn = self._turn(kind)
            if not turn.acquire(blocking=wait):
                continue
            try:
                if kind in self._forgotten:
                    self._clear(kind)
            finally:
                turn.release()

    def _clear(self, kind):
        """clear() for the one whose turn it is."""
        gone = super().clear(kind)
        if gone:
            self._forgotten.discard(kind)
            self._unread.discard(kind)
            if kind not in self._held:
                self._try_note(remove=[kind])
        return gone

    def _answered(self):
        """In a worker: the keyring took or gave a secret just now."""
        for ring in (self, *self._others):
            # Not behind a store() or removal that waits for a prompt.
            ring._remove(list(ring._forgotten), wait=False)

    # --- reading and storing -----------------------------------------

    def read(self, kind):
        if kind in self._forgotten:
            return None
        asks = kind not in self._memory
        try:
            value = super().read(kind)
        except KeyringUnavailable:
            self._unread.add(kind)
            raise
        if asks:
            self._unread.discard(kind)
            self._answered()
        return value

    def store(self, kind, value):
        with self._turn(kind):
            self._forgotten.discard(kind)
            super().store(kind, value)
            refused = self.session_only(kind)
            if kind not in self._held:
                self._settle(kind)
        if not refused:
            self._unread.discard(kind)
            self._answered()

    def hold(self, *kinds):
        """What the keyring has of `kinds`, and what store() puts there, is
        not used by a later start until settle(): for a secret that belongs
        to something saved elsewhere, here the account file. Raises OSError
        when that can't be noted."""
        self._note(add=kinds)
        self._held.update(kinds)

    def settle(self, *kinds):
        """The end of hold(): the secrets count, except those forgotten
        meanwhile and those the keyring did not take, where it may have an
        older one."""
        for kind in kinds:
            self._held.discard(kind)
            self._settle(kind)

    def _settle(self, kind):
        if kind not in self._forgotten and not self.session_only(kind):
            self._try_note(remove=[kind])

    def forget_memory(self):
        """As after a restart."""
        super().forget_memory()
        self._held.clear()
        self._unread.clear()
        self._forgotten = self._noted()
