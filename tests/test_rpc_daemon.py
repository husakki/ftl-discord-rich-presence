"""Unit tests for config, Discord IPC client, and FTL RPC daemon."""

from __future__ import annotations

from dataclasses import dataclass
import ctypes
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import types
import unittest
import uuid

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Allow tests to run independently before or alongside save-parser's ftl_save.py.
try:
    from ftl_rpc.ftl_save import FtlRunState  # type: ignore[import-not-found]
except ModuleNotFoundError:
    _stub_mod = types.ModuleType("ftl_rpc.ftl_save")

    @dataclass(frozen=True)
    class FtlRunState:  # type: ignore[no-redef]
        ship_blueprint_id: str
        ship_class: str
        ship_type: str
        ship_name: str
        sector_number: int
        sector_name: str
        difficulty: str
        dlc_enabled: bool
        beacons_explored: int
        ships_defeated: int
        sector_tree_seed: int
        is_hidden_sector: bool

    def _stub_parse(path: str | Path) -> FtlRunState:
        raise NotImplementedError("Stub parser should be mocked in tests")

    _stub_mod.FtlRunState = FtlRunState  # type: ignore[attr-defined]
    _stub_mod.parse_continue_sav = _stub_parse  # type: ignore[attr-defined]
    sys.modules["ftl_rpc.ftl_save"] = _stub_mod

from ftl_rpc.config import (
    DEFAULT_BUTTON_LABEL,
    DEFAULT_CLIENT_ID,
    DEFAULT_ICON_STYLE,
    DEFAULT_LARGE_IMAGE,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_STEAM_URL,
    ICON_STYLE_SHIP_BADGE,
    ICON_STYLE_SHIP_BANNER,
    PROTON_SAVE_REL,
    WINDOWS_ONEDRIVE_SAVE_REL,
    WINDOWS_SAVE_REL,
    Config,
    default_config_path,
    discover_save_path,
    load_config,
    normalize_icon_style,
    parse_libraryfolders_vdf,
)
from ftl_rpc.daemon import (
    FtlRpcDaemon,
    _find_ftl_pid_windows,
    _normalize_wrap_cmd,
    build_arg_parser,
    build_menu_activity,
    build_run_activity,
    find_ftl_pid,
    main as daemon_main,
    read_save_state,
)
from ftl_rpc.discord_ipc import (
    OP_FRAME,
    OP_HANDSHAKE,
    OP_PING,
    OP_PONG,
    DiscordIPCClient,
    decode_header,
    discover_ipc_paths,
    encode_frame,
)
from ftl_rpc.ships import SHIP_IMAGE_URLS


def _sample_state(
    *,
    ship_blueprint_id: str = "PLAYER_SHIP_HARD",
    ship_class: str = "Kestrel Cruiser",
    ship_type: str = "A",
    ship_name: str = "The Kestrel",
    sector_number: int = 1,
    sector_name: str = "Civilian Sector",
    difficulty: str = "Normal",
    dlc_enabled: bool = True,
    beacons_explored: int = 3,
    sector_tree_seed: int = 12345,
) -> FtlRunState:
    return FtlRunState(
        ship_blueprint_id=ship_blueprint_id,
        ship_class=ship_class,
        ship_type=ship_type,
        ship_name=ship_name,
        sector_number=sector_number,
        sector_name=sector_name,
        difficulty=difficulty,
        dlc_enabled=dlc_enabled,
        beacons_explored=beacons_explored,
        ships_defeated=2,
        sector_tree_seed=sector_tree_seed,
        is_hidden_sector=False,
    )


class _MockIPCServer:
    """In-process Unix domain socket server simulating Discord IPC."""

    def __init__(self, sock_path: Path, *, send_ping_before_ack: bool = False, drop_first_set: bool = False) -> None:
        self.sock_path = sock_path
        self.send_ping_before_ack = send_ping_before_ack
        self.drop_first_set = drop_first_set
        self.received: list[tuple[int, dict[str, object]]] = []
        self.connections = 0
        self._stop = threading.Event()
        self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._srv.bind(str(sock_path))
        self._srv.listen(4)
        self._srv.settimeout(0.2)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._active_conn: socket.socket | None = None
        self._dropped_once = False

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._active_conn is not None:
            try:
                self._active_conn.close()
            except OSError:
                pass
        try:
            self._srv.close()
        except OSError:
            pass
        self._thread.join(timeout=2.0)

    def send_unsolicited_ping(self, payload: dict[str, object]) -> None:
        if self._active_conn is not None:
            self._active_conn.sendall(encode_frame(OP_PING, payload))

    def _recv_frame(self, conn: socket.socket) -> tuple[int, dict[str, object]] | None:
        header = b""
        while len(header) < 8:
            chunk = conn.recv(8 - len(header))
            if not chunk:
                return None
            header += chunk
        op, length = decode_header(header)
        body = b""
        while len(body) < length:
            chunk = conn.recv(length - len(body))
            if not chunk:
                return None
            body += chunk
        return op, json.loads(body.decode("utf-8"))

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._srv.accept()
            except TimeoutError:
                continue
            except OSError:
                break

            self.connections += 1
            self._active_conn = conn
            conn.settimeout(0.5)
            try:
                while not self._stop.is_set():
                    try:
                        frame = self._recv_frame(conn)
                    except TimeoutError:
                        continue
                    if frame is None:
                        break
                    op, payload = frame
                    self.received.append((op, payload))
                    if op == OP_HANDSHAKE:
                        conn.sendall(
                            encode_frame(
                                OP_FRAME,
                                {"cmd": "DISPATCH", "evt": "READY", "data": {}},
                            )
                        )
                    elif op == OP_FRAME and payload.get("cmd") == "SET_ACTIVITY":
                        if self.drop_first_set and not self._dropped_once:
                            self._dropped_once = True
                            conn.close()
                            break
                        if self.send_ping_before_ack:
                            conn.sendall(encode_frame(OP_PING, {"ping": 1}))
                        conn.sendall(
                            encode_frame(
                                OP_FRAME,
                                {
                                    "cmd": "SET_ACTIVITY",
                                    "nonce": payload.get("nonce"),
                                    "data": payload.get("args"),
                                },
                            )
                        )
            except OSError:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass


