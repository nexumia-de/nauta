"""The link to the sync service (docs/connect.md#the-link): finds its
address like the music server's (strict local route, home networks),
keeps one WebSocket open, signs in with the music server's credentials
in the first message, measures the clock and passes the service's
messages on as signals. No widgets."""
import json
import socket as host_socket
import uuid

from gi.repository import GLib, GObject
from phosh_toolkit.http import NETWORK, SERVER, Client, HttpError, origin
from phosh_toolkit.router import OFFLINE, Router

from nauta import USER_AGENT, settings
from nauta.keeping import NOT_SAVED, Keeping
from nauta.sync.clock import Clock
from nauta.sync.socket import Socket

# Seconds between reconnects: doubled after each failure up to the last.
RETRY = (2, 4, 8, 16, 32, 60)
# Pings right after connecting, then every PING_EVERY seconds.
FIRST_PINGS = 5
PING_EVERY = 15
# Link states besides the Router's.
OFF, SIGNED_IN = "off", "signed-in"


def host_name():
    return host_socket.gethostname().split(".")[0] or "Device"


class Link(Keeping, Router):
    __gsignals__ = {
        "not-saved": NOT_SAVED,
        # Devices, group, link state or an error changed.
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # A group message: (group view, role, host?)
        "group": (GObject.SignalFlags.RUN_FIRST, None, (object, str, bool)),
        # This device left a group: (reason, state or None)
        "left": (GObject.SignalFlags.RUN_FIRST, None, (str, object)),
        # Someone asks to join our session: (request id, device name, user)
        "request": (GObject.SignalFlags.RUN_FIRST, None, (str, str, str)),
        # A remote wants to control this device, which plays alone: (device id)
        "share": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "volume": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
        # Something for a toast.
        "notice": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    # The service can't say who it is: the local address only on a
    # listed home Wi-Fi.
    strict_local = True

    def __init__(self, connection, store=None, watch=True):
        super().__init__(watch=watch)
        self.connection = connection
        # Reached with the music server's login, which comes later.
        self._login_read = connection.connect("login-read",
                                              lambda *_: self.reconnect())
        self.store = store or settings.SyncStore()
        self.account = self.store.load()
        if not self.account.device_id:
            self.account.device_id = uuid.uuid4().hex
            self.try_save()     # disk full: another id at the next start
        self.http = Client(USER_AGENT)
        self.clock = Clock()
        self.socket = Socket(self._on_text, self._on_closed)
        self.signed_in = False
        self.user = ""
        self.devices = []
        self.group = None
        self.role = None
        self.host = False
        self.problem = ""
        # The session token and the address it was issued at.
        self._token = None
        self._token_url = ""
        # In a group when the link was lost: ours again, or gone?
        self._was_in_group = False
        self._ping_timer = 0
        self._pings = 0
        self._ping_id = 0
        self._timer = 0
        self._retry = 0
        self._status = None
        self._closed = False

    # --- settings ----------------------------------------------------------

    @property
    def configured(self):
        return self.account.configured

    @property
    def device_id(self):
        return self.account.device_id

    @property
    def device_name(self):
        return self.account.device_name or host_name()

    def rename(self, name):
        """Returns whether the name is saved (keep())."""
        self.account.device_name = name.strip()
        kept = self.keep()
        self._send(type="rename", name=self.device_name)
        return kept

    def forget(self):
        """Returns whether the removal is saved (keep())."""
        self.account.remote_url = self.account.local_url = ""
        kept = self.keep()
        self.reconnect()
        return kept

    # --- Router ------------------------------------------------------------

    def addresses(self):
        a, music = self.account, self.connection.account
        return a.remote_url, a.local_url, music.home_networks

    def probe(self, url, timeout):
        response = self.http.request("GET", f"{url}/health",
                                     {"Accept": "application/json"}, timeout=timeout)
        try:
            info = json.loads(response.body)
        except ValueError:
            info = {}
        if not isinstance(info, dict) or info.get("status") != "ok":
            raise HttpError(SERVER, "This is no Jukebox sync service")
        return "", info

    def resolve(self, done=None):
        if not self._may_connect():
            if done:
                done(HttpError(NETWORK, "No sync service"))
            return
        super().resolve(done)

    def resolved(self, kind, url, info):
        self._open(url)

    def _may_connect(self):
        return not self._closed and self.configured and self.connection.signed_in \
            and not self.connection.starting \
            and not self.connection.account.offline_mode

    # --- connection ----------------------------------------------------------

    def load_login(self):
        """The music server's certificate, cookies and proxy login, for
        the sync service's addresses (docs/connect.md#the-link)."""
        music = self.connection.api.http
        self.http.certificate = music.certificate
        self.http.tls_database = music.tls_database
        self.http.certificate_hosts = music.certificate_hosts
        self.http.cookies = dict(music.cookies)
        # Only to the remote address, like the music server's: the local
        # one is reached without the proxy, often over plain HTTP.
        account, remote = self.connection.account, self.account.remote_url
        login = music.proxy_auth.get(origin(account.remote_url)) \
            if account.remote_url else None
        self.http.proxy_auth = {origin(remote): login} if remote and login else {}

    def reconnect(self):
        """After the addresses changed, the sign-in, or Offline Mode."""
        self._stop()
        self.base_url = ""
        self.problem = ""
        if not self.connection.signed_in:
            self._token = None      # the next sign-in may be another user
        if not self._may_connect():
            self._set_state(OFFLINE)
            self.emit("changed")
            return
        self.load_login()
        self.resolve(self._on_resolved)

    def _on_resolved(self, error):
        if error is not None:
            self.problem = str(error)
            self.emit("changed")
            self._later()

    def _open(self, url):
        if url != self._token_url:
            self._token, self._token_url = None, url
        self.socket.connect(f"{url}/ws", self.http)

    def _stop(self):
        self.socket.close()
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        was = self.signed_in or self.group is not None
        self.signed_in = False
        self.devices = []
        self._lose_group()
        if was:
            self.emit("changed")

    def close(self):
        if not self._closed:
            self.connection.disconnect(self._login_read)
        self._closed = True
        self._stop()

    def _later(self):
        """Try again after the next pause of RETRY."""
        if self._closed or self._timer:
            return
        delay = RETRY[min(self._retry, len(RETRY) - 1)]
        self._retry += 1
        self._timer = GLib.timeout_add_seconds(delay, self._on_retry)

    def _on_retry(self):
        self._timer = 0
        self.reconnect()
        return GLib.SOURCE_REMOVE

    def _on_closed(self, error):
        lost = self.signed_in
        self.signed_in = False
        self.devices = []
        if error:
            self.problem = error
        elif lost:
            self.problem = "Connection lost"
        self._lose_group()
        self.emit("changed")
        self.base_url = ""
        self._later()

    def _lose_group(self):
        """The group stays for a while on the service: it is ours again
        when we come back in time (_on_devices); until then nothing
        plays here as part of it."""
        if self.group is not None:
            self.group = self.role = None
            self._was_in_group = True
            self.emit("left", "offline", None)

    # --- messages ------------------------------------------------------------

    def _send(self, **message):
        if self.signed_in or message.get("type") == "hello":
            self.socket.send(json.dumps(message))

    def _on_text(self, text):
        if text is None:        # open: say who we are
            api = self.connection.api
            hello = {"type": "hello", "device": {"id": self.device_id,
                                                 "name": self.device_name}}
            if self._token:
                hello["token"] = self._token
            else:
                hello["auth"] = api.credentials()
            self._send(**hello)
            return
        try:
            message = json.loads(text)
        except ValueError:
            return
        kind = message.get("type") if isinstance(message, dict) else None
        handler = getattr(self, f"_on_{kind}", None) if isinstance(kind, str) else None
        if handler is not None:
            handler(message)

    def _on_welcome(self, message):
        self.signed_in = True
        self._token = message.get("token")
        self.user = message.get("user") or ""
        self.problem = ""
        self._retry = 0
        self.clock.reset()
        self._pings = 0
        if self._ping_timer:        # of the connection before
            GLib.source_remove(self._ping_timer)
        self._ping()
        self._status = None
        self.emit("changed")

    def _ping(self):
        self._ping_timer = 0
        if not self.signed_in:
            return GLib.SOURCE_REMOVE
        self._ping_id += 1
        self._send(type="ping", id=self._ping_id, sent=self.clock.local())
        self._pings += 1
        delay = 500 if self._pings < FIRST_PINGS else PING_EVERY * 1000
        self._ping_timer = GLib.timeout_add(delay, self._ping)
        return GLib.SOURCE_REMOVE

    def _on_pong(self, message):
        sent, server = message.get("sent"), message.get("server")
        if isinstance(sent, (int, float)) and isinstance(server, (int, float)):
            self.clock.add(sent, server, self.clock.local())

    def _on_error(self, message):
        code = message.get("code")
        text = message.get("message") or "The sync service refused"
        if code in ("auth", "hello", "server"):
            # Not signed in: a token may be stale; try with credentials.
            self._token = None
            self.problem = text
            self.emit("changed")
            return
        self.emit("notice", text)

    def _on_devices(self, message):
        self.devices = [d for d in message.get("devices") or [] if isinstance(d, dict)]
        if self._was_in_group:
            # The first message after signing in again says whether the
            # service kept our place.
            self._was_in_group = False
            if not any(d.get("group") for d in self.devices
                       if d.get("id") == self.device_id):
                self.emit("left", "lost", None)
        self.emit("changed")

    def _on_group(self, message):
        group = message.get("group")
        if not isinstance(group, dict):
            return
        self.group = group
        self.role = message.get("role")
        self.host = message.get("host") is True
        self.emit("group", group, self.role or "", self.host)
        self.emit("changed")

    def _on_left(self, message):
        self.group = self.role = None
        self.host = False
        state = message.get("state")
        self.emit("left", message.get("reason") or "", state if isinstance(state, dict) else None)
        self.emit("changed")

    def _on_request(self, message):
        self.emit("request", str(message.get("request") or ""),
                  str(message.get("name") or ""), str(message.get("user") or ""))

    def _on_waiting(self, message):
        self.emit("notice", f"Waiting for {message.get('host') or 'the host'} to let you in")

    def _on_refused(self, message):
        self.emit("notice", "The host didn't let you in")

    def _on_share(self, message):
        if isinstance(message.get("for"), str):
            self.emit("share", message["for"])

    def _on_volume(self, message):
        if isinstance(message.get("value"), (int, float)):
            self.emit("volume", float(message["value"]))

    # --- what this device does -------------------------------------------

    def others(self):
        """Other online devices of this user."""
        return [d for d in self.devices if d.get("id") != self.device_id]

    def name_of(self, device_id):
        return next((d.get("name") or "" for d in self.devices
                     if d.get("id") == device_id), "")

    def player_name(self):
        """Where the group plays, for a remote."""
        for member in (self.group or {}).get("members") or []:
            if member.get("role") == "player":
                return member.get("name") or ""
        return ""

    def status(self, playing, title, volume):
        status = (playing, title, round(volume, 2))
        if status != self._status and self.signed_in:
            self._status = status
            self._send(type="status", playing=playing, title=title, volume=volume)

    def transfer(self, device_id, state=None):
        self._send(type="transfer", to=device_id, state=state)

    def control(self, device_id):
        self._send(type="control", to=device_id)

    def adopt(self, device_id, state):
        """Our state for the remote that asked; None: it can't have it."""
        self._send(type="adopt", state=state, **{"for": device_id})

    def command(self, action, **args):
        self._send(type="command", action=action, **args)

    def set_volume(self, device_id, value):
        self._send(type="volume", to=device_id, value=value)

    def start(self, state):
        self._send(type="start", state=state)

    def join(self, code):
        self._send(type="join", code=code)

    def answer(self, request, accept):
        self._send(type="answer", request=request, accept=accept)

    def leave(self):
        self._send(type="leave")

    def unavailable(self, song_id):
        self._send(type="unavailable", song=song_id)
