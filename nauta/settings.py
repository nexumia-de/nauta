"""The server account on disk: addresses, home networks, user name,
streaming quality and style. The password and the certificate password
are in the keyring (nauta/keyring.py), the client certificate is a
private copy in the data directory (phosh_toolkit.certificate). No GTK."""
from dataclasses import dataclass, field

from phosh_toolkit.certificate import CertificateFile
from phosh_toolkit.settings import JsonStore, app_dir

from nauta import keyring

VERSION = 1
# Maximum streaming bitrate in kbit/s; 0 plays the original file. Above
# it the server converts to its default format (docs/playback.md).
QUALITIES = (
    (0, "Original"),
    (320, "320 kbit/s"),
    (192, "192 kbit/s"),
    (128, "128 kbit/s"),
    (96, "96 kbit/s"),
)


@dataclass
class Account:
    remote_url: str = ""
    local_url: str = ""
    home_networks: list = field(default_factory=list)
    certificate: bool = False
    # Hosts besides the server's that get the client certificate in the
    # proxy login (toolkit ConnectionForm, docs/connection.md).
    certificate_hosts: list = field(default_factory=list)
    user_name: str = ""
    # How the user signed in: "password" or "api-key" (the secret itself
    # is in the keyring, nauta.keyring).
    auth: str = "password"
    # From the server's answer, for the preferences ("navidrome 0.64.2").
    server_type: str = ""
    server_version: str = ""
    quality_home: int = 0
    quality_away: int = 192
    style: str = "system"
    # Volume normalisation: nauta.loudness OFF, TRACK or ALBUM.
    replay_gain: str = "track"
    # Order of the Albums view (nauta.library.SORTS).
    album_sort: str = "newest"
    # Closing the window while a song is loaded keeps the music going
    # (docs/playback.md); off: closing quits.
    play_in_background: bool = True
    # Where downloads for offline listening may run
    # (phosh_toolkit.download_network): "wifi" (not metered), "home" or
    # "any" (Preferences → Offline).
    download_on: str = "wifi"
    # Offline Mode: no request at all, only downloads (docs/offline.md).
    # Kept across restarts.
    offline_mode: bool = False
    # Quality of downloaded songs (nauta.offline_quality) and the most
    # space downloads may take, in GB (0: none).
    download_quality: str = "original"
    download_limit: int = 0
    # The folder downloads go to, as the file chooser gave it; "": in
    # the app's own directory (docs/offline.md).
    download_folder: str = ""
    # Songs streamed recently are kept up to this many MB (nauta.play_cache);
    # 0: off.
    play_cache_mb: int = 1000
    # Music from folders on the phone (docs/local-music.md): added folders
    # as the file chooser gave them, and the switch of ~/Music.
    music_folders: list = field(default_factory=list)
    music_default_on: bool = True
    # Used as a player for the music folders, without a server account
    # (docs/local-music.md#without-a-server); signing in ends it.
    without_server: bool = False
    # The WebDAV folder on the server songs from this phone are copied to
    # (docs/uploads.md), login in the keyring; "": no uploads.
    upload_url: str = ""
    # The address has changed since logins name theirs: one without an
    # address is not for this one (set by phosh_toolkit.upload_channel).
    upload_login_named: bool = False
    # Smart downloads (docs/smart-downloads.md): off by default (owner,
    # nexumia-de/nauta#53), how many songs they keep, and whether they
    # make room for the user's own downloads.
    smart_downloads: bool = False
    smart_songs: int = 200
    free_up_space: bool = True

    @property
    def signed_in(self):
        return bool(self.user_name and (self.remote_url or self.local_url))


@dataclass
class DownloadServer:
    """The user's MeTube server for finding new music (docs/downloads.md);
    the same fields as Account for the connection form."""
    remote_url: str = ""
    local_url: str = ""
    home_networks: list = field(default_factory=list)
    certificate: bool = False
    certificate_hosts: list = field(default_factory=list)
    # MeTube's audio format (nauta.metube.FORMATS) and the last search
    # source (nauta.metube.SOURCES) and what was searched there
    # (nauta.metube.KINDS; YouTube searches videos only).
    audio_format: str = "m4a"
    source: str = "youtube-music"
    kind: str = "songs"

    @property
    def configured(self):
        return bool(self.remote_url or self.local_url)


@dataclass
class SyncServer:
    """The sync service for playing on other devices and listening
    together (docs/connect.md): its addresses, and this device's id and
    name. It is reached with the music server's client certificate,
    proxy login and home networks."""
    remote_url: str = ""
    local_url: str = ""
    # Random, made at the first start; the name the user gives the device
    # ("" is the host name).
    device_id: str = ""
    device_name: str = ""

    @property
    def configured(self):
        return bool(self.remote_url or self.local_url)


def config_dir():
    return app_dir("config", "nauta")


def data_dir():
    return app_dir("data", "nauta")


def cache_dir():
    return app_dir("cache", "nauta")


def certificates():
    """The saved client certificate and its password in the keyring."""
    return CertificateFile(data_dir() / "client-certificate", keyring.KEYRING)


def download_certificates():
    """The download server's client certificate, password in its own
    keyring schema."""
    return CertificateFile(data_dir() / "download-certificate", keyring.DOWNLOADS)


class DownloadStore(JsonStore):
    def __init__(self, path=None):
        super().__init__(path or config_dir() / "downloads.json", DownloadServer,
                         VERSION)


class SyncStore(JsonStore):
    def __init__(self, path=None):
        super().__init__(path or config_dir() / "sync.json", SyncServer, VERSION)


class Store(JsonStore):
    def __init__(self, path=None):
        super().__init__(path or config_dir() / "account.json", Account, VERSION)
