#!/usr/bin/env bash
# Setup YurLaps all-in-one backend + Chromium kiosk on Armbian (Orange Pi 4 Pro).
#
# Usage (from the repository root):
#   sudo YURLAPS_USER=orangepi bash docs/orange-pi/setup.sh
#
# Optional overrides:
#   YURLAPS_APP_DIR=/opt/yurlaps
#   YURLAPS_DATA_DIR=/var/lib/yurlaps
#   YURLAPS_VENV_DIR=/opt/yurlaps/.venv
#   YURLAPS_PORT=8080
#   YURLAPS_INSTALL_PIPER=1   # 0 = skip pip install piper-tts
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Jalankan dengan sudo: sudo YURLAPS_USER=orangepi bash $0" >&2
  exit 1
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
SERVICE_USER="${YURLAPS_USER:-orangepi}"
SERVICE_GROUP="$(id -gn "$SERVICE_USER" 2>/dev/null || true)"
if [[ -z "$SERVICE_GROUP" ]]; then
  echo "User '$SERVICE_USER' tidak ditemukan. Buat user desktop dulu atau set YURLAPS_USER." >&2
  exit 1
fi
HOME_DIR="$(getent passwd "$SERVICE_USER" | cut -d: -f6)"
APP_DIR="${YURLAPS_APP_DIR:-/opt/yurlaps}"
DATA_DIR="${YURLAPS_DATA_DIR:-/var/lib/yurlaps}"
VENV_DIR="${YURLAPS_VENV_DIR:-$APP_DIR/.venv}"
PORT="${YURLAPS_PORT:-8080}"
INSTALL_PIPER="${YURLAPS_INSTALL_PIPER:-1}"

APP_DIR="${APP_DIR%/}"
DATA_DIR="${DATA_DIR%/}"
VENV_DIR="${VENV_DIR%/}"
for value in "$APP_DIR" "$DATA_DIR" "$VENV_DIR" "$HOME_DIR"; do
  if [[ -z "$value" || "$value" =~ [[:space:]] ]]; then
    echo "Path tidak valid (kosong atau mengandung spasi): '$value'" >&2
    exit 1
  fi