class _WinMockIPCServer:
    """In-process Windows Named Pipe server simulating Discord IPC."""

    def __init__(
        self,
        pipe_path: Path,
        *,
        send_ping_before_ack: bool = False,
        drop_first_set: bool = False,
    ) -> None:
        from ctypes import wintypes

        self.pipe_path = pipe_path
        self.pipe_name = str(pipe_path)
        self.send_ping_before_ack = send_ping_before_ack
        self.drop_first_set = drop_first_set
        self.received: list[tuple[int, dict[str, object]]] = []
        self.connections = 0
        self._stop = threading.Event()
        self._write_lock = threading.Lock()
        self._active_pipe: int | None = None
        self._dropped_once = False

        class _OVERLAPPED(ctypes.Structure):
            _fields_ = [
                ("Internal", ctypes.c_size_t),
                ("InternalHigh", ctypes.c_size_t),
                ("Offset", wintypes.DWORD),
                ("OffsetHigh", wintypes.DWORD),
                ("hEvent", wintypes.HANDLE),
            ]

        self._OVERLAPPED = _OVERLAPPED
        self._wintypes = wintypes
        self._invalid_handle = ctypes.c_void_p(-1).value
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateNamedPipeW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
        ]
        k32.CreateNamedPipeW.restype = wintypes.HANDLE
        k32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.POINTER(_OVERLAPPED)]
        k32.ConnectNamedPipe.restype = wintypes.BOOL
        k32.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
        k32.DisconnectNamedPipe.restype = wintypes.BOOL
        k32.FlushFileBuffers.argtypes = [wintypes.HANDLE]
        k32.FlushFileBuffers.restype = wintypes.BOOL
        k32.CreateEventW.argtypes = [
            wintypes.LPVOID,
            wintypes.BOOL,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        k32.CreateEventW.restype = wintypes.HANDLE
        k32.ResetEvent.argtypes = [wintypes.HANDLE]
        k32.ResetEvent.restype = wintypes.BOOL
        k32.ReadFile.argtypes = [
            wintypes.HANDLE,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(_OVERLAPPED),
        ]
        k32.ReadFile.restype = wintypes.BOOL
        k32.WriteFile.argtypes = [
            wintypes.HANDLE,
            wintypes.LPCVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(_OVERLAPPED),
        ]
        k32.WriteFile.restype = wintypes.BOOL
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.GetOverlappedResult.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_OVERLAPPED),
            ctypes.POINTER(wintypes.DWORD),
            wintypes.BOOL,
        ]
        k32.GetOverlappedResult.restype = wintypes.BOOL
        k32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(_OVERLAPPED)]
        k32.CancelIoEx.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        self._k32 = k32

        self._initial_pipe = self._create_pipe_instance()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def _create_pipe_instance(self) -> int:
        pipe_access_duplex = 0x00000003
        file_flag_overlapped = 0x40000000
        pipe_type_byte = 0x00000000
        pipe_readmode_byte = 0x00000000
        pipe_wait = 0x00000000
        handle = self._k32.CreateNamedPipeW(
            self.pipe_name,
            pipe_access_duplex | file_flag_overlapped,
            pipe_type_byte | pipe_readmode_byte | pipe_wait,
            4,
            65536,
            65536,
            0,
            None,
        )
        if handle == self._invalid_handle:
            raise OSError(f"CreateNamedPipeW failed (winerr={ctypes.get_last_error()})")
        return handle

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=3.0)

    def _write_all(self, pipe: int, data: bytes) -> None:
        with self._write_lock:
            event = self._k32.CreateEventW(None, True, False, None)
            try:
                ov = self._OVERLAPPED(hEvent=event)
                written = self._wintypes.DWORD(0)
                ok = self._k32.WriteFile(pipe, data, len(data), ctypes.byref(written), ctypes.byref(ov))
                if not ok:
                    err = ctypes.get_last_error()
                    if err == 997:  # ERROR_IO_PENDING
                        self._k32.WaitForSingleObject(event, 2000)
                        self._k32.GetOverlappedResult(pipe, ctypes.byref(ov), ctypes.byref(written), False)
                    else:
                        raise OSError(f"Server WriteFile failed (winerr={err})")
            finally:
                self._k32.CloseHandle(event)

    def _read_exact(self, pipe: int, size: int, event: int) -> bytes | None:
        chunks: list[bytes] = []
        remaining = size
        while remaining > 0 and not self._stop.is_set():
            buf = ctypes.create_string_buffer(remaining)
            self._k32.ResetEvent(event)
            ov = self._OVERLAPPED(hEvent=event)
            read_bytes = self._wintypes.DWORD(0)
            ok = self._k32.ReadFile(pipe, buf, remaining, ctypes.byref(read_bytes), ctypes.byref(ov))
            if ok:
                count = read_bytes.value
            else:
                err = ctypes.get_last_error()
                if err == 997:  # ERROR_IO_PENDING
                    while not self._stop.is_set():
                        wait_res = self._k32.WaitForSingleObject(event, 100)
                        if wait_res == 0:
                            if not self._k32.GetOverlappedResult(
                                pipe, ctypes.byref(ov), ctypes.byref(read_bytes), False
                            ):
                                return None
                            count = read_bytes.value
                            break
                    else:
                        self._k32.CancelIoEx(pipe, ctypes.byref(ov))
                        self._k32.GetOverlappedResult(pipe, ctypes.byref(ov), ctypes.byref(read_bytes), True)
                        return None
                else:
                    return None
            if count == 0:
                return None
            chunks.append(buf.raw[:count])
            remaining -= count
        return b"".join(chunks) if remaining == 0 else None

    def _recv_frame(self, pipe: int, event: int) -> tuple[int, dict[str, object]] | None:
        header = self._read_exact(pipe, 8, event)
        if header is None:
            return None
        op, length = decode_header(header)
        body = self._read_exact(pipe, length, event) if length else b"{}"
        if body is None:
            return None
        return op, json.loads(body.decode("utf-8"))

    def send_unsolicited_ping(self, payload: dict[str, object]) -> None:
        pipe = self._active_pipe
        if pipe is not None:
            self._write_all(pipe, encode_frame(OP_PING, payload))

    def _serve(self) -> None:
        connect_event = self._k32.CreateEventW(None, True, False, None)
        read_event = self._k32.CreateEventW(None, True, False, None)
        next_pipe: int | None = self._initial_pipe
        try:
            while not self._stop.is_set():
                pipe = next_pipe if next_pipe is not None else self._create_pipe_instance()
                next_pipe = None
                self._k32.ResetEvent(connect_event)
                ov = self._OVERLAPPED(hEvent=connect_event)
                connected = bool(self._k32.ConnectNamedPipe(pipe, ctypes.byref(ov)))
                if not connected:
                    err = ctypes.get_last_error()
                    if err == 535:  # ERROR_PIPE_CONNECTED
                        connected = True
                    elif err == 997:  # ERROR_IO_PENDING
                        while not self._stop.is_set():
                            if self._k32.WaitForSingleObject(connect_event, 100) == 0:
                                transferred = self._wintypes.DWORD(0)
                                connected = bool(
                                    self._k32.GetOverlappedResult(
                                        pipe, ctypes.byref(ov), ctypes.byref(transferred), False
                                    )
                                )
                                break
                        if not connected:
                            self._k32.CancelIoEx(pipe, ctypes.byref(ov))
                            transferred = self._wintypes.DWORD(0)
                            self._k32.GetOverlappedResult(
                                pipe, ctypes.byref(ov), ctypes.byref(transferred), True
                            )
                            self._k32.CloseHandle(pipe)
                            continue
                    else:
                        self._k32.CloseHandle(pipe)
                        break

                self.connections += 1
                self._active_pipe = pipe
                try:
                    while not self._stop.is_set():
                        frame = self._recv_frame(pipe, read_event)
                        if frame is None:
                            break
                        op, payload = frame
                        self.received.append((op, payload))
                        if op == OP_HANDSHAKE:
                            self._write_all(
                                pipe,
                                encode_frame(
                                    OP_FRAME,
                                    {"cmd": "DISPATCH", "evt": "READY", "data": {}},
                                ),
                            )
                        elif op == OP_FRAME and payload.get("cmd") == "SET_ACTIVITY":
                            if self.drop_first_set and not self._dropped_once:
                                self._dropped_once = True
                                # Pre-create next pipe instance before disconnecting so reconnect never races.
                                next_pipe = self._create_pipe_instance()
                                break
                            if self.send_ping_before_ack:
                                self._write_all(pipe, encode_frame(OP_PING, {"ping": 1}))
                            self._write_all(
                                pipe,
                                encode_frame(
                                    OP_FRAME,
                                    {
                                        "cmd": "SET_ACTIVITY",
                                        "nonce": payload.get("nonce"),
                                        "data": payload.get("args"),
                                    },
                                ),
                            )
                except OSError:
                    pass
                finally:
                    self._active_pipe = None
                    self._k32.DisconnectNamedPipe(pipe)
                    self._k32.CloseHandle(pipe)
        finally:
            if next_pipe is not None:
                self._k32.CloseHandle(next_pipe)
            self._k32.CloseHandle(connect_event)
            self._k32.CloseHandle(read_event)


