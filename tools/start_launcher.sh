#!/bin/sh
# Starts the desk launcher. The desktop session runs this at login (install_boot.sh
# sets that up).
#
#   * If the launcher crashes, it is started again after a short pause.
#   * If it exits normally (for example ESC on a keyboard), or keeps crashing
#     right after starting, the normal Raspberry Pi desktop is brought back, so
#     there is always a way to get in and fix things.
#
# Messages from the launcher go to state/launcher.log.

DESK="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$DESK/state/launcher.log"
DELAY="${DESK_RESTART_DELAY:-2}"          # seconds to wait before a restart
FAST="${DESK_FAIL_WINDOW:-15}"            # a run shorter than this counts as a failure
LIMIT=6                                   # this many failures in a row: give up

mkdir -p "$DESK/state"
cd "$DESK" || exit 1
if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 1000000 ]; then : > "$LOG"; fi

failures=0
while [ "$failures" -lt "$LIMIT" ]; do
    started=$(date +%s)
    python3 "$DESK/launcher.py" >> "$LOG" 2>&1
    code=$?
    if [ "$code" -eq 0 ]; then
        break
    fi
    ended=$(date +%s)
    if [ $((ended - started)) -lt "$FAST" ]; then
        failures=$((failures + 1))
    else
        failures=0
    fi
    sleep "$DELAY"
done

# Bring back the regular desktop (panel and wallpaper) so the device can be used or fixed.
if command -v wf-panel-pi > /dev/null 2>&1; then
    wf-panel-pi > /dev/null 2>&1 &
fi
if command -v pcmanfm > /dev/null 2>&1; then
    pcmanfm --desktop --profile LXDE-pi > /dev/null 2>&1 &
fi
