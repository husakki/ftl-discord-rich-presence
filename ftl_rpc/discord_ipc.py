"""Pure-Python stdlib Discord Rich Presence Unix-socket IPC client."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import select
import socket
import struct
import time
from typing import Any, Mapping, Sequence
import uuid

logger = logging.getLogger(__name__)

OP_HANDSHAKE = 0
OP_FRAME = 1
OP_CLOSE = 2
OP_PING = 3
OP_PONG = 4

_HEADER_STRUCT = struct.Struct("<II")
_MAX_FRAME_SIZE = 1024 * 1024  # 1 MiB safety cap


class DiscordIPCError(Exception):
    """Raised when Discord IPC protocol framing or handshake fails."""


def encode_frame(opcode: int, payload: Mapping[str, Any]) -> bytes:
    """Encode an IPC opcode and JSON payload with <II little-endian framing."""
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return _HEADER_STRUCT.pack(opcode, len(body)) + body


def decode_header(header: bytes) -> tuple[int, int]:
    """Decode an 8-byte <II IPC header into (opcode, payload_length)."""
    if len(header) != _HEADER_STRUCT.size:
        raise DiscordIPCError(f"Expected 8-byte IPC header, got {len(header)} bytes")
    opcode, length = _HEADER_STRUCT.unpack(header)
    return opcode, length


def discover_ipc_paths(env: Mapping[str, str] | None = None) -> list[Path]:
    """Return candidate Linux Discord IPC socket paths in discovery order."""
    environ = os.environ if env is None else env
    runtime_dir = environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    rt = Path(runtime_dir)

    directories = [
        rt,
        rt / "app" / "com.discordapp.Discord",
        rt / "app" / "dev.vencord.Vesktop",
        rt / "app" / "io.github.equicord.equibop",
        rt / "snap.discord",
        Path("/tmp"),
    ]

    paths: list[Path] = []
    seen_dirs: set[Path] = set()
    for directory in directories:
        if directory in seen_dirs:
            continue
        seen_dirs.add(directory)
        for idx in range(10):
            paths.append(directory / f"discord-ipc-{idx}")
    return paths


class DiscordIPCClient:
    """Unix-socket Discord IPC client supporting handshake, SET_ACTIVITY, and PING/PONG."""

    def __init__(
        self,
        client_id: str,
        timeout: float = 2.0,
        socket_paths: Sequence[Path] | None = None,
    ) -> None:
        self.client_id = client_id
        self.timeout = timeout
        self._socket_paths = list(socket_paths) if socket_paths is not None else None
        self._sock: socket.socket | None = None
        self.socket_path: Path | None = None

    @property
    def connected(self) -> bool:
        return self._sock is not None

    def close(self) -> None:
        """Close the active IPC socket if open."""
        sock = self._sock
        self._sock = None
        self.socket_path = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _candidate_paths(self) -> list[Path]:
        if self._socket_paths is not None:
            return list(self._socket_paths)
        return discover_ipc_paths()

    def connect(self) -> bool:
        """Connect to the first responsive Discord IPC socket and complete handshake."""
        if self.connected:
            return True

        for path in self._candidate_paths():
            if not path.exists():
                continue
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(self.timeout)
            try:
                sock.connect(str(path))
                self._sock = sock
                self.socket_path = path
                self._handshake()
                logger.info("Connected to Discord IPC at %s", path)
                return True
            except (OSError, DiscordIPCError, ValueError) as exc:
                logger.debug("Discord IPC connection failed on %s: %s", path, exc)
                self.close()
                try:
                    sock.close()
                except OSError:
                    pass

        return False

    def _handshake(self) -> dict[str, Any]:
        self._send_frame(OP_HANDSHAKE, {"v": 1, "client_id": self.client_id})
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise DiscordIPCError("Timed out waiting for Discord READY handshake")
            opcode, payload = self._read_frame(timeout=remaining)
            if opcode == OP_PING:
                self._send_frame(OP_PONG, payload)
                continue
            if opcode == OP_CLOSE:
                raise DiscordIPCError(f"Discord closed IPC during handshake: {payload}")
            if opcode == OP_FRAME:
                if payload.get("evt") == "ERROR":
                    raise DiscordIPCError(f"Discord handshake error: {payload}")
                if payload.get("cmd") == "DISPATCH" and payload.get("evt") == "READY":
                    return payload
                return payload

    def _send_frame(self, opcode: int, payload: Mapping[str, Any]) -> None:
        if self._sock is None:
            raise ConnectionResetError("Discord IPC socket is not connected")
        self._sock.sendall(encode_frame(opcode, payload))

    def _recv_exact(self, size: int) -> bytes:
        if self._sock is None:
            raise ConnectionResetError("Discord IPC socket is not connected")
        chunks: list[bytes] = []
        remaining = size
        while remaining > 0:
            chunk = self._sock.recv(remaining)
            if not chunk:
                raise ConnectionResetError("Discord IPC socket closed (EOF)")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _read_frame(self, timeout: float | None = None) -> tuple[int, dict[str, Any]]:
        if self._sock is None:
            raise ConnectionResetError("Discord IPC socket is not connected")
        prev_timeout = self._sock.gettimeout()
        if timeout is not None:
            self._sock.settimeout(timeout)
        try:
            header = self._recv_exact(_HEADER_STRUCT.size)
            opcode, length = decode_header(header)
            if length > _MAX_FRAME_SIZE:
                raise DiscordIPCError(f"IPC frame too large: {length} bytes")
            raw_body = self._recv_exact(length) if length else b"{}"
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise DiscordIPCError(f"Invalid JSON in IPC frame: {exc}") from exc
            if not isinstance(payload, dict):
                raise DiscordIPCError(f"Expected JSON object in IPC frame, got {type(payload)}")
            return opcode, payload
        finally:
            if self._sock is not None:
                try:
                    self._sock.settimeout(prev_timeout)
                except OSError:
                    pass

    def poll_incoming(self) -> None:
        """Process any queued frames (PING -> PONG, CLOSE -> disconnect) without blocking."""
        if self._sock is None:
            return
        while self._sock is not None:
            try:
                readable, _, _ = select.select([self._sock], [], [], 0.0)
            except (OSError, ValueError):
                self.close()
                return
            if not readable:
                return
            try:
                opcode, payload = self._read_frame(timeout=self.timeout)
            except (
                BrokenPipeError,
                ConnectionResetError,
                TimeoutError,
                OSError,
                DiscordIPCError,
            ) as exc:
                logger.debug("Discord IPC disconnected during poll: %s", exc)
                self.close()
                return

            if opcode == OP_PING:
                try:
                    self._send_frame(OP_PONG, payload)
                except OSError:
                    self.close()
                    return
            elif opcode == OP_CLOSE:
                logger.debug("Discord IPC sent CLOSE: %s", payload)
                self.close()
                return

    def set_activity(
        self,
        activity: dict[str, Any] | None,
        pid: int | None = None,
    ) -> bool:
        """Send SET_ACTIVITY (or clear when activity is None), reconnecting once on error."""
        effective_pid = os.getpid() if pid is None else pid
        for attempt in range(2):
            if not self.connected and not self.connect():
                return False
            nonce = str(uuid.uuid4())
            frame = {
                "cmd": "SET_ACTIVITY",
                "args": {
                    "pid": effective_pid,
                    "activity": activity,
                },
                "nonce": nonce,
            }
            try:
                self._send_frame(OP_FRAME, frame)
                self._await_nonce(nonce)
                return True
            except (
                BrokenPipeError,
                ConnectionResetError,
                TimeoutError,
                OSError,
                DiscordIPCError,
            ) as exc:
                logger.debug(
                    "SET_ACTIVITY failed (attempt %d/2): %s", attempt + 1, exc
                )
                self.close()
        return False

    def _await_nonce(self, nonce: str) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for SET_ACTIVITY ack ({nonce})")
            opcode, payload = self._read_frame(timeout=remaining)
            if opcode == OP_PING:
                self._send_frame(OP_PONG, payload)
                continue
            if opcode == OP_CLOSE:
                raise ConnectionResetError(f"Discord closed IPC: {payload}")
            if opcode == OP_FRAME:
                if payload.get("nonce") == nonce:
                    if payload.get("evt") == "ERROR":
                        raise DiscordIPCError(f"SET_ACTIVITY rejected: {payload}")
                    return payload

    def clear_activity(self, pid: int | None = None) -> bool:
        """Clear Rich Presence activity if currently connected."""
        if not self.connected:
            return True
        return self.set_activity(None, pid=pid)
