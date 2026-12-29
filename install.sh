#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/.local/bin"
BIN_LINK="${BIN_DIR}/ftl-discord-rpc"
UNIT_DIR="${HOME}/.config/systemd/user"
UNIT_NAME="ftl-discord-rpc.service"
UNIT_DEST="${UNIT_DIR}/${UNIT_NAME}"
CONFIG_DIR="${HOME}/.config/ftl-rpc"
CONFIG_FILE="${CONFIG_DIR}/config.json"

DRY_RUN=0
UNINSTALL=0
NO_SERVICE=0
ICON_STYLE="ship-banner"
ICON_STYLE_SET=0

for arg in "$@"; do
    case "$arg" in
        --dry-run)
            DRY_RUN=1
            ;;
        --no-service)
            NO_SERVICE=1
            ;;
        --uninstall)
            UNINSTALL=1
            ;;
        --ship-banner)
            if [[ "$ICON_STYLE_SET" -eq 1 && "$ICON_STYLE" != "ship-banner" ]]; then
                echo "Cannot combine --ship-banner and --ship-badge" >&2
                exit 1
            fi
            ICON_STYLE="ship-banner"
            ICON_STYLE_SET=1
            ;;
        --ship-badge)
            if [[ "$ICON_STYLE_SET" -eq 1 && "$ICON_STYLE" != "ship-badge" ]]; then
                echo "Cannot combine --ship-banner and --ship-badge" >&2
                exit 1
            fi
            ICON_STYLE="ship-badge"
            ICON_STYLE_SET=1
            ;;
        -h|--help)
            cat <<'EOF'
Usage: ./install.sh [--ship-banner | --ship-badge] [--no-service] [--dry-run] [--uninstall]

Options:
  --ship-banner  Show your ship as the large Discord artwork (default)
  --ship-badge   Keep the classic FTL logo as large artwork and show your ship as a small corner icon
  --no-service   Install ~/.local/bin/ftl-discord-rpc only (no background service)
  --dry-run      Print actions without modifying files or systemd state
  --uninstall    Disable/stop the systemd user service and remove installed files
EOF
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 1
            ;;
    esac
done

run() {
    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "[dry-run] $*"
    else
        "$@"
    fi
}

configure_icon_style() {
    if [[ "$ICON_STYLE" == "ship-banner" && "$ICON_STYLE_SET" -eq 0 && ! -f "$CONFIG_FILE" ]]; then
        return 0
    fi
    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "[dry-run] set icon_style=${ICON_STYLE} in ${CONFIG_FILE}"
        return 0
    fi
    mkdir -p "${CONFIG_DIR}"
    python3 - "${CONFIG_FILE}" "${ICON_STYLE}" <<'PY'
import json
from pathlib import Path
import sys

cfg_path = Path(sys.argv[1])
icon_style = sys.argv[2]
data = {}
if cfg_path.is_file():
    try:
        loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    except (OSError, json.JSONDecodeError):
        data = {}

data["icon_style"] = icon_style
cfg_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PY
}

if [[ "$UNINSTALL" -eq 1 ]]; then
    echo "Uninstalling ftl-discord-rpc..."
    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "[dry-run] systemctl --user disable --now ${UNIT_NAME}"
    else
        systemctl --user disable --now "${UNIT_NAME}" 2>/dev/null || true
    fi
    run rm -f "${UNIT_DEST}" "${BIN_LINK}"
    run systemctl --user daemon-reload
    echo "Uninstalled ftl-discord-rpc."
    exit 0
fi

if [[ "$NO_SERVICE" -eq 1 ]]; then
    echo "Installing ftl-discord-rpc CLI from ${SCRIPT_DIR} (style: ${ICON_STYLE}, without background service)..."
    run chmod +x "${SCRIPT_DIR}/ftl-discord-rpc"
    run mkdir -p "${BIN_DIR}"
    run ln -sfn "${SCRIPT_DIR}/ftl-discord-rpc" "${BIN_LINK}"
    configure_icon_style
    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "[dry-run] systemctl --user disable --now ${UNIT_NAME}"
        echo "[dry-run] rm -f ${UNIT_DEST}"
        echo "[dry-run] systemctl --user daemon-reload"
    else
        systemctl --user disable --now "${UNIT_NAME}" 2>/dev/null || true
        if [[ -f "${UNIT_DEST}" ]]; then
            rm -f "${UNIT_DEST}"
            systemctl --user daemon-reload 2>/dev/null || true
        fi
    fi
    echo "Installed ${BIN_LINK} (style: ${ICON_STYLE}, no background service)."
    echo "Set FTL's Steam Launch Options to:"
    echo "  ~/.local/bin/ftl-discord-rpc --wrap -- %command%"
    exit 0
fi

echo "Installing ftl-discord-rpc from ${SCRIPT_DIR} (style: ${ICON_STYLE})..."
run chmod +x "${SCRIPT_DIR}/ftl-discord-rpc"
run mkdir -p "${BIN_DIR}" "${UNIT_DIR}"
run ln -sfn "${SCRIPT_DIR}/ftl-discord-rpc" "${BIN_LINK}"
configure_icon_style
run install -m 0644 "${SCRIPT_DIR}/${UNIT_NAME}" "${UNIT_DEST}"
run systemctl --user daemon-reload
run systemctl --user enable --now "${UNIT_NAME}"
run systemctl --user restart "${UNIT_NAME}"

echo "Installed and started ${UNIT_NAME} (style: ${ICON_STYLE})."
echo "Check status with: systemctl --user status ${UNIT_NAME}"
