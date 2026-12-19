#!/bin/sh
# Makes the device start in the desk launcher instead of the Raspberry Pi desktop,
# and starts the Claude status receiver at boot. Run it once, on the Pi:
#
#     sh ~/desk/tools/install_boot.sh
#
# Undo it with:  sh ~/desk/tools/uninstall_boot.sh
#
# Run it as your normal user, not with sudo. It asks for your password only for the
# system parts. Setting DESK_BOOT_DRY_RUN=1 skips the system parts (for testing).

set -e

DRY="${DESK_BOOT_DRY_RUN:-}"
if [ -z "$DRY" ] && [ "$(id -u)" -eq 0 ]; then
    echo "Run this as your normal user, without sudo." >&2
    exit 1
fi

DESK="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="$(id -un)"
SYSTEM_AUTOSTART="${LABWC_SYSTEM_AUTOSTART:-/etc/xdg/labwc/autostart}"
USER_DIR="${LABWC_USER_DIR:-$HOME/.config/labwc}"
USER_AUTOSTART="$USER_DIR/autostart"
BEGIN="# >>> desk launcher (added by install_boot.sh) >>>"
END="# <<< desk launcher <<<"
TAG="# desk: "

chmod +x "$DESK/tools/start_launcher.sh"
mkdir -p "$USER_DIR" "$DESK/state"

# ---- 1. The desktop session starts the launcher instead of the panel and wallpaper ----
# Start from the owner's own autostart file if there is one, otherwise from the system
# default (which also starts things we want to keep, such as display settings). Switch
# off the lines that start the panel and the desktop background, and add the launcher.
# Keep the owner's own file (never our own earlier version) so uninstall can restore it.
if [ -f "$USER_AUTOSTART" ] && [ ! -f "$USER_AUTOSTART.before-desk" ] \
        && ! grep -qF "$BEGIN" "$USER_AUTOSTART"; then
    cp "$USER_AUTOSTART" "$USER_AUTOSTART.before-desk"
fi
if [ -f "$USER_AUTOSTART" ]; then
    BASE="$USER_AUTOSTART"
elif [ -f "$SYSTEM_AUTOSTART" ]; then
    BASE="$SYSTEM_AUTOSTART"
else
    BASE=""
fi

TMP="$(mktemp)"
if [ -n "$BASE" ]; then
    awk -v b="$BEGIN" -v e="$END" -v tag="$TAG" '
        $0 == b { skipping = 1; next }
        $0 == e { skipping = 0; next }
        skipping { next }
        /^[ \t]*#/ { print; next }
        /wf-panel-pi|pcmanfm/ { print tag $0; next }
        { print }
    ' "$BASE" > "$TMP"
fi
{
    echo "$BEGIN"
    echo "\"$DESK/tools/start_launcher.sh\" &"
    echo "$END"
} >> "$TMP"
cp "$TMP" "$USER_AUTOSTART"
rm -f "$TMP"
echo "Desktop session now starts the launcher ($USER_AUTOSTART)."

# ---- 2. The system parts (these need your password) ----
if [ -n "$DRY" ]; then
    echo "(dry run: skipped the status receiver service, auto-login, and screen blanking)"
    exit 0
fi

echo "Setting up the status receiver service..."
pkill -f status_server.py 2> /dev/null || true
sudo tee /etc/systemd/system/desk-status.service > /dev/null << UNIT
[Unit]
Description=Desk status receiver
After=network.target

[Service]
User=$USER_NAME
WorkingDirectory=$DESK
ExecStart=/usr/bin/python3 $DESK/status_server.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now desk-status.service

echo "Making sure the Pi logs in to the desktop by itself at boot..."
sudo raspi-config nonint do_boot_behaviour B4 || echo "(could not set it; check Boot options in raspi-config)"
echo "Turning off screen blanking, so the display stays on..."
sudo raspi-config nonint do_blanking 1 || echo "(could not set it; check Display options in raspi-config)"

echo
echo "Done. Restart to try it:   sudo reboot"
echo "To go back to the normal desktop:   sh $DESK/tools/uninstall_boot.sh"
