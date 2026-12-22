"""The WebSocket protocol (RFC 6455) on asyncio streams, as far as JSON
messages need it: the accept key, text frames (fragmented ones are put
together), ping, pong and close. No extensions. Clients mask what they
send, servers don't."""
import asyncio
import base64
import hashlib
import os
import struct

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
# Largest message taken; bigger ones close the connection (1009). A
# queue of MAX_QUEUE songs with long non-Latin titles fits.
MAX_MESSAGE = 4 << 20
CONTINUATION, TEXT, BINARY, CLOSE, PING, PONG = 0, 1, 2, 8, 9, 10


class Closed(Exception):
    """The other side closed the connection, or broke the protocol."""


def accept_key(key):
    """Sec-WebSocket-Accept for a Sec-WebSocket-Key."""
    digest = hashlib.sha1((key.strip() + GUID).encode()).digest()
    return base64.b64encode(digest).decode()


def _xor(data, key):
    n = len(data)
    if not n:
        return data
    mask = (key * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(mask, "big")).to_bytes(n, "big")


def frame(opcode, payload, mask=False):
    """One final frame."""
    n = len(payload)
    bit = 0x80 if mask else 0
    head = bytes([0x80 | opcode])
    if n < 126:
        head += bytes([bit | n])
    elif n < 1 << 16:
        head += bytes([bit | 126]) + struct.pack("!H", n)
    else:
        head += bytes([bit | 127]) + struct.pack("!Q", n)
    if mask:
        key = os.urandom(4)
        return head + key + _xor(payload, key)
    return head + payload


class Connection:
    """A WebSocket after the handshake. `client`: this side is the
    client and masks its frames."""

    def __init__(self, reader, writer, client=False):
        self.reader = reader
        self.writer = writer
        self.client = client
        self.closed = False

    async def recv(self):
        """The next text message; raises Closed."""
        parts, size = [], 0
        while True:
            opcode, final, payload = await self._frame()
            if opcode in (PING, PONG, CLOSE):
                if opcode == PING:
                    await self._write(frame(PONG, payload, self.client))
                elif opcode == CLOSE:
                    await self.close()
                    raise Closed("closed by the other side")
                continue
            if opcode not in (TEXT, CONTINUATION) or \
                    (opcode == TEXT) == bool(parts):
                await self.close(1003)
                raise Closed("unexpected frame")
            size += len(payload)
            if size > MAX_MESSAGE:
                await self.close(1009)
                raise Closed("message too big")
            parts.append(payload)
            if final:
                try:
                    return b"".join(parts).decode("utf-8")
                except UnicodeDecodeError:
                    await self.close(1007)
                    raise Closed("not UTF-8") from None

    async def send(self, text):
        await self._write(frame(TEXT, text.encode("utf-8"), self.client))

    async def close(self, code=1000):
        if self.closed:
            return
        self.closed = True
        try:
            await self._write(frame(CLOSE, struct.pack("!H", code), self.client))
        except (ConnectionError, RuntimeError):
            pass
        self.writer.close()

    async def _write(self, data):
        if self.writer.is_closing():
            raise Closed("connection gone")
        self.writer.write(data)
        await self.writer.drain()

    async def _frame(self):
        try:
            b1, b2 = await self.reader.readexactly(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", await self.reader.readexactly(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", await self.reader.readexactly(8))[0]
            if n > MAX_MESSAGE:
                await self.close(1009)
                raise Closed("frame too big")
            key = await self.reader.readexactly(4) if b2 & 0x80 else None
            payload = await self.reader.readexactly(n)
        except (OSError, asyncio.IncompleteReadError) as e:
            raise Closed(str(e) or type(e).__name__) from None
        if key is not None:
            payload = _xor(payload, key)
        return b1 & 0x0F, bool(b1 & 0x80), payload
