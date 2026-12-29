"""Pure-Python stdlib Discord Rich Presence IPC client (Linux Unix sockets & Windows Named Pipes)."""

from __future__ import annotations

import ctypes
import json
import logging
import os
from pathlib import Path
import select
import socket
import struct
import sys
import time
from typing import Any, Mapping, Protocol, Sequence
import uuid

logger = logging.getLogger(__name__)

OP_HANDSHAKE = 0
OP_FRAME = 1
OP_CLOSE = 2
OP_PING = 3
OP_PONG = 4

_HEADER_STRUCT = struct.Struct("<II")
_MAX_FRAME_SIZE = 1024 * 1024  # 1 MiB safety cap

# Win32 constants for Named Pipe IPC (only used on Windows)
_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_OPEN_EXISTING = 3
_FILE_FLAG_OVERLAPPED = 0x40000000
_WAIT_OBJECT_0 = 0x00000000
_WAIT_TIMEOUT = 0x00000102
_ERROR_BROKEN_PIPE = 109
_ERROR_PIPE_BUSY = 231
_ERROR_NO_DATA = 232
_ERROR_PIPE_NOT_CONNECTED = 233
_ERROR_IO_PENDING = 997
_PIPE_CLOSED_ERRORS = frozenset(
    {_ERROR_BROKEN_PIPE, _ERROR_NO_DATA, _ERROR_PIPE_NOT_CONNECTED}
)


class DiscordIPCError(Exception):
    """Raised when Discord IPC protocol framing or handshake fails."""


class _IPCTransport(Protocol):
    def send_all(self, data: bytes, timeout: float) -> None: ...
    def recv_exact(self, size: int, timeout: float) -> bytes: ...
    def has_readable_data(self) -> bool: ...
    def close(self) -> None: ...


class _UnixSocketTransport:
    """POSIX AF_UNIX stream socket transport."""

    def __init__(self, path: Path, timeout: float) -> None:
        if not path.exists():
            raise FileNotFoundError(f"IPC socket not found: {path}")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect(str(path))
        except OSError:
            try:
                sock.close()
            except OSError:
                pass
            raise
        self._sock: socket.socket | None = sock

    def send_all(self, data: bytes, timeout: float) -> None:
        if self._sock is None:
            raise ConnectionResetError("Discord IPC socket is not connected")
        prev_timeout = self._sock.gettimeout()
        self._sock.settimeout(timeout)
        try:
            self._sock.sendall(data)
        finally:
            if self._sock is not None:
                try:
                    self._sock.settimeout(prev_timeout)
                except OSError:
                    pass

    def recv_exact(self, size: int, timeout: float) -> bytes:
        if self._sock is None:
            raise ConnectionResetError("Discord IPC socket is not connected")
        prev_timeout = self._sock.gettimeout()
        self._sock.settimeout(timeout)
        try:
            chunks: list[bytes] = []
            remaining = size
            while remaining > 0:
                chunk = self._sock.recv(remaining)
                if not chunk:
                    raise ConnectionResetError("Discord IPC socket closed (EOF)")
                chunks.append(chunk)
                remaining -= len(chunk)
            return b"".join(chunks)
        finally:
            if self._sock is not None:
                try:
                    self._sock.settimeout(prev_timeout)
                except OSError:
                    pass

    def has_readable_data(self) -> bool:
        if self._sock is None:
            return False
        readable, _, _ = select.select([self._sock], [], [], 0.0)
        return bool(readable)

    def close(self) -> None:
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


