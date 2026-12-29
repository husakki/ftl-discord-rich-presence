"""FTL: Faster Than Light Discord Rich Presence daemon and CLI."""

from __future__ import annotations

import argparse
import ctypes
from dataclasses import asdict, replace
import json
import logging
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import time
from typing import Any, Callable

from ftl_rpc.config import (
    ICON_STYLE_SHIP_BADGE,
    VALID_ICON_STYLES,
    Config,
    load_config,
)
from ftl_rpc.discord_ipc import DiscordIPCClient
from ftl_rpc.ftl_save import FtlRunState, parse_continue_sav
from ftl_rpc.ships import get_ship_image_url

logger = logging.getLogger(__name__)

FTL_PROCESS_NAMES = frozenset({"ftlgame.exe", "ftl.amd64", "ftl.x86"})
_IGNORED_INTERPRETERS = frozenset(
    {"python", "python3", "grep", "egrep", "fgrep", "rg", "pgrep", "sh", "bash", "zsh"}
)


def _basename_any_os(token: str) -> str:
    """Return the filename portion of a Unix or Windows path token."""
    cleaned = token.strip().strip('"').strip("'")
    if not cleaned:
        return ""
    return cleaned.replace("\\", "/").rsplit("/", 1)[-1].lower()


def _find_ftl_pid_windows(
    self_pid: int,
    target_names: frozenset[str] = FTL_PROCESS_NAMES,
) -> int | None:
    """Detect a running FTL process on Windows using Toolhelp32."""
    from ctypes import wintypes

    th32cs_snapprocess = 0x00000002
    max_path = 260
    invalid_handle_value = ctypes.c_void_p(-1).value

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * max_path),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_PROCESSENTRY32W),
    ]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_PROCESSENTRY32W),
    ]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    snapshot = kernel32.CreateToolhelp32Snapshot(th32cs_snapprocess, 0)
    if snapshot == invalid_handle_value:
        return None

    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            return None
        while True:
            pid = int(entry.th32ProcessID)
            if pid != self_pid and entry.szExeFile.lower() in target_names:
                return pid
            if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snapshot)

    return None


def find_ftl_pid(proc_root: Path | None = None, self_pid: int | None = None) -> int | None:
    """Detect a running FTL process (Windows/Proton FTLGame.exe or native FTL.amd64/FTL.x86)."""
    own_pid = os.getpid() if self_pid is None else self_pid
    if proc_root is None and sys.platform == "win32":
        return _find_ftl_pid_windows(own_pid)

    effective_proc_root = Path("/proc") if proc_root is None else proc_root
    try:
        entries = list(effective_proc_root.iterdir())
    except OSError:
        return None

    for entry in entries:
        name = entry.name
        if not name.isdigit():
            continue
        pid = int(name)
        if pid == own_pid:
            continue

        try:
            comm = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip().lower()
        except OSError:
            comm = ""
        if comm in FTL_PROCESS_NAMES:
            return pid

        try:
            raw_cmdline = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if not raw_cmdline:
            continue

        parts = [
            part.decode("utf-8", errors="replace")
            for part in raw_cmdline.split(b"\x00")
            if part
        ]
        if not parts:
            continue

        exe_name = _basename_any_os(parts[0])
        if exe_name in FTL_PROCESS_NAMES:
            return pid
        if exe_name in _IGNORED_INTERPRETERS:
            continue
        for arg in parts[1:]:
            if _basename_any_os(arg) in FTL_PROCESS_NAMES:
                return pid

    return None


