#!/usr/bin/env python3
"""Windowless Python launcher for ftl-discord-rpc on Windows (pythonw.exe)."""

from __future__ import annotations

from pathlib import Path
import sys

_REPO_ROOT = Path(__file__).resolve().parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from ftl_rpc.daemon import main

if __name__ == "__main__":
    sys.exit(main())
