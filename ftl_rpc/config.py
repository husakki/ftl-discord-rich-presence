"""Configuration and FTL save-path discovery for FTL Discord Rich Presence."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
import sys
from typing import Iterable, Mapping

logger = logging.getLogger(__name__)

DEFAULT_CLIENT_ID = "363414030188150801"
DEFAULT_STEAM_URL = "https://store.steampowered.com/app/212680/FTL_Faster_Than_Light/"
DEFAULT_BUTTON_LABEL = "View on Steam"
DEFAULT_LARGE_IMAGE = (
    "https://cdn.discordapp.com/app-icons/363414030188150801/"
    "6bb701757ad6232284893750cb3c5d08.png?size=512"
)
DEFAULT_POLL_INTERVAL = 2.0

ICON_STYLE_SHIP_BANNER = "ship-banner"
ICON_STYLE_SHIP_BADGE = "ship-badge"
VALID_ICON_STYLES = frozenset({ICON_STYLE_SHIP_BANNER, ICON_STYLE_SHIP_BADGE})
DEFAULT_ICON_STYLE = ICON_STYLE_SHIP_BADGE

PROTON_SAVE_REL = Path(
    "steamapps/compatdata/212680/pfx/drive_c/users/steamuser/"
    "Documents/My Games/FasterThanLight/continue.sav"
)
NATIVE_SAVE_REL = Path(".local/share/FasterThanLight/continue.sav")
WINDOWS_SAVE_REL = Path("Documents/My Games/FasterThanLight/continue.sav")
WINDOWS_ONEDRIVE_SAVE_REL = Path("OneDrive/Documents/My Games/FasterThanLight/continue.sav")

_VDF_PATH_RE = re.compile(r'"path"\s+"([^"]+)"', re.IGNORECASE)


def default_config_path(
    env: Mapping[str, str] | None = None,
    *,
    platform: str | None = None,
) -> Path:
    """Return the default config.json path for the current or specified platform."""
    target_platform = sys.platform if platform is None else platform
    environ = os.environ if env is None else env
    if target_platform == "win32":
        appdata = environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "ftl-rpc" / "config.json"
    return Path.home() / ".config" / "ftl-rpc" / "config.json"


DEFAULT_CONFIG_PATH = default_config_path()


@dataclass(frozen=True)
class Config:
    """Runtime configuration for the FTL Discord RPC daemon."""

    client_id: str = DEFAULT_CLIENT_ID
    save_path: Path = Path.home() / (
        WINDOWS_SAVE_REL if sys.platform == "win32" else NATIVE_SAVE_REL
    )
    steam_url: str = DEFAULT_STEAM_URL
    button_label: str = DEFAULT_BUTTON_LABEL
    large_image: str = DEFAULT_LARGE_IMAGE
    poll_interval: float = DEFAULT_POLL_INTERVAL
    icon_style: str = DEFAULT_ICON_STYLE


def normalize_icon_style(raw: object) -> str:
    """Validate and normalize an icon_style value, falling back to default."""
    if raw is None:
        return DEFAULT_ICON_STYLE
    cleaned = str(raw).strip().lower().replace("_", "-")
    if not cleaned:
        return DEFAULT_ICON_STYLE
    if cleaned in VALID_ICON_STYLES:
        return cleaned
    logger.warning("Invalid icon_style %r; using default %r", raw, DEFAULT_ICON_STYLE)
    return DEFAULT_ICON_STYLE


def parse_libraryfolders_vdf(vdf_path: Path) -> list[Path]:
    """Extract Steam library root directories from a libraryfolders.vdf file."""
    try:
        text = vdf_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    roots: list[Path] = []
    seen: set[Path] = set()
    for match in _VDF_PATH_RE.finditer(text):
        raw = match.group(1).replace("\\\\", "\\")
        candidate = Path(raw).expanduser()
        if candidate not in seen:
            seen.add(candidate)
            roots.append(candidate)
    return roots


def _windows_documents_dir() -> Path | None:
    """Resolve the Windows Documents known folder via SHGetFolderPathW."""
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes

        csidl_personal = 0x0005
        shgfp_type_current = 0
        max_path = 260
        buf = ctypes.create_unicode_buffer(max_path)
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.SHGetFolderPathW.argtypes = [
            wintypes.HWND,
            ctypes.c_int,
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
        ]
        shell32.SHGetFolderPathW.restype = ctypes.c_long
        if shell32.SHGetFolderPathW(None, csidl_personal, None, shgfp_type_current, buf) == 0:
            if buf.value:
                return Path(buf.value)
    except OSError:
        return None
    return None


def _windows_candidate_save_paths(
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> list[Path]:
    """Return ordered candidate continue.sav paths on Windows."""
    environ = os.environ if env is None else env
    if home is not None:
        home_dir = home
    elif environ.get("USERPROFILE"):
        home_dir = Path(environ["USERPROFILE"])
    else:
        home_dir = Path.home()

    candidates: list[Path] = []
    seen: set[Path] = set()

    def _add(path: Path) -> None:
        if path not in seen:
            seen.add(path)
            candidates.append(path)

    if home is None and sys.platform == "win32":
        docs = _windows_documents_dir()
        if docs is not None:
            _add(docs / "My Games" / "FasterThanLight" / "continue.sav")

    _add(home_dir / WINDOWS_SAVE_REL)

    onedrive = environ.get("OneDrive") or environ.get("OneDriveConsumer")
    if onedrive:
        _add(Path(onedrive) / "Documents" / "My Games" / "FasterThanLight" / "continue.sav")

    _add(home_dir / WINDOWS_ONEDRIVE_SAVE_REL)
    return candidates


def candidate_save_paths(
    home: Path | None = None,
    extra_steam_roots: Iterable[Path] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    platform: str | None = None,
) -> list[Path]:
    """Return ordered candidate continue.sav paths for Windows or Linux (Proton + native)."""
    target_platform = sys.platform if platform is None else platform
    if target_platform == "win32":
        return _windows_candidate_save_paths(home=home, env=env)

    home_dir = home or Path.home()

    seed_roots: list[Path] = [
        home_dir / ".local/share/Steam",
        home_dir / ".steam/steam",
        home_dir / ".steam/root",
        home_dir / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
    ]
    if extra_steam_roots:
        seed_roots.extend(extra_steam_roots)

    steam_roots: list[Path] = []
    seen_roots: set[Path] = set()

    def _add_root(root: Path) -> None:
        resolved = root.expanduser()
        if resolved not in seen_roots:
            seen_roots.add(resolved)
            steam_roots.append(resolved)

    for root in seed_roots:
        _add_root(root)
        vdf = root.expanduser() / "steamapps/libraryfolders.vdf"
        if vdf.is_file():
            for lib_root in parse_libraryfolders_vdf(vdf):
                _add_root(lib_root)

    candidates: list[Path] = []
    seen_paths: set[Path] = set()
    for root in steam_roots:
        sav = root / PROTON_SAVE_REL
        if sav not in seen_paths:
            seen_paths.add(sav)
            candidates.append(sav)

    native_sav = home_dir / NATIVE_SAVE_REL
    if native_sav not in seen_paths:
        candidates.append(native_sav)

    return candidates


def discover_save_path(
    home: Path | None = None,
    extra_steam_roots: Iterable[Path] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    platform: str | None = None,
) -> Path:
    """Auto-discover the active FTL continue.sav path (Windows, Proton, or native Linux)."""
    candidates = candidate_save_paths(
        home=home,
        extra_steam_roots=extra_steam_roots,
        env=env,
        platform=platform,
    )

    existing_files: list[tuple[float, Path]] = []
    for path in candidates:
        try:
            if path.is_file():
                existing_files.append((path.stat().st_mtime, path))
        except OSError:
            continue
    if existing_files:
        existing_files.sort(key=lambda item: item[0], reverse=True)
        return existing_files[0][1]

    for path in candidates:
        try:
            if path.parent.is_dir():
                return path
        except OSError:
            continue

    return candidates[0]


def _load_json_file(config_path: Path) -> dict[str, object]:
    if not config_path.is_file():
        return {}
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
        logger.warning("Ignoring non-object config file: %s", config_path)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to read config %s: %s", config_path, exc)
    return {}


def load_config(
    config_path: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Config:
    """Load configuration with precedence: env > config.json > defaults."""
    environ = os.environ if env is None else env
    cfg_path = config_path or default_config_path(env=environ)
    file_cfg = _load_json_file(cfg_path)

    client_id = (
        environ.get("FTL_DISCORD_CLIENT_ID")
        or (str(file_cfg["client_id"]) if file_cfg.get("client_id") else None)
        or DEFAULT_CLIENT_ID
    )

    raw_save_path = environ.get("FTL_SAVE_PATH") or (
        str(file_cfg["save_path"]) if file_cfg.get("save_path") else None
    )
    save_path = (
        Path(raw_save_path).expanduser()
        if raw_save_path
        else discover_save_path(env=environ)
    )

    steam_url = (
        str(file_cfg["steam_url"]) if file_cfg.get("steam_url") else DEFAULT_STEAM_URL
    )
    button_label = (
        str(file_cfg["button_label"])
        if file_cfg.get("button_label")
        else DEFAULT_BUTTON_LABEL
    )
    large_image = (
        str(file_cfg["large_image"])
        if file_cfg.get("large_image")
        else DEFAULT_LARGE_IMAGE
    )

    poll_interval = DEFAULT_POLL_INTERVAL
    if file_cfg.get("poll_interval") is not None:
        try:
            poll_interval = max(0.5, float(file_cfg["poll_interval"]))
        except (TypeError, ValueError):
            logger.warning("Invalid poll_interval in %s; using default", cfg_path)

    raw_icon_style = environ.get("FTL_ICON_STYLE") or file_cfg.get("icon_style")
    icon_style = normalize_icon_style(raw_icon_style)

    return Config(
        client_id=client_id,
        save_path=save_path,
        steam_url=steam_url,
        button_label=button_label,
        large_image=large_image,
        poll_interval=poll_interval,
        icon_style=icon_style,
    )