if sys.platform == "win32":
    from ctypes import wintypes

    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class _OVERLAPPED(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_size_t),
            ("InternalHigh", ctypes.c_size_t),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _kernel32.CreateFileW.restype = wintypes.HANDLE

    _kernel32.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
    _kernel32.WaitNamedPipeW.restype = wintypes.BOOL

    _kernel32.CreateEventW.argtypes = [
        wintypes.LPVOID,
        wintypes.BOOL,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    ]
    _kernel32.CreateEventW.restype = wintypes.HANDLE

    _kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
    _kernel32.ResetEvent.restype = wintypes.BOOL

    _kernel32.ReadFile.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(_OVERLAPPED),
    ]
    _kernel32.ReadFile.restype = wintypes.BOOL

    _kernel32.WriteFile.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(_OVERLAPPED),
    ]
    _kernel32.WriteFile.restype = wintypes.BOOL

    _kernel32.PeekNamedPipe.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.PeekNamedPipe.restype = wintypes.BOOL

    _kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _kernel32.WaitForSingleObject.restype = wintypes.DWORD

    _kernel32.GetOverlappedResult.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_OVERLAPPED),
        ctypes.POINTER(wintypes.DWORD),
        wintypes.BOOL,
    ]
    _kernel32.GetOverlappedResult.restype = wintypes.BOOL

    _kernel32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(_OVERLAPPED)]
    _kernel32.CancelIoEx.restype = wintypes.BOOL

    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    class _WinNamedPipeTransport:
        """Windows Named Pipe transport using overlapped Win32 I/O via ctypes."""

        def __init__(self, path: Path, timeout: float) -> None:
            pipe_name = str(path)
            handle = self._open_pipe(pipe_name, timeout)
            event = _kernel32.CreateEventW(None, True, False, None)
            if not event:
                err = ctypes.get_last_error()
                _kernel32.CloseHandle(handle)
                raise OSError(f"CreateEventW failed (winerr={err})")
            self._handle: int | None = handle
            self._event: int | None = event

        @staticmethod
        def _open_pipe(pipe_name: str, timeout: float) -> int:
            for attempt in range(2):
                handle = _kernel32.CreateFileW(
                    pipe_name,
                    _GENERIC_READ | _GENERIC_WRITE,
                    0,
                    None,
                    _OPEN_EXISTING,
                    _FILE_FLAG_OVERLAPPED,
                    None,
                )
                if handle != _INVALID_HANDLE_VALUE:
                    return handle
                err = ctypes.get_last_error()
                if err == _ERROR_PIPE_BUSY and attempt == 0:
                    wait_ms = max(50, min(int(timeout * 1000), 500))
                    if _kernel32.WaitNamedPipeW(pipe_name, wait_ms):
                        continue
                raise OSError(f"Cannot open Windows named pipe {pipe_name} (winerr={err})")
            raise OSError(f"Cannot open Windows named pipe {pipe_name}")

        def _await_overlapped(self, ov: _OVERLAPPED, timeout: float, op_name: str) -> int:
            assert self._handle is not None and self._event is not None
            wait_ms = max(0, int(timeout * 1000))
            wait_res = _kernel32.WaitForSingleObject(self._event, wait_ms)
            transferred = wintypes.DWORD(0)
            if wait_res == _WAIT_OBJECT_0:
                if _kernel32.GetOverlappedResult(
                    self._handle, ctypes.byref(ov), ctypes.byref(transferred), False
                ):
                    return transferred.value
                err = ctypes.get_last_error()
                if err in _PIPE_CLOSED_ERRORS:
                    raise ConnectionResetError(f"Discord IPC pipe closed during {op_name} (winerr={err})")
                raise OSError(f"GetOverlappedResult failed during {op_name} (winerr={err})")

            # Cancel pending I/O and wait for kernel completion before buffer is released.
            _kernel32.CancelIoEx(self._handle, ctypes.byref(ov))
            _kernel32.GetOverlappedResult(
                self._handle, ctypes.byref(ov), ctypes.byref(transferred), True
            )
            if wait_res == _WAIT_TIMEOUT:
                raise TimeoutError(f"Timed out during Windows named pipe {op_name}")
            raise OSError(f"WaitForSingleObject failed during {op_name} (res={wait_res})")

        def send_all(self, data: bytes, timeout: float) -> None:
            if self._handle is None or self._event is None:
                raise ConnectionResetError("Discord IPC pipe is not connected")
            deadline = time.monotonic() + timeout
            view = memoryview(data)
            offset = 0
            total = len(data)
            while offset < total:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Timed out writing to Discord IPC pipe")
                chunk = bytes(view[offset:])
                _kernel32.ResetEvent(self._event)
                ov = _OVERLAPPED(hEvent=self._event)
                written = wintypes.DWORD(0)
                ok = _kernel32.WriteFile(
                    self._handle,
                    chunk,
                    len(chunk),
                    ctypes.byref(written),
                    ctypes.byref(ov),
                )
                if ok:
                    count = written.value
                else:
                    err = ctypes.get_last_error()
                    if err == _ERROR_IO_PENDING:
                        count = self._await_overlapped(ov, remaining, "write")
                    elif err in _PIPE_CLOSED_ERRORS:
                        raise ConnectionResetError(f"Discord IPC pipe closed on write (winerr={err})")
                    else:
                        raise OSError(f"WriteFile failed (winerr={err})")
                if count == 0:
                    raise ConnectionResetError("Discord IPC pipe wrote 0 bytes")
                offset += count

        def recv_exact(self, size: int, timeout: float) -> bytes:
            if self._handle is None or self._event is None:
                raise ConnectionResetError("Discord IPC pipe is not connected")
            deadline = time.monotonic() + timeout
            chunks: list[bytes] = []
            remaining_bytes = size
            while remaining_bytes > 0:
                remaining_time = deadline - time.monotonic()
                if remaining_time <= 0:
                    raise TimeoutError("Timed out reading from Discord IPC pipe")
                buf = ctypes.create_string_buffer(remaining_bytes)
                _kernel32.ResetEvent(self._event)
                ov = _OVERLAPPED(hEvent=self._event)
                read_bytes = wintypes.DWORD(0)
                ok = _kernel32.ReadFile(
                    self._handle,
                    buf,
                    remaining_bytes,
                    ctypes.byref(read_bytes),
                    ctypes.byref(ov),
                )
                if ok:
                    count = read_bytes.value
                else:
                    err = ctypes.get_last_error()
                    if err == _ERROR_IO_PENDING:
                        count = self._await_overlapped(ov, remaining_time, "read")
                    elif err in _PIPE_CLOSED_ERRORS:
                        raise ConnectionResetError(f"Discord IPC pipe closed on read (winerr={err})")
                    else:
                        raise OSError(f"ReadFile failed (winerr={err})")
                if count == 0:
                    raise ConnectionResetError("Discord IPC pipe closed (EOF)")
                chunks.append(buf.raw[:count])
                remaining_bytes -= count
            return b"".join(chunks)

        def has_readable_data(self) -> bool:
            if self._handle is None:
                return False
            avail = wintypes.DWORD(0)
            ok = _kernel32.PeekNamedPipe(
                self._handle, None, 0, None, ctypes.byref(avail), None
            )
            if not ok:
                err = ctypes.get_last_error()
                if err in _PIPE_CLOSED_ERRORS:
                    raise ConnectionResetError(f"Discord IPC pipe closed during peek (winerr={err})")
                raise OSError(f"PeekNamedPipe failed (winerr={err})")
            return avail.value > 0

        def close(self) -> None:
            handle = self._handle
            event = self._event
            self._handle = None
            self._event = None
            if handle is not None:
                try:
                    _kernel32.CloseHandle(handle)
                except OSError:
                    pass
            if event is not None:
                try:
                    _kernel32.CloseHandle(event)
                except OSError:
                    pass


