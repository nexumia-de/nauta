"""Songs from folders on the phone (docs/local-music.md): the music
folders, the index of their files, the scan in a worker thread and what
the pages read. Signal "changed" when a scan finished with another
result, "scanned" when the last scan asked for is done."""
import logging
import threading
from pathlib import Path

from gi.repository import GLib, GObject
from phosh_toolkit.folders import FolderList

from nauta import local_library, local_scan, settings

log = logging.getLogger("nauta.local")


class LocalMusic(GObject.Object):
    """`account` holds `music_folders` and `music_default_on`; `skip()`
    gives the paths that are no local songs (Nauta's own downloads);
    `read` reads one file's tags."""
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
                    "scanned": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, account, skip=lambda: frozenset(), read=None,
                 root=None):
        super().__init__()
        self.account = account
        self.folders = FolderList(account.music_folders, default="MUSIC",
                                  default_on=account.music_default_on)
        self._skip = skip
        self._read = read
        root = Path(root or settings.cache_dir() / "local")
        self._index_file = root / "local.json"
        self._covers = root / "covers"
        self._index = local_scan.load(self._index_file)
        self.songs, self.albums, self.artists, self.cover_files = \
            local_library.build(self._index)
        # The server's songs that are a file here {server id: local id},
        # filled by nauta.local_online as pages show them; this session only.
        self.aliases = {}
        self.scanning = False
        self._again = False
        self._closed = False
        self._stop = threading.Event()

    def close(self):
        self._closed = True
        self._stop.set()

    # --- what the pages read -----------------------------------------------

    def has_songs(self):
        return bool(self.songs)

    def path(self, song_id):
        """The file of a local song, or of a server's song that is a
        file here, or None."""
        song = self.songs.get(self.aliases.get(song_id, song_id))
        return Path(song["path"]) if song and Path(song["path"]).is_file() else None

    def cover(self, cover_id):
        """The bytes of a cover picture, or None."""
        file = self.cover_files.get(cover_id)
        try:
            return Path(file).read_bytes() if file else None
        except OSError:
            return None

    # --- scanning -------------------------------------------------------------

    def folders_changed(self):
        """The folder list changed: save it and scan again."""
        self.account.music_folders = list(self.folders.paths)
        self.account.music_default_on = self.folders.default_on
        self.rescan()

    def rescan(self):
        """Scan the folders again in a worker thread (at start, when the
        folders change, on Refresh Library); a request while a scan runs
        makes another follow."""
        if self._closed:
            return
        if self.scanning:
            self._again = True
            return
        self.scanning = True
        folders, previous = self.folders.active(), dict(self._index)
        skip = frozenset(self._skip())
        threading.Thread(target=self._scan, args=(folders, previous, skip),
                         daemon=True, name="local-scan").start()

    def _scan(self, folders, previous, skip):
        kwargs = {"read": self._read} if self._read else {}
        try:
            index = local_scan.scan(folders, previous, self._covers, skip,
                                    stop=self._stop.is_set, **kwargs)
        except Exception:
            log.exception("local: scan failed")
            index = None
        GLib.idle_add(self._scanned, index, priority=GLib.PRIORITY_DEFAULT)

    def _scanned(self, index):
        self.scanning = False
        if self._closed:
            return GLib.SOURCE_REMOVE
        if index is not None and index != self._index:
            self._index = index
            local_scan.save(self._index_file, index)
            old = self.songs
            self.songs, self.albums, self.artists, self.cover_files = \
                local_library.build(index)
            # A server's song stays a file only while that file is unchanged.
            for server_id, local_id in list(self.aliases.items()):
                if self.songs.get(local_id) != old.get(local_id):
                    self.aliases.pop(server_id, None)
            self.emit("changed")
        if self._again:
            self._again = False
            self.rescan()
        else:
            self.emit("scanned")
        return GLib.SOURCE_REMOVE