def read_save_state(
    save_path: Path,
    parser: Callable[[Path], FtlRunState] = parse_continue_sav,
    retries: int = 3,
    retry_delay: float = 0.15,
) -> tuple[FtlRunState | None, bool]:
    """Read and parse continue.sav with retries for mid-write races.

    Returns (state, exists):
    - (FtlRunState, True) when parsed successfully
    - (None, False) when continue.sav does not exist (Main Menu / Hangar)
    - (None, True) when continue.sav exists but could not be parsed after retries
    """
    if not save_path.is_file():
        return None, False

    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            return parser(save_path), True
        except FileNotFoundError:
            return None, False
        except (OSError, ValueError, EOFError, struct.error) as exc:
            last_exc = exc
            if attempt + 1 < retries:
                time.sleep(retry_delay)

    logger.warning("Failed to parse %s after %d attempts: %s", save_path, retries, last_exc)
    return None, True


def build_run_activity(
    state: FtlRunState,
    config: Config,
    start_ts: int,
) -> dict[str, Any]:
    """Build the Discord Rich Presence activity dict for an active FTL run."""
    ae_suffix = " • AE" if state.dlc_enabled else ""
    state_ae_suffix = " (AE)" if state.dlc_enabled else ""
    game_text = f"FTL: Faster Than Light ({state.difficulty}{ae_suffix})"
    ship_short = state.ship_class.removesuffix(" Cruiser")
    ship_img = get_ship_image_url(state.ship_blueprint_id)

    if ship_img is not None:
        ship_text = f"{ship_short} Type {state.ship_type} — {state.ship_name}"
        if len(ship_text) > 128:
            ship_text = ship_text[:127] + "…"
        if config.icon_style == ICON_STYLE_SHIP_BADGE:
            assets: dict[str, str] = {
                "large_image": config.large_image,
                "large_text": game_text,
                "small_image": ship_img,
                "small_text": ship_text,
            }
        else:
            assets = {
                "large_image": ship_img,
                "large_text": ship_text,
            }
    else:
        assets = {
            "large_image": config.large_image,
            "large_text": game_text,
        }

    return {
        "details": f"{ship_short} Type {state.ship_type}",
        "state": f"{state.sector_name} ({state.sector_number}/8) | {state.difficulty}{state_ae_suffix}",
        "timestamps": {"start": int(start_ts)},
        "assets": assets,
        "buttons": [
            {
                "label": config.button_label,
                "url": config.steam_url,
            }
        ],
    }


def build_menu_activity(config: Config, start_ts: int) -> dict[str, Any]:
    """Build the Discord Rich Presence activity dict for Main Menu / Hangar."""
    return {
        "details": "In Hangar / Main Menu",
        "state": "Preparing for launch",
        "timestamps": {"start": int(start_ts)},
        "assets": {
            "large_image": config.large_image,
            "large_text": "FTL: Faster Than Light",
        },
        "buttons": [
            {
                "label": config.button_label,
                "url": config.steam_url,
            }
        ],
    }


