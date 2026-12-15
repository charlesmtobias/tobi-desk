#!/usr/bin/env python3
"""status_server.py - receives Claude Code activity and keeps the latest status.

Runs in the background on the device, separate from the apps, so a message
can arrive at any time (even while a game is open). It stores the latest
state of each Claude Code session in state/status.json, which apps read.
The Status app is the main reader.

Messages come from a small hook script on the owner's computer
(tools/claude_status_hook.py). Each is an HTTP POST to /event:

    {"session": "<id>", "project": "<folder name>", "state": "working"}

state is one of: idle, working, needs_you, done, ended ("ended" removes the
session). Sessions that go silent are dropped automatically (see
EXPIRY_SECONDS), so a closed window cannot leave a stale status behind. Every POST must carry the shared password in an X-Desk-Token
header. The password is generated on first start and saved in
state/token.txt (or set DESK_STATUS_TOKEN).

Other endpoints:
    GET /health   returns {"ok": true}, no password needed
    GET /status   returns all sessions as JSON, password needed

Run it:  python3 status_server.py
Port:    8765 (override with DESK_STATUS_PORT)
"""

import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.environ.get("DESK_STATE_DIR", os.path.join(ROOT, "state"))
STATE_FILE = os.path.join(STATE_DIR, "status.json")
TOKEN_FILE = os.path.join(STATE_DIR, "token.txt")

PORT = int(os.environ.get("DESK_STATUS_PORT", "8765"))
VALID_STATES = ("idle", "working", "needs_you", "done", "ended")
# A session that has been silent this long (no events at all) is assumed
# dead (a closed window, a crash) and is dropped. "working" sessions send an
# event after every tool call, so a long silence there means something broke.
EXPIRY_SECONDS = {
    "working": 45 * 60,
    "needs_you": 4 * 3600,
    "done": 3 * 3600,
    "idle": 1 * 3600,
}
DEFAULT_EXPIRY = 3 * 3600
MAX_BODY = 4096                 # bytes

TOKEN = None
_lock = threading.Lock()


# --------------------------------------------------------------------------
# State (shared with the apps through a JSON file)
# --------------------------------------------------------------------------
def read_sessions():
    """Return {session_id: {...}}. Empty if nothing yet or unreadable."""
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            sessions = json.load(f).get("sessions", {})
        return sessions if isinstance(sessions, dict) else {}
    except (OSError, ValueError):
        return {}


def fresh(sessions, now=None):
    """Drop sessions that have been silent longer than their state allows."""
    now = time.time() if now is None else now
    return {
        sid: s for sid, s in sessions.items()
        if now - s.get("updated", 0)
        <= EXPIRY_SECONDS.get(s.get("state"), DEFAULT_EXPIRY)
    }


def read_active_sessions(now=None):
    """Like read_sessions(), minus expired ones. Use this for display, so a
    dead session disappears even if no new events arrive."""
    return fresh(read_sessions(), now)


def _write_sessions(sessions):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"sessions": sessions}, f)
    os.replace(tmp, STATE_FILE)         # atomic: readers never see half a file


def apply_event(session, project, state, now=None):
    """Record one event. 'since' is when the session entered its current
    state; 'updated' is when we last heard from it."""
    now = time.time() if now is None else now
    with _lock:
        sessions = read_sessions()
        if state == "ended":
            sessions.pop(session, None)
        else:
            current = sessions.get(session)
            if current and current.get("state") == state:
                current["updated"] = now
                if project:
                    current["project"] = project
            else:
                sessions[session] = {
                    "state": state,
                    "project": project or (current or {}).get("project", ""),
                    "since": now,
                    "updated": now,
                }
        sessions = fresh(sessions, now)
        _write_sessions(sessions)


# --------------------------------------------------------------------------
# Password
# --------------------------------------------------------------------------
def load_token():
    token = os.environ.get("DESK_STATUS_TOKEN")
    if token:
        return token
    try:
        with open(TOKEN_FILE, encoding="utf-8") as f:
            token = f.read().strip()
        if token:
            return token
    except OSError:
        pass
    os.makedirs(STATE_DIR, exist_ok=True)
    token = secrets.token_urlsafe(16)
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write(token + "\n")
    os.chmod(TOKEN_FILE, 0o600)
    return token


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "DeskStatus"

    def log_message(self, fmt, *args):
        sys.stderr.write("status: %s\n" % (fmt % args))

    def _send(self, code, body=None):
        payload = json.dumps(body if body is not None else {"ok": code < 400}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _authorized(self):
        supplied = self.headers.get("X-Desk-Token", "")
        return secrets.compare_digest(supplied.encode(), TOKEN.encode())

    def do_GET(self):
        if self.path == "/health":
            return self._send(200)
        if self.path == "/status":
            if not self._authorized():
                return self._send(401)
            return self._send(200, {"sessions": read_sessions()})
        self._send(404)

    def do_POST(self):
        if self.path != "/event":
            return self._send(404)
        if not self._authorized():
            return self._send(401)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._send(400)
        if length <= 0 or length > MAX_BODY:
            return self._send(400)
        try:
            data = json.loads(self.rfile.read(length))
        except ValueError:
            return self._send(400)
        if not isinstance(data, dict) or data.get("state") not in VALID_STATES:
            return self._send(400)
        session = str(data.get("session") or "unknown")[:100]
        project = str(data.get("project") or "")[:60]
        apply_event(session, project, data["state"])
        self._send(200)


def main():
    global TOKEN
    TOKEN = load_token()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("Status receiver listening on port %d" % PORT)
    print("Password is saved in %s" % TOKEN_FILE)
    print("Quick check from another computer: curl http://<this-device>:%d/health" % PORT)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
