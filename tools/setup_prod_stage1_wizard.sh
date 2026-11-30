#!/usr/bin/env bash
#
# Interactive wizard for the manual (HITL) production steps of Stage 1.
# Generated using the /wizard skill from .agents/skills/wizard/template.sh.
#
# Everything above the "STAGES" marker is the wizard library: do not hand-edit
# it. Author the per-step stages below the marker.

set -euo pipefail

# ──────────────────────────────────────────────────────────────────────────
# Wizard library: delightful, consistent UX, identical across every wizard.
# ──────────────────────────────────────────────────────────────────────────

if [[ -t 1 ]] && command -v tput >/dev/null 2>&1 && [[ "$(tput colors 2>/dev/null || echo 0)" -ge 8 ]]; then
  BOLD=$(tput bold); DIM=$(tput dim); RESET=$(tput sgr0)
  BLUE=$(tput setaf 4); GREEN=$(tput setaf 2); YELLOW=$(tput setaf 3)
else
  BOLD=""; DIM=""; RESET=""; BLUE=""; GREEN=""; YELLOW=""
fi

# Author sets this at the top of the stages section.
TOTAL_STAGES=0

_STAGE_INDEX=0
ENV_FILE="${ENV_FILE:-.env}"
WRITTEN_ENV=()    # KEYs written to ENV_FILE this run
WRITTEN_SECRET=() # secret NAMEs set this run
SKIPPED=()        # things we couldn't do (e.g. gh missing)

# _clear wipes the terminal so only the current step is on screen. No-op when
# output isn't a terminal, so piped logs stay readable.
_clear() {
  [[ -t 1 ]] || return 0
  if command -v tput >/dev/null 2>&1 && tput clear 2>/dev/null; then return 0; fi
  printf '\033[2J\033[3J\033[H'
}

# banner "Title" shows the opening frame: what this wizard does.
banner() {
  _clear
  printf '\n%s%s  %s%s\n' "$BOLD" "$BLUE" "$1" "$RESET"
  printf '%s  %s stages%s\n\n' "$DIM" "$TOTAL_STAGES" "$RESET"
  printf '%s  You drive the browser; this wizard tells you exactly what to do and\n' "$DIM"
  printf '  captures the values you copy back. Stop any time with Ctrl-C and re-run\n'
  printf '  later, since it remembers values already saved.%s\n' "$RESET"
  pause "Ready to start?"
}

# stage "Name" clears the screen, then announces a stage and shows progress.
# Clearing keeps only the current step on screen.
stage() {
  _clear
  _STAGE_INDEX=$((_STAGE_INDEX + 1))
  printf '\n%s%s▸ Stage %s/%s · %s%s\n' \
    "$BOLD" "$BLUE" "$_STAGE_INDEX" "$TOTAL_STAGES" "$1" "$RESET"
}

# say "..." prints a plain instruction line.
say()  { printf '  %s\n' "$1"; }
# step "..." is a numbered-feeling action the human takes in the browser.
step() { printf '  %s•%s %s\n' "$BLUE" "$RESET" "$1"; }
note() { printf '  %s%s%s\n' "$DIM" "$1" "$RESET"; }
warn() { printf '  %s⚠ %s%s\n' "$YELLOW" "$1" "$RESET"; }

# open_url URL opens it in the human's browser, cross-platform incl. WSL.
open_url() {
  local url="$1"
  printf '  %s↗ opening%s %s\n' "$GREEN" "$RESET" "$url"
  { if   command -v wslview     >/dev/null 2>&1; then wslview "$url"
    elif command -v explorer.exe >/dev/null 2>&1; then explorer.exe "$url"
    elif command -v xdg-open    >/dev/null 2>&1; then xdg-open "$url"
    elif command -v open        >/dev/null 2>&1; then open "$url"
    else false; fi
  } >/dev/null 2>&1 || warn "couldn't open a browser, so visit it manually: $url"
}

# pause "msg" waits for the human to confirm they've done the manual part.
pause() {
  printf '  %s%s%s ' "$DIM" "${1:-Press Enter to continue}" "$RESET"
  read -r _ || true
}

