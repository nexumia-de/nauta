"""The service over real sockets: /health, the handshake, sign-in with
Navidrome's getUsers (a stand-in) and a session token."""
import asyncio
import base64
import json
import os
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from nauta_sync import navidrome
from nauta_sync.service import Service
from nauta_sync.websocket import Connection, accept_key


class FakeNavidrome:
    """getUsers answers for robin's token "good" or the API key "key"."""

    def __init__(self):
        self.bodies = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                form = {k: v[0] for k, v in parse_qs(
                    self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
                outer.bodies.append((self.path, form))
                ok = form.get("t") == "good" or form.get("apiKey") == "key"
                answer = {"status": "ok", "users": {"user": [{"username": "robin"}]}} if ok \
                    else {"status": "failed", "error": {"code": 40}}
                data = json.dumps({"subsonic-response": answer}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture(scope="module")
def navidrome_stand_in():
    fake = FakeNavidrome()
    yield fake
    fake.server.shutdown()


@pytest.fixture(scope="module")
def service(navidrome_stand_in):
    return Service(navidrome_stand_in.url, "127.0.0.1", 0).start_in_thread()


async def connect(port):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    key = base64.b64encode(os.urandom(16)).decode()
    writer.write((f"GET /ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\n"
                  f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                  "Sec-WebSocket-Version: 13\r\n\r\n").encode())
    head = (await reader.readuntil(b"\r\n\r\n")).decode()
    assert head.startswith("HTTP/1.1 101") and accept_key(key) in head
    return Connection(reader, writer, client=True)


async def say(conn, **message):
    await conn.send(json.dumps(message))


async def hear(conn, kind):
    while True:
        message = json.loads(await asyncio.wait_for(conn.recv(), 5))
        if message["type"] == kind or message["type"] == "error":
            return message


def test_health(service):
    with urllib.request.urlopen(f"{service.url}/health", timeout=5) as r:
        assert json.loads(r.read())["status"] == "ok"


def test_sign_in_token_and_devices(service, navidrome_stand_in):
    async def run():
        phone = await connect(service.port)
        await say(phone, type="hello", device={"id": "phone-0001", "name": "Phone"},
                  auth={"u": "robin", "t": "good", "s": "salt"})
        welcome = await hear(phone, "welcome")
        assert welcome["user"] == "robin"
        path, form = navidrome_stand_in.bodies[-1]
        assert path == "/rest/getUsers" and form["t"] == "good"
        # The token signs in without credentials; a long message in
        # several frames sizes is fine.
        legion = await connect(service.port)
        await say(legion, type="hello", device={"id": "legion-0001", "name": "Legion Go"},
                  token=welcome["token"])
        assert (await hear(legion, "welcome"))["user"] == "robin"
        devices = await hear(phone, "devices")
        while len(devices["devices"]) < 2:
            devices = await hear(phone, "devices")
        await say(phone, type="transfer", to="legion-0001",
                  state={"queue": [{"id": "s" * 100, "title": "x" * 400}] * 50,
                         "playing": True})
        group = await hear(legion, "group")
        assert group["role"] == "player" and len(group["group"]["state"]["queue"]) == 50
        await phone.close()
        await legion.close()
    asyncio.run(run())


def test_refused_credentials(service):
    async def run():
        conn = await connect(service.port)
        await say(conn, type="hello", device={"id": "phone-0002", "name": "Phone"},
                  auth={"u": "robin", "t": "bad", "s": "salt"})
        assert (await hear(conn, "welcome"))["code"] == "auth"
    asyncio.run(run())


def test_a_hello_that_is_no_object(service):
    async def run():
        conn = await connect(service.port)
        await conn.send("[1]")
        assert (await hear(conn, "welcome"))["code"] == "hello"
    asyncio.run(run())


def test_api_key_names_the_user(navidrome_stand_in):
    assert navidrome.user_name(navidrome_stand_in.url, {"apiKey": "key"}) == "robin"
    with pytest.raises(navidrome.Refused):
        navidrome.user_name(navidrome_stand_in.url, {"u": "robin"})
    with pytest.raises(navidrome.Unreachable):
        navidrome.user_name("http://127.0.0.1:9", {"apiKey": "key"}, timeout=2)


def test_a_silent_device_is_gone(navidrome_stand_in):
    """A phone that lost its network says no goodbye."""
    service = Service(navidrome_stand_in.url, "127.0.0.1", 0)
    service.idle = 0.3
    service.start_in_thread()

    async def run():
        conn = await connect(service.port)
        await say(conn, type="hello", device={"id": "phone-0003", "name": "Phone"},
                  auth={"u": "robin", "t": "good", "s": "salt"})
        await hear(conn, "welcome")
        for _ in range(3):      # pings keep it
            await asyncio.sleep(0.2)
            await say(conn, type="ping", id=1, sent=0)
        assert (await hear(conn, "pong"))["type"] == "pong"
        assert [d.online for d in service.hub.devices.values()] == [True]
        await asyncio.sleep(0.8)
        assert [d.online for d in service.hub.devices.values()] == [False]
    asyncio.run(run())


def test_a_long_queue_with_long_titles_fits(service):
    async def run():
        conn = await connect(service.port)
        await say(conn, type="hello", device={"id": "phone-0004", "name": "Phone"},
                  auth={"u": "robin", "t": "good", "s": "salt"})
        await hear(conn, "welcome")
        await say(conn, type="start", state={"queue": [
            {"id": "s" * 22, "title": "\u97f3" * 100, "album": "\u697d" * 60}] * 2000})
        group = await hear(conn, "group")
        assert len(group["group"]["state"]["queue"]) == 2000
        await conn.close()
    asyncio.run(run())
