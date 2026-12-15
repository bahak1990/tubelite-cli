"""Standalone native Windows WebView2 desktop application for TubeWork (browser-free, frameless)."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import threading
import time
import webbrowser

from tubelite.server import _trigger_background_prewarm, _trigger_background_refresh, create_server, set_window_controller


class _WindowApi:
    def __init__(self) -> None:
        self._window = None
        self._maximized = False
        self._fullscreen = False

    def attach(self, window) -> None:
        self._window = window
        try:
            window.events.maximized += self._on_maximized
            window.events.restored += self._on_restored
        except Exception:
            pass

    def _on_maximized(self) -> None:
        self._maximized = True

    def _on_restored(self) -> None:
        self._maximized = False

    def set_fullscreen(self, enable: bool) -> bool:
        if self._window is None:
            return False
        want = bool(enable)
        if want != self._fullscreen:
            self._window.toggle_fullscreen()
            self._fullscreen = want
        return self._fullscreen

    def minimize(self) -> None:
        if self._window is not None:
            self._window.minimize()

    def toggle_maximize(self) -> bool:
        if self._window is None:
            return False
        if self._maximized:
            self._window.restore()
            self._maximized = False
        else:
            self._window.maximize()
            self._maximized = True
        return self._maximized

    def get_pos(self) -> list[int]:
        if self._window is None:
            return [0, 0]
        return [int(self._window.x), int(self._window.y)]

    def get_bounds(self) -> list[int]:
        if self._window is None:
            return [0, 0, 1200, 700]
        return [int(self._window.x), int(self._window.y), int(self._window.width), int(self._window.height)]

    def move_to(self, x: int, y: int) -> None:
        if self._window is not None and not self._maximized:
            self._window.move(int(x), int(y))

    def set_bounds(self, x: int, y: int, w: int, h: int) -> None:
        if self._window is not None and not self._maximized:
            self._window.move(int(x), int(y))
            self._window.resize(max(640, int(w)), max(480, int(h)))

    def close(self) -> None:
        if self._window is not None:
            self._window.destroy()


def main() -> None:
    _trigger_background_refresh()
    _trigger_background_prewarm()
    server, port = create_server(host="127.0.0.1", port=8765)
    url = f"http://127.0.0.1:{port}/?desktop=1"

    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    time.sleep(0.15)

    try:
        import webview  # type: ignore

        storage_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "TubeWork" / "WebView2"
        storage_dir.mkdir(parents=True, exist_ok=True)

        icon_path = None
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            cand = Path(sys._MEIPASS) / "assets" / "tubework.ico"
            if cand.exists():
                icon_path = str(cand)
        else:
            cand = Path(__file__).resolve().parent / "assets" / "tubework.ico"
            if cand.exists():
                icon_path = str(cand)

        api = _WindowApi()
        window = webview.create_window(
            title="TubeWork",
            url=url,
            width=1200,
            height=700,
            min_size=(640, 480),
            background_color="#000000",
            frameless=True,
            easy_drag=False,
            js_api=api,
        )
        api.attach(window)
        set_window_controller(api)
        webview.start(
            gui="edgechromium",
            storage_path=str(storage_dir),
            private_mode=False,
            icon=icon_path,
        )
    except Exception:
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
