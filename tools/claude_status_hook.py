#!/usr/bin/env python3
"""claude_status_hook.py - runs on the OWNER'S COMPUTER, not on the device.

Claude Code runs this script when hook events fire. It reads the event from
standard input and tells the desk device what Claude is doing, so the
device's Status app can show it.

Usage (set up in ~/.claude/settings.json, see tools/claude-hooks-example.json):

    python3 ~/claude_status_hook.py <state>

where <state> is one of: idle, working, needs_you, done, ended.

Setup:
  1. Copy this file to your home folder.
  2. Create ~/.desk_status.json:
         {"host": "tobi-desk.local", "port": 8765, "token": "<password>"}
     The password is in state/token.txt on the device (printed path when
     status_server.py starts). Use the device's IP address instead of the
     .local name if the name does not resolve on your network.
  3. Merge tools/claude-hooks-example.json into ~/.claude/settings.json.

This script must never get in Claude Code's way, so:
  * it prints nothing (hook output can be fed back to Claude),
  * it always exits 0,
  * it gives up after about a second, and
  * if the device cannot be reached (for example you are away from home),
    it stays quiet for a minute before trying again, so it adds no delay.
"""

import json
import os
import sys
import tempfile
import threading
import time
import urllib.request

CONFIG = os.path.expanduser("~/.desk_status.json")
BACKOFF_FILE = os.path.join(tempfile.gettempdir(), "desk_status_backoff")
BACKOFF_SECONDS = 60
TIMEOUT = 1.0


def main():
    if len(sys.argv) < 2:
        return
    state = sys.argv[1]

    try:
        with open(CONFIG, encoding="utf-8") as f:
            config = json.load(f)
        url = "http://%s:%d/event" % (config["host"], int(config.get("port", 8765)))
        token = config["token"]
    except Exception:
        return

    try:
        if time.time() - os.path.getmtime(BACKOFF_FILE) < BACKOFF_SECONDS:
            return
    except OSError:
        pass

    payload = {}
    try:
        if not sys.stdin.isatty():
            # Read raw bytes and decode as UTF-8 ourselves. On Windows the
            # default text decoding can mangle non-ASCII paths, and piping
            # from PowerShell can prepend a byte-order mark (utf-8-sig
            # strips it).
            raw = sys.stdin.buffer.read().decode("utf-8-sig")
            payload = json.loads(raw)
    except Exception:
        pass
    if not isinstance(payload, dict):
        payload = {}

    cwd = str(payload.get("cwd") or "").rstrip("/\\")
    body = json.dumps({
        "session": str(payload.get("session_id") or "unknown"),
        "project": os.path.basename(cwd.replace("\\", "/")),
        "state": state,
    }).encode()

    result = {}

    def send():
        try:
            request = urllib.request.Request(
                url, data=body, method="POST",
                headers={"Content-Type": "application/json", "X-Desk-Token": token})
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                result["ok"] = response.status == 200
        except Exception:
            result["ok"] = False

    # A thread, so a slow name lookup cannot hold things up past TIMEOUT.
    worker = threading.Thread(target=send, daemon=True)
    worker.start()
    worker.join(TIMEOUT + 0.5)

    if not result.get("ok"):
        try:
            with open(BACKOFF_FILE, "w") as f:
                f.write(str(time.time()))
        except OSError:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
