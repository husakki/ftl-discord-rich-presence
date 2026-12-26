#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/.local/bin"
BIN_LINK="${BIN_DIR}/ftl-discord-rpc"
UNIT_DIR="${HOME}/.config/systemd/user"
UNIT_NAME="ftl-discord-rpc.service"
UNIT_DEST="${UNIT_DIR}/${UNIT_NAME}"

DRY_RUN=0
UNINSTALL=0
NO_SERVICE=0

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
        -h|--help)
            cat <<'EOF'
Usage: ./install.sh [--no-service] [--dry-run] [--uninstall]

Options:
  --no-service  Install ~/.local/bin/ftl-discord-rpc only (no background service)
  --dry-run     Print actions without modifying files or systemd state
  --uninstall   Disable/stop the systemd user service and remove installed files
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
    echo "Installing ftl-discord-rpc CLI from ${SCRIPT_DIR} (without background service)..."
    run chmod +x "${SCRIPT_DIR}/ftl-discord-rpc"
    run mkdir -p "${BIN_DIR}"
    run ln -sfn "${SCRIPT_DIR}/ftl-discord-rpc" "${BIN_LINK}"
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
    echo "Installed ${BIN_LINK} (no background service)."
    echo "Set FTL's Steam Launch Options to:"
    echo "  ~/.local/bin/ftl-discord-rpc --wrap -- %command%"
    exit 0
fi

echo "Installing ftl-discord-rpc from ${SCRIPT_DIR}..."
run chmod +x "${SCRIPT_DIR}/ftl-discord-rpc"
run mkdir -p "${BIN_DIR}" "${UNIT_DIR}"
run ln -sfn "${SCRIPT_DIR}/ftl-discord-rpc" "${BIN_LINK}"
run install -m 0644 "${SCRIPT_DIR}/${UNIT_NAME}" "${UNIT_DEST}"
run systemctl --user daemon-reload
run systemctl --user enable --now "${UNIT_NAME}"

echo "Installed and started ${UNIT_NAME}."
echo "Check status with: systemctl --user status ${UNIT_NAME}"
