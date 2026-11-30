#!/usr/bin/env bash
# Backup local: snapshot consistente de subscribers.db + replies_processed.db
# via sqlite3.Connection.backup() + tar.gz atomico + verificacion + rotation
# de 7 copias. Funciona sin Drive.
# NO te salva de: VM destruida, Oracle revoke free tier (para eso: backup_drive.sh).
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="${REPO_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/arxiv}"
ENV_FILE="${ENV_FILE:-$REPO_DIR/.env.prod}"
DATA_DIR="$REPO_DIR/data"

# Cargar BACKUP_HEALTHCHECK_URL desde ENV_FILE si no viene en el entorno
if [[ -z "${BACKUP_HEALTHCHECK_URL:-}" && -f "$ENV_FILE" ]]; then
    _raw_hc="$(grep -E '^BACKUP_HEALTHCHECK_URL=' "$ENV_FILE" | head -n1 | cut -d= -f2- || true)"
    _raw_hc="${_raw_hc#"${_raw_hc%%[![:space:]]*}"}"
    _raw_hc="${_raw_hc%"${_raw_hc##*[![:space:]]}"}"
    _raw_hc="${_raw_hc%\"}"
    _raw_hc="${_raw_hc#\"}"
    _raw_hc="${_raw_hc%\'}"
    _raw_hc="${_raw_hc#\'}"
    BACKUP_HEALTHCHECK_URL="$_raw_hc"
fi
BACKUP_HEALTHCHECK_URL="${BACKUP_HEALTHCHECK_URL:-}"
BACKUP_HEALTHCHECK_URL="${BACKUP_HEALTHCHECK_URL%/}"

_hc_ping() {
    local url="${1:-}"
    local body="${2:-}"
    if [[ -z "${BACKUP_HEALTHCHECK_URL:-}" || -z "$url" ]]; then
        return 0
    fi
    curl -fsS -m 10 -X POST --data-binary "$body" "$url" >/dev/null 2>&1 || true
}

STAGE_DIR=""
ARCHIVE=""

_cleanup() {
    if [[ -n "${STAGE_DIR:-}" && -d "${STAGE_DIR:-}" ]]; then
        rm -rf "$STAGE_DIR"
    fi
    if [[ -n "${ARCHIVE:-}" && -e "${ARCHIVE}.tmp" ]]; then
        rm -f "${ARCHIVE}.tmp"
    fi
    return 0
}

trap '_hc_ping "${BACKUP_HEALTHCHECK_URL}/fail" "backup_local failed at line $LINENO"' ERR
trap _cleanup EXIT

if [[ -n "$BACKUP_HEALTHCHECK_URL" ]]; then
    _hc_ping "${BACKUP_HEALTHCHECK_URL}/start" "backup_local started"
fi

if [[ ! -f "$DATA_DIR/subscribers.db" ]]; then
    echo "[$(date -u +%H:%M:%S)] ERROR: missing required database: $DATA_DIR/subscribers.db" >&2
    false
fi

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

STAGE_DIR="$(mktemp -d)"
chmod 700 "$STAGE_DIR"

TS="$(date -u +%Y%m%d-%H%M%S)"
ARCHIVE="$BACKUP_DIR/arxiv-$TS.tar.gz"

_needs_sudo() {
    local src="$1"
    if [[ -d "$DATA_DIR" && ! -w "$DATA_DIR" ]]; then
        return 0
    fi
    local path
    for path in "$src" "${src}-wal" "${src}-shm"; do
        if [[ -e "$path" && ! -w "$path" ]]; then
            return 0
        fi
    done
    return 1
}

_snapshot_db() {
    local src_path="$1"
    local dst_path="$2"
    local py_cmd=(python3)
    if _needs_sudo "$src_path"; then
        py_cmd=(sudo python3)
    fi
    "${py_cmd[@]}" - "$src_path" "$dst_path" <<'PY'
import os
import sqlite3
import sys

src_path, dst_path = sys.argv[1], sys.argv[2]

src = sqlite3.connect(src_path, timeout=30.0)
dst = sqlite3.connect(dst_path)
try:
    src.backup(dst, pages=256, sleep=0.05)
finally:
    dst.close()
    src.close()

chk = sqlite3.connect(dst_path)
try:
    chk.execute("PRAGMA journal_mode=DELETE").fetchall()
    res = chk.execute("PRAGMA integrity_check").fetchall()
    if res != [("ok",)]:
        raise RuntimeError(f"integrity_check failed for {dst_path}: {res!r}")
finally:
    chk.close()

for suffix in ("-wal", "-shm", "-journal"):
    sidecar = f"{dst_path}{suffix}"
    if os.path.exists(sidecar):
        os.unlink(sidecar)

os.chmod(dst_path, 0o600)
if "SUDO_UID" in os.environ and "SUDO_GID" in os.environ:
    os.chown(dst_path, int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"]))
PY
}

_snapshot_db "$DATA_DIR/subscribers.db" "$STAGE_DIR/subscribers.db"
DB_FILES=("subscribers.db")

if [[ -f "$DATA_DIR/replies_processed.db" ]]; then
    _snapshot_db "$DATA_DIR/replies_processed.db" "$STAGE_DIR/replies_processed.db"
    DB_FILES+=("replies_processed.db")
fi

EXTRA_ITEMS=()
if [[ -e "$DATA_DIR/public_digest_preview.json" ]]; then
    EXTRA_ITEMS+=("public_digest_preview.json")
fi
if [[ -d "$DATA_DIR/archive" ]]; then
    EXTRA_ITEMS+=("archive")
fi

TAR_ARGS=(-C "$STAGE_DIR" "${DB_FILES[@]}")
if (( ${#EXTRA_ITEMS[@]} > 0 )); then
    TAR_ARGS+=(-C "$DATA_DIR" "${EXTRA_ITEMS[@]}")
fi

tar czf "${ARCHIVE}.tmp" "${TAR_ARGS[@]}"
tar tzf "${ARCHIVE}.tmp" >/dev/null
test -s "${ARCHIVE}.tmp"
chmod 600 "${ARCHIVE}.tmp"
mv "${ARCHIVE}.tmp" "$ARCHIVE"

SIZE_KB="$(du -k "$ARCHIVE" | cut -f1)"
echo "[$(date -u +%H:%M:%S)] backup: $ARCHIVE (${SIZE_KB}KB) integrity=ok"

# Rotation: mantener ultimos 7 solo despues del mv atomico
old_archives=()
while IFS= read -r line; do
    [[ -n "$line" ]] && old_archives+=("$line")
done < <(ls -1t "$BACKUP_DIR"/arxiv-*.tar.gz | tail -n +8)
if (( ${#old_archives[@]} > 0 )); then
    rm -f "${old_archives[@]}"
fi

_hc_ping "${BACKUP_HEALTHCHECK_URL}" "ok: $(basename "$ARCHIVE") integrity=ok"
echo "[$(date -u +%H:%M:%S)] backup local done. manteniendo ultimos 7."