def _create_mock_ipc_server(
    tmp_dir: Path,
    *,
    send_ping_before_ack: bool = False,
    drop_first_set: bool = False,
) -> tuple[Path, _MockIPCServer | _WinMockIPCServer]:
    if sys.platform == "win32":
        pipe_path = Path(rf"\\.\pipe\ftl-rpc-test-{os.getpid()}-{uuid.uuid4().hex}")
        server: _MockIPCServer | _WinMockIPCServer = _WinMockIPCServer(
            pipe_path,
            send_ping_before_ack=send_ping_before_ack,
            drop_first_set=drop_first_set,
        )
        return pipe_path, server
    sock_path = tmp_dir / "discord-ipc-0"
    return sock_path, _MockIPCServer(
        sock_path,
        send_ping_before_ack=send_ping_before_ack,
        drop_first_set=drop_first_set,
    )


class _FakeIPC:
    """In-memory stub DiscordIPCClient for deterministic daemon tests."""

    def __init__(self) -> None:
        self.connected = False
        self.sent_activities: list[tuple[dict[str, object] | None, int | None]] = []
        self.cleared = 0
        self.closed = 0
        self.polled = 0

    def poll_incoming(self) -> None:
        self.polled += 1

    def set_activity(self, activity: dict[str, object] | None, pid: int | None = None) -> bool:
        self.connected = True
        self.sent_activities.append((activity, pid))
        return True

    def clear_activity(self, pid: int | None = None) -> bool:
        self.cleared += 1
        self.sent_activities.append((None, pid))
        return True

    def close(self) -> None:
        self.closed += 1
        self.connected = False


