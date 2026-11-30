#!/usr/bin/env bash
# Backup off-VM: sube el ultimo backup local a Google Drive via rclone.
# Asume que backup_local.sh ya corrio (encadenado en cron).
# Rotation: mantiene ultimos 30 dias en Drive (mas que local que son 7).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="${REPO_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/arxiv}"
ENV_FILE="${ENV_FILE:-$REPO_DIR/.env.prod}"

# Cargar BACKUP_DRIVE_HEALTHCHECK_URL desde ENV_FILE si no viene en el entorno
if [[ -z "${BACKUP_DRIVE_HEALTHCHECK_URL:-}" && -f "$ENV_FILE" ]]; then
    _raw_hc="$(grep -E '^BACKUP_DRIVE_HEALTHCHECK_URL=' "$ENV_FILE" | head -n1 | cut -d= -f2- || true)"
    _raw_hc="${_raw_hc#"${_raw_hc%%[![:space:]]*}"}"
    _raw_hc="${_raw_hc%"${_raw_hc##*[![:space:]]}"}"
    _raw_hc="${_raw_hc%\"}"
    _raw_hc="${_raw_hc#\"}"
    _raw_hc="${_raw_hc%\'}"
    _raw_hc="${_raw_hc#\'}"
    BACKUP_DRIVE_HEALTHCHECK_URL="$_raw_hc"
fi
BACKUP_DRIVE_HEALTHCHECK_URL="${BACKUP_DRIVE_HEALTHCHECK_URL:-}"
BACKUP_DRIVE_HEALTHCHECK_URL="${BACKUP_DRIVE_HEALTHCHECK_URL%/}"

_hc_ping() {
    local url="${1:-}"
    local body="${2:-}"
    if [[ -z "${BACKUP_DRIVE_HEALTHCHECK_URL:-}" || -z "$url" ]]; then
        return 0
    fi
    curl -fsS -m 10 -X POST --data-binary "$body" "$url" >/dev/null 2>&1 || true
}

trap '_hc_ping "${BACKUP_DRIVE_HEALTHCHECK_URL}/fail" "backup_drive failed at line $LINENO"' ERR

shopt -s nullglob
candidates=("$BACKUP_DIR"/arxiv-*.tar.gz)
shopt -u nullglob

if (( ${#candidates[@]} == 0 )); then
    echo "[$(date -u +%H:%M:%S)] ERROR: no local backup found in $BACKUP_DIR" >&2
    false
fi

LATEST="$(ls -1t "${candidates[@]}" | head -n1)"

# Verificar que el ultimo backup no tenga mas de 26 horas
if [[ -n "$(find "$LATEST" -mmin +1560)" ]]; then
    echo "[$(date -u +%H:%M:%S)] ERROR: latest backup $LATEST is older than 26h" >&2
    false
fi

LATEST_NAME="$(basename "$LATEST")"
echo "[$(date -u +%H:%M:%S)] uploading $LATEST to gdrive:arxiv-backup/"
rclone copy "$LATEST" gdrive:arxiv-backup/

# Verificar que el objeto existe en remoto
rclone lsf "gdrive:arxiv-backup/$LATEST_NAME" | grep -Fxq "$LATEST_NAME"

# Prune Drive (mantener ultimos 30 dias)
rclone delete gdrive:arxiv-backup/ --min-age 30d

_hc_ping "${BACKUP_DRIVE_HEALTHCHECK_URL}" "ok: $LATEST_NAME"
echo "[$(date -u +%H:%M:%S)] drive backup done: $LATEST_NAME"
