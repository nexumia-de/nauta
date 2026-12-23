"""A WebSocket to the sync service with libsoup, on the main loop. The
handshake carries what the music server's requests carry: the client
certificate, the proxy's cookies and its HTTP Basic login for this
origin (phosh_toolkit.http.Client), never the Subsonic credentials."""
import logging

from gi.repository import Gio, GLib, Soup
from phosh_toolkit.http import classify, origin

from nauta import USER_AGENT

log = logging.getLogger("nauta.sync")

# A queue of a few thousand songs fits.
MAX_MESSAGE = 4 << 20
# libsoup pings the service this often, so that proxies keep it open.
KEEPALIVE = 20


class Socket:
    """on_message(text), on_closed(error message or "")."""

    def __init__(self, on_message, on_closed):
        self.on_message = on_message
        self.on_closed = on_closed
        self.connection = None
        self._cancellable = None

    @property
    def open(self):
        return self.connection is not None and \
            self.connection.get_state() == Soup.WebsocketState.OPEN

    def connect(self, url, http):
        """Open `url` (http or https) with the certificate, cookies and
        proxy login of the phosh_toolkit.http.Client `http`."""
        self.close()
        session = Soup.Session(user_agent=USER_AGENT, timeout=30)
        if http.tls_database is not None:
            session.set_tls_database(http.tls_database)
        message = Soup.Message.new("GET", url)
        if message is None:
            self.on_closed("Invalid address")
            return
        # A redirect (a proxy's login page) would take the certificate,
        # the cookies and the proxy login along to another host.
        message.add_flags(Soup.MessageFlags.NO_REDIRECT)
        if http.certificate is not None:
            message.set_tls_client_certificate(http.certificate)
        message.connect("network-event", _before_handshake)
        key = origin(url)
        if http.cookies.get(key):
            message.props.request_headers.replace("Cookie", http.cookies[key])
        if http.proxy_auth.get(key):
            message.props.request_headers.replace("Authorization", http.proxy_auth[key])
        self._cancellable = cancellable = Gio.Cancellable()
        session.websocket_connect_async(message, None, None, GLib.PRIORITY_DEFAULT,
                                        cancellable, self._on_connected, cancellable)

    def _on_connected(self, session, result, cancellable):
        if cancellable.is_cancelled():
            return
        try:
            connection = session.websocket_connect_finish(result)
        except GLib.Error as e:
            self.on_closed(str(classify(e)))
            return
        connection.set_max_incoming_payload_size(MAX_MESSAGE)
        connection.set_keepalive_interval(KEEPALIVE)
        connection.connect("message", self._on_message)
        connection.connect("closed", self._on_closed)
        self.connection = connection
        self.on_message(None)       # open

    def _on_message(self, connection, kind, data):
        if connection is self.connection and kind == Soup.WebsocketDataType.TEXT:
            self.on_message(data.get_data().decode("utf-8", "replace"))

    def _on_closed(self, connection):
        if connection is self.connection:
            self.connection = None
            self.on_closed("")

    def send(self, text):
        if self.open:
            self.connection.send_text(text)

    def close(self):
        if self._cancellable is not None:
            self._cancellable.cancel()
            self._cancellable = None
        connection, self.connection = self.connection, None
        if connection is not None and \
                connection.get_state() == Soup.WebsocketState.OPEN:
            connection.close(Soup.WebsocketCloseCode.NORMAL, None)


def _before_handshake(_message, event, connection):
    """Keep this connection's TLS session from later ones: glib-networking
    stores it for the whole process and finds it again whatever client
    certificate they have, so the music server on the same host would take
    a removed certificate for still there (#212)."""
    if event == Gio.SocketClientEvent.TLS_HANDSHAKING:
        connection.set_property("session-resumption-enabled", False)