# confirm "question" is a y/N gate; returns success on yes.
confirm() {
  local reply=""
  printf '  %s? %s [y/N] ' "$YELLOW" "$1"
  read -r reply || true
  [[ "$reply" =~ ^[Yy] ]]
}

# _existing KEY: current value of KEY in ENV_FILE, if any, with write_env's single
# quotes or a plain dotenv double-quoted value undone.
_existing() {
  [[ -f "$ENV_FILE" ]] || return 1
  local line value sq="'\\''"; line=$(grep -E "^${1}=" "$ENV_FILE" | tail -n1) || return 1
  value="${line#*=}"
  if [[ "$value" == \'*\' ]]; then value="${value:1:${#value}-2}"; value="${value//"$sq"/\'}"
  elif [[ "$value" == \"*\" ]]; then
    value="${value:1:${#value}-2}"
    [[ "$value" == *[\\\$\"]* ]] && return 1   # escapes, $ or ": can't decode safely; ask again
  fi
  printf '%s' "$value"
}

# ask KEY "Prompt" reads a value into $KEY. Offers the existing .env value as
# a default on re-runs (Enter keeps it). Visible input (non-secret), edited
# with Readline. Fails at EOF with no input.
ask() {
  local key="$1" prompt="$2" current input s=$'\001' e=$'\002' p rc=0
  current=$(_existing "$key" || true)
  # Readline needs the colour codes wrapped in \001..\002 to place the cursor.
  p="  $s$BOLD$e$prompt$s$RESET$e "
  [[ -n "$current" ]] && p+="$s$DIM$e[Enter keeps current]$s$RESET$e "
  read -e -r -p "$p" input || rc=1
  if (( rc )) && [[ -z "$input" ]]; then return 1; fi
  [[ -z "$input" && -n "$current" ]] && input="$current"
  printf -v "$key" '%s' "$input"
}

# ask_secret KEY "Prompt" is like ask, but input is hidden.
ask_secret() {
  local key="$1" prompt="$2" current input rc=0
  current=$(_existing "$key" || true)
  if [[ -n "$current" ]]; then
    printf '  %s%s%s %s[Enter keeps current]%s ' "$BOLD" "$prompt" "$RESET" "$DIM" "$RESET"
  else
    printf '  %s%s%s ' "$BOLD" "$prompt" "$RESET"
  fi
  read -rs input || rc=1
  printf '\n'
  if (( rc )) && [[ -z "$input" ]]; then return 1; fi
  [[ -z "$input" && -n "$current" ]] && input="$current"
  printf -v "$key" '%s' "$input"
}

# write_env KEY VALUE upserts KEY='VALUE' into ENV_FILE (replaces any existing
# line) and sets $KEY. Idempotent. Creates ENV_FILE at mode 0600; writes through
# a symlink and keeps an existing file's mode.
write_env() {
  local key="$1" value="$2" tmp sq="'\\''"
  [[ -e "$ENV_FILE" ]] || (umask 077 && : > "$ENV_FILE")
  tmp=$(mktemp)
  grep -vE "^${key}=" "$ENV_FILE" > "$tmp" || true
  printf "%s='%s'\n" "$key" "${value//\'/$sq}" >> "$tmp"
  cat "$tmp" > "$ENV_FILE"
  rm -f "$tmp"
  printf -v "$key" '%s' "$value"
  WRITTEN_ENV+=("$key")
  printf '  %s✓ wrote%s %s → %s\n' "$GREEN" "$RESET" "$key" "$ENV_FILE"
}

# set_secret NAME VALUE sets a GitHub Actions repo secret via gh. Falls back
# to a warning (and records it) if gh is unavailable or unauthenticated.
set_secret() {
  local name="$1" value="$2"
  if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    if printf '%s' "$value" | gh secret set "$name" >/dev/null 2>&1; then
      WRITTEN_SECRET+=("$name")
      printf '  %s✓ set%s GitHub secret %s\n' "$GREEN" "$RESET" "$name"
      return
    fi
  fi
  SKIPPED+=("GitHub secret $name (set it manually: gh secret set $name)")
  warn "skipped GitHub secret $name: gh not ready; set it later"
}

# set_var NAME VALUE sets a GitHub Actions repo variable (non-secret).
set_var() {
  local name="$1" value="$2"
  if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    if gh variable set "$name" --body "$value" >/dev/null 2>&1; then
      printf '  %s✓ set%s GitHub variable %s\n' "$GREEN" "$RESET" "$name"
      return
    fi
  fi
  SKIPPED+=("GitHub variable $name")
  warn "skipped GitHub variable $name, gh not ready; set it later"
}

# finish clears, then shows a closing summary of everything configured.
finish() {
  _clear
  printf '\n%s%s  ✓ Setup complete%s\n' "$BOLD" "$GREEN" "$RESET"
  (( ${#WRITTEN_ENV[@]} ))    && note "wrote ${#WRITTEN_ENV[@]} value(s) to $ENV_FILE: ${WRITTEN_ENV[*]}"
  (( ${#WRITTEN_SECRET[@]} )) && note "set ${#WRITTEN_SECRET[@]} GitHub secret(s): ${WRITTEN_SECRET[*]}"
  if (( ${#SKIPPED[@]} )); then
    printf '\n'; warn "still to do by hand:"
    for s in "${SKIPPED[@]}"; do note "  - $s"; done
  fi
  printf '\n'
}

# ──────────────────────────────────────────────────────────────────────────
# STAGES: author this section. One stage() per step the human takes.
# Replace the example below. Set TOTAL_STAGES to match the stages you write.
# Keep every stage inside run_wizard and the last line as is: bash then parses
# the whole file before the first prompt, so an edit mid-run can't break it.
# ──────────────────────────────────────────────────────────────────────────

run_wizard() {

ENV_FILE="${ENV_FILE:-.env.prod}"
if [[ "$ENV_FILE" == ".env" ]]; then
  ENV_FILE=".env.prod"
fi

TOTAL_STAGES=7

banner "The Daily Abstract — Stage 1 Production Setup"

# ── Stage 1: .env.prod permissions & password-manager custody ─────────────
stage "VM .env.prod permissions & secret custody"
say "Run this wizard inside the repo on your VM (or pass ENV_FILE=/path/to/.env.prod)."
step "On the VM, restrict .env.prod permissions: chmod 600 $ENV_FILE"
step "Verify EXPOSE_ADMIN=0 and SUBSCRIBE_RATE_PER_HOUR=5 in $ENV_FILE."
step "Save SUBSCRIPTIONS_SECRET, SMTP_PASS, and MAILSAC_API_KEY in your password manager."
ask SUBSCRIPTIONS_DOMAIN "Enter your public subdomain (e.g. arxivdaily.ignorelist.com):"
if [[ -f "$ENV_FILE" ]]; then
  chmod 600 "$ENV_FILE" || warn "Could not chmod 600 $ENV_FILE"
fi
pause "Confirm secrets are saved in your password manager (Enter to continue)"

# ── Stage 2: Mandatory DMARC TXT record in FreeDNS ────────────────────────
stage "FreeDNS: Mandatory DMARC TXT record"
say "DMARC is mandatory so mailbox providers accept one-click unsubscribe and deliverability stays healthy."
open_url "https://freedns.afraid.org/subdomain/"
step "Add a TXT record for subdomain: _dmarc.${SUBSCRIPTIONS_DOMAIN}"
step "Value: v=DMARC1; p=none"
warn "RFC 7489 note: do NOT add rua=mailto:you@gmail.com (Gmail does not publish _report._dmarc authorization)."
pause "Save the TXT record in FreeDNS, then press Enter to verify via dig"
if command -v dig >/dev/null 2>&1; then
  note "dig +short TXT _dmarc.${SUBSCRIPTIONS_DOMAIN}:"
  dig +short TXT "_dmarc.${SUBSCRIPTIONS_DOMAIN}" || true
else
  note "dig not installed locally; run on VM: dig +short TXT _dmarc.${SUBSCRIPTIONS_DOMAIN}"
fi
pause "Press Enter to continue"

# ── Stage 3: Healthchecks.io (4 checks) ───────────────────────────────────
stage "Healthchecks.io: 4 monitoring checks"
say "Free tier includes 20 checks. Create/verify these 4 checks and paste their ping URLs."
open_url "https://healthchecks.io/"
step "1) Digest check: Cron '0 7 * * *', TZ America/Lima, Grace 2-4 hours."
ask HEALTHCHECK_URL "Paste HEALTHCHECK_URL:"
step "2) Listener heartbeat: Period 1 hour, Grace 2 hours (used when POLL_INTERVAL_S=2100)."
ask HEALTHCHECK_URL_LISTENER "Paste HEALTHCHECK_URL_LISTENER:"
step "3) Local backup check: Period 1 day, Grace 2 hours."
ask BACKUP_HEALTHCHECK_URL "Paste BACKUP_HEALTHCHECK_URL:"
step "4) Google Drive backup check: Period 1 day, Grace 4 hours."
ask BACKUP_DRIVE_HEALTHCHECK_URL "Paste BACKUP_DRIVE_HEALTHCHECK_URL:"
write_env HEALTHCHECK_URL "$HEALTHCHECK_URL"
write_env HEALTHCHECK_URL_LISTENER "$HEALTHCHECK_URL_LISTENER"
write_env BACKUP_HEALTHCHECK_URL "$BACKUP_HEALTHCHECK_URL"
write_env BACKUP_DRIVE_HEALTHCHECK_URL "$BACKUP_DRIVE_HEALTHCHECK_URL"

# ── Stage 4: UptimeRobot monitor ──────────────────────────────────────────
stage "UptimeRobot: Public /health monitor"
open_url "https://dashboard.uptimerobot.com/"
step "Create an HTTP(S) / Keyword monitor:"
say "  URL: https://${SUBSCRIPTIONS_DOMAIN}/health"
say "  Interval: 5 minutes · Expected keyword: ok"
pause "Press Enter once the UptimeRobot monitor is active"

# ── Stage 5: Google Drive rclone OAuth (Production mode) ──────────────────
stage "Google Drive rclone OAuth (avoid 7-day token expiry)"
say "Google Cloud OAuth apps left in 'Testing' mode expire refresh tokens every 7 days."
open_url "https://console.cloud.google.com/apis/credentials/consent"
step "In Google Cloud Console -> OAuth consent screen, publish the app status to Production."
step "On the VM, ensure 'rclone config' has remote 'gdrive' configured (and test 'rclone lsf gdrive:arxiv-backup/')."
pause "Press Enter once rclone gdrive remote is verified in Production mode"

# ── Stage 6: VM Backup cron & WAL restore drill ───────────────────────────
stage "VM Cron & SQLite WAL backup/restore drill"
say "Add a daily cron job chained with '&&' (NOT ';') so Drive sync aborts if local backup fails:"
note "  15 3 * * * cd ~/arxiv-digest && ./tools/backup_local.sh && ./tools/backup_drive.sh >> /var/log/arxiv-backup.log 2>&1"
step "Run once manually on the VM: ./tools/backup_local.sh && ./tools/backup_drive.sh"
step "Verify restore integrity in a private temp directory:"
note "  RESTORE_DIR=\$(mktemp -d) && tar xzf \$(ls -1t /var/backups/arxiv/arxiv-*.tar.gz | head -n1) -C \"\$RESTORE_DIR\""
note "  python3 -c \"import sqlite3; print(sqlite3.connect('\$RESTORE_DIR/subscribers.db').execute('PRAGMA integrity_check').fetchall())\""
note "  rm -rf \"\$RESTORE_DIR\""
pause "Press Enter once the manual backup + restore drill returned [('ok',)]"

# ── Stage 7: Verify Resend DKIM h= & List-Unsubscribe ─────────────────────
stage "Resend DKIM h= & List-Unsubscribe verification"
open_url "https://resend.com/domains"
step "Trigger a test digest on the VM:"
note "  docker compose -f docker-compose.prod.yml --env-file .env.prod exec digest python -c 'from main import run_digest; run_digest()'"
step "Open the delivered email in Gmail -> 'Show original' and confirm:"
say "  • SPF: PASS, DKIM: PASS, DMARC: PASS"
say "  • DKIM-Signature 'h=' header includes list-unsubscribe and list-unsubscribe-post"
say "  • Footer displays arXiv interoperability acknowledgment + non-affiliation notice"
pause "Press Enter once verified"

finish
}

run_wizard "$@"; exit