class TestConfig(unittest.TestCase):
    def test_defaults_and_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_default = load_config(config_path=cfg_path, env={})
            self.assertEqual(cfg_default.client_id, DEFAULT_CLIENT_ID)
            self.assertEqual(cfg_default.steam_url, DEFAULT_STEAM_URL)
            self.assertEqual(cfg_default.button_label, DEFAULT_BUTTON_LABEL)
            self.assertEqual(cfg_default.large_image, DEFAULT_LARGE_IMAGE)
            self.assertEqual(cfg_default.poll_interval, DEFAULT_POLL_INTERVAL)
            self.assertEqual(cfg_default.icon_style, DEFAULT_ICON_STYLE)

            cfg_path.write_text(
                json.dumps(
                    {
                        "client_id": "111111",
                        "save_path": "/tmp/from-config/continue.sav",
                        "poll_interval": 3.5,
                        "icon_style": "ship-badge",
                    }
                ),
                encoding="utf-8",
            )
            cfg_file = load_config(config_path=cfg_path, env={})
            self.assertEqual(cfg_file.client_id, "111111")
            self.assertEqual(cfg_file.save_path, Path("/tmp/from-config/continue.sav"))
            self.assertEqual(cfg_file.poll_interval, 3.5)
            self.assertEqual(cfg_file.icon_style, ICON_STYLE_SHIP_BADGE)

            cfg_env = load_config(
                config_path=cfg_path,
                env={
                    "FTL_DISCORD_CLIENT_ID": "222222",
                    "FTL_SAVE_PATH": "/tmp/from-env/continue.sav",
                    "FTL_ICON_STYLE": "ship_banner",
                },
            )
            self.assertEqual(cfg_env.client_id, "222222")
            self.assertEqual(cfg_env.save_path, Path("/tmp/from-env/continue.sav"))
            self.assertEqual(cfg_env.icon_style, ICON_STYLE_SHIP_BANNER)

            self.assertEqual(normalize_icon_style("ship_badge"), ICON_STYLE_SHIP_BADGE)
            self.assertEqual(normalize_icon_style("invalid-value"), DEFAULT_ICON_STYLE)

    def test_vdf_parsing_and_save_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            lib_a = tmp_path / "lib_a"
            lib_b = tmp_path / "lib_b"
            vdf = tmp_path / "libraryfolders.vdf"
            vdf.write_text(
                f'"libraryfolders"\n{{\n  "0" {{ "path" "{lib_a}" }}\n  "1" {{ "path" "{lib_b}" }}\n}}\n',
                encoding="utf-8",
            )
            roots = parse_libraryfolders_vdf(vdf)
            self.assertEqual(roots, [lib_a, lib_b])

            sav_b = lib_b / PROTON_SAVE_REL
            sav_b.parent.mkdir(parents=True, exist_ok=True)
            sav_b.write_bytes(b"fake-save")

            discovered = discover_save_path(
                home=tmp_path / "fake_home",
                extra_steam_roots=[lib_a, lib_b],
                platform="linux",
            )
            self.assertEqual(discovered, sav_b)

    def test_windows_save_path_and_config_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "userprofile"
            appdata = tmp_path / "AppData" / "Roaming"

            cfg_win = default_config_path(env={"APPDATA": str(appdata)}, platform="win32")
            self.assertEqual(cfg_win, appdata / "ftl-rpc" / "config.json")

            # Default Windows Documents path when nothing exists yet
            default_sav = discover_save_path(home=fake_home, env={}, platform="win32")
            self.assertEqual(default_sav, fake_home / WINDOWS_SAVE_REL)

            # OneDrive Documents fallback when standard Documents has no save
            onedrive_sav = fake_home / WINDOWS_ONEDRIVE_SAVE_REL
            onedrive_sav.parent.mkdir(parents=True, exist_ok=True)
            onedrive_sav.write_bytes(b"onedrive-save")
            discovered_od = discover_save_path(home=fake_home, env={}, platform="win32")
            self.assertEqual(discovered_od, onedrive_sav)

            # Standard Documents save preferred when newer
            std_sav = fake_home / WINDOWS_SAVE_REL
            std_sav.parent.mkdir(parents=True, exist_ok=True)
            std_sav.write_bytes(b"standard-save")
            os.utime(std_sav, (onedrive_sav.stat().st_atime + 10, onedrive_sav.stat().st_mtime + 10))
            discovered_std = discover_save_path(home=fake_home, env={}, platform="win32")
            self.assertEqual(discovered_std, std_sav)


