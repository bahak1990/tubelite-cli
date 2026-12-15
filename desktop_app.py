"""Standalone Windows desktop application launcher for TubeWork."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

from tubelite.server import _trigger_background_refresh, create_server


def _find_app_browser() -> str | None:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return shutil.which("msedge") or shutil.which("chrome")


def main() -> None:
    _trigger_background_refresh()
    server, port = create_server(host="127.0.0.1", port=8765)
    url = f"http://127.0.0.1:{port}"

    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    time.sleep(0.25)

    browser_exe = _find_app_browser()
    if browser_exe:
        profile_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "TubeWork" / "AppProfile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            browser_exe,
            f"--app={url}",
            f"--user-data-dir={profile_dir}",
            "--window-size=1380,880",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        try:
            proc = subprocess.Popen(cmd)
            proc.wait()
        except Exception:
            webbrowser.open(url)
            try:
                while srv_thread.is_alive():
                    time.sleep(1)
            except KeyboardInterrupt:
                pass
    else:
        webbrowser.open(url)
        try:
            while srv_thread.is_alive():
                time.sleep(1)
        except KeyboardInterrupt:
            pass

    try:
        server.shutdown()
        server.server_close()
    except Exception:
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
