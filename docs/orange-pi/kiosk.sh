#!/usr/bin/env bash
# Launch Chromium in kiosk mode for the local YurLaps backend.
set -euo pipefail

URL="${YURLAPS_URL:-http://127.0.0.1:8080/}"
PROFILE="${YURLAPS_KIOSK_PROFILE:-$HOME/.config/yurlaps-kiosk}"
BROWSER_BIN="${YURLAPS_BROWSER_BIN:-}"

if [[ -z "$BROWSER_BIN" ]]; then
  for candidate in chromium chromium-browser google-chrome-stable google-chrome; do
    if command -v "$candidate" >/dev/null 2>&1; then
      BROWSER_BIN="$(command -v "$candidate")"
      break
    fi
  done
fi
if [[ -z "$BROWSER_BIN" ]]; then
  echo "Chromium tidak ditemukan. Pasang paket chromium atau set YURLAPS_BROWSER_BIN." >&2
  exit 1
fi

# Wait for the desktop X socket when started by systemd before/at login.
if [[ -n "${DISPLAY:-}" && "$DISPLAY" =~ ^:([0-9]+)(\.[0-9]+)?$ ]]; then
  x_socket="/tmp/.X11-unix/X${BASH_REMATCH[1]}"
  for _ in $(seq 1 60); do
    [[ -S "$x_socket" ]] && break
    sleep 1
  done
  if [[ ! -S "$x_socket" ]]; then
    echo "Display $DISPLAY belum siap (X socket $x_socket tidak ditemukan)." >&2
    exit 1
  fi
fi

BASE_URL="${URL%%\?*}"
BASE_URL="${BASE_URL%/}"
HEALTH_URL="${YURLAPS_HEALTH_URL:-$BASE_URL/api/health}"
ready=0
for _ in $(seq 1 60); do
  if curl -fsS "$HEALTH_URL" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if [[ "$ready" -ne 1 ]]; then
  echo "Backend YurLaps belum siap di $HEALTH_URL." >&2
  exit 1
fi

mkdir -p "$PROFILE"
exec "$BROWSER_BIN" \
  --kiosk "$URL" \
  --user-data-dir="$PROFILE" \
  --no-first-run \
  --no-default-browser-check \
  --noerrdialogs \
  --disable-infobars \
  --disable-session-crashed-bubble \
  --disable-translate \
  --disable-features=Translate,MediaRouter \
  --autoplay-policy=no-user-gesture-required \
  --password-store=basic \
  --overscroll-history-navigation=0 \
  --disable-pinch \
  --check-for-update-interval=31536000