class FtlRpcDaemon:
    """Polls FTL process + continue.sav and keeps Discord Rich Presence updated."""

    def __init__(
        self,
        config: Config,
        ipc: DiscordIPCClient | None = None,
        *,
        dry_run: bool = False,
        proc_finder: Callable[[], int | None] = find_ftl_pid,
        save_parser: Callable[[Path], FtlRunState] = parse_continue_sav,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.config = config
        self.ipc = ipc if ipc is not None else DiscordIPCClient(config.client_id)
        self.dry_run = dry_run
        self._find_pid = proc_finder
        self._save_parser = save_parser
        self._clock = clock

        self._stop_requested = False
        self._ftl_running = False
        self._in_menu = False
        self._run_start_ts: int | None = None
        self._last_seed: int | None = None
        self._last_beacons: int | None = None
        self._last_save_sig: tuple[int, int] | None = None
        self._last_state: FtlRunState | None = None
        self._last_sent_activity: dict[str, Any] | None = None

    def request_stop(self) -> None:
        self._stop_requested = True

    def _reset_session(self) -> None:
        self._ftl_running = False
        self._in_menu = False
        self._run_start_ts = None
        self._last_seed = None
        self._last_beacons = None
        self._last_save_sig = None
        self._last_state = None
        self._last_sent_activity = None

    def _compute_save_state(self) -> tuple[FtlRunState | None, bool]:
        save_path = self.config.save_path
        try:
            st = save_path.stat()
        except OSError:
            self._last_save_sig = None
            self._last_state = None
            return None, False

        sig = (st.st_mtime_ns, st.st_size)
        if sig == self._last_save_sig and self._last_state is not None:
            return self._last_state, True

        state, exists = read_save_state(save_path, parser=self._save_parser)
        if not exists:
            self._last_save_sig = None
            self._last_state = None
            return None, False

        if state is not None:
            self._last_save_sig = sig
            self._last_state = state
            return state, True

        # Parse failed on existing file; keep previous valid state if we have one.
        return self._last_state, True

    def _update_run_timer(self, state: FtlRunState | None) -> int:
        now = int(self._clock())
        if self._run_start_ts is None:
            self._run_start_ts = now

        if state is None:
            self._in_menu = True
            return self._run_start_ts

        new_run = False
        if self._in_menu:
            new_run = True
        elif self._last_seed is not None and state.sector_tree_seed != self._last_seed:
            new_run = True
        elif self._last_beacons is not None and state.beacons_explored < self._last_beacons:
            new_run = True

        if new_run:
            self._run_start_ts = now

        self._in_menu = False
        self._last_seed = state.sector_tree_seed
        self._last_beacons = state.beacons_explored
        return self._run_start_ts

    def poll_once(self, fallback_pid: int | None = None) -> dict[str, Any] | None:
        """Execute one poll cycle. Returns the current activity dict (or None if FTL not running)."""
        ftl_pid = self._find_pid()
        if ftl_pid is None:
            ftl_pid = fallback_pid

        if ftl_pid is None:
            if self._ftl_running:
                logger.info("FTL exited; clearing Discord Rich Presence")
                if not self.dry_run:
                    self.ipc.clear_activity()
                    self.ipc.close()
                else:
                    print(json.dumps({"activity": None}))
            self._reset_session()
            return None

        if not self._ftl_running:
            logger.info("Detected FTL process (pid=%d)", ftl_pid)
            self._ftl_running = True
            self._run_start_ts = int(self._clock())

        state, exists = self._compute_save_state()
        if exists and state is not None:
            start_ts = self._update_run_timer(state)
            activity = build_run_activity(state, self.config, start_ts)
        else:
            start_ts = self._update_run_timer(None)
            activity = build_menu_activity(self.config, start_ts)

        if self.dry_run:
            if activity != self._last_sent_activity:
                print(json.dumps(activity, indent=2))
                self._last_sent_activity = activity
            return activity

        if self.ipc.connected:
            self.ipc.poll_incoming()

        needs_send = activity != self._last_sent_activity or not self.ipc.connected
        if needs_send:
            if self.ipc.set_activity(activity, pid=ftl_pid):
                self._last_sent_activity = activity
                logger.info(
                    "Updated Discord presence: %s | %s",
                    activity["details"],
                    activity["state"],
                )
            else:
                logger.debug("Discord IPC unavailable; will retry on next poll")

        return activity

    def shutdown(self) -> None:
        """Cleanly clear activity and close IPC socket on daemon exit."""
        if not self.dry_run and self.ipc.connected:
            try:
                self.ipc.clear_activity()
            finally:
                self.ipc.close()
        self._reset_session()

    def run_wrapped(self, cmd: list[str]) -> int:
        """Spawn a command, maintain Discord Rich Presence until it exits, then clean up."""
        if not cmd:
            raise ValueError("Wrapped command must not be empty")

        logger.info(
            "Launching wrapped command (%s) with FTL Discord RPC (client_id=%s, save_path=%s, poll=%.1fs)",
            cmd[0],
            self.config.client_id,
            self.config.save_path,
            self.config.poll_interval,
        )
        proc = subprocess.Popen(cmd)
        try:
            while not self._stop_requested and proc.poll() is None:
                self.poll_once(fallback_pid=proc.pid)
                if self._stop_requested or proc.poll() is not None:
                    break
                deadline = time.monotonic() + self.config.poll_interval
                while not self._stop_requested:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    try:
                        proc.wait(timeout=min(remaining, 0.2))
                        break
                    except subprocess.TimeoutExpired:
                        continue
        finally:
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                except OSError:
                    pass
            self.shutdown()

        returncode = proc.returncode if proc.returncode is not None else 0
        logger.info("Wrapped command exited with code %d", returncode)
        return returncode

    def run(self, once: bool = False) -> int:
        """Run the polling loop until stopped (or once if once=True)."""
        if once:
            self.poll_once()
            return 0

        logger.info(
            "Starting FTL Discord RPC daemon (client_id=%s, save_path=%s, poll=%.1fs)",
            self.config.client_id,
            self.config.save_path,
            self.config.poll_interval,
        )
        try:
            while not self._stop_requested:
                self.poll_once()
                if self._stop_requested:
                    break
                time.sleep(self.config.poll_interval)
        finally:
            self.shutdown()
        return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ftl-discord-rpc",
        description="Discord Rich Presence daemon for FTL: Faster Than Light.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single poll iteration and exit.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print Rich Presence JSON payloads without connecting to Discord IPC.",
    )
    parser.add_argument(
        "--test-save",
        metavar="PATH",
        help="Parse a continue.sav file, print the parsed state and Rich Presence JSON, and exit.",
    )
    parser.add_argument(
        "--wrap",
        action="store_true",
        help="Run a wrapped command (e.g. Steam %%command%%) and exit cleanly when it finishes.",
    )
    parser.add_argument(
        "--icon-style",
        choices=sorted(VALID_ICON_STYLES),
        default=None,
        help=(
            "In-run Discord image layout: 'ship-badge' (classic FTL logo with small ship "
            "corner icon, default) or 'ship-banner' (ship as main image)."
        ),
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging.",
    )
    parser.add_argument(
        "wrap_cmd",
        nargs=argparse.REMAINDER,
        metavar="COMMAND",
        help="Command to execute when --wrap is specified (optional leading -- is stripped).",
    )
    return parser