def _open_transport(path: Path, timeout: float) -> _IPCTransport:
    if sys.platform == "win32":
        return _WinNamedPipeTransport(path, timeout)
    return _UnixSocketTransport(path, timeout)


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


def discover_ipc_paths(
    env: Mapping[str, str] | None = None,
    *,
    platform: str | None = None,
) -> list[Path]:
    """Return candidate Discord IPC paths in discovery order (Linux sockets or Windows pipes)."""
    target_platform = sys.platform if platform is None else platform
    if target_platform == "win32":
        return [Path(rf"\\.\pipe\discord-ipc-{idx}") for idx in range(10)]

    environ = os.environ if env is None else env
    uid = os.getuid() if hasattr(os, "getuid") else 0
    runtime_dir = environ.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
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
    """Cross-platform Discord IPC client supporting handshake, SET_ACTIVITY, and PING/PONG."""

    def __init__(
        self,
        client_id: str,
        timeout: float = 2.0,
        socket_paths: Sequence[Path] | None = None,
    ) -> None:
        self.client_id = client_id
        self.timeout = timeout
        self._socket_paths = list(socket_paths) if socket_paths is not None else None
        self._transport: _IPCTransport | None = None
        self.socket_path: Path | None = None

    @property
    def connected(self) -> bool:
        return self._transport is not None

    def close(self) -> None:
        """Close the active IPC transport if open."""
        transport = self._transport
        self._transport = None
        self.socket_path = None
        if transport is not None:
            transport.close()

    def _candidate_paths(self) -> list[Path]:
        if self._socket_paths is not None:
            return list(self._socket_paths)
        return discover_ipc_paths()

    def connect(self) -> bool:
        """Connect to the first responsive Discord IPC endpoint and complete handshake."""
        if self.connected:
            return True

        for path in self._candidate_paths():
            transport: _IPCTransport | None = None
            try:
                transport = _open_transport(path, self.timeout)
                self._transport = transport
                self.socket_path = path
                self._handshake()
                logger.info("Connected to Discord IPC at %s", path)
                return True
            except (OSError, DiscordIPCError, ValueError) as exc:
                logger.debug("Discord IPC connection failed on %s: %s", path, exc)
                self.close()
                if transport is not None:
                    transport.close()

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
        if self._transport is None:
            raise ConnectionResetError("Discord IPC is not connected")
        self._transport.send_all(encode_frame(opcode, payload), self.timeout)

    def _read_frame(self, timeout: float | None = None) -> tuple[int, dict[str, Any]]:
        if self._transport is None:
            raise ConnectionResetError("Discord IPC is not connected")
        effective_timeout = self.timeout if timeout is None else timeout
        deadline = time.monotonic() + effective_timeout
        header = self._transport.recv_exact(_HEADER_STRUCT.size, effective_timeout)
        opcode, length = decode_header(header)
        if length > _MAX_FRAME_SIZE:
            raise DiscordIPCError(f"IPC frame too large: {length} bytes")
        if length:
            remaining = max(0.01, deadline - time.monotonic())
            raw_body = self._transport.recv_exact(length, remaining)
        else:
            raw_body = b"{}"
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DiscordIPCError(f"Invalid JSON in IPC frame: {exc}") from exc
        if not isinstance(payload, dict):
            raise DiscordIPCError(f"Expected JSON object in IPC frame, got {type(payload)}")
        return opcode, payload

    def poll_incoming(self) -> None:
        """Process any queued frames (PING -> PONG, CLOSE -> disconnect) without blocking."""
        if self._transport is None:
            return
        while self._transport is not None:
            try:
                has_data = self._transport.has_readable_data()
            except (OSError, ValueError):
                self.close()
                return
            if not has_data:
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
