"""Native Windows WebView2 desktop launcher for Souls FXR Studio."""

from __future__ import annotations

import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn

from . import server


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_ready(url: str, timeout: float = 6.0) -> bool:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        try:
            with urllib.request.urlopen(url, timeout=0.6) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.08)
    return False


def launch(
    *,
    web: bool = False,
    port: int = 8768,
    check: bool = False,
    fxr_dir: Path | None = None,
    tex_dir: Path | None = None,
    ws_url: str | None = None,
) -> int:
    if fxr_dir is not None:
        server.FXR_DIR = fxr_dir
    if tex_dir is not None:
        server.TEX_DIR = tex_dir
    if ws_url:
        server.WS_URL = ws_url

    if web:
        uvicorn.run(server.app, host="127.0.0.1", port=port)
        return 0

    chosen_port = _find_free_port()
    config = uvicorn.Config(server.app, host="127.0.0.1", port=chosen_port, log_level="warning")
    uv_server = uvicorn.Server(config)
    th = threading.Thread(target=uv_server.run, daemon=True)
    th.start()

    base_url = f"http://127.0.0.1:{chosen_port}"
    if not _wait_ready(f"{base_url}/api/schema"):
        print("ERROR: Studio backend failed to start", file=sys.stderr)
        uv_server.should_exit = True
        return 1

    if check:
        print(f"SOULS_FXR_STUDIO_CHECK_OK: {base_url}")
        uv_server.should_exit = True
        th.join(timeout=2.0)
        return 0

    import webview

    webview.create_window(
        "Souls FXR Studio — Bloodborne FXR2 ⇄ DS3 FXR3",
        base_url,
        width=1480,
        height=920,
        min_size=(1100, 700),
        background_color="#111318",
    )
    webview.start(gui="edgechromium")
    uv_server.should_exit = True
    th.join(timeout=2.0)
    return 0