class TestDiscordIPC(unittest.TestCase):
    def test_framing_encode_decode(self) -> None:
        payload = {"v": 1, "client_id": DEFAULT_CLIENT_ID}
        frame = encode_frame(OP_HANDSHAKE, payload)
        op, length = decode_header(frame[:8])
        self.assertEqual(op, OP_HANDSHAKE)
        self.assertEqual(length, len(frame) - 8)
        self.assertEqual(json.loads(frame[8:].decode("utf-8")), payload)

    def test_ipc_path_discovery(self) -> None:
        paths = discover_ipc_paths(env={"XDG_RUNTIME_DIR": "/run/user/1000"}, platform="linux")
        as_str = [p.as_posix() for p in paths]
        self.assertIn("/run/user/1000/discord-ipc-0", as_str)
        self.assertIn("/run/user/1000/app/com.discordapp.Discord/discord-ipc-0", as_str)
        self.assertIn("/run/user/1000/app/dev.vencord.Vesktop/discord-ipc-0", as_str)
        self.assertIn("/run/user/1000/app/io.github.equicord.equibop/discord-ipc-0", as_str)
        self.assertIn("/run/user/1000/snap.discord/discord-ipc-0", as_str)
        self.assertIn("/tmp/discord-ipc-9", as_str)

        win_paths = [str(p) for p in discover_ipc_paths(platform="win32")]
        self.assertEqual(len(win_paths), 10)
        self.assertEqual(win_paths[0], r"\\.\pipe\discord-ipc-0")
        self.assertEqual(win_paths[9], r"\\.\pipe\discord-ipc-9")

    def test_handshake_set_activity_ping_pong_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            endpoint, server = _create_mock_ipc_server(Path(tmp), send_ping_before_ack=True)
            server.start()
            try:
                client = DiscordIPCClient(
                    DEFAULT_CLIENT_ID, timeout=2.0, socket_paths=[endpoint]
                )
                self.assertTrue(client.connect())
                self.assertTrue(client.set_activity({"details": "Kestrel Type A"}, pid=4242))

                # Unsolicited ping handled without blocking
                server.send_unsolicited_ping({"nonce": "keepalive"})
                # Wait briefly for ping to arrive on IPC buffer
                threading.Event().wait(0.05)
                client.poll_incoming()
                # Second poll with empty buffer returns immediately
                client.poll_incoming()

                self.assertTrue(client.clear_activity(pid=4242))
                client.close()

                # Verify handshake, PONG responses, SET_ACTIVITY, and clear activity=None
                ops = [op for op, _ in server.received]
                self.assertIn(OP_HANDSHAKE, ops)
                self.assertGreaterEqual(ops.count(OP_PONG), 2)
                set_frames = [
                    p for op, p in server.received if op == OP_FRAME and p.get("cmd") == "SET_ACTIVITY"
                ]
                self.assertEqual(len(set_frames), 2)
                self.assertIsNone(set_frames[1]["args"]["activity"])  # type: ignore[index]
            finally:
                server.stop()

    def test_reconnect_on_broken_pipe_or_eof(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            endpoint, server = _create_mock_ipc_server(Path(tmp), drop_first_set=True)
            server.start()
            try:
                client = DiscordIPCClient(
                    DEFAULT_CLIENT_ID, timeout=2.0, socket_paths=[endpoint]
                )
                self.assertTrue(client.connect())
                self.assertTrue(client.set_activity({"details": "Recovered"}, pid=999))
                self.assertGreaterEqual(server.connections, 2)
                client.close()
            finally:
                server.stop()


class TestPayloadFormatting(unittest.TestCase):
    def test_run_activity_ae_and_classic(self) -> None:
        cfg = Config(icon_style=ICON_STYLE_SHIP_BANNER)
        state_ae = _sample_state(
            ship_blueprint_id="PLAYER_SHIP_HARD",
            ship_class="Kestrel Cruiser",
            ship_type="A",
            ship_name="The Kestrel",
            sector_number=1,
            sector_name="Civilian Sector",
            difficulty="Normal",
            dlc_enabled=True,
        )
        act = build_run_activity(state_ae, cfg, 1700000000)
        self.assertEqual(act["details"], "Kestrel Type A")
        self.assertEqual(act["state"], "Civilian Sector (1/8) | Normal (AE)")
        self.assertEqual(act["timestamps"], {"start": 1700000000})
        self.assertEqual(act["assets"]["large_image"], SHIP_IMAGE_URLS["PLAYER_SHIP_HARD"])
        self.assertEqual(act["assets"]["large_text"], "Kestrel Type A — The Kestrel")
        self.assertNotIn("small_image", act["assets"])
        self.assertNotIn("small_text", act["assets"])
        self.assertEqual(
            act["buttons"],
            [{"label": "View on Steam", "url": DEFAULT_STEAM_URL}],
        )

        state_classic = _sample_state(
            ship_blueprint_id="PLAYER_SHIP_CIRCLE_3",
            ship_class="Engi Cruiser",
            ship_type="C",
            ship_name="Tetragon",
            difficulty="Hard",
            dlc_enabled=False,
            sector_number=8,
            sector_name="The Last Stand",
        )
        act_classic = build_run_activity(state_classic, cfg, 1700000100)
        self.assertEqual(act_classic["details"], "Engi Type C")
        self.assertEqual(act_classic["state"], "The Last Stand (8/8) | Hard")
        self.assertEqual(
            act_classic["assets"]["large_image"], SHIP_IMAGE_URLS["PLAYER_SHIP_CIRCLE_3"]
        )
        self.assertEqual(act_classic["assets"]["large_text"], "Engi Type C — Tetragon")
        self.assertNotIn("small_image", act_classic["assets"])
        self.assertNotIn("small_text", act_classic["assets"])

        # Long custom ship name is truncated to <= 128 chars
        state_long_name = _sample_state(
            ship_blueprint_id="PLAYER_SHIP_ENERGY",
            ship_class="Zoltan Cruiser",
            ship_type="A",
            ship_name="X" * 150,
        )
        act_long = build_run_activity(state_long_name, cfg, 1700000150)
        self.assertLessEqual(len(act_long["assets"]["large_text"]), 128)

        # Modded/unknown ship falls back to FTL logo without small_image
        state_modded = _sample_state(
            ship_blueprint_id="PLAYER_SHIP_MODDED_2",
            ship_class="Modded Frigate",
            ship_type="B",
            ship_name="Modded Frigate",
            difficulty="Easy",
            dlc_enabled=True,
        )
        act_modded = build_run_activity(state_modded, cfg, 1700000200)
        self.assertEqual(act_modded["details"], "Modded Frigate Type B")
        self.assertEqual(act_modded["state"], "Civilian Sector (1/8) | Easy (AE)")
        self.assertEqual(act_modded["assets"]["large_image"], DEFAULT_LARGE_IMAGE)
        self.assertEqual(act_modded["assets"]["large_text"], "FTL: Faster Than Light (Easy • AE)")
        self.assertNotIn("small_image", act_modded["assets"])
        self.assertNotIn("small_text", act_modded["assets"])

    def test_run_activity_ship_badge_style(self) -> None:
        cfg = Config()  # ship-badge is default
        state = _sample_state(
            ship_blueprint_id="PLAYER_SHIP_HARD",
            ship_class="Kestrel Cruiser",
            ship_type="A",
            ship_name="The Kestrel",
            sector_number=3,
            sector_name="Engi Controlled Sector",
            difficulty="Normal",
            dlc_enabled=True,
        )
        act = build_run_activity(state, cfg, 1700000300)
        self.assertEqual(act["details"], "Kestrel Type A")
        self.assertEqual(act["state"], "Engi Controlled Sector (3/8) | Normal (AE)")
        self.assertEqual(act["assets"]["large_image"], DEFAULT_LARGE_IMAGE)
        self.assertEqual(act["assets"]["large_text"], "FTL: Faster Than Light (Normal • AE)")
        self.assertEqual(act["assets"]["small_image"], SHIP_IMAGE_URLS["PLAYER_SHIP_HARD"])
        self.assertEqual(act["assets"]["small_text"], "Kestrel Type A — The Kestrel")

        # Long ship name truncated in small_text
        state_long = _sample_state(ship_name="Y" * 150)
        act_long = build_run_activity(state_long, cfg, 1700000350)
        self.assertLessEqual(len(act_long["assets"]["small_text"]), 128)

        # Modded/unknown ship keeps classic logo with no small_image
        state_modded = _sample_state(
            ship_blueprint_id="PLAYER_SHIP_MODDED",
            ship_class="Modded Cruiser",
            ship_type="A",
            ship_name="Modded Cruiser",
            difficulty="Hard",
            dlc_enabled=False,
        )
        act_modded = build_run_activity(state_modded, cfg, 1700000400)
        self.assertEqual(act_modded["assets"]["large_image"], DEFAULT_LARGE_IMAGE)
        self.assertEqual(act_modded["assets"]["large_text"], "FTL: Faster Than Light (Hard)")
        self.assertNotIn("small_image", act_modded["assets"])
        self.assertNotIn("small_text", act_modded["assets"])

    def test_menu_activity(self) -> None:
        cfg = Config()
        act = build_menu_activity(cfg, 1700000500)
        self.assertEqual(act["details"], "In Hangar / Main Menu")
        self.assertEqual(act["state"], "Preparing for launch")
        self.assertEqual(act["timestamps"], {"start": 1700000500})
        self.assertEqual(act["assets"]["large_image"], DEFAULT_LARGE_IMAGE)
        self.assertNotIn("small_image", act["assets"])
        self.assertEqual(act["buttons"][0]["label"], "View on Steam")


class TestProcessDetection(unittest.TestCase):
    def _make_proc(self, proc_root: Path, pid: int, comm: str, cmdline: list[str]) -> None:
        pdir = proc_root / str(pid)
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "comm").write_text(comm + "\n", encoding="utf-8")
        (pdir / "cmdline").write_bytes(b"\x00".join(s.encode("utf-8") for s in cmdline) + b"\x00")

    def test_detects_proton_and_native_ignores_unrelated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc_root = Path(tmp)
            self._make_proc(proc_root, 100, "python3", ["python3", "ftl-discord-rpc", "--test-save", "FTLGame.exe"])
            self._make_proc(proc_root, 101, "grep", ["grep", "FTLGame.exe"])
            self.assertIsNone(find_ftl_pid(proc_root=proc_root, self_pid=9999))

            # Proton Windows path in cmdline
            self._make_proc(
                proc_root,
                200,
                "wine-preloader",
                [r"Z:\games\steam\steamapps\common\FTL Faster Than Light\FTLGame.exe"],
            )
            self.assertEqual(find_ftl_pid(proc_root=proc_root, self_pid=9999), 200)

        with tempfile.TemporaryDirectory() as tmp:
            proc_root = Path(tmp)
            self._make_proc(proc_root, 305, "FTL.amd64", ["/games/FTL/FTL.amd64"])
            self.assertEqual(find_ftl_pid(proc_root=proc_root, self_pid=9999), 305)

        with tempfile.TemporaryDirectory() as tmp:
            proc_root = Path(tmp)
            self._make_proc(proc_root, 405, "wrapper", ["/games/FTL/FTL.x86"])
            self.assertEqual(find_ftl_pid(proc_root=proc_root, self_pid=9999), 405)

    @unittest.skipUnless(sys.platform == "win32", "Windows Toolhelp32 test")
    def test_windows_toolhelp32_process_detection(self) -> None:
        exe_name = Path(sys.executable).name.lower()
        found = _find_ftl_pid_windows(self_pid=0, target_names=frozenset({exe_name}))
        self.assertIsNotNone(found)
        self.assertGreater(found, 0)  # type: ignore[arg-type]
        self.assertIsNone(
            _find_ftl_pid_windows(
                self_pid=os.getpid(),
                target_names=frozenset({"__nonexistent_ftl_test_proc__.exe"}),
            )
        )


