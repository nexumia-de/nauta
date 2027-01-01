"""Which secrets the keyring may still have although they are not wanted
any more, kept across restarts (#250, docs/connection.md#what-the-keyring-refuses).
Only names, never a secret. No GTK."""
import threading

from phosh_toolkit.state_file import StateFile

VERSION = 1


class Leftovers:
    """The names of one keyring schema each, in the file `path()`."""

    def __init__(self, path):
        self._path = path
        self._lock = threading.Lock()

    def load(self, schema):
        """The kinds noted for `schema`."""
        with self._lock:
            return set(self._read().get(schema, ()))

    def change(self, schema, add=(), remove=()):
        """Raises OSError when the file can't be written; then nothing has
        changed."""
        with self._lock:
            noted = self._read()
            before = set(noted.get(schema, ()))
            after = (before | set(add)) - set(remove)
            if after != before:
                noted[schema] = sorted(after)
                StateFile(self._path()).save(
                    {"version": VERSION, "kinds": noted})

    def _read(self):
        return StateFile(self._path()).load(_kinds) or {}


def _kinds(data):
    kinds = data.get("kinds") if isinstance(data, dict) else None
    if not isinstance(kinds, dict) or not all(
            isinstance(names, list) and all(isinstance(n, str) for n in names)
            for names in kinds.values()):
        raise ValueError("not a list of leftovers")
    return kinds
