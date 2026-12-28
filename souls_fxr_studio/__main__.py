"""Entrypoint for Souls FXR Studio (Desktop WebView2, Web Server, or CLI)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .cli import run_cli
from .desktop import launch

_CLI_CMDS = {
    "convert",
    "inspect",
    "recolor",
    "scale",
    "retime",
    "replace-resources",
    "to-json",
    "from-json",
}


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] in _CLI_CMDS:
        return run_cli(args_list)

    ap = argparse.ArgumentParser(
        prog="souls-fxr-studio",
        description="Souls FXR Studio (Desktop WebView2 by default; pass a subcommand for CLI mode)",
    )
    ap.add_argument("--web", action="store_true", help="Run HTTP server for browser instead of WebView2 window")
    ap.add_argument("--port", type=int, default=8768, help="Port for --web mode")
    ap.add_argument("--check", action="store_true", help="Verify backend startup and exit")
    ap.add_argument("--check-file", type=Path, default=None, help="Optional JSON report path for --check")
    ap.add_argument("--dir", type=Path, default=None, help="Optional folder of .fxr files")
    ap.add_argument("--textures", type=Path, default=None, help="Optional folder of extracted .png textures")
    ap.add_argument("--ws-url", default=None, help="WebSocket FXR reloader URL (default ws://127.0.0.1:24621)")
    ns = ap.parse_args(args_list)
    return launch(
        web=ns.web,
        port=ns.port,
        check=ns.check,
        check_file=ns.check_file,
        fxr_dir=ns.dir,
        tex_dir=ns.textures,
        ws_url=ns.ws_url,
    )


if __name__ == "__main__":
    raise SystemExit(main())