class TestFtlRpcDaemon(unittest.TestCase):
    def test_read_save_state_retries_transient_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sav = Path(tmp) / "continue.sav"
            sav.write_bytes(b"partial")
            attempts = {"n": 0}
            expected = _sample_state()

            def flaky_parser(_path: Path) -> FtlRunState:
                attempts["n"] += 1
                if attempts["n"] < 2:
                    raise EOFError("mid-write")
                return expected

            state, exists = read_save_state(sav, parser=flaky_parser, retries=3, retry_delay=0.01)
            self.assertTrue(exists)
            self.assertEqual(state, expected)
            self.assertEqual(attempts["n"], 2)

    def test_lifecycle_diffing_and_timer_resets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sav = Path(tmp) / "continue.sav"
            cfg = Config(save_path=sav)
            fake_ipc = _FakeIPC()

            now = {"t": 1000.0}
            running_pid: dict[str, int | None] = {"pid": 5555}
            current_state: dict[str, FtlRunState] = {
                "state": _sample_state(sector_tree_seed=100, beacons_explored=1, sector_number=1)
            }

            daemon = FtlRpcDaemon(
                cfg,
                ipc=fake_ipc,  # type: ignore[arg-type]
                proc_finder=lambda: running_pid["pid"],
                save_parser=lambda _p: current_state["state"],
                clock=lambda: now["t"],
            )

            # 1. FTL running, no continue.sav -> Menu
            act1 = daemon.poll_once()
            self.assertIsNotNone(act1)
            self.assertEqual(act1["details"], "In Hangar / Main Menu")  # type: ignore[index]
            self.assertEqual(act1["timestamps"]["start"], 1000)  # type: ignore[index]
            self.assertEqual(len(fake_ipc.sent_activities), 1)

            # 2. Identical poll -> diff prevents duplicate SET_ACTIVITY
            now["t"] = 1005.0
            daemon.poll_once()
            self.assertEqual(len(fake_ipc.sent_activities), 1)

            # 3. Run starts (continue.sav appears) -> timer resets to 1050
            now["t"] = 1050.0
            sav.write_bytes(b"v1")
            act3 = daemon.poll_once()
            self.assertEqual(act3["details"], "Kestrel Type A")  # type: ignore[index]
            self.assertEqual(act3["state"], "Civilian Sector (1/8) | Normal (AE)")  # type: ignore[index]
            self.assertEqual(act3["timestamps"]["start"], 1050)  # type: ignore[index]
            self.assertEqual(len(fake_ipc.sent_activities), 2)

            # 4. Jump to next sector in same run -> timer stays 1050
            now["t"] = 1200.0
            current_state["state"] = _sample_state(
                sector_tree_seed=100,
                beacons_explored=12,
                sector_number=2,
                sector_name="Engi Controlled Sector",
            )
            sav.write_bytes(b"v2-longer")
            act4 = daemon.poll_once()
            self.assertEqual(act4["state"], "Engi Controlled Sector (2/8) | Normal (AE)")  # type: ignore[index]
            self.assertEqual(act4["timestamps"]["start"], 1050)  # type: ignore[index]
            self.assertEqual(len(fake_ipc.sent_activities), 3)

            # 5. New run via seed change -> timer resets to 1500
            now["t"] = 1500.0
            current_state["state"] = _sample_state(
                sector_tree_seed=200,
                beacons_explored=1,
                sector_number=1,
                sector_name="Civilian Sector",
            )
            sav.write_bytes(b"v3-new-seed-run")
            act5 = daemon.poll_once()
            self.assertEqual(act5["timestamps"]["start"], 1500)  # type: ignore[index]

            # 6. New run via beacons_explored decrease (same seed edge case) -> timer resets to 1600
            now["t"] = 1600.0
            current_state["state"] = _sample_state(
                sector_tree_seed=200,
                beacons_explored=0,
                sector_number=1,
            )
            sav.write_bytes(b"v4-beacons-drop-run!")
            act6 = daemon.poll_once()
            self.assertEqual(act6["timestamps"]["start"], 1600)  # type: ignore[index]

            # 7. FTL exits -> clear activity + close IPC
            running_pid["pid"] = None
            act7 = daemon.poll_once()
            self.assertIsNone(act7)
            self.assertEqual(fake_ipc.cleared, 1)
            self.assertEqual(fake_ipc.closed, 1)

    def test_wrap_mode_exit_code_and_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sav = Path(tmp) / "continue.sav"
            cfg = Config(save_path=sav, poll_interval=0.05)
            fake_ipc = _FakeIPC()

            daemon = FtlRpcDaemon(
                cfg,
                ipc=fake_ipc,  # type: ignore[arg-type]
                proc_finder=lambda: None,
            )

            rc = daemon.run_wrapped([sys.executable, "-c", "import time; time.sleep(0.08)"])
            self.assertEqual(rc, 0)
            self.assertGreaterEqual(len(fake_ipc.sent_activities), 2)
            # First sent activity is Main Menu while wrapped command is running
            first_act, first_pid = fake_ipc.sent_activities[0]
            self.assertIsNotNone(first_act)
            self.assertEqual(first_act["details"], "In Hangar / Main Menu")  # type: ignore[index]
            self.assertIsNotNone(first_pid)
            # On child exit, activity is cleared and IPC closed
            self.assertEqual(fake_ipc.cleared, 1)
            self.assertEqual(fake_ipc.closed, 1)

    def test_wrap_mode_propagates_nonzero_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sav = Path(tmp) / "continue.sav"
            cfg = Config(save_path=sav, poll_interval=0.05)
            fake_ipc = _FakeIPC()

            daemon = FtlRpcDaemon(
                cfg,
                ipc=fake_ipc,  # type: ignore[arg-type]
                proc_finder=lambda: None,
            )

            rc = daemon.run_wrapped(
                [sys.executable, "-c", "import sys, time; time.sleep(0.08); sys.exit(42)"]
            )
            self.assertEqual(rc, 42)
            self.assertEqual(fake_ipc.cleared, 1)
            self.assertEqual(fake_ipc.closed, 1)

    def test_wrap_cli_arg_parsing_and_dry_run(self) -> None:
        parser = build_arg_parser()

        ns_with_sep = parser.parse_args(["--wrap", "--", "echo", "-n", "hello"])
        self.assertTrue(ns_with_sep.wrap)
        self.assertEqual(_normalize_wrap_cmd(ns_with_sep.wrap_cmd), ["echo", "-n", "hello"])

        ns_without_sep = parser.parse_args(["--wrap", "echo", "-n", "hello"])
        self.assertTrue(ns_without_sep.wrap)
        self.assertEqual(_normalize_wrap_cmd(ns_without_sep.wrap_cmd), ["echo", "-n", "hello"])

        ns_style = parser.parse_args(["--icon-style", "ship-badge", "--once", "--dry-run"])
        self.assertEqual(ns_style.icon_style, ICON_STYLE_SHIP_BADGE)

        rc = daemon_main(
            [
                "--dry-run",
                "--wrap",
                "--",
                sys.executable,
                "-c",
                "import sys, time; time.sleep(0.05); sys.exit(7)",
            ]
        )
        self.assertEqual(rc, 7)