done
if ! [[ "$PORT" =~ ^[0-9]+$ ]] || (( 10#$PORT < 1 || 10#$PORT > 65535 )); then
  echo "Port tidak valid: $PORT" >&2
  exit 1
fi

echo "[1/8] Paket sistem (Armbian 64-bit)"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends \
  ca-certificates curl rsync python3 python3-venv python3-pip \
  alsa-utils usbutils

if ! command -v chromium >/dev/null 2>&1 \
   && ! command -v chromium-browser >/dev/null 2>&1 \
   && ! command -v google-chrome >/dev/null 2>&1; then
  if ! apt-get install -y --no-install-recommends chromium; then
    if ! apt-get install -y --no-install-recommends chromium-browser; then
      echo "Peringatan: Chromium belum terpasang. Pasang browser Chromium sebelum mode kiosk." >&2
    fi
  fi
fi

echo "[2/8] Salin aplikasi ke $APP_DIR"
if [[ "$(realpath -m "$REPO_DIR")" != "$(realpath -m "$APP_DIR")" ]]; then
  mkdir -p "$APP_DIR"
  rsync -a --delete \
    --exclude '.git' --exclude '.github' \
    --exclude '.venv' --exclude 'venv' \
    --exclude '__pycache__' --exclude '*.pyc' \
    --exclude 'node_modules' --exclude 'desktop/dist' --exclude 'desktop/out' \
    "$REPO_DIR/" "$APP_DIR/"
fi
chmod +x "$APP_DIR/docs/orange-pi/kiosk.sh" "$APP_DIR/docs/orange-pi/setup.sh"

echo "[3/8] Virtualenv Python + dependensi runtime"
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
  python3 -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/pip" install --no-cache-dir -r "$APP_DIR/requirements.txt"
if [[ "$INSTALL_PIPER" == "1" ]]; then
  if ! "$VENV_DIR/bin/python" -c 'import piper_tts' 2>/dev/null \
     && ! "$VENV_DIR/bin/python" -c 'import piper' 2>/dev/null \
     && [[ ! -x "$VENV_DIR/bin/piper" ]]; then
    echo "Mencoba memasang paket Python piper-tts (opsional; bisa dilewati dengan YURLAPS_INSTALL_PIPER=0)."
    if ! "$VENV_DIR/bin/pip" install --no-cache-dir piper-tts; then
      echo "Peringatan: piper-tts gagal dipasang. Pasang biner Piper aarch64 di $APP_DIR/bin/piper." >&2
    fi
  fi
fi
mkdir -p "$APP_DIR/bin"

echo "[4/8] Folder data, suara, dan konfigurasi offline awal"
install -d -o "$SERVICE_USER" -g "$SERVICE_GROUP" -m 0750 \
  "$DATA_DIR" "$DATA_DIR/tts" "$DATA_DIR/tts/voices" "$DATA_DIR/tts/cache" \
  "$DATA_DIR/bin" "$DATA_DIR/sounds"
chown -R "$SERVICE_USER:$SERVICE_GROUP" "$APP_DIR" "$DATA_DIR"
if [[ ! -f "$DATA_DIR/config.json" ]]; then
  printf '%s\n' '{"online_enabled": false, "auto_check_updates": false}' \
    > "$DATA_DIR/config.json"
  chown "$SERVICE_USER:$SERVICE_GROUP" "$DATA_DIR/config.json"
  chmod 0600 "$DATA_DIR/config.json"
fi

echo "[5/8] Aturan USB/udev dan izin decoder"
getent group plugdev >/dev/null || groupadd plugdev
usermod -aG plugdev "$SERVICE_USER"
install -m 0644 "$APP_DIR/docs/orange-pi/99-yurlaps-decoder.rules" \
  /etc/udev/rules.d/99-yurlaps-decoder.rules
install -m 0644 "$APP_DIR/docs/orange-pi/yurlaps-rtl-sdr.conf" \
  /etc/modprobe.d/yurlaps-rtl-sdr.conf
udevadm control --reload-rules || true
udevadm trigger || true
modprobe -r dvb_usb_rtl28xxu rtl2832_sdr rtl2832 rtl8xxxu 2>/dev/null || true

echo "[6/8] Unit systemd backend + kiosk"
render_unit() {
  local source="$1" target="$2"
  sed \
    -e "s|/opt/yurlaps/.venv|$VENV_DIR|g" \
    -e "s|/opt/yurlaps|$APP_DIR|g" \
    -e "s|/var/lib/yurlaps|$DATA_DIR|g" \
    -e "s|/home/orangepi|$HOME_DIR|g" \
    -e "s|^User=.*|User=$SERVICE_USER|" \
    -e "s|^Group=.*|Group=$SERVICE_GROUP|" \
    -e "s|--port 8080|--port $PORT|g" \
    -e "s|127.0.0.1:8080|127.0.0.1:$PORT|g" \
    "$source" > "$target"
}
tmp_unit="$(mktemp)"
trap 'rm -f "$tmp_unit"' EXIT
render_unit "$APP_DIR/docs/orange-pi/yurlaps.service" "$tmp_unit"
install -m 0644 "$tmp_unit" /etc/systemd/system/yurlaps.service
render_unit "$APP_DIR/docs/orange-pi/yurlaps-kiosk.service" "$tmp_unit"
install -m 0644 "$tmp_unit" /etc/systemd/system/yurlaps-kiosk.service
rm -f "$tmp_unit"
trap - EXIT

echo "[7/8] Mengaktifkan layanan"
systemctl daemon-reload
systemctl enable yurlaps.service
systemctl enable yurlaps-kiosk.service
systemctl restart yurlaps.service

echo "[8/8] Selesai"
cat <<EOF
Backend  : http://127.0.0.1:$PORT/  (data: $DATA_DIR)
Aplikasi : $APP_DIR  (venv: $VENV_DIR)
Kiosk    : aktif otomatis setelah desktop/autologin siap (DISPLAY=:0).
Reboot sekarang untuk menerapkan blacklist DVB, grup plugdev, dan kiosk:
  sudo reboot
Periksa setelah reboot:
  systemctl status yurlaps.service yurlaps-kiosk.service
  curl -fsS http://127.0.0.1:$PORT/api/health
EOF
