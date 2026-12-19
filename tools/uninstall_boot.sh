#!/bin/sh
# Undoes install_boot.sh: the Pi starts the normal desktop again, and the status
# receiver service is removed.
#
#     sh ~/desk/tools/uninstall_boot.sh
#
# DESK_BOOT_DRY_RUN=1 skips the system parts (for testing).

DRY="${DESK_BOOT_DRY_RUN:-}"
USER_DIR="${LABWC_USER_DIR:-$HOME/.config/labwc}"
USER_AUTOSTART="$USER_DIR/autostart"

if [ -f "$USER_AUTOSTART.before-desk" ]; then
    mv "$USER_AUTOSTART.before-desk" "$USER_AUTOSTART"
    echo "Restored your earlier autostart file."
else
    rm -f "$USER_AUTOSTART"
    echo "Removed the launcher from the desktop session (the system default is used again)."
fi

if [ -n "$DRY" ]; then
    echo "(dry run: skipped the status receiver service)"
    exit 0
fi

sudo systemctl disable --now desk-status.service 2> /dev/null || true
sudo rm -f /etc/systemd/system/desk-status.service
sudo systemctl daemon-reload
echo "Removed the status receiver service. Restart to get the normal desktop:   sudo reboot"
