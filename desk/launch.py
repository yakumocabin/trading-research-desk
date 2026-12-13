"""start.bat and `python -m desk start | open | link`: start the desk, or find it running, and open a browser tab that
connects by itself (a one-time link, desk/connect.py)."""
from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from . import connect
from .config import ROOT, api_token, settings

# Straight to 127.0.0.1: a system or environment proxy (common with VPN tools) must not carry these requests.
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def port() -> int:
    return int(settings()["server"]["port"])


def running(p: int, timeout: float = 1.0) -> bool:
    """Whether a Research Desk answers on this port."""
    try:
        with _LOCAL.open(f"http://127.0.0.1:{p}/api/health", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")).get("ok") is True
    except (OSError, ValueError, AttributeError):
        return False


def port_taken(p: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", p)) == 0


def link_from_running(p: int) -> str:
    """A new one-time link from the desk running on this port, asked for with the token in data/api_token.txt."""
    req = urllib.request.Request(f"http://127.0.0.1:{p}/api/connect/link", data=b"", method="POST",
                                 headers={"Authorization": "Bearer " + api_token()})
    with _LOCAL.open(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))["url"]


def _open_when_ready(p: int, url: str, wait: float = 60) -> None:
    deadline = time.time() + wait
    while time.time() < deadline:
        if running(p, 0.5):
            webbrowser.open(url)
            return
        time.sleep(0.3)


def serve(open_browser: bool = False) -> None:
    import uvicorn

    p = port()
    print(f"Research Desk on http://127.0.0.1:{p}", flush=True)
    if open_browser:
        url = connect.link(p, connect.new_code())
        print("Opening Research Desk in your browser. If no browser opens, copy this link into one",
              "(it works once, for 10 minutes):", url, "Closing this window stops Research Desk.", sep="\n", flush=True)
        threading.Thread(target=_open_when_ready, args=(p, url), daemon=True).start()
    uvicorn.run("desk.server:app", host="127.0.0.1", port=p, log_level="warning")


def _marker() -> Path:
    return Path(sys.prefix) / "research-desk-requirements.sha256"


def _wanted() -> str:
    return hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest()


def deps(force: bool = False) -> int:
    """Install requirements.txt into the desk's .venv when it changed since the last install (after an update).
    Never into a Python that is not a virtual environment."""
    if sys.prefix == sys.base_prefix:
        return 0
    marker = _marker()
    if not force and marker.is_file() and marker.read_text(encoding="utf-8").strip() == _wanted():
        return 0
    print("Installing the Python packages Research Desk needs (a few minutes the first time)...", flush=True)
    code = subprocess.call([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-r",
                            str(ROOT / "requirements.txt")])
    if code:
        print("Installing the Python packages failed; see the messages above. Check the network and try again.",
              flush=True)
        return code
    marker.write_text(_wanted(), encoding="utf-8")
    return 0


def start() -> int:
    """Start the desk and open a connected tab; if it is already running, only open the tab."""
    p = port()
    if running(p):
        return open_tab()
    if deps():
        return 1
    if port_taken(p):
        print(f"Port {p} is used by another program. Close it, or choose another port: create config.toml in the "
              "Research Desk folder with the lines [server] and port = 8770.", flush=True)
        return 1
    serve(open_browser=True)
    return 0


def _link(p: int) -> str | None:
    """link_from_running(), or None after saying why not: the desk on this port may be another folder's copy, whose
    token is not the one in this folder's data/api_token.txt."""
    try:
        return link_from_running(p)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            print(f"Port {p} is used by another copy of Research Desk (from a different folder). Close that one, or "
                  "give this one another port: create config.toml in this folder with the lines [server] and "
                  "port = 8770.", flush=True)
        else:
            print(f"Research Desk on port {p} answered with an error ({e.code}).", flush=True)
    except (OSError, ValueError, KeyError) as e:
        print(f"Could not reach Research Desk on port {p}: {type(e).__name__}.", flush=True)
    return None


def open_tab() -> int:
    p = port()
    if not running(p):
        print("Research Desk is not running: double-click start.bat to start it.", flush=True)
        return 1
    url = _link(p)
    if not url:
        return 1
    webbrowser.open(url)
    print("Research Desk is already running; it is open in your browser now.", flush=True)
    return 0


def print_link() -> int:
    """A one-time link for another browser: paste it there."""
    p = port()
    if not running(p):
        print("Research Desk is not running: double-click start.bat to start it.", flush=True)
        return 1
    url = _link(p)
    if not url:
        return 1
    print("Copy this link into the browser you want to connect (it works once, for 10 minutes):", url, sep="\n",
          flush=True)
    return 0
