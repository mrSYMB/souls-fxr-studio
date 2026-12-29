"""Clean, standalone FastAPI backend for Souls FXR Studio."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import os
import pathlib
import re
import sys
import uuid
import xml.etree.ElementTree as ET
from typing import Any

import websockets
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel

from .core import bb_to_ds3, fxr3_builders, fxr3_codec, fxr3_ops

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    PKG_DIR = pathlib.Path(sys._MEIPASS) / "souls_fxr_studio"
else:
    PKG_DIR = pathlib.Path(__file__).resolve().parent
STATIC_DIR = PKG_DIR / "static"
SCHEMA_PATH = PKG_DIR / "data" / "fxr_schema.json"

FXR_DIR: pathlib.Path | None = pathlib.Path(os.environ["FXR_STUDIO_DIR"]) if os.environ.get("FXR_STUDIO_DIR") else None
TEX_DIR: pathlib.Path | None = pathlib.Path(os.environ["FXR_STUDIO_TEX_DIR"]) if os.environ.get("FXR_STUDIO_TEX_DIR") else None
WS_URL: str = os.environ.get("FXR_STUDIO_WS_URL", "ws://127.0.0.1:24621")

try:
    ATLAS_SCHEMA: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8")) if SCHEMA_PATH.exists() else {}
except Exception:
    ATLAS_SCHEMA = {}

BLEND_NAMES = {
    0: "Add/Norm(0)",
    1: "Opaque(1)",
    2: "Normal(2)",
    3: "Multiply(3)",
    4: "Add(4)",
    5: "Subtract(5)",
    6: "Normal+34(6)",
    7: "Add+36(7)",
}

ACTION_NAMES: dict[int, str] = {
    0: "Empty Slot",
    1: "Transform / Slot",
    34: "Spawn Rotation",
    35: "Transform",
    36: "Random Transform",
    55: "Gravity",
    60: "Orbit / Vortex",
    64: "Speed + Gravity",
    75: "Sound",
    83: "Wobble / Osc",
    84: "Turbulence + Grav",
    105: "Accel / Drag",
    106: "Curve Movement",
    113: "Node Rotation",
    128: "Duration",
    129: "Lifetime",
    130: "End / Tail",
    131: "Initial Velocity",
    132: "Sub-FXR Call",
    133: "Group Timer",
    199: "StateConfigMap",
    300: "Periodic Emitter",
    301: "Equal-Dist Spawner",
    399: "Single Spawn",
    400: "Point Emitter",
    401: "Disk Emitter",
    403: "Sphere Emitter",
    404: "Box Emitter",
    500: "Zero Spread",
    501: "Cone Spread",
    602: "Line / Streak",
    603: "Billboard",
    604: "MultiTex Billboard",
    605: "3D Model (FLVER)",
    606: "Ribbon / Trail",
    607: "Distortion",
    608: "Mesh / Beam",
    609: "Point Light",
    10000: "GPU Particle",
    10003: "GPU Beam / Mesh",
    10100: "Root Config",
    10400: "Root LOD Mask",
    10500: "Root Flags",
}

RENDER_AIDS = {"602", "603", "604", "605", "606", "607", "608", "609", "10000", "10003", "132"}

ET.register_namespace("xsi", bb_to_ds3.XSI_NS)
ET.register_namespace("xsd", bb_to_ds3.XSD_NS)

app = FastAPI(title="Souls FXR Studio")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

_FALLBACK_GLOW_PNG: bytes | None = None


def _get_fallback_glow_png() -> bytes:
    global _FALLBACK_GLOW_PNG
    if _FALLBACK_GLOW_PNG is None:
        size = 64
        im = Image.new("RGBA", (size, size))
        px = im.load()
        half = (size - 1) / 2.0
        for y in range(size):
            for x in range(size):
                dx = (x - half) / half
                dy = (y - half) / half
                d = math.sqrt(dx * dx + dy * dy)
                v = max(0.0, 1.0 - d)
                a = int(round((v ** 1.8) * 255))
                px[x, y] = (255, 255, 255, a)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        _FALLBACK_GLOW_PNG = buf.getvalue()
    return _FALLBACK_GLOW_PNG


def _extract_bb_arg_val(arg: dict | None, default: float = 0.0) -> float:
    if not arg:
        return default
    t = arg.get("type")
    if t in ("float", "int", "billboard_res", "model_res"):
        return float(arg.get("val", default))
    if t == "tick_random":
        return float(arg.get("min", arg.get("max", default)))
    if t in ("float_linear", "int_linear", "float_hermite"):
        vals = arg.get("values") or []
        return float(vals[0]) if vals else default
    if t == "float_random":
        return float(arg.get("lo", default))
    return default


def _extract_bb_scalar_curve(arg: dict | None, default: float = 1.0) -> list[dict[str, Any]]:
    if not arg:
        return [{"t": 0.0, "v": default}]
    t = arg.get("type")
    if t in ("float_linear", "int_linear", "float_hermite"):
        vals = arg.get("values") or []
        times = arg.get("times") or [float(i) for i in range(len(vals))]
        tan_out = arg.get("tan_out") or []
        tan_in = arg.get("tan_in") or []
        if vals:
            pts = []
            for i, v in enumerate(vals):
                pt: dict[str, Any] = {"t": float(times[i]) if i < len(times) else float(i), "v": float(v)}
                if t == "float_hermite" and i < len(tan_out) and i < len(tan_in):
                    pt["tan_out"] = float(tan_out[i])
                    pt["tan_in"] = float(tan_in[i])
                    pt["interp"] = "hermite"
                pts.append(pt)
            return pts
    return [{"t": 0.0, "v": _extract_bb_arg_val(arg, default)}]


def _extract_bb_rgba_peak(arg: dict | None) -> tuple[list[float], list[dict[str, Any]]]:
    if not arg:
        return [1.0, 1.0, 1.0, 1.0], []
    if "values" in arg and arg["values"]:
        times = arg.get("times") or [float(i) for i in range(len(arg["values"]))]
        curve = []
        best = None
        best_a = -1.0
        for i, v in enumerate(arg["values"]):
            if isinstance(v, (list, tuple)) and len(v) >= 4:
                rgba = [float(v[0]), float(v[1]), float(v[2]), float(v[3])]
                t = float(times[i]) if i < len(times) else float(i)
                curve.append({"t": t, "rgba": rgba})
                if rgba[3] > best_a:
                    best_a = rgba[3]
                    best = rgba
        if best is not None:
            return best, curve
    if "val" in arg and isinstance(arg["val"], (list, tuple)) and len(arg["val"]) >= 4:
        rgba = [float(x) for x in arg["val"][:4]]
        return rgba, [{"t": 0.0, "rgba": rgba}]
    return [1.0, 1.0, 1.0, 1.0], []


def _serialize_bb_layers(raw_layers: list[dict]) -> list[dict[str, Any]]:
    out = []
    for idx, lay in enumerate(raw_layers):
        app_d = lay.get("appearance") or {}
        app_aid = app_d.get("aid")
        args = app_d.get("args") or []
        tr_d = lay.get("transform") or {}
        tr_args = tr_d.get("args") or []
        pos = [_extract_bb_arg_val(tr_args[i], 0.0) if i < len(tr_args) else 0.0 for i in range(3)]
        rot = [_extract_bb_arg_val(tr_args[i], 0.0) if i < len(tr_args) else 0.0 for i in range(3, 6)]

        ctrl_d = lay.get("ctrl") or {}
        if "interval" in ctrl_d:
            interval = float(ctrl_d.get("interval", 1.0))
            max_concurrent = int(ctrl_d.get("max_concurrent", -1))
        else:
            ctrl_args = ctrl_d.get("args") or []
            interval = _extract_bb_arg_val(ctrl_args[0], 1.0) if ctrl_args else 1.0
            max_concurrent = -1

        mov_d = lay.get("movement") or {}
        mov_args = mov_d.get("args") or []
        mov_aid = mov_d.get("aid")
        gravity = _extract_bb_arg_val(mov_args[0], 0.0) if mov_aid in (55, 60, 64, 84, 105) and mov_args else 0.0

        emit_d = lay.get("emitter") or {}
        emit_args = emit_d.get("args") or []
        emit_aid = emit_d.get("aid")
        speed = 0.0
        spread_angle = 0.0
        dir_mode = 0
        emit_inside = 1
        emit_params: list[float] = []
        if emit_aid == 28:
            spread_angle = _extract_bb_arg_val(emit_args[1], 0.0) if len(emit_args) > 1 else 0.0
            speed = _extract_bb_arg_val(emit_args[3], 0.0) if len(emit_args) > 3 else 0.0
            dir_mode = int(_extract_bb_arg_val(emit_args[6], 0)) if len(emit_args) > 6 else 0
            emit_params = [spread_angle, speed, float(dir_mode)]
        elif emit_aid == 30:
            rad = _extract_bb_arg_val(emit_args[1], 0.5) if len(emit_args) > 1 else 0.5
            spread_angle = _extract_bb_arg_val(emit_args[2], 0.0) if len(emit_args) > 2 else 0.0
            speed = _extract_bb_arg_val(emit_args[4], 0.0) if len(emit_args) > 4 else 0.0
            dir_mode = int(_extract_bb_arg_val(emit_args[7], 0)) if len(emit_args) > 7 else 0
            emit_inside = int(_extract_bb_arg_val(emit_args[11], 1)) if len(emit_args) > 11 else 1
            emit_params = [rad]
        elif emit_aid == 31:
            rad = _extract_bb_arg_val(emit_args[1], 0.1) if len(emit_args) > 1 else 0.1
            spread_angle = _extract_bb_arg_val(emit_args[2], 0.0) if len(emit_args) > 2 else 0.0
            speed = _extract_bb_arg_val(emit_args[4], 0.0) if len(emit_args) > 4 else 0.0
            emit_inside = int(_extract_bb_arg_val(emit_args[10], 1)) if len(emit_args) > 10 else 1
            emit_params = [rad]
        elif emit_aid == 32:
            bx = _extract_bb_arg_val(emit_args[1], 0.2) if len(emit_args) > 1 else 0.2
            by = _extract_bb_arg_val(emit_args[2], 0.2) if len(emit_args) > 2 else 0.2
            bz = _extract_bb_arg_val(emit_args[3], 0.2) if len(emit_args) > 3 else 0.2
            spread_angle = _extract_bb_arg_val(emit_args[4], 0.0) if len(emit_args) > 4 else 0.0
            speed = _extract_bb_arg_val(emit_args[6], 0.0) if len(emit_args) > 6 else 0.0
            emit_inside = int(_extract_bb_arg_val(emit_args[9], 1)) if len(emit_args) > 9 else 1
            dir_mode = int(_extract_bb_arg_val(emit_args[13], 0)) if len(emit_args) > 13 else 0
            emit_params = [bx, by, bz]
        elif emit_aid == 18:
            bx = _extract_bb_arg_val(emit_args[1], 0.2) if len(emit_args) > 1 else 0.2
            by = _extract_bb_arg_val(emit_args[2], 0.2) if len(emit_args) > 2 else 0.2
            bz = _extract_bb_arg_val(emit_args[3], 0.2) if len(emit_args) > 3 else 0.2
            spread_angle = _extract_bb_arg_val(emit_args[4], 0.0) if len(emit_args) > 4 else 0.0
            emit_inside = int(_extract_bb_arg_val(emit_args[7], 1)) if len(emit_args) > 7 else 1
            dir_mode = int(_extract_bb_arg_val(emit_args[8], 0)) if len(emit_args) > 8 else 0
            emit_params = [bx, by, bz]
        elif emit_aid == 117:
            bx = _extract_bb_arg_val(emit_args[1], 0.0) if len(emit_args) > 1 else 0.0
            by = _extract_bb_arg_val(emit_args[2], 0.0) if len(emit_args) > 2 else 0.0
            bz = _extract_bb_arg_val(emit_args[3], 0.0) if len(emit_args) > 3 else 0.0
            spread_angle = _extract_bb_arg_val(emit_args[4], 0.0) if len(emit_args) > 4 else 0.0
            speed = _extract_bb_arg_val(emit_args[6], 0.0) if len(emit_args) > 6 else 0.0
            emit_inside = int(_extract_bb_arg_val(emit_args[9], 1)) if len(emit_args) > 9 else 1
            dir_mode = int(_extract_bb_arg_val(emit_args[12], 0)) if len(emit_args) > 12 else 0
            emit_params = [bx, by, bz]
        elif emit_aid == 8:
            rad = _extract_bb_arg_val(emit_args[1], 0.1) if len(emit_args) > 1 else 0.1
            spread_angle = _extract_bb_arg_val(emit_args[2], 0.0) if len(emit_args) > 2 else 0.0
            dir_mode = int(_extract_bb_arg_val(emit_args[6], 0)) if len(emit_args) > 6 else 0
            emit_inside = int(_extract_bb_arg_val(emit_args[7], 1)) if len(emit_args) > 7 else 1
            emit_params = [rad]
        else:
            emit_params = [_extract_bb_arg_val(x, 0.0) for x in emit_args[:6]]

        if mov_aid == 64 and len(mov_args) > 1:
            speed = _extract_bb_arg_val(mov_args[1], speed)

        tex1 = None
        tex2 = None
        flver_id = None
        bm = 4
        scale = [1.0, 1.0]
        scale_x_curve: list[dict[str, Any]] = [{"t": 0.0, "v": 1.0}]
        scale_y_curve: list[dict[str, Any]] = [{"t": 0.0, "v": 1.0}]
        color = [1.0, 1.0, 1.0, 1.0]
        color_curve: list[dict[str, Any]] = []
        life = 1.0
        grid_cols = 1
        grid_frames = 1
        is_light = False
        light_info: dict[str, Any] | None = None
        rgb_mult = 1.0
        alpha_mult_val = 1.0
        bloom = 0.0
        bloom_color = [1.0, 1.0, 1.0, 1.0]
        tex_blend_type = 0
        color_blend_type = 0
        sort_bias = 0.0
        uv2_scroll = [0.0, 0.0]
        uv2_offset = [0.0, 0.0]
        uv2_scale = [1.0, 1.0]

        def _tail(start_idx: int):
            nonlocal rgb_mult, alpha_mult_val, bloom, bloom_color, tex_blend_type, color_blend_type
            if len(args) > start_idx:
                rgb_mult = _extract_bb_arg_val(args[start_idx], 1.0)
            if len(args) > start_idx + 1:
                alpha_mult_val = _extract_bb_arg_val(args[start_idx + 1], 1.0)
            if len(args) > start_idx + 11:
                bloom_color = [_extract_bb_arg_val(args[start_idx + 8 + k], 1.0) for k in range(4)]
            if len(args) > start_idx + 7 and int(_extract_bb_arg_val(args[start_idx + 7], 0)) != 0:
                bloom = bloom_color[0]
            if len(args) > start_idx + 13:
                tex_blend_type = int(_extract_bb_arg_val(args[start_idx + 13], 0))
            if len(args) > start_idx + 19:
                color_blend_type = int(_extract_bb_arg_val(args[start_idx + 19], 0))

        if app_aid == 71:
            tex1 = int(_extract_bb_arg_val(args[1], 0)) if len(args) > 1 else 0
            life = _extract_bb_arg_val(args[3], 1.0) if len(args) > 3 else 1.0
            raw_bm = int(_extract_bb_arg_val(args[5], 4)) if len(args) > 5 else 4
            bm = 4 if raw_bm == 0 else raw_bm
            grid_cols = max(1, int(_extract_bb_arg_val(args[6], 1))) if len(args) > 6 else 1
            grid_frames = max(1, int(_extract_bb_arg_val(args[7], 1))) if len(args) > 7 else 1
            scale_x_curve = _extract_bb_scalar_curve(args[10] if len(args) > 10 else None, 1.0)
            scale_y_curve = _extract_bb_scalar_curve(args[11] if len(args) > 11 else None, scale_x_curve[0]["v"])
            scale = [
                scale_x_curve[0]["v"] if scale_x_curve else 1.0,
                scale_y_curve[0]["v"] if scale_y_curve else 1.0,
            ]
            if len(args) > 12:
                color, color_curve = _extract_bb_rgba_peak(args[12])
            if len(args) > 32:
                sort_bias = _extract_bb_arg_val(args[32], 0.0)
            _tail(55 if len(args) == 62 else 60)
        elif app_aid == 70:
            tex1 = int(_extract_bb_arg_val(args[1], 0)) if len(args) > 1 else 0
            tex2 = int(_extract_bb_arg_val(args[2], 0)) if len(args) > 2 else 0
            life = _extract_bb_arg_val(args[4], 1.0) if len(args) > 4 else 1.0
            raw_bm = int(_extract_bb_arg_val(args[6], 4)) if len(args) > 6 else 4
            bm = 4 if raw_bm == 0 else raw_bm
            uv2_scroll = [
                _extract_bb_arg_val(args[11], 0.0) if len(args) > 11 else 0.0,
                _extract_bb_arg_val(args[12], 0.0) if len(args) > 12 else 0.0,
            ]
            uv2_offset = [
                _extract_bb_arg_val(args[13], 0.0) if len(args) > 13 else 0.0,
                _extract_bb_arg_val(args[14], 0.0) if len(args) > 14 else 0.0,
            ]
            uv2_scale = [
                _extract_bb_arg_val(args[61], 1.0) if len(args) > 61 else 1.0,
                _extract_bb_arg_val(args[62], 1.0) if len(args) > 62 else 1.0,
            ]
            scale_x_curve = _extract_bb_scalar_curve(args[19] if len(args) > 19 else None, 1.0)
            scale_y_curve = _extract_bb_scalar_curve(args[20] if len(args) > 20 else None, scale_x_curve[0]["v"])
            scale = [
                scale_x_curve[0]["v"] if scale_x_curve else 1.0,
                scale_y_curve[0]["v"] if scale_y_curve else 1.0,
            ]
            if len(args) > 22:
                color, color_curve = _extract_bb_rgba_peak(args[22])
            if len(args) > 43:
                sort_bias = _extract_bb_arg_val(args[43], 0.0)
            _tail(67)
        elif app_aid == 59:
            tex1 = int(_extract_bb_arg_val(args[0], 0)) if len(args) > 0 else 0
            scale_x_curve = _extract_bb_scalar_curve(args[1] if len(args) > 1 else None, 1.0)
            scale_y_curve = _extract_bb_scalar_curve(args[2] if len(args) > 2 else None, scale_x_curve[0]["v"])
            scale = [
                scale_x_curve[0]["v"] if scale_x_curve else 1.0,
                scale_y_curve[0]["v"] if scale_y_curve else 1.0,
            ]
            raw_bm = int(_extract_bb_arg_val(args[7], 4)) if len(args) > 7 else 4
            bm = 4 if raw_bm == 0 else raw_bm
            if len(args) > 8:
                color, color_curve = _extract_bb_rgba_peak(args[8])
            grid_cols = max(1, int(_extract_bb_arg_val(args[9], 1))) if len(args) > 9 else 1
            grid_frames = max(1, int(_extract_bb_arg_val(args[10], 1))) if len(args) > 10 else 1
            if len(args) > 17:
                sort_bias = _extract_bb_arg_val(args[17], 0.0)
            _tail(47)
        elif app_aid == 66:
            life = _extract_bb_arg_val(args[1], 1.0) if len(args) > 1 else 1.0
            raw_bm = int(_extract_bb_arg_val(args[2], 4)) if len(args) > 2 else 4
            bm = 4 if raw_bm == 0 else raw_bm
            scale_x_curve = _extract_bb_scalar_curve(args[9] if len(args) > 9 else None, 0.005)
            scale_y_curve = _extract_bb_scalar_curve(args[10] if len(args) > 10 else None, 0.1)
            scale = [
                scale_x_curve[0]["v"] if scale_x_curve else 0.005,
                scale_y_curve[0]["v"] if scale_y_curve else 0.1,
            ]
            if len(args) > 5:
                color, color_curve = _extract_bb_rgba_peak(args[5])
            if len(args) > 12:
                sort_bias = _extract_bb_arg_val(args[12], 0.0)
            _tail(21)
        elif app_aid == 27:
            tex1 = int(_extract_bb_arg_val(args[1], 0)) if len(args) > 1 else 0
            life = _extract_bb_arg_val(args[2], 1.0) if len(args) > 2 else 1.0
            raw_bm = int(_extract_bb_arg_val(args[3], 4)) if len(args) > 3 else 4
            bm = 4 if raw_bm == 0 else raw_bm
            scale_x_curve = _extract_bb_scalar_curve(args[4] if len(args) > 4 else None, 1.0)
            scale_y_curve = scale_x_curve
            scale = [
                scale_x_curve[0]["v"] if scale_x_curve else 1.0,
                scale_y_curve[0]["v"] if scale_y_curve else 1.0,
            ]
            if len(args) > 6:
                color, color_curve = _extract_bb_rgba_peak(args[6])
            if len(args) > 16:
                sort_bias = _extract_bb_arg_val(args[16], 0.0)
            _tail(22)
        elif app_aid == 20:
            tex1 = int(_extract_bb_arg_val(args[0], 0)) if len(args) > 0 else 0
            scale_x_curve = _extract_bb_scalar_curve(args[1] if len(args) > 1 else None, 1.0)
            scale_y_curve = _extract_bb_scalar_curve(args[2] if len(args) > 2 else None, scale_x_curve[0]["v"])
            scale = [
                scale_x_curve[0]["v"] if scale_x_curve else 1.0,
                scale_y_curve[0]["v"] if scale_y_curve else 1.0,
            ]
            raw_bm = int(_extract_bb_arg_val(args[4], 4)) if len(args) > 4 else 4
            bm = 4 if raw_bm == 0 else raw_bm
            if len(args) > 5:
                color, color_curve = _extract_bb_rgba_peak(args[5])
            grid_cols = max(1, int(_extract_bb_arg_val(args[6], 1))) if len(args) > 6 else 1
            grid_frames = max(1, int(_extract_bb_arg_val(args[7], 1))) if len(args) > 7 else 1
            if len(args) > 14:
                sort_bias = _extract_bb_arg_val(args[14], 0.0)
            _tail(28 if len(args) >= 48 else 23)
        elif app_aid == 43:
            tex1 = int(_extract_bb_arg_val(args[14], 0)) if len(args) > 14 else 0
            tex2 = int(_extract_bb_arg_val(args[18], 0)) if len(args) > 18 else 0
            bm = int(_extract_bb_arg_val(args[17], 0)) if len(args) > 17 else 0
            if len(args) > 16:
                color, color_curve = _extract_bb_rgba_peak(args[16])
            if len(args) > 21:
                sort_bias = _extract_bb_arg_val(args[21], 0.0)
            _tail(20)
        elif app_aid == 108:
            flver_id = int(_extract_bb_arg_val(args[1], 0)) if len(args) > 1 else 0
            life = _extract_bb_arg_val(args[2], 1.0) if len(args) > 2 else 1.0
            sx = _extract_bb_arg_val(args[3], 1.0) if len(args) > 3 else 1.0
            sy = _extract_bb_arg_val(args[4], sx) if len(args) > 4 else sx
            sz = _extract_bb_arg_val(args[5], sx) if len(args) > 5 else sx
            scale = [sx, sy, sz]
            scale_x_curve = [{"t": 0.0, "v": sx}]
            scale_y_curve = [{"t": 0.0, "v": sy}]
            raw_bm = int(_extract_bb_arg_val(args[23], 2)) if len(args) > 23 else 2
            bm = 4 if raw_bm == 0 else raw_bm
            if len(args) > 6:
                color, color_curve = _extract_bb_rgba_peak(args[6])
            if len(args) > 32:
                sort_bias = _extract_bb_arg_val(args[32], 0.0)
            _tail(62)
        elif app_aid == 61:
            flver_id = int(_extract_bb_arg_val(args[0], 0)) if len(args) > 0 else 0
            sx = _extract_bb_arg_val(args[1], 1.0) if len(args) > 1 else 1.0
            sy = _extract_bb_arg_val(args[2], sx) if len(args) > 2 else sx
            sz = _extract_bb_arg_val(args[3], sx) if len(args) > 3 else sx
            scale = [sx, sy, sz]
            scale_x_curve = [{"t": 0.0, "v": sx}]
            scale_y_curve = [{"t": 0.0, "v": sy}]
            raw_bm = int(_extract_bb_arg_val(args[8], 2)) if len(args) > 8 else 2
            bm = 4 if raw_bm == 0 else raw_bm
            if len(args) > 9:
                color, color_curve = _extract_bb_rgba_peak(args[9])
            _tail(45)
        elif app_aid == 10000:
            tex1 = int(_extract_bb_arg_val(args[2], 0)) if len(args) > 2 else 0
            raw_bm = int(_extract_bb_arg_val(args[149], 4)) if len(args) > 149 else 4
            bm = 4 if raw_bm == 0 else raw_bm
        elif app_aid == 24:
            is_light = True
            if len(args) > 0:
                color, color_curve = _extract_bb_rgba_peak(args[0])
            spec_col, _ = _extract_bb_rgba_peak(args[1]) if len(args) > 1 else ([1.0, 1.0, 1.0, 1.0], [])
            rad = _extract_bb_arg_val(args[2], 1.0) if len(args) > 2 else 1.0
            scale = [rad, rad]
            light_info = {
                "radius": rad,
                "specular": spec_col,
                "falloff_mode": int(_extract_bb_arg_val(args[17], 0)) if len(args) > 17 else 0,
                "flicker_on": bool(int(_extract_bb_arg_val(args[16], 0))) if len(args) > 16 else False,
                "flicker_min": _extract_bb_arg_val(args[23], 0.25) if len(args) > 23 else 0.25,
                "flicker_max": _extract_bb_arg_val(args[24], 0.5) if len(args) > 24 else 0.5,
                "flicker_mult": _extract_bb_arg_val(args[25], 0.875) if len(args) > 25 else 0.875,
                "cast_shadows": bool(int(_extract_bb_arg_val(args[26], 0))) if len(args) > 26 else False,
                "enable_spec": bool(int(_extract_bb_arg_val(args[27], 1))) if len(args) > 27 else True,
                "sharpness": _extract_bb_arg_val(args[28], 1.0) if len(args) > 28 else 1.0,
                "falloff_power": _extract_bb_arg_val(args[30], 1.0) if len(args) > 30 else 1.0,
                "offset_on": bool(int(_extract_bb_arg_val(args[31], 0))) if len(args) > 31 else False,
                "offset_xyz": [
                    _extract_bb_arg_val(args[32], 0.0) if len(args) > 32 else 0.0,
                    _extract_bb_arg_val(args[33], 0.0) if len(args) > 33 else 0.0,
                    _extract_bb_arg_val(args[34], 0.0) if len(args) > 34 else 0.0,
                ],
                "trans_power": _extract_bb_arg_val(args[35], 1.0) if len(args) > 35 else 1.0,
                "trans_exp": _extract_bb_arg_val(args[36], 1.0) if len(args) > 36 else 1.0,
                "render_mask_bit4": bool(int(_extract_bb_arg_val(args[38], 0))) if len(args) > 38 else False,
                "priority": int(_extract_bb_arg_val(args[39], 100)) if len(args) > 39 else 100,
            }

        is_sound = (app_aid == 75) or (lay.get("node_kind") == "sound")
        is_single = (
            lay.get("node_kind") in ("single", "spawner_child")
            or app_aid in (59, 20, 61, 43, 24, 75, 10000, 10003)
        )
        eff_life = abs(life) if abs(life) > 0.05 else 2.0
        if is_single and abs(life) <= 1.05 and color_curve and color_curve[-1]["t"] > 0.05:
            eff_life = float(color_curve[-1]["t"])
        if is_single:
            rate = 0.0
            max_count = 1
        else:
            rate = round(1.0 / max(0.016667, interval), 3) if interval > 0 else 1.0
            max_count = max_concurrent if max_concurrent > 0 else -1

        tex1_ds3 = tex1
        tex2_ds3 = tex2

        out.append({
            "layer_idx": idx,
            "node_kind": lay.get("node_kind", ""),
            "app_aid": app_aid,
            "bb_aid": app_aid,
            "is_light": is_light,
            "is_sound": is_sound,
            "is_single": is_single,
            "max_count": max_count,
            "light": light_info,
            "bm": bm,
            "blend_name": BLEND_NAMES.get(bm, f"BM({bm})"),
            "tex1": tex1,
            "tex1_ds3": tex1_ds3,
            "tex2": tex2,
            "tex2_ds3": tex2_ds3,
            "flver_id": flver_id,
            "grid_cols": grid_cols,
            "grid_frames": grid_frames,
            "scale": scale,
            "scale_x_curve": scale_x_curve,
            "scale_y_curve": scale_y_curve,
            "color": color,
            "color1": color,
            "color_curve": color_curve,
            "rgb_mult": rgb_mult,
            "alpha_mult": alpha_mult_val,
            "bloom": bloom,
            "bloom_color": bloom_color,
            "tex_blend_type": tex_blend_type,
            "color_blend_type": color_blend_type,
            "sort_bias": sort_bias,
            "uv2_scroll": uv2_scroll,
            "uv2_offset": uv2_offset,
            "uv2_scale": uv2_scale,
            "life": eff_life,
            "rate": rate,
            "pos": pos,
            "rot": rot,
            "gravity": gravity,
            "speed": speed,
            "spread_angle": spread_angle,
            "dir_mode": dir_mode,
            "emit_inside": emit_inside,
            "emitter_aid": emit_aid,
            "emitter_params": emit_params,
        })
    return out


def _read_prop_scalar(prop: ET.Element, default: float = 1.0) -> tuple[float, list[dict[str, Any]]]:
    ta = prop.attrib.get("TypeEnumA", "0")
    fs = prop.findall("Fields/FFXField")
    if ta == "32" and fs:
        v = float(fs[0].attrib.get("Value", default))
        return v, [{"t": 0.0, "v": v}]
    if ta in ("64", "80") and len(fs) >= 5:
        n = int(fs[0].attrib.get("Value", "0"))
        if n > 0 and len(fs) >= 3 + 2 * n:
            times = [float(fs[3 + i].attrib.get("Value", "0")) for i in range(n)]
            vals = [float(fs[3 + n + i].attrib.get("Value", "0")) for i in range(n)]
            pts = [{"t": times[i], "v": vals[i]} for i in range(n)]
            if ta == "80" and len(fs) >= 3 + 4 * n:
                for i in range(n):
                    pts[i]["tan_out"] = float(fs[3 + 2 * n + i].attrib.get("Value", "0"))
                    pts[i]["tan_in"] = float(fs[3 + 3 * n + i].attrib.get("Value", "0"))
                    pts[i]["interp"] = "hermite"
            return vals[0], pts
    return default, [{"t": 0.0, "v": default}]


def _read_prop_rgba(prop: ET.Element) -> tuple[list[float], list[dict[str, Any]]]:
    ta = prop.attrib.get("TypeEnumA", "0")
    fs = prop.findall("Fields/FFXField")
    if ta == "35" and len(fs) >= 4:
        rgba = [float(fs[i].attrib.get("Value", "1")) for i in range(4)]
        return rgba, [{"t": 0.0, "rgba": rgba}]
    if ta in ("67", "99") and len(fs) >= 14:
        n = int(fs[0].attrib.get("Value", "0"))
        if n > 0 and len(fs) >= 9 + 5 * n:
            times = [float(fs[9 + i].attrib.get("Value", "0")) for i in range(n)]
            curve = []
            best = None
            best_a = -1.0
            for i in range(n):
                base = 9 + n + i * 4
                rgba = [float(fs[base + k].attrib.get("Value", "1")) for k in range(4)]
                curve.append({"t": times[i], "rgba": rgba})
                if rgba[3] > best_a:
                    best_a = rgba[3]
                    best = rgba
            return best or [1.0, 1.0, 1.0, 1.0], curve
    return [1.0, 1.0, 1.0, 1.0], []


def _find_render_action(eb: ET.Element) -> ET.Element | None:
    for act in eb.findall("Actions/FFXActionCall"):
        if act.attrib.get("ActionID") in RENDER_AIDS:
            return act
    return None


def _parse_ds3_layers(root: ET.Element) -> list[dict[str, Any]]:
    layers = []
    idx = 0
    for eb in root.iter("FFXEffectCallB"):
        if eb.attrib.get("EffectID") != "1004":
            continue
        r_act = _find_render_action(eb)
        if r_act is None:
            continue
        acts = {a.attrib.get("ActionID"): a for a in eb.findall("Actions/FFXActionCall")}
        aid = r_act.attrib.get("ActionID")
        f1 = [float(v.attrib.get("Value", "0")) for v in r_act.findall("Fields1/FFXField")]
        f2 = [float(v.attrib.get("Value", "0")) for v in r_act.findall("Fields2/FFXField")]
        p1 = r_act.findall("Properties1/FFXProperty")
        p2 = r_act.findall("Properties2/FFXProperty")

        node_sx, node_sy = 1.0, 1.0
        if "1" in acts:
            p1_1 = acts["1"].findall("Properties1/FFXProperty")
            if p1_1:
                node_sx, _ = _read_prop_scalar(p1_1[0], 1.0)
                node_sy = node_sx

        tex1, tex2, flver_id = None, None, None
        grid_cols, grid_frames = 1, 1
        bm = 4
        scale = [1.0, 1.0]
        scale_x_curve = [{"t": 0.0, "v": 1.0}]
        scale_y_curve = [{"t": 0.0, "v": 1.0}]
        color1 = [1.0, 1.0, 1.0, 1.0]
        color3 = [1.0, 1.0, 1.0, 1.0]
        c1_curve: list[dict[str, Any]] = []
        c3_curve: list[dict[str, Any]] = []
        bloom = 0.0
        bloom_color = [1.0, 1.0, 1.0]
        rgb_mult, alpha_mult_val = 1.0, 1.0
        tex_blend_type, color_blend_type = 0, 2
        sort_bias = 0.0
        uv2_scroll, uv2_offset, uv2_scale = [0.0, 0.0], [0.0, 0.0], [1.0, 1.0]
        is_light = False
        light_info: dict[str, Any] | None = None

        if aid in ("602", "603", "604", "605", "606", "607", "608", "10000"):
            if len(p2) > 0:
                rgb_mult, _ = _read_prop_scalar(p2[0], 1.0)
            if len(p2) > 1:
                alpha_mult_val, _ = _read_prop_scalar(p2[1], 1.0)

        if aid == "602":
            bm = int(f1[0]) if len(f1) > 0 else 4
            color1, c1_curve = _read_prop_rgba(p1[2]) if len(p1) > 2 else ([1.0, 1.0, 1.0, 1.0], [])
            sx, scale_x_curve = _read_prop_scalar(p1[6], 0.005) if len(p1) > 6 else (0.005, [{"t": 0.0, "v": 0.005}])
            sy, scale_y_curve = _read_prop_scalar(p1[7], 0.1) if len(p1) > 7 else (0.1, [{"t": 0.0, "v": 0.1}])
            scale = [sx * node_sx, sy * node_sy]
        elif aid == "603":
            tex1 = int(f1[1]) if len(f1) > 1 else None
            bm = int(f1[3]) if len(f1) > 3 else 4
            if len(f1) > 9 and int(f1[8]) > 1:
                grid_cols, grid_frames = int(f1[8]), int(f1[9])
            sx, scale_x_curve = _read_prop_scalar(p1[3], 1.0) if len(p1) > 3 else (1.0, [{"t": 0.0, "v": 1.0}])
            sy, scale_y_curve = _read_prop_scalar(p1[4], sx) if len(p1) > 4 else (sx, [{"t": 0.0, "v": sx}])
            scale_x_curve = [{**pt, "v": pt["v"] * node_sx} for pt in scale_x_curve]
            scale_y_curve = [{**pt, "v": pt["v"] * node_sy} for pt in scale_y_curve]
            scale = [scale_x_curve[0]["v"] if scale_x_curve else sx * node_sx, scale_y_curve[0]["v"] if scale_y_curve else sy * node_sy]
            color1, c1_curve = _read_prop_rgba(p1[5]) if len(p1) > 5 else ([1.0, 1.0, 1.0, 1.0], [])
            color3, c3_curve = _read_prop_rgba(p1[7]) if len(p1) > 7 else ([1.0, 1.0, 1.0, 1.0], [])
        elif aid == "607":
            tex1 = int(f1[4]) if len(f1) > 4 else None
            tex2 = int(f1[5]) if len(f1) > 5 else None
            bm = int(f1[6]) if len(f1) > 6 else 0
            sx, scale_x_curve = _read_prop_scalar(p1[3], 1.0) if len(p1) > 3 else (1.0, [{"t": 0.0, "v": 1.0}])
            sy, scale_y_curve = _read_prop_scalar(p1[4], sx) if len(p1) > 4 else (sx, [{"t": 0.0, "v": sx}])
            scale = [sx * node_sx, sy * node_sy]
            color1, c1_curve = _read_prop_rgba(p1[6]) if len(p1) > 6 else ([1.0, 1.0, 1.0, 1.0], [])
        elif aid == "604":
            tex1 = int(f1[1]) if len(f1) > 1 else None
            tex2 = int(f1[2]) if len(f1) > 2 else None
            bm = int(f1[4]) if len(f1) > 4 else 4
            if len(f1) > 8 and int(f1[7]) > 1:
                grid_cols, grid_frames = int(f1[7]), int(f1[8])
            sx, scale_x_curve = _read_prop_scalar(p1[31], 1.0) if len(p1) > 31 else (1.0, [{"t": 0.0, "v": 1.0}])
            sy, scale_y_curve = _read_prop_scalar(p1[32], sx) if len(p1) > 32 else (sx, [{"t": 0.0, "v": sx}])
            scale = [sx * node_sx, sy * node_sy]
            color1, c1_curve = _read_prop_rgba(p1[14]) if len(p1) > 14 else ([1.0, 1.0, 1.0, 1.0], [])
            color3, c3_curve = _read_prop_rgba(p1[16]) if len(p1) > 16 else ([1.0, 1.0, 1.0, 1.0], [])
            if len(p1) > 9:
                uv2_scroll[0], _ = _read_prop_scalar(p1[9], 0.0)
            if len(p1) > 10:
                uv2_scroll[1], _ = _read_prop_scalar(p1[10], 0.0)
            if len(p1) > 11:
                uv2_offset[0], _ = _read_prop_scalar(p1[11], 0.0)
            if len(p1) > 12:
                uv2_offset[1], _ = _read_prop_scalar(p1[12], 0.0)
            if len(p1) > 27:
                uv2_scale[0], _ = _read_prop_scalar(p1[27], 1.0)
            if len(p1) > 28:
                uv2_scale[1], _ = _read_prop_scalar(p1[28], 1.0)
        elif aid == "605":
            flver_id = int(f1[1]) if len(f1) > 1 else None
            bm = int(f1[6]) if len(f1) > 6 else 2
            scale = [f1[2] if len(f1) > 2 else 1.0, f1[3] if len(f1) > 3 else 1.0]
            color1, c1_curve = _read_prop_rgba(p1[12]) if len(p1) > 12 else ([1.0, 1.0, 1.0, 1.0], [])
        elif aid == "609":
            is_light = True
            color1, c1_curve = _read_prop_rgba(p1[0]) if len(p1) > 0 else ([1.0, 1.0, 1.0, 1.0], [])
            spec_c, _ = _read_prop_rgba(p1[1]) if len(p1) > 1 else ([1.0, 1.0, 1.0, 1.0], [])
            rad, _ = _read_prop_scalar(p1[2], 4.0) if len(p1) > 2 else (4.0, [])
            light_info = {
                "radius": rad,
                "diffuse": color1,
                "specular": spec_c,
                "falloff_mode": int(f2[0]) if len(f2) > 0 else 0,
                "flicker": bool(int(f2[1])) if len(f2) > 1 else False,
                "flicker_min": f2[7] if len(f2) > 7 else 0.0,
                "flicker_max": f2[8] if len(f2) > 8 else 1.0,
                "flicker_mult": f2[9] if len(f2) > 9 else 1.0,
                "cast_shadows": bool(int(f2[10])) if len(f2) > 10 else False,
                "sharpness": f2[12] if len(f2) > 12 else 1.0,
                "falloff_power": f2[14] if len(f2) > 14 else 1.0,
                "offset_on": bool(int(f2[15])) if len(f2) > 15 else False,
                "offset_xyz": [f2[18], f2[19], f2[20]] if len(f2) > 20 else [0.0, 0.0, 0.0],
                "priority": int(f2[22]) if len(f2) > 22 else 100,
                "mask_bit4": bool(int(f2[23])) if len(f2) > 23 else False,
            }
        elif aid == "10000":
            tex1 = int(f1[1]) if len(f1) > 1 else None
            tex2 = int(f1[2]) if len(f1) > 2 else None
            bm = int(f1[105]) if len(f1) > 105 else 4
            scale = [f1[71] if len(f1) > 71 else 0.1, f1[72] if len(f1) > 72 else 0.1]
            color1, c1_curve = _read_prop_rgba(p1[13]) if len(p1) > 13 else ([1.0, 1.0, 1.0, 1.0], [])
        elif aid == "10003":
            tex1 = int(f1[0]) if len(f1) > 0 else None
            bm = int(f1[1]) if len(f1) > 1 else 4
            color1, c1_curve = _read_prop_rgba(p1[2]) if len(p1) > 2 else ([1.0, 1.0, 1.0, 1.0], [])

        if len(f2) > 8 and int(f2[4]) == 1 and aid in ("602", "603", "604", "605", "606", "607", "608", "10000"):
            bloom_color = [f2[5], f2[6], f2[7]]
            bloom = max(bloom_color)
        if len(f2) > 10:
            tex_blend_type = int(f2[10])
        if len(f2) > 13:
            color_blend_type = int(f2[13])
        if len(f2) > 26:
            sort_bias = f2[26]

        pos, rot = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        if "35" in acts:
            af1 = [float(v.attrib.get("Value", "0")) for v in acts["35"].findall("Fields1/FFXField")]
            if len(af1) >= 6:
                pos, rot = af1[:3], af1[3:6]

        rate, life, speed_131 = 1.0, 2.0, 0.0
        max_count = -1
        is_single = False
        if "131" in acts:
            sp1 = acts["131"].findall("Properties1/FFXProperty")
            if sp1:
                speed_131, _ = _read_prop_scalar(sp1[0], 0.0)
        if "300" in acts:
            af1_300 = [float(v.attrib.get("Value", "0")) for v in acts["300"].findall("Fields1/FFXField")]
            if af1_300 and int(af1_300[0]) > 0:
                max_count = int(af1_300[0])
            cp1 = acts["300"].findall("Properties1/FFXProperty")
            if cp1:
                iv, _ = _read_prop_scalar(cp1[0], 1.0)
                if 0.005 < iv < 100.0:
                    rate = round(1.0 / iv, 3)
        elif "301" in acts:
            af1_301 = [float(v.attrib.get("Value", "0")) for v in acts["301"].findall("Fields1/FFXField")]
            if af1_301 and int(af1_301[0]) > 0:
                max_count = int(af1_301[0])
            cp1 = acts["301"].findall("Properties1/FFXProperty")
            step_dist = _read_prop_scalar(cp1[0], 0.25)[0] if cp1 else 0.25
            rate = round(1.0 / max(0.05, step_dist * 0.25), 3)
        else:
            is_single = True
            max_count = 1
        if "129" in acts:
            lf1 = [float(v.attrib.get("Value", "0")) for v in acts["129"].findall("Fields1/FFXField")]
            lp1 = acts["129"].findall("Properties1/FFXProperty")
            lv = 2.0
            if lp1:
                lv, _ = _read_prop_scalar(lp1[0], 2.0)
            if (lf1 and int(lf1[0]) == 1) or lv <= 0.0:
                is_single = True
                max_count = 1
                life = c1_curve[-1]["t"] if (c1_curve and c1_curve[-1]["t"] > 0.05) else 2.0
            elif lv > 0.05:
                life = lv

        gravity, speed = 0.0, speed_131
        for gaid in ("55", "60", "64", "84", "105"):
            if gaid in acts:
                gp1 = acts[gaid].findall("Properties1/FFXProperty")
                if gp1:
                    gravity, _ = _read_prop_scalar(gp1[0], 0.0)
                if gaid == "64" and len(gp1) > 1:
                    speed, _ = _read_prop_scalar(gp1[1], speed)
                break

        emitter_aid, emitter_params, dir_mode, emit_inside = None, [], 0, 1
        for eaid in ("400", "401", "403", "404"):
            if eaid in acts:
                emitter_aid = int(eaid)
                ef1 = [float(v.attrib.get("Value", "0")) for v in acts[eaid].findall("Fields1/FFXField")]
                ep1 = acts[eaid].findall("Properties1/FFXProperty")
                emitter_params = [_read_prop_scalar(p, 0.0)[0] for p in ep1[:6]]
                if eaid == "403" and ef1:
                    emit_inside = int(ef1[0])
                elif ef1:
                    dir_mode = int(ef1[0])
                    if eaid == "404" and len(ef1) > 1:
                        emit_inside = int(ef1[1])
                break
        spread_angle = 0.0
        if "501" in acts:
            sp1 = acts["501"].findall("Properties1/FFXProperty")
            if sp1:
                spread_angle, _ = _read_prop_scalar(sp1[0], 0.0)

        layers.append({
            "layer_idx": idx,
            "render_aid": aid,
            "is_light": is_light,
            "is_sound": (aid == "75"),
            "is_single": is_single,
            "max_count": max_count,
            "light": light_info,
            "bm": bm,
            "blend_name": BLEND_NAMES.get(bm, f"BM({bm})"),
            "tex1": tex1,
            "tex2": tex2,
            "flver_id": flver_id,
            "grid_cols": grid_cols,
            "grid_frames": grid_frames,
            "scale": scale,
            "scale_x_curve": scale_x_curve,
            "scale_y_curve": scale_y_curve,
            "color1": color1,
            "color3": color3,
            "color3_curve": c3_curve,
            "rgb_mult": rgb_mult,
            "alpha_mult": alpha_mult_val,
            "alpha": color1[3] if len(color1) >= 4 else 1.0,
            "bloom": bloom,
            "bloom_color": bloom_color,
            "tex_blend_type": tex_blend_type,
            "color_blend_type": color_blend_type,
            "sort_bias": sort_bias,
            "uv2_scroll": uv2_scroll,
            "uv2_offset": uv2_offset,
            "uv2_scale": uv2_scale,
            "pos": pos,
            "rot": rot,
            "rate": rate,
            "life": life,
            "gravity": gravity,
            "speed": speed,
            "spread_angle": spread_angle,
            "dir_mode": dir_mode,
            "emit_inside": emit_inside,
            "emitter_aid": emitter_aid,
            "emitter_params": emitter_params,
            "alpha_curve": [{"t": pt["t"], "v": pt["rgba"][3]} for pt in c1_curve] if c1_curve else [{"t": 0.0, "v": color1[3] if len(color1) >= 4 else 1.0}],
            "color_curve": c1_curve,
            "raw_fields": {"f1": f1[:28], "f2": f2[:28]},
        })
        idx += 1
    return layers


async def _ws_send(payload: dict) -> dict:
    try:
        async with websockets.connect(WS_URL, open_timeout=2.5) as ws:
            _ = await asyncio.wait_for(ws.recv(), timeout=2.5)
            await ws.send(json.dumps(payload))
            return json.loads(await asyncio.wait_for(ws.recv(), timeout=8.0))
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"FXR WS Reloader unavailable ({WS_URL}): {e}")


def _load_fxr_bytes(raw: bytes, filename: str = "input.fxr", ds3_id_override: int | None = None) -> dict[str, Any]:
    if len(raw) >= 8 and raw[:8] == b"FXR\0\0\0\2\0":
        m = re.search(r"(\d+)", pathlib.Path(filename).stem)
        fid = ds3_id_override if ds3_id_override is not None else (int(m.group(1)) if m else 900000)
        res = bb_to_ds3.translate_fxr2_bytes(raw, fid)
        xml_root = res["xml_root"]
        fxr_obj = res["fxr"]
        return {
            "format": "fxr2_translated",
            "filename": filename,
            "ds3_id": fid,
            "bb_layers": _serialize_bb_layers(res["bb_layers"]),
            "layers": _parse_ds3_layers(xml_root),
            "raw_xml": res["raw_xml"],
            "inspect": fxr3_ops.inspect_fxr3(fxr_obj, ACTION_NAMES),
            "fxr_json": fxr3_ops.fxr3_to_dict(fxr_obj),
        }
    if len(raw) >= 8 and raw[:4] == b"FXR\x00":
        fxr_obj = fxr3_codec.read_fxr3(raw)
        if ds3_id_override is not None:
            fxr_obj.fxr_id = int(ds3_id_override)
        xml_root = fxr3_codec.fxr3_to_xml(fxr_obj)
        raw_xml = ET.tostring(xml_root, encoding="unicode")
        return {
            "format": "fxr3",
            "filename": filename,
            "ds3_id": fxr_obj.fxr_id,
            "bb_layers": [],
            "layers": _parse_ds3_layers(xml_root),
            "raw_xml": raw_xml,
            "inspect": fxr3_ops.inspect_fxr3(fxr_obj, ACTION_NAMES),
            "fxr_json": fxr3_ops.fxr3_to_dict(fxr_obj),
        }
    raise HTTPException(status_code=400, detail=f"Unsupported FXR binary format: {filename}")


class OpenB64Req(BaseModel):
    filename: str
    content_b64: str
    ds3_id: int | None = None


class ConvertReq(BaseModel):
    filename: str
    ds3_id: int


class ApplyReq(BaseModel):
    ds3_id: int
    raw_xml: str
    solo_idx: int | None = None
    muted_idxs: list[int] = []
    layer_edits: dict[str, dict[str, Any]] = {}
    push_live: bool = False


class InspectReq(BaseModel):
    raw_xml: str


class TransformReq(BaseModel):
    ds3_id: int
    raw_xml: str
    op: str
    params: dict[str, Any] = {}
    push_live: bool = False


class FromJsonReq(BaseModel):
    ds3_id: int
    fxr_json: dict[str, Any]
    push_live: bool = False


class ExportReq(BaseModel):
    ds3_id: int
    raw_xml: str


@app.get("/")
def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/schema")
def get_schema():
    return ATLAS_SCHEMA


@app.get("/api/catalog")
def get_catalog():
    items = []
    if FXR_DIR and FXR_DIR.exists():
        for p in sorted(FXR_DIR.glob("*.fxr")):
            m = re.match(r"f(\d+)\.fxr", p.name, re.I)
            fid = int(m.group(1)) if m else 0
            items.append({"filename": p.name, "bb_id": fid, "ds3_id": fid, "size": p.stat().st_size})
    return {"items": items, "dir": str(FXR_DIR) if FXR_DIR else None}


@app.post("/api/new_demo")
def new_demo():
    tree = fxr3_builders.build_skeleton_xml(900001)
    root = tree.getroot()
    parent_a = root.find("RootEffectCall/EffectAs/FFXEffectCallA/EffectAs/FFXEffectCallA/EffectAs/FFXEffectCallA")
    if parent_a is not None:
        eas = parent_a.find("EffectAs")
        if eas is not None:
            light_node = fxr3_builders.build_light_layer_node_xml()
            a609 = light_node.find(".//FFXActionCall[@ActionID='609']")
            if a609 is not None:
                p1 = a609.findall("Properties1/FFXProperty")
                if len(p1) >= 3:
                    bb_to_ds3.set_rgba_const_prop(p1[0], 1.0, 0.58, 0.18, 0.8)
                    bb_to_ds3.set_rgba_const_prop(p1[1], 1.0, 0.72, 0.35, 0.5)
                    bb_to_ds3.set_scalar_float_prop(p1[2], 4.5)
            eas.append(light_node)

            bb_node = fxr3_builders.build_billboard_layer_node_xml()
            a603 = bb_node.find(".//FFXActionCall[@ActionID='603']")
            if a603 is not None:
                p1 = a603.findall("Properties1/FFXProperty")
                if len(p1) > 5:
                    bb_to_ds3.set_scalar_float_prop(p1[3], 0.75)
                    bb_to_ds3.set_scalar_float_prop(p1[4], 0.95)
                    bb_to_ds3.set_rgba_const_prop(p1[5], 1.0, 0.68, 0.22, 0.85)
            a300 = bb_node.find(".//FFXActionCall[@ActionID='300']")
            if a300 is not None:
                p1 = a300.findall("Properties1/FFXProperty")
                if p1:
                    bb_to_ds3.set_scalar_float_prop(p1[0], 0.25)
            a129 = bb_node.find(".//FFXActionCall[@ActionID='129']")
            if a129 is not None:
                p1 = a129.findall("Properties1/FFXProperty")
                if p1:
                    bb_to_ds3.set_scalar_float_prop(p1[0], 1.4)
            a131 = bb_node.find(".//FFXActionCall[@ActionID='131']")
            if a131 is not None:
                p1 = a131.findall("Properties1/FFXProperty")
                if p1:
                    bb_to_ds3.set_scalar_float_prop(p1[0], 0.45)
            a501 = bb_node.find(".//FFXActionCall[@ActionID='501']")
            if a501 is not None:
                p1 = a501.findall("Properties1/FFXProperty")
                if p1:
                    bb_to_ds3.set_scalar_float_prop(p1[0], 18.0)
            eas.append(bb_node)
    fxr_obj = fxr3_codec.xml_to_fxr3(root)
    return {
        "format": "fxr3",
        "filename": "demo_900001.fxr",
        "ds3_id": 900001,
        "bb_layers": [],
        "layers": _parse_ds3_layers(root),
        "raw_xml": ET.tostring(root, encoding="unicode"),
        "inspect": fxr3_ops.inspect_fxr3(fxr_obj, ACTION_NAMES),
        "fxr_json": fxr3_ops.fxr3_to_dict(fxr_obj),
    }


@app.post("/api/open_fxr")
async def open_fxr(file: UploadFile = File(...), ds3_id: int | None = Form(None)):
    raw = await file.read()
    return _load_fxr_bytes(raw, file.filename or "upload.fxr", ds3_id)


@app.post("/api/open_fxr_b64")
def open_fxr_b64(req: OpenB64Req):
    raw = base64.b64decode(req.content_b64)
    return _load_fxr_bytes(raw, req.filename, req.ds3_id)


@app.post("/api/convert")
def convert_fxr(req: ConvertReq):
    if not FXR_DIR or not (FXR_DIR / req.filename).exists():
        raise HTTPException(status_code=404, detail=f"File not found in FXR_DIR: {req.filename}")
    return _load_fxr_bytes((FXR_DIR / req.filename).read_bytes(), req.filename, req.ds3_id)


def _scale_prop_scalar(prop: ET.Element, mult: float) -> None:
    ta = prop.attrib.get("TypeEnumA", "0")
    fs = prop.findall("Fields/FFXField")
    if ta == "32" and fs:
        v = float(fs[0].attrib.get("Value", "1")) * mult
        fs[0].attrib["Value"] = f"{v:.6g}"
    elif ta in ("64", "80") and len(fs) >= 5:
        n = int(fs[0].attrib.get("Value", "0"))
        if n > 0 and len(fs) >= 3 + 2 * n:
            vals = [float(fs[3 + n + i].attrib.get("Value", "1")) * mult for i in range(n)]
            for i, v in enumerate(vals):
                fs[3 + n + i].attrib["Value"] = f"{v:.6g}"
            fs[1].attrib["Value"] = f"{min(vals):.6g}"
            fs[2].attrib["Value"] = f"{max(vals):.6g}"


def _set_prop_rgba_scale(prop: ET.Element, rgb: list[float] | None, alpha_mult: float | None) -> None:
    ta = prop.attrib.get("TypeEnumA", "0")
    fs = prop.findall("Fields/FFXField")
    if ta == "35" and len(fs) >= 4:
        if rgb is not None:
            for k in range(3):
                fs[k].attrib["Value"] = f"{rgb[k]:.6g}"
        if alpha_mult is not None:
            a = float(fs[3].attrib.get("Value", "1")) * alpha_mult
            fs[3].attrib["Value"] = f"{a:.6g}"
    elif ta in ("67", "99") and len(fs) >= 14:
        n = int(fs[0].attrib.get("Value", "0"))
        if n > 0 and len(fs) >= 9 + 5 * n:
            cols = []
            for i in range(n):
                base = 9 + n + i * 4
                c = [float(fs[base + k].attrib.get("Value", "1")) for k in range(4)]
                if rgb is not None:
                    c[0], c[1], c[2] = rgb[0], rgb[1], rgb[2]
                if alpha_mult is not None:
                    c[3] *= alpha_mult
                for k in range(4):
                    fs[base + k].attrib["Value"] = f"{c[k]:.6g}"
                cols.append(c)
            for k in range(4):
                fs[1 + k].attrib["Value"] = f"{min(c[k] for c in cols):.6g}"
                fs[5 + k].attrib["Value"] = f"{max(c[k] for c in cols):.6g}"


@app.post("/api/apply_and_push")
async def apply_and_push(req: ApplyReq):
    try:
        root = ET.fromstring(req.raw_xml)
    except ET.ParseError as e:
        raise HTTPException(status_code=400, detail=f"Invalid XML: {e}")

    ea_map: list[tuple[int, ET.Element, ET.Element, ET.Element]] = []
    idx = 0
    for parent_eas in root.iter("EffectAs"):
        for ea in list(parent_eas):
            if ea.tag != "FFXEffectCallA":
                continue
            eb = ea.find("EffectBs/FFXEffectCallB")
            if eb is None or eb.attrib.get("EffectID") != "1004":
                continue
            if _find_render_action(eb) is not None:
                ea_map.append((idx, parent_eas, ea, eb))
                idx += 1

    xsi_key = f"{{{bb_to_ds3.XSI_NS}}}type"
    for lidx, _p, _ea, eb in ea_map:
        ed = req.layer_edits.get(str(lidx))
        if not ed:
            continue
        r_act = _find_render_action(eb)
        if r_act is None:
            continue
        aid = r_act.attrib.get("ActionID")
        f1 = r_act.findall("Fields1/FFXField")
        f2 = r_act.findall("Fields2/FFXField")
        p1 = r_act.findall("Properties1/FFXProperty")
        p2 = r_act.findall("Properties2/FFXProperty")

        if ed.get("blend_mode") is not None:
            bm = str(int(ed["blend_mode"]))
            if aid in ("603", "607") and len(f1) > (6 if aid == "607" else 3):
                f1[6 if aid == "607" else 3].attrib["Value"] = bm
            elif aid == "604" and len(f1) > 4:
                f1[4].attrib["Value"] = bm
            elif aid == "605" and len(f1) > 6:
                f1[6].attrib["Value"] = bm
        if ed.get("tex1") is not None:
            t1v = str(int(ed["tex1"]))
            if aid == "607" and len(f1) > 4:
                f1[4].attrib["Value"] = t1v
            elif aid in ("603", "604", "10000") and len(f1) > 1:
                f1[1].attrib["Value"] = t1v
        if ed.get("tex2") is not None:
            t2v = str(int(ed["tex2"]))
            if aid == "604" and len(f1) > 2:
                f1[2].attrib["Value"] = t2v
            elif aid == "607" and len(f1) > 5:
                f1[5].attrib["Value"] = t2v
        if ed.get("tex_blend_type") is not None and aid in ("603", "604") and len(f2) > 10:
            f2[10].attrib[xsi_key] = "FFXFieldInt"
            f2[10].attrib["Value"] = str(int(ed["tex_blend_type"]))
        if ed.get("rgb_mult") is not None and aid in ("603", "604") and len(p2) > 0:
            bb_to_ds3.set_scalar_float_prop(p2[0], float(ed["rgb_mult"]))
        if ed.get("alpha_mult_p2") is not None and aid in ("603", "604") and len(p2) > 1:
            bb_to_ds3.set_scalar_float_prop(p2[1], float(ed["alpha_mult_p2"]))
        if ed.get("scale_mult") is not None:
            sm = float(ed["scale_mult"])
            if aid in ("603", "604", "607"):
                for si in (3, 4):
                    if si < len(p1):
                        _scale_prop_scalar(p1[si], sm)
        if ed.get("bloom") is not None and aid in ("603", "604") and len(f2) > 8:
            bv = max(0.0, float(ed["bloom"]))
            f2[4].attrib[xsi_key] = "FFXFieldInt"
            f2[4].attrib["Value"] = "1" if bv > 0.0 else "0"
            for bi in (5, 6, 7):
                f2[bi].attrib[xsi_key] = "FFXFieldInt" if bv == 0.0 else "FFXFieldFloat"
                f2[bi].attrib["Value"] = "0" if bv == 0.0 else f"{bv:.6g}"

        c1_idx = 14 if aid == "604" else (0 if aid == "609" else (12 if aid == "605" else (6 if aid == "607" else 5)))
        c3_idx = 16 if aid == "604" else 7
        if ("color1" in ed or "alpha_mult" in ed) and len(p1) > c1_idx:
            _set_prop_rgba_scale(p1[c1_idx], ed.get("color1"), ed.get("alpha_mult"))
        if ed.get("color3") is not None and len(p1) > c3_idx and aid not in ("609", "607", "605"):
            _set_prop_rgba_scale(p1[c3_idx], ed.get("color3"), None)

        if aid == "609":
            if ed.get("specular_color") is not None and len(p1) > 1:
                _set_prop_rgba_scale(p1[1], ed.get("specular_color"), ed.get("alpha_mult"))
            if ed.get("light_radius") is not None and len(p1) > 2:
                bb_to_ds3.set_scalar_float_prop(p1[2], max(0.05, float(ed["light_radius"])))

        if "pos" in ed or "rot" in ed:
            for act in eb.findall("Actions/FFXActionCall"):
                if act.attrib.get("ActionID") == "35":
                    af1 = act.findall("Fields1/FFXField")
                    if "pos" in ed and len(af1) >= 3:
                        for i in range(3):
                            pv = float(ed["pos"][i])
                            af1[i].attrib[xsi_key] = "FFXFieldInt" if abs(pv) < 1e-6 else "FFXFieldFloat"
                            af1[i].attrib["Value"] = "0" if abs(pv) < 1e-6 else f"{pv:.6g}"
                    if "rot" in ed and len(af1) >= 6:
                        for i in range(3):
                            rv = float(ed["rot"][i])
                            af1[3 + i].attrib[xsi_key] = "FFXFieldInt" if abs(rv) < 1e-6 else "FFXFieldFloat"
                            af1[3 + i].attrib["Value"] = "0" if abs(rv) < 1e-6 else f"{rv:.6g}"

    edited_layers = _parse_ds3_layers(root)
    muted = set(req.muted_idxs)
    for lidx, parent_eas, ea, _eb in ea_map:
        keep = (lidx == req.solo_idx) if req.solo_idx is not None else (lidx not in muted)
        if not keep:
            parent_eas.remove(ea)

    fxr_obj = fxr3_codec.xml_to_fxr3(root)
    fxr3_codec.validate_fxr3(fxr_obj)
    fxr_bytes = fxr3_codec.write_fxr3(fxr_obj)

    ws_resp = None
    if req.push_live:
        b64 = base64.b64encode(fxr_bytes).decode("ascii")
        ws_resp = await _ws_send({"request_id": str(uuid.uuid4()), "type": "reload_fxrs", "fxrs": [b64]})

    return {"ds3_id": req.ds3_id, "compiled_bytes": len(fxr_bytes), "layers": edited_layers, "ws_response": ws_resp}


async def _finalize_mutation(fxr_obj: fxr3_codec.FXR3File, ds3_id: int, push_live: bool, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    fxr3_codec.validate_fxr3(fxr_obj)
    fxr_bytes = fxr3_codec.write_fxr3(fxr_obj)
    xml_root = fxr3_codec.fxr3_to_xml(fxr_obj)
    ws_resp = None
    if push_live:
        b64 = base64.b64encode(fxr_bytes).decode("ascii")
        ws_resp = await _ws_send({"request_id": str(uuid.uuid4()), "type": "reload_fxrs", "fxrs": [b64]})
    res: dict[str, Any] = {
        "ds3_id": ds3_id,
        "compiled_bytes": len(fxr_bytes),
        "raw_xml": ET.tostring(xml_root, encoding="unicode"),
        "layers": _parse_ds3_layers(xml_root),
        "inspect": fxr3_ops.inspect_fxr3(fxr_obj, ACTION_NAMES),
        "fxr_json": fxr3_ops.fxr3_to_dict(fxr_obj),
        "ws_response": ws_resp,
    }
    if extra:
        res.update(extra)
    return res


@app.post("/api/fxr/inspect")
def inspect_fxr(req: InspectReq):
    try:
        root = ET.fromstring(req.raw_xml)
    except ET.ParseError as e:
        raise HTTPException(status_code=400, detail=f"Invalid XML: {e}")
    fxr_obj = fxr3_codec.xml_to_fxr3(root)
    return {"inspect": fxr3_ops.inspect_fxr3(fxr_obj, ACTION_NAMES), "fxr_json": fxr3_ops.fxr3_to_dict(fxr_obj)}


@app.post("/api/fxr/transform")
async def transform_fxr(req: TransformReq):
    try:
        root = ET.fromstring(req.raw_xml)
    except ET.ParseError as e:
        raise HTTPException(status_code=400, detail=f"Invalid XML: {e}")

    fxr_obj = fxr3_codec.xml_to_fxr3(root)
    op = req.op.strip().lower()
    p = req.params or {}
    layer_idxs = p.get("layer_idxs")

    if op == "recolor":
        new_fxr, changed = fxr3_ops.recolor_fxr3(
            fxr_obj,
            mode=str(p.get("mode", "replace")),
            hex_color=str(p.get("hex_color", "#ff8800")),
            hue_shift=float(p.get("hue_shift", 0.0)),
            sat_mult=float(p.get("sat_mult", 1.0)),
            val_mult=float(p.get("val_mult", 1.0)),
            alpha_mult=float(p.get("alpha_mult", 1.0)),
            include_bloom=bool(p.get("include_bloom", True)),
            include_lights=bool(p.get("include_lights", True)),
            layer_idxs=layer_idxs,
        )
    elif op == "scale":
        new_fxr, changed = fxr3_ops.scale_fxr3(
            fxr_obj,
            factor=float(p.get("factor", 1.0)),
            scale_positions=bool(p.get("scale_positions", True)),
            scale_emitters=bool(p.get("scale_emitters", True)),
            scale_speeds=bool(p.get("scale_speeds", True)),
            scale_lights=bool(p.get("scale_lights", True)),
            layer_idxs=layer_idxs,
        )
    elif op == "retime":
        new_fxr, changed = fxr3_ops.retime_fxr3(fxr_obj, rate=float(p.get("rate", 1.0)), layer_idxs=layer_idxs)
    elif op == "replace_resources":
        new_fxr, changed = fxr3_ops.replace_resources_fxr3(fxr_obj, replacements=list(p.get("replacements") or []))
    else:
        raise HTTPException(status_code=400, detail=f"Unknown transform op: {req.op}")

    return await _finalize_mutation(new_fxr, req.ds3_id, req.push_live, {"op": op, "changed_count": changed})


@app.post("/api/fxr/from_json")
async def fxr_from_json(req: FromJsonReq):
    try:
        fxr_obj = fxr3_ops.dict_to_fxr3(req.fxr_json)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid FXR JSON: {e}")
    return await _finalize_mutation(fxr_obj, req.ds3_id, req.push_live)


@app.post("/api/fxr/export")
def export_fxr(req: ExportReq):
    try:
        fxr_bytes = fxr3_codec.compile_xml_str(req.raw_xml)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Compile failed: {e}")
    return Response(
        content=fxr_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="f{req.ds3_id:09d}.fxr"'},
    )


@app.get("/api/ds3/status")
async def ds3_status():
    try:
        async with websockets.connect(WS_URL, open_timeout=1.5) as ws:
            info = json.loads(await asyncio.wait_for(ws.recv(), timeout=2.0))
            return {"connected": True, "server_info": info}
    except Exception as e:
        return {"connected": False, "error": str(e)}


@app.get("/api/texture/{tex_id}.png")
def get_texture(tex_id: int):
    if TEX_DIR and TEX_DIR.exists():
        for cand in (
            TEX_DIR / f"s{tex_id:05d}.png",
            TEX_DIR / f"s{tex_id:04d}.png",
            TEX_DIR / f"{tex_id}.png",
        ):
            if cand.exists():
                return FileResponse(str(cand))
    return Response(content=_get_fallback_glow_png(), media_type="image/png")
