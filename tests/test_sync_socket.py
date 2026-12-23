"""The sync WebSocket leaves no TLS 1.3 session behind that brings a
removed or changed client certificate back (issue #212): glib-networking
keeps session tickets for the whole process. Against a local server that
asks for a client certificate, takes connections without one and resumes
sessions, as the music server and the sync service behind one reverse
proxy. No GTK."""
import base64
import hashlib
import json
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from phosh_toolkit import tls
from phosh_toolkit.http import Client
from phosh_toolkit.testing import server_context

from conftest import run_until
from nauta.sync.socket import Socket

# The name in the client certificate of the test CA; None is no certificate.
ROBIN = "Robin's phone"
WEBSOCKET_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"    # RFC 6455


class Handler(BaseHTTPRequestHandler):
    """GET /ws becomes a WebSocket; anything else answers {"client": the
    client certificate's name or null}."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        subject = (self.connection.getpeercert() or {}).get("subject", ())
        client = next((value for part in subject for key, value in part
                       if key == "commonName"), None)
        if self.path == "/ws":
            self.server.websockets.append(client)
            key = self.headers["Sec-WebSocket-Key"].encode() + WEBSOCKET_GUID
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", base64.b64encode(
                hashlib.sha1(key).digest()).decode())
            self.end_headers()
            self.rfile.read(1)      # until the client closes
            self.close_connection = True
            return
        body = json.dumps({"client": client}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def server(pki):
    context = server_context(pki)
    context.verify_mode = ssl.CERT_OPTIONAL
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    httpd.websockets = []
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    httpd.url = f"https://127.0.0.1:{httpd.server_address[1]}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def new_client(pki, trust):
    def make(name):
        client = Client("test/1.0")
        client.tls_database = trust
        if name is not None:
            client.certificate = tls.load(
                (pki / "client-combined.pem").read_bytes())
        return client
    return make


def by_request(client, server):
    """The certificate the server knows the client by."""
    return json.loads(client.request("GET", server.url + "/").body)["client"]


def by_websocket(client, server):
    opened, closed = [], []
    socket = Socket(opened.append, closed.append)
    socket.connect(server.url + "/ws", client)
    run_until(lambda: opened or closed)
    assert not closed
    socket.close()
    return server.websockets[-1]


# Only the first case failed before the fix; the second guards the way back.
@pytest.mark.parametrize("before, after", [(ROBIN, None), (None, ROBIN)])
def test_a_request_does_not_resume_the_websockets_session(
        new_client, server, before, after):
    assert by_websocket(new_client(before), server) == before
    assert by_request(new_client(after), server) == after
