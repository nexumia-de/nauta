"""The HTTP side of the sync service: /health for the container and the
proxy, /ws for the devices (docs/connect.md#the-service). The first
message on a WebSocket must be "hello" with the device and either the
Subsonic credentials or a session token; then messages go to the hub."""
import asyncio
import json
import logging
import threading
import time

from nauta_sync import VERSION, navidrome
from nauta_sync.hub import Hub
from nauta_sync.tokens import Tokens
from nauta_sync.websocket import Closed, Connection, accept_key

log = logging.getLogger("nauta_sync")

HELLO_TIMEOUT = 15
# A device that says nothing for this long is gone (its network dropped
# without a goodbye): the app pings every 15 seconds.
IDLE_TIMEOUT = 60
MAX_HEADER = 16 * 1024
MAX_NAME = 100


class Service:
    def __init__(self, navidrome_url, host="0.0.0.0", port=8080, clock=time.time,
                 check=navidrome.user_name):
        self.navidrome_url = navidrome_url
        self.host = host
        self.port = port
        self.clock = clock
        self.check = check
        self.idle = IDLE_TIMEOUT
        self.tokens = Tokens(clock)
        self.hub = Hub(clock, self._later)
        self.loop = None
        self.server = None

    def _later(self, seconds, fn):
        self.loop.call_later(seconds, fn)

    async def start(self):
        self.loop = asyncio.get_running_loop()
        self.server = await asyncio.start_server(self._client, self.host, self.port,
                                                 limit=MAX_HEADER)
        self.port = self.server.sockets[0].getsockname()[1]
        log.info("listening on %s:%s, Navidrome at %s", self.host, self.port,
                 self.navidrome_url)

    def start_in_thread(self):
        """Run in a daemon thread (the app's demo); returns self once it
        listens."""
        ready = threading.Event()

        def run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(self.start())
            ready.set()
            loop.run_forever()
        threading.Thread(target=run, daemon=True, name="nauta-sync").start()
        ready.wait(10)
        return self

    def call(self, fn, *args):
        """Run fn in the service's thread (from another thread)."""
        self.loop.call_soon_threadsafe(fn, *args)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    # --- HTTP ------------------------------------------------------------

    async def _client(self, reader, writer):
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HELLO_TIMEOUT)
        except (asyncio.TimeoutError, asyncio.IncompleteReadError,
                asyncio.LimitOverrunError, OSError):
            writer.close()
            return
        lines = head.decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        headers = {}
        for line in lines[1:]:
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
        path = parts[1].split("?")[0] if len(parts) == 3 else ""
        if parts[0] in ("GET", "HEAD") and path == "/health":
            body = json.dumps({"status": "ok", "version": VERSION}).encode()
            await self._respond(writer, "200 OK", body if parts[0] == "GET" else b"",
                                len(body))
        elif parts[0] == "GET" and path == "/ws" and \
                "websocket" in headers.get("upgrade", "").lower() and \
                headers.get("sec-websocket-key") and \
                headers.get("sec-websocket-version") == "13":
            writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                          "Connection: Upgrade\r\nSec-WebSocket-Accept: "
                          f"{accept_key(headers['sec-websocket-key'])}\r\n\r\n").encode())
            await writer.drain()
            await self._socket(Connection(reader, writer))
        else:
            body = b'{"error": "not found"}'
            await self._respond(writer, "404 Not Found", body, len(body))

    async def _respond(self, writer, status, body, length):
        writer.write((f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\n"
                      f"Content-Length: {length}\r\nCache-Control: no-store\r\n"
                      "Connection: close\r\n\r\n").encode() + body)
        try:
            await writer.drain()
        finally:
            writer.close()

    # --- WebSocket ---------------------------------------------------------

    async def _socket(self, connection):
        outbox = asyncio.Queue()

        def send(message):
            outbox.put_nowait(json.dumps(message))

        async def pump():
            try:
                while True:
                    await connection.send(await outbox.get())
            except (Closed, OSError):
                pass
        writer = asyncio.ensure_future(pump())
        device = None
        try:
            hello = json.loads(await asyncio.wait_for(connection.recv(), HELLO_TIMEOUT))
            device = await self._hello(hello, send, connection)
            if device is None:
                await asyncio.sleep(0.1)    # the error goes out first
                return
            while True:
                text = await asyncio.wait_for(connection.recv(), self.idle)
                try:
                    message = json.loads(text)
                except ValueError:
                    send({"type": "error", "code": "json", "message": "Not JSON"})
                    continue
                self.hub.receive(device, message)
        except (Closed, asyncio.TimeoutError, ValueError, OSError):
            pass
        finally:
            if device is not None:
                self.hub.detach(device, connection)
            writer.cancel()
            await connection.close()

    async def _hello(self, hello, send, connection):
        """The device of a "hello", signed in, or None (error sent)."""
        if not isinstance(hello, dict):
            hello = {}
        info = hello.get("device")
        device_id = info.get("id") if isinstance(info, dict) else None
        name = info.get("name") if isinstance(info, dict) else None
        if hello.get("type") != "hello" or not isinstance(device_id, str) or \
                not 8 <= len(device_id) <= 64 or not isinstance(name, str):
            send({"type": "error", "code": "hello", "message": "Say hello first"})
            return None
        user = self.tokens.user(hello.get("token"))
        token = hello.get("token") if user else None
        if user is None:
            try:
                user = await asyncio.to_thread(self.check, self.navidrome_url,
                                               hello.get("auth"))
            except navidrome.Refused:
                send({"type": "error", "code": "auth",
                      "message": "The music server didn't accept the sign-in"})
                return None
            except navidrome.Unreachable as e:
                log.warning("Navidrome: %s", e)
                send({"type": "error", "code": "server",
                      "message": "The sync service can't reach the music server"})
                return None
            token = self.tokens.issue(user)
        name = name.strip()[:MAX_NAME] or "Device"
        send({"type": "welcome", "token": token, "user": user,
              "server": self.clock(), "version": VERSION})
        return self.hub.attach(user, device_id, name, send, connection)
