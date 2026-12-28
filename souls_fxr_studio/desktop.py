"""Native Windows WebView2 desktop launcher for Souls FXR Studio."""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn

from . import server


def _safe_print(msg: str, *, err: bool = False) -> None:
    stream = sys.stderr if err else sys.stdout
    if stream is not None:
        stream.write(msg + "\n")
        stream.flush()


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
    check_file: Path | None = None,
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
        uvicorn.run(server.app, host="127.0.0.1", port=port, log_config=None)
        return 0

    chosen_port = _find_free_port()
    config = uvicorn.Config(server.app, host="127.0.0.1", port=chosen_port, log_level="warning", log_config=None)
    uv_server = uvicorn.Server(config)
    th = threading.Thread(target=uv_server.run, daemon=True)
    th.start()

    base_url = f"http://127.0.0.1:{chosen_port}"
    if not _wait_ready(f"{base_url}/api/schema"):
        _safe_print("ERROR: Studio backend failed to start", err=True)
        uv_server.should_exit = True
        return 1

    if check:
        with urllib.request.urlopen(f"{base_url}/api/schema", timeout=2.0) as r:
            schema = json.loads(r.read().decode("utf-8"))
        with urllib.request.urlopen(f"{base_url}/", timeout=2.0) as r:
            index_ok = r.status == 200 and b"Souls FXR Studio" in r.read()
        req = urllib.request.Request(f"{base_url}/api/new_demo", method="POST")
        with urllib.request.urlopen(req, timeout=2.0) as r:
            demo = json.loads(r.read().decode("utf-8"))
        report = {
            "ok": bool(index_ok and len(demo.get("layers", [])) == 2),
            "url": base_url,
            "index_ok": index_ok,
            "schema_version": schema.get("schema_version"),
            "demo_layers": len(demo.get("layers", [])),
        }
        if check_file is not None:
            check_file.parent.mkdir(parents=True, exist_ok=True)
            check_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
        _safe_print(f"SOULS_FXR_STUDIO_CHECK_OK: {base_url}")
        uv_server.should_exit = True
        th.join(timeout=2.0)
        return 0 if report["ok"] else 1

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
