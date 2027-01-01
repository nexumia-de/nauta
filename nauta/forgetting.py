"""A keyring that forgets at once. Removing a secret from a locked keyring
may wait for its unlock prompt, which would freeze the window on the main
thread (#244, docs/connection.md#the-keyrings-prompt). No GTK."""
import threading

from phosh_toolkit import tasks
from phosh_toolkit.keyring import Keyring


class ForgettingKeyring(Keyring):
    """forget() works from the main thread: the secrets count as gone from
    then on, whatever the keyring still has, and a worker removes them. A
    store() after it, e.g. of the next sign-in, is never undone by a
    removal that comes late."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Forgotten and not stored again: never read, and the worker may
        # remove them.
        self._forgotten = set()
        # {kind: lock}: its removal and a store() take turns.
        self._turns = {}

    def forget(self, *kinds):
        self._forgotten.update(kinds)
        tasks.run(self._remove, None, kinds)

    def _turn(self, kind):
        return self._turns.setdefault(kind, threading.Lock())

    def _remove(self, kinds):
        for kind in kinds:
            with self._turn(kind):
                if kind in self._forgotten:
                    self.clear(kind)

    def read(self, kind):
        return None if kind in self._forgotten else super().read(kind)

    def store(self, kind, value):
        with self._turn(kind):
            self._forgotten.discard(kind)
            super().store(kind, value)

    def forget_memory(self):
        super().forget_memory()
        self._forgotten.clear()