class TestInstallScript(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "POSIX install.sh test")
    def test_install_style_flags_and_config_persistence(self) -> None:
        install_sh = REPO_ROOT / "install.sh"
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            fake_bin = Path(tmp) / "bin"
            fake_home.mkdir()
            fake_bin.mkdir()
            # Shadow systemctl so tests never touch the user's real systemd session.
            fake_systemctl = fake_bin / "systemctl"
            fake_systemctl.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            fake_systemctl.chmod(0o755)
            env = {
                **os.environ,
                "HOME": str(fake_home),
                "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
            }

            # Conflicting flags fail cleanly
            conflict = subprocess.run(
                [str(install_sh), "--ship-banner", "--ship-badge", "--dry-run"],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(conflict.returncode, 0)
            self.assertIn("Cannot combine", conflict.stderr)

            # Seed existing config key to ensure install.sh preserves it
            cfg_file = fake_home / ".config" / "ftl-rpc" / "config.json"
            cfg_file.parent.mkdir(parents=True, exist_ok=True)
            cfg_file.write_text(json.dumps({"poll_interval": 4.0}) + "\n", encoding="utf-8")

            # Install --no-service --ship-badge
            res_badge = subprocess.run(
                [str(install_sh), "--no-service", "--ship-badge"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("ship-badge", res_badge.stdout)
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            self.assertEqual(data["poll_interval"], 4.0)
            self.assertEqual(data["icon_style"], ICON_STYLE_SHIP_BADGE)

            # Switch back to --ship-banner
            res_banner = subprocess.run(
                [str(install_sh), "--no-service", "--ship-banner"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("ship-banner", res_banner.stdout)
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            self.assertEqual(data["poll_interval"], 4.0)
            self.assertEqual(data["icon_style"], ICON_STYLE_SHIP_BANNER)

    @unittest.skipUnless(sys.platform == "win32", "Windows install.ps1 test")
    def test_windows_install_ps1_flags_and_config_persistence(self) -> None:
        install_ps1 = REPO_ROOT / "install.ps1"
        with tempfile.TemporaryDirectory() as tmp:
            fake_appdata = Path(tmp) / "AppData" / "Roaming"
            fake_appdata.mkdir(parents=True, exist_ok=True)
            env = {**os.environ, "APPDATA": str(fake_appdata)}

            def _run_ps1(*args: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(install_ps1),
                        *args,
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                )

            conflict = _run_ps1("-ShipBanner", "-ShipBadge", "-DryRun")
            self.assertNotEqual(conflict.returncode, 0)
            self.assertIn("Cannot combine", conflict.stderr)

            cfg_file = fake_appdata / "ftl-rpc" / "config.json"
            cfg_file.parent.mkdir(parents=True, exist_ok=True)
            cfg_file.write_text(json.dumps({"poll_interval": 4.0}) + "\n", encoding="utf-8")

            res_badge = _run_ps1("-NoService", "-ShipBadge")
            self.assertEqual(res_badge.returncode, 0, res_badge.stderr)
            self.assertIn("ship-badge", res_badge.stdout)
            self.assertIn("ftl-discord-rpc.pyw", res_badge.stdout)
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            self.assertEqual(data["poll_interval"], 4.0)
            self.assertEqual(data["icon_style"], ICON_STYLE_SHIP_BADGE)

            res_banner = _run_ps1("-NoService", "-ShipBanner")
            self.assertEqual(res_banner.returncode, 0, res_banner.stderr)
            self.assertIn("ship-banner", res_banner.stdout)
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            self.assertEqual(data["poll_interval"], 4.0)
            self.assertEqual(data["icon_style"], ICON_STYLE_SHIP_BANNER)

            res_dry = _run_ps1("-DryRun", "-ShipBadge")
            self.assertEqual(res_dry.returncode, 0, res_dry.stderr)
            self.assertIn("FTL Discord RPC.lnk", res_dry.stdout)


if __name__ == "__main__":
    unittest.main()