def _normalize_wrap_cmd(raw_cmd: list[str]) -> list[str]:
    """Strip an optional leading '--' separator from wrapped command arguments."""
    if raw_cmd and raw_cmd[0] == "--":
        return raw_cmd[1:]
    return list(raw_cmd)


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    wrap_cmd = _normalize_wrap_cmd(args.wrap_cmd)
    if args.wrap and not wrap_cmd:
        parser.error("--wrap requires a command to run (e.g. --wrap -- %command%)")
    if not args.wrap and args.wrap_cmd:
        parser.error(f"unrecognized arguments: {' '.join(args.wrap_cmd)}")

    log_level = logging.DEBUG if args.debug else logging.INFO
    if sys.stderr is None:
        logging.basicConfig(level=log_level, handlers=[logging.NullHandler()])
    else:
        logging.basicConfig(
            level=log_level,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        )

    config = load_config()
    if args.icon_style:
        config = replace(config, icon_style=args.icon_style)

    if args.test_save:
        save_path = Path(args.test_save).expanduser()
        state = parse_continue_sav(save_path)
        activity = build_run_activity(state, config, int(time.time()))
        output = {
            "save_path": str(save_path),
            "parsed_state": asdict(state),
            "activity": activity,
        }
        print(json.dumps(output, indent=2))
        return 0

    daemon = FtlRpcDaemon(config, dry_run=args.dry_run)

    def _handle_signal(signum: int, _frame: Any) -> None:
        logger.info("Received signal %d; shutting down", signum)
        daemon.request_stop()

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _handle_signal)

    if args.wrap:
        try:
            return daemon.run_wrapped(wrap_cmd)
        except FileNotFoundError as exc:
            logger.error("Wrapped command not found: %s", exc)
            return 127

    return daemon.run(once=args.once)


if __name__ == "__main__":
    sys.exit(main())
