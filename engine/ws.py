"""Implémentation minimale de WebSocket (RFC 6455) sans dépendance externe.

Suffisant pour le transport local PCC <-> interface : texte, ping/pong, close.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_FRAME = 8 * 1024 * 1024


class WSError(Exception):
    pass


async def handshake(reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                    token: str) -> str | None:
    """Négocie la connexion. Retourne le chemin demandé ou None si refusée."""
    try:
        raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10)
    except Exception:
        return None
    text = raw.decode("latin-1")
    lines = text.split("\r\n")
    if not lines or not lines[0].startswith("GET "):
        await _reject(writer, 400, "Bad Request")
        return None
    parts = lines[0].split(" ")
    path = parts[1] if len(parts) > 1 else "/"
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            headers[key.strip().lower()] = value.strip()
    supplied = headers.get("x-pcc-token")
    if supplied is None and "?" in path:
        query = path.split("?", 1)[1]
        for item in query.split("&"):
            if item.startswith("token="):
                supplied = item.split("=", 1)[1]
    if token and supplied != token:
        await _reject(writer, 401, "Unauthorized")
        return None
    key = headers.get("sec-websocket-key")
    if not key or headers.get("upgrade", "").lower() != "websocket":
        await _reject(writer, 400, "Bad Request")
        return None
    accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
    response = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept}\r\n"
        "\r\n"
    )
    writer.write(response.encode("latin-1"))
    await writer.drain()
    return path.split("?", 1)[0]


async def _reject(writer: asyncio.StreamWriter, status: int, reason: str) -> None:
    body = reason.encode()
    writer.write((f"HTTP/1.1 {status} {reason}\r\nContent-Type: text/plain\r\n"
                  f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode()
                 + body)
    try:
        await writer.drain()
    finally:
        writer.close()


def encode_frame(payload: bytes, opcode: int = 0x1) -> bytes:
    header = bytearray([0x80 | opcode])
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header += struct.pack(">H", length)
    else:
        header.append(127)
        header += struct.pack(">Q", length)
    return bytes(header) + payload


async def read_frame(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    first = await reader.readexactly(2)
    opcode = first[0] & 0x0F
    masked = bool(first[1] & 0x80)
    length = first[1] & 0x7F
    if length == 126:
        length = struct.unpack(">H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack(">Q", await reader.readexactly(8))[0]
    if length > MAX_FRAME:
        raise WSError("frame too large")
    mask = await reader.readexactly(4) if masked else b""
    payload = await reader.readexactly(length) if length else b""
    if masked:
        payload = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
    return opcode, payload


class WSClient:
    """Client WebSocket utilitaire (tests, outillage)."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer

    @classmethod
    async def connect(cls, host: str, port: int, token: str, path: str = "/ws") -> "WSClient":
        reader, writer = await asyncio.open_connection(host, port)
        key = base64.b64encode(b"pcc-simulator-key").decode()
        request = (
            f"GET {path}?token={token} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        writer.write(request.encode())
        await writer.drain()
        head = await reader.readuntil(b"\r\n\r\n")
        if b"101" not in head.split(b"\r\n")[0]:
            raise WSError(f"handshake refused: {head!r}")
        return cls(reader, writer)

    async def send(self, payload: dict) -> None:
        self.writer.write(encode_frame(json.dumps(payload).encode()))
        await self.writer.drain()

    async def recv(self, timeout: float = 10) -> dict:
        while True:
            opcode, data = await asyncio.wait_for(read_frame(self.reader), timeout)
            if opcode == 0x8:
                raise WSError("closed")
            if opcode == 0x9:
                self.writer.write(encode_frame(data, 0xA))
                await self.writer.drain()
                continue
            if opcode == 0x1:
                return json.loads(data.decode())

    async def close(self) -> None:
        try:
            self.writer.write(encode_frame(b"", 0x8))
            await self.writer.drain()
        except Exception:
            pass
        finally:
            self.writer.close()
