"""Automatic Bloodborne FXR2 -> Dark Souls III FXR3 binary translator.

Reads ALL emitter timings, transforms, curves (including class 149 Hermite -> DS3 TypeEnumA=96),
appearance actions (A71 -> A603, dual-texture A70 -> A604, light A24 -> A609),
and native movement actions (A105, A64, A55) directly from the BB FXR2 binary.
Zero hand-tuned per-effect parameters.

Usage:
    python bb_fxr2_translator.py <bb_fxr_path> <ds3_id> <out_fxr_path> [tpf_remap_json]
"""
import copy
import json
import math
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from . import fxr3_builders, fxr3_codec
from .fxr2_reader import FXR2, decode_node

XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
XSD_NS = "http://www.w3.org/2001/XMLSchema"


def make_field(xsi_type: str, value) -> ET.Element:
    el = ET.Element("FFXField")
    el.set(f"{{{XSI_NS}}}type", xsi_type)
    el.set("Value", str(value))
    return el


def set_empty_prop(prop: ET.Element, type_a: int = 0, type_b: int = 0):
    prop.set("TypeEnumA", str(type_a))
    prop.set("TypeEnumB", str(type_b))
    s8s = prop.find("Section8s")
    if s8s is not None:
        s8s.clear()
    fs = prop.find("Fields")
    if fs is not None:
        fs.clear()


def set_scalar_float_prop(prop: ET.Element, value: float):
    prop.set("TypeEnumA", "32")
    prop.set("TypeEnumB", "8")
    s8s = prop.find("Section8s")
    if s8s is not None:
        s8s.clear()
    fs = prop.find("Fields")
    if fs is not None:
        fs.clear()
        fs.append(make_field("FFXFieldFloat", value))


def set_rgba_const_prop(prop: ET.Element, r: float, g: float, b: float, a: float):
    prop.set("TypeEnumA", "35")
    prop.set("TypeEnumB", "11")
    s8s = prop.find("Section8s")
    if s8s is not None:
        s8s.clear()
    fs = prop.find("Fields")
    if fs is not None:
        fs.clear()
        for v in (r, g, b, a):
            fs.append(make_field("FFXFieldFloat", v))

# Exact BB FXR2 -> DS3 FXR3 BlendMode mapping proven from bb_eboot.elf & DarkSoulsIII.exe:
# - BB A71_ctx_init (0x28ec320) & A70_ctx_init (0x28f0230) pass param_3=2 (Add) to BB_28fa570.
# - DS3 CPU/tessellated A603 (0x140269c56..0x140269c5f) & A604 (0x14027823a..0x140278243) map
#   raw bm=0 -> edi=1 -> 0x1402607e0(1) -> [rcx+0x960]=1 (Normal), whereas bm=4 -> edi=3 ->
#   0x1402607e0(3) -> [rcx+0x960]=2 (Add). Therefore BB bm=0 (Add) must map to DS3 bm=4 (Add).
# - All other values (1..7) preserve both GPU blend state and DS3 shader mode flags (0x34/0x36).
BB_TO_DS3_BLEND = {
    0: 4,  # Add (BB param_3=2 -> DS3 bm=4 -> [rcx+0x960]=2 Add; DS3 raw bm=0 would be Normal!)
    1: 1,  # Opaque (BlendEnable=0, ONE, ZERO, ADD)
    2: 2,  # Normal (SRC_ALPHA, INV_SRC_ALPHA, ADD)
    3: 3,  # Multiply (DEST_COLOR, ZERO, ADD)
    4: 4,  # Add (SRC_ALPHA, ONE, ADD)
    5: 5,  # Subtract (SRC_ALPHA, ONE, REV_SUBTRACT)
    6: 6,  # Normal (SRC_ALPHA, INV_SRC_ALPHA, ADD) + shader flag 0x34 when DAT_14473dad6!=0
    7: 7,  # Add (SRC_ALPHA, ONE, ADD) + shader flag 0x36 when DAT_14473dad6!=0
}


# ---------------------------------------------------------------------------
# BB FXR2 property decoders (including exact class 149 Hermite)
# ---------------------------------------------------------------------------
def decode_cls149(data: bytes, off: int) -> dict:
    ptr_times, ptr_vals, count = struct.unpack_from("<QQI", data, off + 8)
    times = list(struct.unpack_from(f"<{count}f", data, ptr_times))
    vals = list(struct.unpack_from(f"<{count}f", data, ptr_vals))
    tan_out = list(struct.unpack_from(f"<{count}f", data, ptr_vals + 4 * count))
    tan_in = list(struct.unpack_from(f"<{count}f", data, ptr_vals + 8 * count))
    min_v, max_v = struct.unpack_from("<2f", data, ptr_vals + 12 * count)
    # Guard against NaN/absurd bounds from trailing padding
    if not (math.isfinite(min_v) and math.isfinite(max_v) and min_v <= max_v):
        min_v, max_v = min(vals), max(vals)
    else:
        min_v = min(min_v, min(vals))
        max_v = max(max_v, max(vals))
    return {
        "cls": 149,
        "type": "float_hermite",
        "count": count,
        "min": min_v,
        "max": max_v,
        "times": times,
        "values": vals,
        "tan_out": tan_out,
        "tan_in": tan_in,
    }


def decode_cls6(data: bytes, off: int) -> dict:
    ptr_times, ptr_vals, count = struct.unpack_from("<QQI", data, off + 8)
    times = list(struct.unpack_from(f"<{count}f", data, ptr_times))
    vals = list(struct.unpack_from(f"<{count}i", data, ptr_vals))
    return {
        "cls": 6,
        "type": "int_linear",
        "count": count,
        "times": times,
        "values": vals,
    }


def decode_cls12(data: bytes, off: int) -> dict:
    """FXFloatLinearCyclicSequenceParamReal: identical layout to cls 11, cyclic modulo times[-1]."""
    ptr_times, ptr_vals, count = struct.unpack_from("<QQI", data, off + 8)
    times = list(struct.unpack_from(f"<{count}f", data, ptr_times))
    vals = list(struct.unpack_from(f"<{count}f", data, ptr_vals))
    return {
        "cls": 12,
        "type": "float_linear",
        "cyclic": True,
        "count": count,
        "times": times,
        "values": vals,
    }


def decode_cls21(data: bytes, off: int) -> dict:
    """FXRGBALinearCyclicSequenceParamReal: identical layout to cls 19, cyclic modulo times[-1]."""
    ptr_times, ptr_vals, count = struct.unpack_from("<QQI", data, off + 8)
    times = list(struct.unpack_from(f"<{count}f", data, ptr_times))
    vals = [list(struct.unpack_from("<4f", data, ptr_vals + 16 * i)) for i in range(count)]
    return {
        "cls": 21,
        "type": "rgba_linear",
        "cyclic": True,
        "count": count,
        "times": times,
        "values": vals,
    }


def decode_cls83(data: bytes, off: int) -> dict:
    """FXRGBASequenceParamRandomSingleBase: c1 at +0x10, c2 at +0x20 (48-byte struct)."""
    c1 = list(struct.unpack_from("<4f", data, off + 0x10))
    c2 = list(struct.unpack_from("<4f", data, off + 0x20))
    return {
        "cls": 83,
        "type": "rgba_random",
        "c1": c1,
        "c2": c2,
    }


def decode_bb_prop(fxr: FXR2, data: bytes, ptr: int) -> dict:
    if not ptr:
        return {"cls": 0, "type": "empty"}
    cls_id = struct.unpack_from("<I", data, ptr)[0]
    if cls_id in (3, 6):
        ptr_times, ptr_vals, count = struct.unpack_from("<QQI", data, ptr + 8)
        if count == 0 or not ptr_times or not ptr_vals:
            return {"cls": cls_id, "type": "empty"}
        times = list(struct.unpack_from(f"<{count}f", data, ptr_times))
        vals = list(struct.unpack_from(f"<{count}i", data, ptr_vals))
        return {"cls": cls_id, "type": "int_linear", "count": count, "times": times, "values": vals}
    if cls_id in (9, 10, 12, 13, 14, 15):
        ptr_times, ptr_vals, count = struct.unpack_from("<QQI", data, ptr + 8)
        if count == 0 or not ptr_times or not ptr_vals:
            return {"cls": cls_id, "type": "empty"}
        times = list(struct.unpack_from(f"<{count}f", data, ptr_times))
        vals = list(struct.unpack_from(f"<{count}f", data, ptr_vals))
        return {
            "cls": cls_id,
            "type": "float_linear",
            "cyclic": cls_id in (10, 12, 14),
            "count": count,
            "times": times,
            "values": vals,
        }
    if cls_id in (20, 21, 152):
        ptr_times, ptr_vals, count = struct.unpack_from("<QQI", data, ptr + 8)
        if count == 0 or not ptr_times or not ptr_vals:
            return {"cls": cls_id, "type": "empty"}
        times = list(struct.unpack_from(f"<{count}f", data, ptr_times))
        vals = [list(struct.unpack_from("<4f", data, ptr_vals + 16 * i)) for i in range(count)]
        return {
            "cls": cls_id,
            "type": "rgba_linear",
            "cyclic": cls_id == 21,
            "count": count,
            "times": times,
            "values": vals,
        }
    if cls_id == 41:
        model_id = struct.unpack_from("<I", data, ptr + 8)[0]
        return {"cls": 41, "type": "model_res", "val": model_id}
    if cls_id == 59:
        ref_type, ref_idx = struct.unpack_from("<QQ", data, ptr + 8)
        return {"cls": 59, "type": "pos_dir_ref", "ref_type": ref_type, "ref_idx": ref_idx}
    if cls_id == 68:
        sound_id, sound_type, vol = struct.unpack_from("<QQf", data, ptr + 8)
        return {"cls": 68, "type": "sound_res", "val": sound_id, "sound_type": sound_type, "vol": vol}
    if cls_id == 69:
        anim_id = struct.unpack_from("<I", data, ptr + 8)[0]
        return {"cls": 69, "type": "anim_res", "val": anim_id}
    if cls_id == 83:
        return decode_cls83(data, ptr)
    if cls_id == 149:
        return decode_cls149(data, ptr)
    return decode_node(fxr, ptr)


def get_scalar(d: dict, default: float = 0.0) -> float:
    if not d:
        return default
    if d.get("type") in ("float", "int", "tick", "billboard_res", "model_res", "sound_res", "anim_res"):
        return float(d.get("val", default))
    if d.get("type") in ("tick_random", "float_random"):
        return float(d.get("min", default))
    if d.get("type") == "float_random_single":
        fl = d.get("floats", [default, default])
        return float(fl[0]) if fl else default
    if d.get("type") == "int_random_single":
        ints = d.get("ints", [default, default])
        return float(ints[0]) if ints else default
    if d.get("type") in ("float_linear", "int_linear", "float_hermite"):
        vs = d.get("values") or []
        return float(vs[0]) if vs else default
    if d.get("type") == "float_seq_random":
        return get_scalar(d.get("base", {}), default)
    return default


def get_int(d: dict, default: int = 0) -> int:
    return int(round(get_scalar(d, float(default))))


# ---------------------------------------------------------------------------
# DS3 FXR3 property encoders
# ---------------------------------------------------------------------------
def _fmt_num_field(v: float, prefer_int_zero: bool = True) -> ET.Element:
    if prefer_int_zero and v == 0.0:
        return make_field("FFXFieldInt", 0)
    if v == 1.0:
        return make_field("FFXFieldFloat", 1)
    return make_field("FFXFieldFloat", v)


def encode_hermite80_prop(prop: ET.Element, h: dict):
    """Encode DS3 TypeEnumA=80 (0x50) TypeEnumB=20 (0x14) — exact cubic Hermite spline.

    Proven in DarkSoulsIII.exe FUN_141aa2c20 + FUN_14028ef50 + FUN_141aa6470:
    - Fields: [N, min, max, times[N], vals[N], tanOut[N], tanIn[N]] (len == 3 + 4*N)
    - Formula matches BB cls 149 (FUN_02aebe70 / FUN_0287f750) term-for-term with NO dt scaling.
    (Note: DS3 TypeEnumA=96 is a circular-arc angle ease curve around pi/4, NOT cubic Hermite!)
    """
    n = h["count"]
    assert n >= 2
    prop.set("TypeEnumA", "80")
    prop.set("TypeEnumB", "20")
    prop.find("Section8s").clear()
    fields = prop.find("Fields")
    fields.clear()
    fields.append(make_field("FFXFieldInt", n))
    fields.append(_fmt_num_field(h["min"]))
    fields.append(_fmt_num_field(h["max"]))
    for t in h["times"]:
        fields.append(_fmt_num_field(t))
    for v in h["values"]:
        fields.append(_fmt_num_field(v))
    for to in h["tan_out"]:
        fields.append(_fmt_num_field(to))
    for ti in h["tan_in"]:
        fields.append(_fmt_num_field(ti))
    assert len(fields) == 3 + 4 * n


def encode_linear64_prop(prop: ET.Element, times: list[float], values: list[float], is_int_zero: bool = False):
    """Encode DS3 TypeEnumA=64 TypeEnumB=16: [N, min, max, t..., v...]."""
    n = len(times)
    assert n == len(values) and n >= 2
    prop.set("TypeEnumA", "64")
    prop.set("TypeEnumB", "16")
    prop.find("Section8s").clear()
    fields = prop.find("Fields")
    fields.clear()
    vmin = float(min(values))
    vmax = float(max(values))
    fields.append(make_field("FFXFieldInt", n))
    fields.append(make_field("FFXFieldInt", 0) if (is_int_zero and vmin == 0.0) else make_field("FFXFieldFloat", vmin))
    fields.append(make_field("FFXFieldFloat", vmax))
    for t in times:
        fields.append(_fmt_num_field(float(t)))
    for v in values:
        fields.append(make_field("FFXFieldInt", 0) if (is_int_zero and float(v) == 0.0) else make_field("FFXFieldFloat", float(v)))
    assert len(fields) == 3 + 2 * n


def encode_rgba67_prop(prop: ET.Element, times: list[float], colors: list[list[float]]):
    n = len(times)
    assert n == len(colors) and n >= 1
    if n == 1:
        r, g, b, a = colors[0]
        set_rgba_const_prop(prop, r, g, b, a)
        return
    prop.set("TypeEnumA", "67")
    prop.set("TypeEnumB", "19")
    prop.find("Section8s").clear()
    fields = prop.find("Fields")
    fields.clear()
    mins = [min(c[i] for c in colors) for i in range(4)]
    maxs = [max(c[i] for c in colors) for i in range(4)]
    fields.append(make_field("FFXFieldInt", n))
    for v in mins:
        fields.append(_fmt_num_field(float(v)))
    for v in maxs:
        fields.append(_fmt_num_field(float(v)))
    for t in times:
        fields.append(_fmt_num_field(float(t)))
    for c in colors:
        for v in c:
            fields.append(_fmt_num_field(float(v)))
    assert len(fields) == 9 + 5 * n


def encode_float_random_prop(prop: ET.Element, lo: float, hi: float, seed: int = 1234567):
    """Encode uniform random range [lo, hi] using vanilla DS3 Section8 Unk00=53328."""
    if abs(hi - lo) < 1e-6:
        if abs(lo) < 1e-6:
            set_empty_prop(prop, 0, 0)
        else:
            set_scalar_float_prop(prop, lo)
        return
    mid = 0.5 * (lo + hi)
    amp = 0.5 * abs(hi - lo)
    set_scalar_float_prop(prop, mid)
    s8s = prop.find("Section8s")
    s8s.clear()
    s8 = ET.SubElement(s8s, "Section8", Unk00="53328")
    ET.SubElement(s8, "Unk04").text = "0"
    ET.SubElement(s8, "Section9s")
    sf = ET.SubElement(s8, "Fields")
    sf.append(make_field("FFXFieldInt", seed))
    sf.append(make_field("FFXFieldFloat", amp))


def encode_bb_scalar_or_curve(prop: ET.Element, d: dict, is_int_zero: bool = False):
    t = d.get("type")
    if t == "float_hermite":
        vals = d.get("values") or []
        times = d.get("times") or []
        if len(vals) == 0:
            set_empty_prop(prop, 0, 0)
        elif len(vals) == 1 or times[-1] <= times[0]:
            set_scalar_float_prop(prop, float(vals[0]))
        else:
            encode_hermite80_prop(prop, d)
    elif t in ("float_linear", "int_linear"):
        times = d.get("times") or []
        vals = d.get("values") or []
        if len(vals) == 0:
            set_empty_prop(prop, 0, 0)
        elif len(vals) == 1:
            set_scalar_float_prop(prop, float(vals[0]))
        else:
            # Ensure strictly increasing times for DS3 linear curve
            if times[-1] <= times[0]:
                set_scalar_float_prop(prop, float(vals[0]))
            else:
                encode_linear64_prop(prop, times, vals, is_int_zero=is_int_zero)
    elif t in ("float", "int", "tick"):
        set_scalar_float_prop(prop, float(d.get("val", 0.0)))
    elif t == "float_random_single":
        fl = d.get("floats", [0.0, 0.0])
        encode_float_random_prop(prop, float(fl[0]), float(fl[1]))
    elif t == "int_random_single":
        ints = d.get("ints", [0, 0])
        encode_float_random_prop(prop, float(ints[0]), float(ints[1]))
    elif t == "float_seq_random":
        base = d.get("base", {})
        amp = float(d.get("amp", 0.0))
        encode_bb_scalar_or_curve(prop, base, is_int_zero=is_int_zero)
        if amp > 0.0:
            s8s = prop.find("Section8s")
            # DS3 0xf050 (61520) @ 0x141aaef00 -> 0x141aae6b0 computes base * (1 + amp * [-1,1)),
            # matching BB cls 82 (0x2af9862 / ev25 0x287e7f0). Keep 53328 (0xd050 additive) ONLY in
            # encode_float_random_prop for [lo, hi] ranges.
            s8 = ET.SubElement(s8s, "Section8", Unk00="61520")
            ET.SubElement(s8, "Unk04").text = "0"
            ET.SubElement(s8, "Section9s")
            sf = ET.SubElement(s8, "Fields")
            sf.append(make_field("FFXFieldInt", 1234567))
            sf.append(make_field("FFXFieldFloat", amp))
    else:
        set_empty_prop(prop, 0, 0)


def _scale_bb_prop(d: dict | None, scale: float) -> dict:
    if not d or abs(scale - 1.0) <= 1e-6:
        return d or {"cls": 0, "type": "empty"}
    t = d.get("type")
    out = dict(d)
    if t in ("float", "int", "tick"):
        out["val"] = float(d.get("val", 0.0)) * scale
    elif t in ("float_linear", "int_linear"):
        out["values"] = [float(v) * scale for v in (d.get("values") or [])]
    elif t == "float_hermite":
        out["values"] = [float(v) * scale for v in (d.get("values") or [])]
        out["tan_out"] = [float(v) * scale for v in (d.get("tan_out") or [])]
        out["tan_in"] = [float(v) * scale for v in (d.get("tan_in") or [])]
        out["min"] = float(d.get("min", 0.0)) * scale
        out["max"] = float(d.get("max", 0.0)) * scale
    elif t == "float_random_single":
        fl = d.get("floats", [0.0, 0.0])
        out["floats"] = [float(x) * scale for x in fl]
    elif t == "float_seq_random":
        out["base"] = _scale_bb_prop(d.get("base"), scale)
    return out


def encode_scaled_scalar_or_curve(prop: ET.Element, d: dict | None, scale: float = 1.0, is_int_zero: bool = False):
    encode_bb_scalar_or_curve(prop, _scale_bb_prop(d, scale), is_int_zero=is_int_zero)


def encode_bb_rgba(prop: ET.Element, d: dict):
    if d.get("type") == "rgba_linear":
        encode_rgba67_prop(prop, d["times"], d["values"])
    elif d.get("type") == "rgba":
        r, g, b, a = d["val"]
        set_rgba_const_prop(prop, r, g, b, a)
    else:
        set_empty_prop(prop, 19, 7)


def _attach_rgba_random_s8(prop: ET.Element, rand_rgba: dict | None):
    """Attach BB cls 83 (FXRGBASequenceParamRandomSingleBase) as DS3 Section8 Unk00=61523 (0xf053).

    Proven in bb_cls_math.c (c83_cb10 @ 0x2880170) and DarkSoulsIII.exe:
    0x141aaed80 (0xf053) -> 0x141aabc10 (per-channel vec4 rng in [-1,1)) + 0x141aae6b0 (mulps + addps).
    8 fields: 4 FFXFieldInt seeds + 4 channel amplitudes (DS3 TypeEnumA=80 / TypeEnumB=20).
    """
    if not rand_rgba or rand_rgba.get("type") != "rgba_random":
        return
    c1 = rand_rgba.get("c1") or [1.0, 1.0, 1.0, 1.0]
    c2 = rand_rgba.get("c2") or [1.0, 1.0, 1.0, 1.0]
    mid = [0.5 * (float(c1[i]) + float(c2[i])) for i in range(4)]
    half = [0.5 * abs(float(c2[i]) - float(c1[i])) for i in range(4)]
    if all(abs(mid[i] - 1.0) <= 1e-4 for i in range(4)) and all(half[i] <= 1e-5 for i in range(4)):
        return

    ta = prop.get("TypeEnumA", "19")
    if ta in ("19", "0"):
        set_rgba_const_prop(prop, mid[0], mid[1], mid[2], mid[3])
    elif ta == "35":
        fields = prop.findall("Fields/FFXField")
        if len(fields) == 4:
            vals = [float(fields[i].get("Value", "1.0")) * mid[i] for i in range(4)]
            set_rgba_const_prop(prop, vals[0], vals[1], vals[2], vals[3])
    elif ta == "67":
        fields_el = prop.find("Fields")
        fields = fields_el.findall("FFXField") if fields_el is not None else []
        if fields:
            n = int(round(float(fields[0].get("Value", "0"))))
            if len(fields) == 9 + 5 * n and n > 0:
                base = 9 + n
                scaled_cols = []
                for i in range(n):
                    scaled_cols.append([
                        float(fields[base + 4 * i + ch].get("Value", "0")) * mid[ch]
                        for ch in range(4)
                    ])
                mins = [min(col[ch] for col in scaled_cols) for ch in range(4)]
                maxs = [max(col[ch] for col in scaled_cols) for ch in range(4)]
                for ch in range(4):
                    new_min = _fmt_num_field(mins[ch])
                    new_max = _fmt_num_field(maxs[ch])
                    fields[1 + ch].set(f"{{{XSI_NS}}}type", new_min.get(f"{{{XSI_NS}}}type"))
                    fields[1 + ch].set("Value", new_min.get("Value"))
                    fields[5 + ch].set(f"{{{XSI_NS}}}type", new_max.get(f"{{{XSI_NS}}}type"))
                    fields[5 + ch].set("Value", new_max.get("Value"))
                for i in range(n):
                    for ch in range(4):
                        nf = _fmt_num_field(scaled_cols[i][ch])
                        fields[base + 4 * i + ch].set(f"{{{XSI_NS}}}type", nf.get(f"{{{XSI_NS}}}type"))
                        fields[base + 4 * i + ch].set("Value", nf.get("Value"))

    if any(h > 1e-5 for h in half):
        use_add = any(mid[i] <= 1e-6 and half[i] > 1e-5 for i in range(4))
        if use_add:
            unk00 = "53331"
            amps = half
        else:
            unk00 = "61523"
            amps = [(half[i] / mid[i]) if mid[i] > 1e-6 else 0.0 for i in range(4)]
        s8s = prop.find("Section8s")
        if s8s is None:
            s8s = ET.SubElement(prop, "Section8s")
        s8 = ET.SubElement(s8s, "Section8", Unk00=unk00)
        ET.SubElement(s8, "Unk04").text = "0"
        ET.SubElement(s8, "Section9s")
        sf = ET.SubElement(s8, "Fields")
        for seed in (-778100011, -589744371, -1868258933, -234340078):
            sf.append(make_field("FFXFieldInt", seed))
        for a in amps:
            if abs(a) <= 1e-6:
                sf.append(make_field("FFXFieldInt", 0))
            else:
                sf.append(make_field("FFXFieldFloat", a))


def encode_bb_rgba_for_ds3_ps(prop_c1: ET.Element, prop_c3: ET.Element, d: dict, col_bm: int, rand_rgba: dict | None = None):
    """Exact analytical inverse of DS3 GXFfxtexture*/GXFfxmultiTexture2Sampler* vertex color math.

    BB GXFfxtexture.ppo / GXFfxmultiTexture2Sampler.ppo compute linear:
        OUT_BB.rgb = tex_eff^2 * v0.rgb * g_vColorScale.rgb
    DS3 GXFfxtexture*.ppo / GXFfxtessellateTexture*.ppo / GXFfxmultiTexture2Sampler*.ppo
    (when g_ps_ColorBlendType == 0) compute:
        L = length(v0.rgb), u = v0.rgb / L
        OUT_DS3.rgb = (u * tex_eff)^2 * g_vColorScale.rgb * L = tex_eff^2 * (v0.rgb^2 / L) * g_vColorScale.rgb

    Factoring desired linear BB color C = (r, g, b) into clamped color1 in [0, 1] and
    unrestricted color3 (ParticleAge float4, passed unclamped by VS/DS):
        color1 = (sqrt(r), sqrt(g), sqrt(b), a)
        color3 = (sqrt(r + g + b), sqrt(r + g + b), sqrt(r + g + b), 1.0)
    makes v0 = color1 * color3 satisfy v0^2 / length(v0) == C exactly.
    """
    if col_bm != 0:
        encode_bb_rgba(prop_c1, d)
        set_empty_prop(prop_c3, 19, 7)
        _attach_rgba_random_s8(prop_c3, rand_rgba)
        return

    if d and d.get("type") == "rgba_linear":
        times = d["times"]
        colors = d["values"]
    elif d and d.get("type") == "rgba":
        times = [0.0]
        colors = [d["val"]]
    else:
        s_white = math.sqrt(3.0)
        set_empty_prop(prop_c1, 19, 7)
        set_rgba_const_prop(prop_c3, s_white, s_white, s_white, 1.0)
        _attach_rgba_random_s8(prop_c3, rand_rgba)
        return

    c1_list = []
    c3_list = []
    s_list = []
    for r, g, b, a in colors:
        r0 = max(float(r), 0.0)
        g0 = max(float(g), 0.0)
        b0 = max(float(b), 0.0)
        s = math.sqrt(r0 + g0 + b0)
        c1_list.append([math.sqrt(r0), math.sqrt(g0), math.sqrt(b0), float(a)])
        c3_list.append([s, s, s, 1.0])
        s_list.append(s)

    encode_rgba67_prop(prop_c1, times, c1_list)
    if max(s_list) <= 1e-6:
        set_empty_prop(prop_c3, 19, 7)
    elif max(s_list) - min(s_list) <= 1e-4:
        s_avg = sum(s_list) / len(s_list)
        set_rgba_const_prop(prop_c3, s_avg, s_avg, s_avg, 1.0)
    else:
        encode_rgba67_prop(prop_c3, times, c3_list)
    _attach_rgba_random_s8(prop_c3, rand_rgba)


# ---------------------------------------------------------------------------
# BB FXR2 layer extractor (hierarchical graph walk with LOD0 filtering)
# ---------------------------------------------------------------------------
def extract_bb_layers(fxr_path: Path | None = None, *, data: bytes | None = None) -> list[dict]:
    if data is None:
        assert fxr_path is not None
        data = fxr_path.read_bytes()
    fxr = FXR2(fxr_path or "<memory>", data=data)
    rep = fxr.report()
    fns = rep["functions"]
    by_off = {fn["offset"]: fn for fn in fns}

    def get_raw_po(off: int) -> list[int]:
        ptr = fxr.u64(off + 16)
        cont = fxr.container(ptr) if ptr else None
        return cont["parameter_offsets"] if cont else []

    def get_args(off: int) -> list[dict]:
        return [decode_bb_prop(fxr, data, po) for po in get_raw_po(off)]

    def make_act(off: int) -> dict:
        fn = by_off[off]
        return {"aid": fn.get("id", -1), "args": get_args(off), "offset": off}

    # Precompute LOD1..N skip ranges for any E37:2117 so pre-LOD root nodes (e.g. A75) are kept
    # and only non-LOD0 branches [po[1], end_of_2117) are skipped.
    lod_skip_ranges: list[tuple[int, int]] = []
    for fn in fns:
        if fn["class"] == 37 and fn.get("id", -1) == 2117:
            po = get_raw_po(fn["offset"])
            if len(po) >= 2 and po[1] > po[0]:
                # Find the furthest offset belonging to this 2117's LOD1..N branches
                lod_skip_ranges.append((po[1], len(data)))
            break

    def in_lod_skip(off: int) -> bool:
        return any(lo <= off < hi for lo, hi in lod_skip_ranges)

    layers: list[dict] = []
    visited_nodes: set[int] = set()

    def walk_node(off: int, ctx: dict):
        if off in visited_nodes or off not in by_off:
            return
        fn = by_off[off]
        cls = fn["class"]
        fid = fn.get("id", -1)
        if cls not in (37, 38) or fid == 0:
            return
        if in_lod_skip(off):
            return
        visited_nodes.add(off)
        po = get_raw_po(off)

        # Transparent wrapper E37:-1 -> [0]=?, [1]=E37 node, [2]=optional sibling group (A14/A79/A87)
        if cls == 37 and fid == -1:
            local_ctx = dict(ctx)
            for idx in (1, 2, 0):
                if idx < len(po) and po[idx] in by_off:
                    res = walk_node(po[idx], local_ctx)
                    if isinstance(res, dict):
                        local_ctx = res
            return None

        # Distance LOD selector E37:2117 -> take LOD0 only (po[0])
        if cls == 37 and fid == 2117:
            if po and po[0] in by_off:
                walk_node(po[0], ctx)
            return None

        # Group nodes A14 (8 slots), A79 (1 slot), and A87 (16 slots)
        if cls == 38 and fid in (14, 79, 87):
            for co in po:
                if co in by_off:
                    walk_node(co, ctx)
            return None

        # Sub-FXR reference: E37(id >= 10000, nargs == 0)
        if cls == 37 and fid >= 10000 and len(po) == 0:
            layers.append({
                "node_kind": "subfxr",
                "ctrl": {"e37_id": fid, "interval": 1.0, "max_concurrent": 1, "spawn_count": 1, "delay": 0.0, "duration": -0.016667},
                "appearance": {"aid": 132, "target_fxr_id": fid, "args": [], "offset": off},
                "emitter": None,
                "movement": None,
                "transform": ctx.get("transform"),
                "rand_transform": ctx.get("rand_transform"),
                "spawner_rot": ctx.get("spawner_rot"),
                "node_rot": ctx.get("node_rot"),
            })
            return

        # Periodic / Equal-Distance cluster emitters E37:2023 / E37:2032 / E37:2034
        if cls == 37 and fid in (2023, 2032, 2034):
            args = get_args(off)
            is_eq_dist = (fid == 2034)
            if fid == 2023:
                interval = get_scalar(args[8], 1.0) if len(args) > 8 else 1.0
                max_c = get_int(args[10], -1) if len(args) > 10 else -1
                delay = 0.0
                spawn_count = -1
                duration = -0.016667
            elif fid == 2032:
                interval = get_scalar(args[9], 0.5) if len(args) > 9 else 0.5
                max_c = get_int(args[14], -1) if len(args) > 14 else -1
                delay = 0.0
                spawn_count = -1
                duration = -0.016667
            else:  # 2034 (Equal-Distance)
                interval = 0.016667
                max_c = get_int(args[14], -1) if len(args) > 14 else -1
                delay = get_scalar(args[8], 0.0) if len(args) > 8 else 0.0
                spawn_count = get_int(args[10], -1) if len(args) > 10 else -1
                duration = get_scalar(args[11], -0.016667) if len(args) > 11 else -0.016667
            ctrl = {
                "e37_id": fid,
                "interval": max(interval, 0.016667),
                "max_concurrent": max_c,
                "spawn_count": spawn_count,
                "delay": delay,
                "duration": duration,
                "equal_distance": is_eq_dist,
            }
            apps = []
            em = None
            mov = None
            tr = ctx.get("transform")
            rand_tr = ctx.get("rand_transform")
            node_rot = ctx.get("node_rot")
            spawner_rot = ctx.get("spawner_rot")
            sub_groups = []
            for co in po:
                if co not in by_off:
                    continue
                cfn = by_off[co]
                if cfn["class"] != 38:
                    continue
                caid = cfn.get("id", -1)
                if caid in (71, 70, 108, 24, 66, 27):
                    apps.append(make_act(co))
                elif caid in (28, 30, 31, 32, 117):
                    em = make_act(co)
                elif caid in (105, 64, 55, 60, 84):
                    mov = make_act(co)
                elif caid == 35:
                    tr = compose_a35(tr, make_act(co))
                elif caid == 36:
                    rand_tr = make_act(co)
                elif caid == 113:
                    node_rot = make_act(co)
                elif caid == 34:
                    spawner_rot = make_act(co)
                elif is_eq_dist and caid in (14, 79, 87):
                    sub_groups.append(co)
            for app in apps:
                layers.append({
                    "node_kind": "cluster",
                    "ctrl": ctrl,
                    "appearance": app,
                    "emitter": em,
                    "movement": mov,
                    "transform": tr,
                    "rand_transform": rand_tr,
                    "spawner_rot": spawner_rot,
                    "node_rot": node_rot,
                })
            for sg_off in sub_groups:
                walk_node(sg_off, ctx)
            return

        # Burst / Periodic Sub-Effect Spawner E37:2031
        if cls == 37 and fid == 2031:
            args = get_args(off)
            sp_em = None
            sp_rot = ctx.get("spawner_rot")
            sp_tr = ctx.get("transform")
            for idx in range(min(6, len(po))):
                co = po[idx]
                if co in by_off and by_off[co]["class"] == 38:
                    caid = by_off[co].get("id", -1)
                    if caid in (4, 8, 10, 18):
                        sp_em = make_act(co)
                    elif caid == 34:
                        sp_rot = make_act(co)
                    elif caid == 35:
                        sp_tr = compose_a35(sp_tr, make_act(co))
            cnt_d = args[6] if len(args) > 6 else {}
            if cnt_d.get("type") == "int_random_single":
                ints = cnt_d.get("ints", [-1, -1])
                sp_count = int(ints[0])
            else:
                sp_count = get_int(cnt_d, -1)
            sp_delay = get_scalar(args[7], 0.0) if len(args) > 7 else 0.0
            intv_d = args[8] if len(args) > 8 else {}
            if intv_d.get("type") == "tick_random":
                sp_interval = 0.5 * (float(intv_d.get("min", 0.0)) + float(intv_d.get("max", 0.0)))
            else:
                sp_interval = get_scalar(intv_d, 0.0)
            dur_d = args[9] if len(args) > 9 else {}
            sp_duration = get_scalar(dur_d, -0.016667)
            new_ctx = dict(ctx)
            new_ctx.update({
                "spawner": {
                    "e37_id": 2031,
                    "emitter": sp_em,
                    "count": sp_count,
                    "delay": sp_delay,
                    "interval": sp_interval,
                    "duration": sp_duration,
                },
                "spawner_rot": sp_rot,
                "transform": sp_tr,
            })
            return new_ctx

        # Single-instance / Container node E37:2101 or E37:2102
        if cls == 37 and fid in (2101, 2102):
            args = get_args(off)
            life = get_scalar(args[0], -0.016667) if len(args) > 0 else -0.016667
            delay = get_scalar(args[3], 0.0) if len(args) > 3 else 0.0
            tr = ctx.get("transform")
            rand_tr = ctx.get("rand_transform")
            mov = ctx.get("movement")
            node_rot = ctx.get("node_rot")
            spawner_rot = ctx.get("spawner_rot")

            if len(po) > 5 and po[5] in by_off and by_off[po[5]]["class"] == 38:
                a5id = by_off[po[5]].get("id", -1)
                if a5id == 35:
                    tr = compose_a35(tr, make_act(po[5]))
                elif a5id == 36:
                    rand_tr = make_act(po[5])
            if len(po) > 6 and po[6] in by_off and by_off[po[6]]["class"] == 38:
                a6id = by_off[po[6]].get("id", -1)
                if a6id in (83, 106, 64, 55, 60, 84, 105):
                    mov = make_act(po[6])
                elif a6id == 113:
                    node_rot = make_act(po[6])
                elif a6id == 34:
                    spawner_rot = make_act(po[6])

            sp = ctx.get("spawner")
            ctrl = {
                "e37_id": 2031 if sp else fid,
                "life": life,
                "delay": sp["delay"] if sp else delay,
                "interval": max(sp["interval"], 0.016667) if (sp and sp["interval"] > 0.0) else 0.016667,
                "spawn_count": sp["count"] if sp else 1,
                "duration": sp["duration"] if sp else -0.016667,
                "max_concurrent": sp["count"] if (sp and sp["count"] > 0) else (-1 if sp else 1),
            }

            # Optional sound at slot [2] (A75)
            if len(po) > 2 and po[2] in by_off and by_off[po[2]]["class"] == 38 and by_off[po[2]].get("id") == 75:
                layers.append({
                    "node_kind": "sound",
                    "ctrl": ctrl,
                    "appearance": make_act(po[2]),
                    "emitter": None,
                    "movement": None,
                    "transform": tr,
                    "rand_transform": rand_tr,
                    "spawner_rot": spawner_rot,
                    "node_rot": node_rot,
                })

            # Appearance at slot [4]
            has_app = False
            if len(po) > 4 and po[4] in by_off and by_off[po[4]]["class"] == 38:
                app_id = by_off[po[4]].get("id", -1)
                if app_id in (59, 20, 61, 43, 107, 40, 24, 10000, 10003):
                    has_app = True
                    layers.append({
                        "node_kind": "spawner_child" if sp else "single",
                        "ctrl": ctrl,
                        "appearance": make_act(po[4]),
                        "emitter": sp["emitter"] if sp else None,
                        "movement": mov,
                        "transform": tr,
                        "rand_transform": rand_tr,
                        "spawner_rot": spawner_rot,
                        "node_rot": node_rot,
                    })

            # Propagate container context to any child group at slot [8] (or sibling in E37:-1)
            child_ctx = dict(ctx)
            child_ctx.update({
                "transform": tr,
                "rand_transform": rand_tr,
                "movement": mov,
                "node_rot": node_rot,
                "spawner_rot": spawner_rot,
            })
            if len(po) > 8 and po[8] in by_off:
                walk_node(po[8], child_ctx)
            if not has_app:
                return child_ctx
            return

    # Walk from states[0].actions first, then any remaining top-level E37 nodes in file order
    # (filtering out LOD1..N branches of any E37:2117).
    base_ctx = {"transform": None, "rand_transform": None, "movement": None, "spawner": None, "spawner_rot": None, "node_rot": None}
    for st in rep.get("states", []):
        for act in st.get("actions", []):
            cont = act.get("arguments")
            if not cont:
                continue
            for co in cont.get("parameter_offsets", []):
                if co in by_off and by_off[co]["class"] in (37, 38):
                    walk_node(co, base_ctx)

    for fn in fns:
        off = fn["offset"]
        if off in visited_nodes or in_lod_skip(off):
            continue
        if fn["class"] == 37:
            fid = fn.get("id", -1)
            if fid in (2117, -1, 2023, 2032, 2034, 2031, 2101, 2102) or fid >= 10000:
                walk_node(off, base_ctx)
    return layers


# ---------------------------------------------------------------------------
# DS3 FXR3 XML builder from authentic BB layer dicts
# ---------------------------------------------------------------------------
def _rot_yxz(rx: float, ry: float, rz: float) -> list[list[float]]:
    """Return 3x3 rotation matrix R = Ry(ry) @ Rx(rx) @ Rz(rz) matching DS3 FUN_140385b50."""
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    return [
        [cy * cz + sy * sx * sz, -cy * sz + sy * sx * cz, sy * cx],
        [cx * sz, cx * cz, -sx],
        [-sy * cz + cy * sx * sz, sy * sz + cy * sx * cz, cy * cx],
    ]


def _mat_mul3(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    return [
        [sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
        for i in range(3)
    ]


def compose_a35(parent: dict | None, child: dict | None) -> dict | None:
    """Compose parent and child A35 transforms using DS3's exact YXZ Euler convention."""
    def _vals(act: dict | None) -> list[float]:
        v = [0.0] * 6
        if act is not None:
            for i in range(min(6, len(act["args"]))):
                v[i] = get_scalar(act["args"][i], 0.0)
        return v

    pv = _vals(parent)
    cv = _vals(child)
    if parent is None or all(abs(x) < 1e-6 for x in pv):
        return child
    if child is None or all(abs(x) < 1e-6 for x in cv):
        return parent

    d2r = math.pi / 180.0
    r2d = 180.0 / math.pi
    tp = (-pv[0], pv[1], pv[2])
    tc = (-cv[0], cv[1], cv[2])
    Rp = _rot_yxz(-pv[3] * d2r, pv[4] * d2r, pv[5] * d2r)
    Rc = _rot_yxz(-cv[3] * d2r, cv[4] * d2r, cv[5] * d2r)

    t_out = [tp[i] + sum(Rp[i][j] * tc[j] for j in range(3)) for i in range(3)]
    R_out = _mat_mul3(Rp, Rc)

    sx = max(-1.0, min(1.0, -R_out[1][2]))
    x = math.asin(sx)
    if abs(math.cos(x)) > 1e-6:
        y = math.atan2(R_out[0][2], R_out[2][2])
        z = math.atan2(R_out[1][0], R_out[1][1])
    else:
        y = math.atan2(-R_out[2][0], R_out[0][0])
        z = 0.0

    out_vals = [0.0 if abs(v) < 1e-6 else v for v in (-t_out[0], t_out[1], t_out[2], -x * r2d, y * r2d, z * r2d)]
    return {
        "aid": 35,
        "args": [{"cls": 7, "type": "float", "val": v} for v in out_vals],
        "offset": (child or parent).get("offset", 0),
    }


def is_rot_only_a36(rand_tr: dict | None) -> bool:
    """True when A36 has zero position/jitter offsets and non-zero rotation angles."""
    if rand_tr is None:
        return False
    args = rand_tr.get("args", [])
    pos_zero = all(abs(get_scalar(args[i], 0.0) if i < len(args) else 0.0) < 1e-5 for i in (0, 1, 2, 6, 7, 8))
    has_rot = any(abs(get_scalar(args[i], 0.0) if i < len(args) else 0.0) > 1e-4 for i in (3, 4, 5))
    return pos_zero and has_rot


def set_a35_fields(act: ET.Element, bb_transform: dict | None):
    vals = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    if bb_transform is not None:
        args = bb_transform["args"]
        for i in range(min(6, len(args))):
            vals[i] = get_scalar(args[i], 0.0)
    # Proven identical in BB (0x02a7f730) & DS3 (0x141ab3e00): both engines negate px and rx
    # and apply the same deg->rad quaternion formula; copy all 6 raw floats unchanged.
    f1_el = act.find("Fields1")
    f1_el.clear()
    for v in vals:
        f1_el.append(make_field("FFXFieldInt", 0) if abs(v) < 1e-6 else make_field("FFXFieldFloat", v))


def set_a36_fields(act: ET.Element, bb_rand_tr: dict):
    args = bb_rand_tr["args"]
    f1_el = act.find("Fields1")
    f1_el.clear()
    for i in range(12):
        v = get_scalar(args[i], 0.0) if i < len(args) else 0.0
        f1_el.append(make_field("FFXFieldInt", 0) if v == 0.0 else make_field("FFXFieldFloat", v))


def build_a34_action(bb_rot: dict, tmpl_a34: ET.Element) -> ET.Element:
    """BB A34 (Spawner Rotation, 7 args) -> DS3 A34 (F1(1), P1(6)). Rad/s -> Deg/s."""
    a = copy.deepcopy(tmpl_a34)
    args = bb_rot["args"]
    f1 = a.findall("Fields1/FFXField")
    if f1:
        f1[0].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
        f1[0].set("Value", str(get_int(args[6], 0) if len(args) > 6 else 0))
    p1 = a.findall("Properties1/FFXProperty")
    r2d = 180.0 / math.pi
    for pi, ai, sc, dflt in ((0, 0, r2d, 0.0), (1, 1, 1.0, 1.0), (2, 2, r2d, 0.0), (3, 3, 1.0, 1.0), (4, 4, r2d, 0.0), (5, 5, 1.0, 1.0)):
        if pi < len(p1):
            src = args[ai] if ai < len(args) else {"type": "empty"}
            if _is_nondefault_prop(src, dflt):
                encode_scaled_scalar_or_curve(p1[pi], src, sc)
            else:
                set_empty_prop(p1[pi], 0 if dflt == 0.0 else 16, 0 if dflt == 0.0 else 4)
    return a


def build_a113_action(bb_rot: dict, tmpl_a113: ET.Element) -> ET.Element:
    """BB A113 (Angular Rotation, 14 args) -> DS3 A113 (F1(4), P1(10)). Rad/s -> Deg/s."""
    a = copy.deepcopy(tmpl_a113)
    args = bb_rot["args"]
    f1 = a.findall("Fields1/FFXField")
    for fi, ai in ((0, 4), (1, 5), (2, 12), (3, 13)):
        if fi < len(f1):
            f1[fi].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
            f1[fi].set("Value", str(get_int(args[ai], 0) if ai < len(args) else 0))
    p1 = a.findall("Properties1/FFXProperty")
    r2d = 180.0 / math.pi
    mapping = (
        (0, 0, 1.0, 0.0), (1, 1, 1.0, 0.0), (2, 2, 1.0, 1.0), (3, 3, 1.0, 0.0),
        (4, 6, r2d, 0.0), (5, 7, 1.0, 1.0),
        (6, 8, r2d, 0.0), (7, 9, 1.0, 1.0),
        (8, 10, r2d, 0.0), (9, 11, 1.0, 1.0),
    )
    for pi, ai, sc, dflt in mapping:
        if pi < len(p1):
            src = args[ai] if ai < len(args) else {"type": "empty"}
            if _is_nondefault_prop(src, dflt):
                encode_scaled_scalar_or_curve(p1[pi], src, sc)
            else:
                set_empty_prop(p1[pi], 0 if dflt == 0.0 else 16, 0 if dflt == 0.0 else 4)
    return a


def build_movement_action(
    bb_mov: dict | None,
    tmpl_a105: ET.Element,
    tmpl_a64: ET.Element,
    tmpl_a55: ET.Element,
    tmpl_a60: ET.Element | None = None,
    tmpl_a84: ET.Element | None = None,
    tmpl_a83: ET.Element | None = None,
    tmpl_a106: ET.Element | None = None,
) -> ET.Element:
    if bb_mov is None:
        return copy.deepcopy(tmpl_a55)
    maid = bb_mov["aid"]
    if maid == 55 or (maid == 60 and tmpl_a60 is not None):
        # BB A55 & A60 (Mov_Speed_compile 0x2865f20): 5 args [0..2]=props, [3]=int, [4]=float
        a = copy.deepcopy(tmpl_a55 if maid == 55 else tmpl_a60)
        args = bb_mov["args"]
        f1 = a.findall("Fields1/FFXField")
        if len(f1) > 0:
            f1[0].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
            f1[0].set("Value", str(get_int(args[3], 0) if len(args) > 3 else 0))
        if len(f1) > 1:
            _set_num_field_elem(f1[1], get_scalar(args[4], 0.0) if len(args) > 4 else 0.0, int_if_exact=(0.0,))
        p1 = a.findall("Properties1/FFXProperty")
        for pi, dflt in ((0, 0.0), (1, 0.0), (2, 1.0)):
            if len(p1) > pi:
                src = args[pi] if len(args) > pi else {"type": "empty"}
                if _is_nondefault_prop(src, dflt):
                    encode_bb_scalar_or_curve(p1[pi], src)
                else:
                    set_empty_prop(p1[pi], 0 if dflt == 0.0 else 16, 0 if dflt == 0.0 else 4)
        return a
    if maid == 105 or (maid == 106 and tmpl_a106 is not None):
        # BB A105 (7 args) & A106 (9 args):
        a = copy.deepcopy(tmpl_a105 if maid == 105 else tmpl_a106)
        args = bb_mov["args"]
        f1 = a.findall("Fields1/FFXField")
        if maid == 105:
            _set_num_field_elem(f1[0], get_scalar(args[3], 0.0) if len(args) > 3 else 0.0, int_if_exact=(0.0,))
            f1[1].set("Value", str(get_int(args[5], 0) if len(args) > 5 else 0))
            f1[2].set("Value", "0")
            p1 = a.findall("Properties1/FFXProperty")
            for pi, ai in ((0, 0), (1, 1), (2, 2), (3, 4), (4, 6)):
                src = args[ai] if len(args) > ai else {"type": "empty"}
                if pi in (0, 1, 3) and not _is_nondefault_prop(src, 0.0):
                    set_empty_prop(p1[pi], 0, 0)
                else:
                    encode_bb_scalar_or_curve(p1[pi], src)
        else:
            f1[0].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
            f1[0].set("Value", str(get_int(args[4], 0) if len(args) > 4 else 0))
            _set_num_field_elem(f1[1], get_scalar(args[5], 0.0) if len(args) > 5 else 0.0, int_if_exact=(0.0,))
            f1[2].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
            f1[2].set("Value", str(get_int(args[7], 0) if len(args) > 7 else 0))
            f1[3].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
            f1[3].set("Value", "0")
            p1 = a.findall("Properties1/FFXProperty")
            for pi, ai, dflt in ((0, 0, 0.0), (1, 1, 0.0), (2, 2, 1.0), (3, 3, 0.0), (4, 6, 0.0), (5, 8, 0.0)):
                if pi < len(p1):
                    src = args[ai] if ai < len(args) else {"type": "empty"}
                    if _is_nondefault_prop(src, dflt):
                        encode_bb_scalar_or_curve(p1[pi], src)
                    else:
                        set_empty_prop(p1[pi], 0 if dflt == 0.0 else 16, 0 if dflt == 0.0 else 4)
        return a
    if maid == 64 or (maid == 84 and tmpl_a84 is not None):
        # BB A64 & A84 (Mov_Yurayura_compile 0x2868530): 6 args
        a = copy.deepcopy(tmpl_a64 if maid == 64 else tmpl_a84)
        args = bb_mov["args"]
        f1 = a.findall("Fields1/FFXField")
        if len(f1) > 0:
            _set_num_field_elem(f1[0], get_scalar(args[3], 0.0) if len(args) > 3 else 0.0, int_if_exact=(0.0,))
        if len(f1) > 1:
            f1[1].set("Value", str(get_int(args[5], 0) if len(args) > 5 else 0))
        p1 = a.findall("Properties1/FFXProperty")
        for pi, ai in ((0, 0), (1, 1), (2, 2), (3, 4)):
            if len(p1) > pi:
                encode_bb_scalar_or_curve(p1[pi], args[ai] if len(args) > ai else {"type": "empty"})
        return a
    if maid == 83 and tmpl_a83 is not None:
        # BB A83 (8 args) -> DS3 A83 (F1(3), P1(5))
        a = copy.deepcopy(tmpl_a83)
        args = bb_mov["args"]
        f1 = a.findall("Fields1/FFXField")
        if len(f1) > 0:
            f1[0].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
            f1[0].set("Value", str(get_int(args[4], 0) if len(args) > 4 else 0))
        if len(f1) > 1:
            _set_num_field_elem(f1[1], get_scalar(args[5], 0.0) if len(args) > 5 else 0.0, int_if_exact=(0.0,))
        if len(f1) > 2:
            f1[2].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
            f1[2].set("Value", str(get_int(args[7], 0) if len(args) > 7 else 0))
        p1 = a.findall("Properties1/FFXProperty")
        for pi, ai, dflt in ((0, 0, 0.0), (1, 1, 0.0), (2, 2, 1.0), (3, 3, 0.0), (4, 6, 0.0)):
            if pi < len(p1):
                src = args[ai] if ai < len(args) else {"type": "empty"}
                if _is_nondefault_prop(src, dflt):
                    encode_bb_scalar_or_curve(p1[pi], src)
                else:
                    set_empty_prop(p1[pi], 0 if dflt == 0.0 else 16, 0 if dflt == 0.0 else 4)
        return a
    return copy.deepcopy(tmpl_a55)


def _is_nondefault_prop(d: dict | None, default: float = 0.0) -> bool:
    if not d or d.get("type") == "empty":
        return False
    t = d.get("type")
    if t in ("float_hermite",):
        return True
    if t in ("float_linear", "int_linear"):
        vals = d.get("values") or []
        if len(vals) > 1:
            return True
        if len(vals) == 1:
            return abs(float(vals[0]) - default) > 1e-6
        return False
    if t == "float_seq_random":
        if abs(float(d.get("amp", 0.0))) > 1e-6:
            return True
        return _is_nondefault_prop(d.get("base"), default=default)
    if t == "float_random_single":
        fl = d.get("floats", [default, default])
        return abs(float(fl[0]) - default) > 1e-6 or abs(float(fl[1]) - default) > 1e-6
    return abs(get_scalar(d, default) - default) > 1e-6


def _is_nonwhite_rgba(d: dict | None) -> bool:
    if not d or d.get("type") == "empty":
        return False
    if d.get("type") == "rgba_linear":
        vs = d.get("values") or []
        if len(vs) > 1:
            return True
        if len(vs) == 1:
            return any(abs(float(c) - 1.0) > 1e-4 for c in vs[0])
        return False
    if d.get("type") == "rgba":
        v = d.get("val", [1.0, 1.0, 1.0, 1.0])
        return any(abs(float(c) - 1.0) > 1e-4 for c in v)
    return False


def _set_num_field_elem(el: ET.Element, value: float, int_if_exact: tuple[float, ...] = (0.0,)):
    if any(abs(value - iv) < 1e-6 for iv in int_if_exact):
        el.set(f"{{{XSI_NS}}}type", "FFXFieldInt")
        el.set("Value", str(int(round(value))))
    else:
        el.set(f"{{{XSI_NS}}}type", "FFXFieldFloat")
        el.set("Value", str(value))


def apply_fxr2_tail_to_f2_p2(args: list[dict], tail_start: int, f2: list[ET.Element], p2: list[ET.Element], preserve_f2_end: bool = False):
    """Map BB FXR2 26-arg tail (A71[60..85] / A70[67..92]) -> DS3 Fields2 / Properties2.

    Proven in bb_eboot.elf (0xf17620..0xf1bb72, 0xf1c60b, 0xeed4d0) and DarkSoulsIII.exe
    (FUN_140263c70, FUN_140264230, GXFfxtessellateTextureGlowD.ppo, GXFfxmultiTexture2SamplerGlowD.ppo).
    """
    def arg(k: int) -> dict | None:
        i = tail_start + k
        return args[i] if i < len(args) else None

    # P2[0] = rgbMultiplier (g_vColorScale.rgb), P2[1] = alphaMultiplier (g_vColorScale.a)
    a0 = arg(0)
    if a0 is not None and a0.get("type") != "empty":
        encode_bb_scalar_or_curve(p2[0], a0)
    else:
        set_scalar_float_prop(p2[0], 1.0)

    if len(p2) > 1:
        a1 = arg(1)
        if a1 is not None and a1.get("type") != "empty":
            encode_bb_scalar_or_curve(p2[1], a1)
        else:
            set_scalar_float_prop(p2[1], 1.0)

    # F2[0] = litFlag / point lights enable
    if len(f2) > 0:
        f2[0].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
        f2[0].set("Value", "1" if get_int(arg(2), 0) != 0 else "0")

    # P2[2] = unk_ds3_p2_2
    if len(p2) > 2:
        a3 = arg(3)
        if _is_nondefault_prop(a3, 0.0):
            encode_bb_scalar_or_curve(p2[2], a3)
        else:
            set_empty_prop(p2[2], 0, 0)

    # F2[1] = bool, F2[2] = max point lights, F2[3] = g_TransrancyPower
    if len(f2) > 1:
        f2[1].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
        f2[1].set("Value", "1" if get_int(arg(4), 0) != 0 else "0")
    if len(f2) > 2:
        f2[2].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
        f2[2].set("Value", str(get_int(arg(5), 8)))
    if len(f2) > 3:
        _set_num_field_elem(f2[3], get_scalar(arg(6), 0.0), int_if_exact=(0.0,))

    # F2[4] = bloom / GlowD enable, F2[5..8] = bloomColor / g_psGlowScale (HDR SV_Target1 only)
    if len(f2) > 4:
        f2[4].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
        f2[4].set("Value", "1" if get_int(arg(7), 0) != 0 else "0")
    for i, fi in enumerate((5, 6, 7, 8)):
        if len(f2) > fi:
            f2[fi].set(f"{{{XSI_NS}}}type", "FFXFieldFloat")
            f2[fi].set("Value", str(get_scalar(arg(8 + i), 1.0)))

    # F2[9] = DS3 cb0[29].w ambient SH blend factor: keep 0 (BB has 0 g_ps_softSpriteParam shaders,
    # and 19/19 vanilla DS3 A603/A604 layers have F2[9]=0).
    if len(f2) > 9:
        f2[9].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
        f2[9].set("Value", "0")

    # F2[10..12] = g_ps_TexBlendType / 2 / 3 (0 = multiply RGB, 1/2 = normalize layer RGB)
    for i, fi in enumerate((10, 11, 12)):
        if len(f2) > fi:
            f2[fi].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
            f2[fi].set("Value", str(get_int(arg(13 + i), 0)))

    # F2[13] = g_ps_ColorBlendType (0 = Multiply, 2 = Overlay)
    if len(f2) > 13:
        f2[13].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
        f2[13].set("Value", str(get_int(arg(19), 0)))

    # F2[14..19] = camera distance fade/cutoffs (-1 = disabled)
    for i in range(6):
        fi = 14 + i
        if len(f2) > fi:
            _set_num_field_elem(f2[fi], get_scalar(arg(20 + i), -1.0), int_if_exact=(-1.0, 0.0))

    # F2[25] = unkDepthBlend1 (default 1), F2[26] = unkDepthBlend2 (default 0),
    # F2[27] = premultiplyAlpha (BB has 0 g_ps_bPreAlphaMult shaders -> always 0).
    if not preserve_f2_end:
        if len(f2) > 25:
            f2[25].set(f"{{{XSI_NS}}}type", "FFXFieldFloat")
            f2[25].set("Value", "1")
        if len(f2) > 26:
            f2[26].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
            f2[26].set("Value", "0")
        if len(f2) > 27:
            f2[27].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
            f2[27].set("Value", "0")

    # P2[3..5] = g_ps_TextureColor1/2/3
    for i, pi in enumerate((3, 4, 5)):
        if len(p2) > pi:
            src = arg(16 + i)
            if _is_nonwhite_rgba(src):
                encode_bb_rgba(p2[pi], src)
            else:
                set_empty_prop(p2[pi], 19, 7)


def translate_fxr2_bytes(
    bb_bytes: bytes,
    ds3_id: int,
    tpf_remap: dict[int, int] | None = None,
    fxr_id_remap: dict[int, int] | None = None,
    flver_remap: dict[int, int] | None = None,
    sound_remap: dict[int, int] | None = None,
) -> dict:
    ET.register_namespace("xsi", XSI_NS)
    ET.register_namespace("xsd", XSD_NS)
    tpf_remap = tpf_remap or {}
    fxr_id_remap = fxr_id_remap or {}
    flver_remap = flver_remap or {}
    sound_remap = sound_remap or {}

    layers = extract_bb_layers(data=bb_bytes)

    skel_tree = fxr3_builders.build_skeleton_xml(ds3_id)
    skel_root = skel_tree.getroot()

    parent_a = skel_root.find("RootEffectCall/EffectAs/FFXEffectCallA/EffectAs/FFXEffectCallA/EffectAs/FFXEffectCallA")
    eas_el = parent_a.find("EffectAs")
    eas_el.clear()

    tmpl_light_a = fxr3_builders.build_light_layer_node_xml()
    tmpl_bboard_a = fxr3_builders.build_billboard_layer_node_xml()
    tmpl_sound_a = fxr3_builders.build_sound_layer_node_xml()
    tmpl_a10003_a = fxr3_builders.build_gpu_layer_node_xml()

    tmpl_404 = fxr3_builders.build_action_xml(404)
    tmpl_a105 = fxr3_builders.build_action_xml(105)
    tmpl_a34 = fxr3_builders.build_action_xml(34)
    tmpl_a36 = fxr3_builders.build_action_xml(36)
    tmpl_a113 = fxr3_builders.build_action_xml(113)
    tmpl_a64 = fxr3_builders.build_action_xml(64)
    tmpl_403 = fxr3_builders.build_action_xml(403)
    tmpl_a604 = fxr3_builders.build_action_xml(604)
    tmpl_a607 = fxr3_builders.build_action_xml(607)
    tmpl_a10000 = fxr3_builders.build_action_xml(10000)
    tmpl_a55 = fxr3_builders.build_action_xml(55)
    tmpl_a605 = fxr3_builders.build_action_xml(605)
    tmpl_a606 = fxr3_builders.build_action_xml(606)
    tmpl_a106 = fxr3_builders.build_action_xml(106)
    tmpl_a608 = fxr3_builders.build_action_xml(608)
    tmpl_a399 = fxr3_builders.build_action_xml(399)
    tmpl_a84 = fxr3_builders.build_action_xml(84)
    tmpl_a0 = fxr3_builders.build_action_xml(0)
    tmpl_a500 = fxr3_builders.build_action_xml(500)
    tmpl_401 = fxr3_builders.build_action_xml(401)
    tmpl_a60 = fxr3_builders.build_action_xml(60)
    tmpl_a83 = fxr3_builders.build_action_xml(83)
    tmpl_a132 = fxr3_builders.build_action_xml(132)
    tmpl_a301 = fxr3_builders.build_action_xml(301)
    tmpl_a602 = fxr3_builders.build_action_xml(602)

    def _layer_sort_key(orig_idx: int, layer: dict) -> tuple[int, float, int, int]:
        l_app = layer["appearance"]
        l_aid = l_app["aid"]
        l_args = l_app["args"]
        if l_aid in (24, 75, 132):
            return (0, 0.0, 0, orig_idx)
        if l_aid == 71:
            sb = get_scalar(l_args[32], 0.0) if len(l_args) > 32 else 0.0
            bb_bm = get_int(l_args[5], 4)
        elif l_aid == 70:
            sb = get_scalar(l_args[43], 0.0) if len(l_args) > 43 else 0.0
            bb_bm = get_int(l_args[6], 0)
        elif l_aid == 59:
            sb = get_scalar(l_args[17], 0.0) if len(l_args) > 17 else 0.0
            bb_bm = get_int(l_args[7], 4)
        elif l_aid == 66:
            sb = get_scalar(l_args[12], 0.0) if len(l_args) > 12 else 0.0
            bb_bm = get_int(l_args[2], 4)
        elif l_aid == 27:
            sb = get_scalar(l_args[16], 0.0) if len(l_args) > 16 else 0.0
            bb_bm = get_int(l_args[3], 4)
        elif l_aid == 20:
            sb = get_scalar(l_args[14], 0.0) if len(l_args) > 14 else 0.0
            bb_bm = get_int(l_args[4], 4)
        elif l_aid == 43:
            sb = get_scalar(l_args[21], 0.0) if len(l_args) > 21 else 0.0
            bb_bm = get_int(l_args[17], 4)
        elif l_aid == 107:
            sb = get_scalar(l_args[1], 0.0) if len(l_args) > 1 else 0.0
            bb_bm = get_int(l_args[0], 4)
        elif l_aid == 40:
            sb = get_scalar(l_args[27], 0.0) if len(l_args) > 27 else 0.0
            bb_bm = get_int(l_args[6], 4)
        elif l_aid == 108:
            sb = get_scalar(l_args[32], 0.0) if len(l_args) > 32 else 0.0
            bb_bm = get_int(l_args[23], 2)
        elif l_aid == 61:
            sb = 0.0
            bb_bm = get_int(l_args[8], 2)
        elif l_aid == 10003:
            sb = 0.0
            bb_bm = get_int(l_args[2], 4)
        else:
            sb = 0.0
            bb_bm = 4
        ds3_bm = (0 if bb_bm == 0 else BB_TO_DS3_BLEND.get(bb_bm, bb_bm)) if l_aid == 43 else BB_TO_DS3_BLEND.get(bb_bm, bb_bm)
        # BB pass 0x25 sorts larger positive sortBias first (behind) and more negative last (on top).
        # On equal sortBias, draw opaque/normal layers before additive/sub/mul so Normal does not occlude Add.
        is_add_like = 1 if ds3_bm in (3, 4, 5, 7) else 0
        return (1, -sb, is_add_like, orig_idx)

    indexed_layers = sorted(enumerate(layers), key=lambda pair: _layer_sort_key(pair[0], pair[1]))

    summary = []
    for out_idx, (orig_idx, layer) in enumerate(indexed_layers):
        app = layer["appearance"]
        aid = app["aid"]
        args = app["args"]
        ctrl = layer["ctrl"]
        node_kind = layer.get("node_kind", "cluster")
        em = layer["emitter"]
        mov = layer["movement"]
        tr = layer["transform"]
        rand_tr = layer.get("rand_transform")
        sp_rot = layer.get("spawner_rot")
        node_rot = layer.get("node_rot")

        if aid == 75 and tmpl_sound_a is not None:
            bb_sid = get_int(args[0], 0)
            ds3_sid = sound_remap.get(bb_sid, bb_sid)
            if ds3_sid is None or int(ds3_sid) <= 0:
                summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A75 SKIPPED (sound={bb_sid}->{ds3_sid})")
                continue
            sa = copy.deepcopy(tmpl_sound_a)
            acts = sa.find("EffectBs/FFXEffectCallB/Actions")
            vol = get_scalar(args[1], 1.0) if len(args) > 1 else 1.0
            rep_f = get_int(args[2], 0) if len(args) > 2 else 0
            for act in acts.findall("FFXActionCall"):
                xid = int(act.get("ActionID"))
                if xid == 35:
                    set_a35_fields(act, tr)
                elif xid == 75:
                    f1 = act.findall("Fields1/FFXField")
                    if len(f1) > 0:
                        f1[0].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                        f1[0].set("Value", str(ds3_sid))
                    if len(f1) > 1:
                        _set_num_field_elem(f1[1], vol, int_if_exact=(0.0, 1.0))
                    if len(f1) > 2:
                        f1[2].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                        f1[2].set("Value", str(rep_f))
            eas_el.append(sa)
            summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A75->A75 sound={bb_sid}->{ds3_sid} vol={vol:.2f}")
            continue

        if aid == 132 and tmpl_a132 is not None:
            la = copy.deepcopy(tmpl_light_a)
            acts = la.find("EffectBs/FFXEffectCallB/Actions")
            bb_fxr_id = app["target_fxr_id"]
            ds3_sub_id = fxr_id_remap.get(bb_fxr_id, bb_fxr_id)
            for act in list(acts.findall("FFXActionCall")):
                xid = int(act.get("ActionID"))
                p1 = act.findall("Properties1/FFXProperty")
                f1 = act.findall("Fields1/FFXField")
                if xid == 128:
                    set_scalar_float_prop(p1[0], -0.0333333351)
                    f1[1].set("Value", "1")
                    f1[3].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                    f1[3].set("Value", "0")
                elif xid == 129:
                    set_scalar_float_prop(p1[0], -0.0333333351)
                elif xid == 35:
                    set_a35_fields(act, tr)
                elif xid == 609:
                    n132 = copy.deepcopy(tmpl_a132)
                    nf1 = n132.findall("Fields1/FFXField")
                    if nf1:
                        nf1[0].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                        nf1[0].set("Value", str(ds3_sub_id))
                    pos = list(acts).index(act)
                    acts.remove(act)
                    acts.insert(pos, n132)
            eas_el.append(la)
            summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] E37:{bb_fxr_id}->A132(target={ds3_sub_id})")
            continue

        if aid == 24:
            # Point Light -> DS3 A609 (full 40-arg binary mapping per FUN_1402b247b / FUN_00f1f120)
            la = copy.deepcopy(tmpl_light_a)
            acts = la.find("EffectBs/FFXEffectCallB/Actions")
            pt_life = ctrl.get("life", -0.0333333351) if node_kind in ("single", "spawner_child") else -0.0333333351
            if pt_life <= 0.0:
                pt_life = -0.0333333351

            def _a(idx: int) -> dict:
                return args[idx] if idx < len(args) else {"type": "empty"}

            for act in acts.findall("FFXActionCall"):
                xid = int(act.get("ActionID"))
                p1 = act.findall("Properties1/FFXProperty")
                p2 = act.findall("Properties2/FFXProperty")
                f1 = act.findall("Fields1/FFXField")
                f2 = act.findall("Fields2/FFXField")
                if xid == 128:
                    set_scalar_float_prop(p1[0], -0.0333333351)
                    f1[1].set("Value", "1")
                    f1[3].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                    f1[3].set("Value", "0")
                elif xid == 129:
                    set_scalar_float_prop(p1[0], pt_life)
                elif xid == 35:
                    set_a35_fields(act, tr)
                elif xid == 609:
                    # F1[0..1] <- A24[3..4]
                    if len(f1) > 0:
                        f1[0].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                        f1[0].set("Value", str(get_int(_a(3), 1)))
                    if len(f1) > 1:
                        _set_num_field_elem(f1[1], get_scalar(_a(4), 0.0), int_if_exact=(0.0,))

                    # F2[0..23] <- exact FUN_1402b247b mapping
                    if len(f2) >= 24:
                        f2_ints = (
                            (0, get_int(_a(17), 0)),
                            (1, 1 if get_int(_a(16), 0) != 0 else 0),
                            (10, 1 if get_int(_a(26), 0) != 0 else 0),
                            (11, 1 if get_int(_a(27), 1) != 0 else 0),
                            (13, get_int(_a(29), 150)),
                            (15, 1 if get_int(_a(31), 0) != 0 else 0),
                            (16, 2),
                            (17, 1),
                            (21, 1 if get_int(_a(37), 0) != 0 else 0),
                            (22, get_int(_a(39), 100) if len(args) > 39 else 100),
                            (23, 1 if (len(args) > 38 and get_int(_a(38), 0) != 0) else 0),
                        )
                        for fi, iv in f2_ints:
                            f2[fi].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                            f2[fi].set("Value", str(iv))

                        f2_floats = (
                            (2, get_scalar(_a(18), 1.0)),
                            (3, get_scalar(_a(19), 0.05)),
                            (4, get_scalar(_a(20), 0.0)),
                            (5, get_scalar(_a(21), 0.0)),
                            (6, get_scalar(_a(22), 0.0)),
                            (7, get_scalar(_a(23), 0.0)),
                            (8, get_scalar(_a(24), 0.0)),
                            (9, get_scalar(_a(25), 1.0)),
                            (12, get_scalar(_a(28), 1.0)),
                            (14, get_scalar(_a(30), 1.0)),
                            (18, get_scalar(_a(32), 0.0)),
                            (19, get_scalar(_a(33), 0.0)),
                            (20, get_scalar(_a(34), 0.0)),
                        )
                        for fi, fv in f2_floats:
                            _set_num_field_elem(f2[fi], fv, int_if_exact=(0.0,))

                    # P1[0..9]
                    encode_bb_rgba(p1[0], _a(0))
                    encode_bb_rgba(p1[1], _a(1))
                    encode_bb_scalar_or_curve(p1[2], _a(2))
                    if len(p1) > 3:
                        if _is_nondefault_prop(_a(5), 0.0):
                            encode_bb_scalar_or_curve(p1[3], _a(5))
                        else:
                            set_empty_prop(p1[3], 0, 0)
                    for pi, ai in ((4, 6), (5, 7), (6, 8)):
                        if pi < len(p1):
                            if _is_nondefault_prop(_a(ai), 1.0):
                                encode_bb_scalar_or_curve(p1[pi], _a(ai))
                            else:
                                set_empty_prop(p1[pi], 16, 4)
                    for pi, ai in ((7, 9), (8, 10), (9, 11)):
                        if pi < len(p1):
                            src = _a(ai)
                            if src.get("type") != "empty":
                                encode_bb_scalar_or_curve(p1[pi], src)
                            else:
                                set_scalar_float_prop(p1[pi], 10.0)

                    # P2[0..1] <- A24[35..36]
                    for pi, ai in ((0, 35), (1, 36)):
                        if pi < len(p2):
                            src = _a(ai)
                            if _is_nondefault_prop(src, 1.0):
                                encode_bb_scalar_or_curve(p2[pi], src)
                            else:
                                set_empty_prop(p2[pi], 16, 4)

            eas_el.append(la)
            off_xyz = [round(get_scalar(_a(k), 0.0), 2) for k in (32, 33, 34)]
            summary.append(
                f"[{out_idx:02d}/bb{orig_idx:02d}] A24->A609 radius={get_scalar(_a(2)):.2f} "
                f"falloff={get_int(_a(17),0)} flicker={1 if get_int(_a(16),0)!=0 else 0} "
                f"shadow={1 if get_int(_a(26),0)!=0 else 0} offset={1 if get_int(_a(31),0)!=0 else 0}{off_xyz} "
                f"pos={[round(get_scalar(x),2) for x in (tr['args'][:3] if tr else [])]}"
            )
            continue

        if aid == 10003 and tmpl_a10003_a is not None:
            ga = copy.deepcopy(tmpl_a10003_a)
            acts = ga.find("EffectBs/FFXEffectCallB/Actions")
            g_life = ctrl.get("life", -0.0333333351)
            if g_life <= 0.0:
                g_life = -0.0333333351
            bb_tex = get_int(args[1], 0)
            ds3_tex = tpf_remap.get(bb_tex, bb_tex) if bb_tex > 0 else 0
            bb_blend = get_int(args[2], 4)
            blend = BB_TO_DS3_BLEND.get(bb_blend, bb_blend)
            for act in acts.findall("FFXActionCall"):
                xid = int(act.get("ActionID"))
                p1 = act.findall("Properties1/FFXProperty")
                f1 = act.findall("Fields1/FFXField")
                if xid == 128:
                    set_scalar_float_prop(p1[0], -0.0333333351)
                elif xid == 129:
                    set_scalar_float_prop(p1[0], g_life)
                elif xid == 35:
                    set_a35_fields(act, tr)
                elif xid == 10003:
                    f1[0].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                    f1[0].set("Value", str(ds3_tex))
                    f1[1].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                    f1[1].set("Value", str(blend))
                    for fi, ai in ((2, 5), (3, 6), (4, 7), (5, 8), (6, 9), (7, 10)):
                        _set_num_field_elem(f1[fi], get_scalar(args[ai], 1.0), int_if_exact=(0.0, 1.0))
                    f1[8].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                    f1[8].set("Value", str(get_int(args[11], 15)))
                    _set_num_field_elem(f1[9], get_scalar(args[12], 1.0), int_if_exact=(0.0, 1.0))
                    _set_num_field_elem(f1[10], get_scalar(args[16], 0.125), int_if_exact=(0.0, 1.0))
                    _set_num_field_elem(f1[11], get_scalar(args[17], 1.0), int_if_exact=(0.0, 1.0))
                    f1[12].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                    f1[12].set("Value", str(get_int(args[18], 0)))
                    _set_num_field_elem(f1[13], -abs(get_scalar(args[20], 2500.0)), int_if_exact=(0.0,))
                    _set_num_field_elem(f1[14], get_scalar(args[21], 0.0), int_if_exact=(0.0,))
                    _set_num_field_elem(f1[15], get_scalar(args[22], 1.0), int_if_exact=(0.0, 1.0))
                    f1[16].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                    f1[16].set("Value", str(get_int(args[23], 1)))
                    encode_bb_scalar_or_curve(p1[0], args[3])
                    encode_bb_scalar_or_curve(p1[1], args[4])
                    encode_bb_rgba(p1[2], args[13])
                    encode_bb_rgba(p1[3], args[14])
                    encode_bb_rgba(p1[4], args[15])
                    if _is_nondefault_prop(args[19], 0.0):
                        encode_bb_scalar_or_curve(p1[5], args[19])
                    else:
                        set_empty_prop(p1[5], 0, 0)
                    for clr_i in (6, 7, 8, 9):
                        if clr_i < len(p1):
                            set_empty_prop(p1[clr_i], 0, 0)
            eas_el.append(ga)
            summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A10003->A10003 tex={bb_tex}->{ds3_tex} blend={bb_blend}->{blend} samples={get_int(args[11],15)}")
            continue

        # All other particle/model/trail/distortion/radialblur/gpu-particle layers
        if aid == 71:
            sort_bias = get_scalar(args[32], 0.0) if len(args) > 32 else 0.0
            life = get_scalar(args[3], 2.0)
        elif aid == 70:
            sort_bias = get_scalar(args[43], 0.0) if len(args) > 43 else 0.0
            life = get_scalar(args[4], 1.0)
        elif aid == 59:
            sort_bias = get_scalar(args[17], 0.0) if len(args) > 17 else 0.0
            life = ctrl.get("life", -0.0333333351)
            if life <= 0.0:
                life = -0.0333333351
        elif aid == 66:
            sort_bias = get_scalar(args[12], 0.0) if len(args) > 12 else 0.0
            life = get_scalar(args[1], 1.0)
        elif aid == 27:
            sort_bias = get_scalar(args[16], 0.0) if len(args) > 16 else 0.0
            life = get_scalar(args[2], 1.0)
        elif aid == 20:
            sort_bias = get_scalar(args[14], 0.0) if len(args) > 14 else 0.0
            life = ctrl.get("life", -0.0333333351)
            if life <= 0.0:
                life = -0.0333333351
        elif aid == 43:
            sort_bias = get_scalar(args[21], 0.0) if len(args) > 21 else 0.0
            life = ctrl.get("life", -0.0333333351)
            if life <= 0.0:
                life = -0.0333333351
        elif aid == 107:
            sort_bias = get_scalar(args[1], 0.0) if len(args) > 1 else 0.0
            life = ctrl.get("life", -0.0333333351)
            if life <= 0.0:
                life = -0.0333333351
        elif aid == 40:
            sort_bias = get_scalar(args[27], 0.0) if len(args) > 27 else 0.0
            life = ctrl.get("life", -0.0333333351)
            if life <= 0.0:
                life = -0.0333333351
        elif aid == 108:
            sort_bias = get_scalar(args[32], 0.0) if len(args) > 32 else 0.0
            life = get_scalar(args[2], 2.0)
        elif aid == 61:
            sort_bias = 0.0
            life = ctrl.get("life", -0.0333333351)
            if life <= 0.0:
                life = -0.0333333351
        else:  # 10000
            sort_bias = 0.0
            life = ctrl.get("life", -0.0333333351)
            if life <= 0.0:
                life = -0.0333333351

        ba = copy.deepcopy(tmpl_bboard_a)
        actions_el = ba.find("EffectBs/FFXEffectCallB/Actions")
        interval = ctrl.get("interval", 1.0)
        raw_max = ctrl.get("max_concurrent", -1)
        eff_life = life if life > 0.0 else 2.0
        max_c = raw_max if raw_max > 0 else max(12, int(math.ceil(eff_life / max(interval, 0.016667))) + 6)

        # Emitter shape & initial velocity
        speed = 0.0
        spread_angle = 0.0
        speed_prop = {"cls": 0, "type": "empty"}
        sx_prop = {"cls": 0, "type": "empty"}
        sy_prop = {"cls": 0, "type": "empty"}
        sz_prop = {"cls": 0, "type": "empty"}
        em_uniform_scale = 0
        em_dir_mode = 0
        em_color = {"cls": 0, "type": "empty"}
        use_box = False
        use_sphere = False
        use_disk = False
        use_equal_distance = bool(ctrl.get("equal_distance"))
        step_dist_prop: dict = {"cls": 0, "type": "empty"}
        disk_radius_prop = {"cls": 0, "type": "empty"}
        disk_dist_val = 0.0
        sphere_radius_prop = {"cls": 0, "type": "empty"}
        sphere_emit_inside = 1
        spawn_inside = 1
        box_dims: list[dict | float] = [0.0, 0.0, 0.0]

        if em is not None:
            ea = em["args"]
            if em["aid"] == 28:
                spread_angle = get_scalar(ea[1], 0.0) if len(ea) > 1 else 0.0
                if len(ea) > 3:
                    speed_prop = ea[3]
                    speed = get_scalar(speed_prop, 0.0)
                sx_prop = ea[4] if len(ea) > 4 else {"cls": 0, "type": "empty"}
                sy_prop = ea[5] if len(ea) > 5 else {"cls": 0, "type": "empty"}
                em_dir_mode = get_int(ea[6], 0) if len(ea) > 6 else 0
                em_uniform_scale = get_int(ea[7], 0) if len(ea) > 7 else 0
                sz_prop = ea[8] if len(ea) > 8 else {"cls": 0, "type": "empty"}
                if len(ea) > 9:
                    em_color = ea[9]
            elif em["aid"] == 30:
                use_disk = True
                disk_radius_prop = ea[1] if len(ea) > 1 else {"type": "empty"}
                spread_angle = get_scalar(ea[2], 0.0) if len(ea) > 2 else 0.0
                if len(ea) > 4:
                    speed_prop = ea[4]
                    speed = get_scalar(speed_prop, 0.0)
                sx_prop = ea[5] if len(ea) > 5 else {"cls": 0, "type": "empty"}
                sy_prop = ea[6] if len(ea) > 6 else {"cls": 0, "type": "empty"}
                em_dir_mode = get_int(ea[7], 0) if len(ea) > 7 else 0
                em_uniform_scale = get_int(ea[8], 0) if len(ea) > 8 else 0
                sz_prop = ea[10] if len(ea) > 10 else {"cls": 0, "type": "empty"}
                disk_inside = get_int(ea[11], 1) if len(ea) > 11 else 1
                disk_dist_val = 0.0 if disk_inside else -1.0
                if len(ea) > 12:
                    em_color = ea[12]
            elif em["aid"] == 31:
                use_sphere = True
                if len(ea) > 1:
                    sphere_radius_prop = ea[1]
                spread_angle = get_scalar(ea[2], 0.0) if len(ea) > 2 else 0.0
                if len(ea) > 4:
                    speed_prop = ea[4]
                    speed = get_scalar(speed_prop, 0.0)
                sx_prop = ea[5] if len(ea) > 5 else {"cls": 0, "type": "empty"}
                sy_prop = ea[6] if len(ea) > 6 else {"cls": 0, "type": "empty"}
                em_uniform_scale = get_int(ea[8], 0) if len(ea) > 8 else 0
                sz_prop = ea[9] if len(ea) > 9 else {"cls": 0, "type": "empty"}
                sphere_emit_inside = get_int(ea[10], 1) if len(ea) > 10 else 1
                if len(ea) > 11:
                    em_color = ea[11]
            elif em["aid"] == 32:
                use_box = True
                box_dims = [
                    get_scalar(ea[1], 0.2) if len(ea) > 1 else 0.2,
                    get_scalar(ea[2], 0.2) if len(ea) > 2 else 0.2,
                    get_scalar(ea[3], 0.2) if len(ea) > 3 else 0.2,
                ]
                spread_angle = get_scalar(ea[4], 0.0) if len(ea) > 4 else 0.0
                if len(ea) > 6:
                    speed_prop = ea[6]
                    speed = get_scalar(speed_prop, 0.0)
                sx_prop = ea[7] if len(ea) > 7 else {"cls": 0, "type": "empty"}
                sy_prop = ea[8] if len(ea) > 8 else {"cls": 0, "type": "empty"}
                # Proven in bb_eboot.elf Box_compile (0x285a5e0) & Box_spawn (0x285ad28/0x285ae14):
                # ea[9] -> +0x88 (bool spawn_inside), ea[13] -> +0x8c (enum dir_mode 0..6)
                spawn_inside = get_int(ea[9], 1) if len(ea) > 9 else 1
                em_uniform_scale = get_int(ea[10], 0) if len(ea) > 10 else 0
                sz_prop = ea[12] if len(ea) > 12 else {"cls": 0, "type": "empty"}
                em_dir_mode = get_int(ea[13], 0) if len(ea) > 13 else 0
                if len(ea) > 14:
                    em_color = ea[14]
            elif em["aid"] == 4:
                spread_angle = get_scalar(ea[1], 0.0) if len(ea) > 1 else 0.0
                em_dir_mode = get_int(ea[4], 0) if len(ea) > 4 else 0
            elif em["aid"] == 10:
                use_disk = True
                disk_radius_prop = ea[1] if len(ea) > 1 else {"type": "empty"}
                spread_angle = get_scalar(ea[2], 0.0) if len(ea) > 2 else 0.0
                em_dir_mode = get_int(ea[5], 0) if len(ea) > 5 else 0
                disk_dist_val = 0.0 if (len(ea) <= 6 or get_int(ea[6], 1) != 0) else -1.0
            elif em["aid"] == 18:
                use_box = True
                box_dims = [
                    ea[1] if len(ea) > 1 else 0.2,
                    ea[2] if len(ea) > 2 else 0.2,
                    ea[3] if len(ea) > 3 else 0.2,
                ]
                spread_angle = get_scalar(ea[4], 0.0) if len(ea) > 4 else 0.0
                spawn_inside = get_int(ea[7], 1) if len(ea) > 7 else 1
                em_dir_mode = get_int(ea[8], 0) if len(ea) > 8 else 0
            elif em["aid"] == 8:
                use_sphere = True
                sphere_radius_prop = ea[1] if len(ea) > 1 else {"cls": 0, "type": "empty"}
                spread_angle = get_scalar(ea[2], 0.0) if len(ea) > 2 else 0.0
                em_dir_mode = get_int(ea[6], 0) if len(ea) > 6 else 0
                sphere_emit_inside = get_int(ea[7], 1) if len(ea) > 7 else 1
            elif em["aid"] == 117:
                use_equal_distance = True
                bdims = [
                    ea[1] if len(ea) > 1 else {"cls": 0, "type": "empty"},
                    ea[2] if len(ea) > 2 else {"cls": 0, "type": "empty"},
                    ea[3] if len(ea) > 3 else {"cls": 0, "type": "empty"},
                ]
                if any(_is_nondefault_prop(d, 0.0) for d in bdims):
                    use_box = True
                    box_dims = bdims
                spread_angle = get_scalar(ea[4], 0.0) if len(ea) > 4 else 0.0
                if len(ea) > 6:
                    speed_prop = ea[6]
                    speed = get_scalar(speed_prop, 0.0)
                sx_prop = ea[7] if len(ea) > 7 else {"cls": 0, "type": "empty"}
                sy_prop = ea[8] if len(ea) > 8 else {"cls": 0, "type": "empty"}
                spawn_inside = get_int(ea[9], 1) if len(ea) > 9 else 1
                em_uniform_scale = get_int(ea[10], 0) if len(ea) > 10 else 0
                sz_prop = ea[11] if len(ea) > 11 else {"cls": 0, "type": "empty"}
                em_dir_mode = get_int(ea[12], 0) if len(ea) > 12 else 0
                if len(ea) > 13:
                    step_dist_prop = ea[13]
                if len(ea) > 14:
                    em_color = ea[14]

        is_inf_life = (life <= 0.0)
        if is_inf_life:
            life = -0.0333333351

        use_single_spawn = (
            (node_kind == "single" or aid == 10000 or (node_kind == "cluster" and interval >= 1000.0 and is_inf_life))
            and tmpl_a399 is not None
        )

        # If node-level A83 wobble is used under a periodic emitter, convert A83 -> cluster A84 + A131 speed
        if not use_single_spawn and mov is not None and mov["aid"] == 83 and speed_prop.get("type") == "empty" and mov["args"]:
            speed_prop = mov["args"][0]
            speed = get_scalar(speed_prop, 0.0)

        for act in list(actions_el.findall("FFXActionCall")):
            xid = int(act.get("ActionID"))
            p1 = act.findall("Properties1/FFXProperty")
            f1 = act.findall("Fields1/FFXField")
            if xid == 128:
                dur = ctrl.get("duration", -0.0333333351) if node_kind == "spawner_child" else -0.0333333351
                if dur <= 0.0:
                    dur = -0.0333333351
                set_scalar_float_prop(p1[0], dur)
                f1[0].set("Value", "0")
                f1[1].set("Value", "1" if (is_inf_life or use_single_spawn) else "0")
                f1[2].set("Value", "1")
                f1[3].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                f1[3].set("Value", "0")
            elif xid == 129:
                set_scalar_float_prop(p1[0], life)
                f1[0].set("Value", "1" if is_inf_life else "0")
            elif xid == 300:
                if use_single_spawn:
                    pos = list(actions_el).index(act)
                    actions_el.remove(act)
                    actions_el.insert(pos, copy.deepcopy(tmpl_a399))
                elif use_equal_distance and tmpl_a301 is not None:
                    n301 = copy.deepcopy(tmpl_a301)
                    p301 = n301.findall("Properties1/FFXProperty")
                    f301 = n301.findall("Fields1/FFXField")
                    if step_dist_prop.get("type") != "empty":
                        encode_bb_scalar_or_curve(p301[0], step_dist_prop)
                    else:
                        set_scalar_float_prop(p301[0], 0.25)
                    set_empty_prop(p301[1], 16, 4)
                    total_em = -1.0 if is_inf_life else float(ctrl.get("spawn_count", -1))
                    set_scalar_float_prop(p301[2], total_em)
                    f301[0].set("Value", str(max_c))
                    f301[1].set("Value", "1")
                    pos = list(actions_el).index(act)
                    actions_el.remove(act)
                    actions_el.insert(pos, n301)
                else:
                    set_scalar_float_prop(p1[0], interval)
                    set_scalar_float_prop(p1[1], 1.0)
                    total_em = -1.0 if is_inf_life else float(ctrl.get("spawn_count", -1))
                    set_scalar_float_prop(p1[2], total_em)
                    f1[0].set("Value", str(max_c))
                    f1[1].set("Value", "1")
            elif xid == 400 and use_box:
                n404 = copy.deepcopy(tmpl_404)
                p404 = n404.findall("Properties1/FFXProperty")
                for bi in range(3):
                    if isinstance(box_dims[bi], dict):
                        encode_bb_scalar_or_curve(p404[bi], box_dims[bi])
                    else:
                        set_scalar_float_prop(p404[bi], float(box_dims[bi]))
                f404 = n404.findall("Fields1/FFXField")
                if len(f404) > 0:
                    f404[0].set("Value", str(em_dir_mode))
                if len(f404) > 1:
                    f404[1].set("Value", "1" if spawn_inside else "0")
                pos = list(actions_el).index(act)
                actions_el.remove(act)
                actions_el.insert(pos, n404)
            elif xid == 400 and use_disk and tmpl_401 is not None:
                n401 = copy.deepcopy(tmpl_401)
                p401 = n401.findall("Properties1/FFXProperty")
                if len(p401) > 0:
                    encode_bb_scalar_or_curve(p401[0], disk_radius_prop)
                if len(p401) > 1:
                    if abs(disk_dist_val) > 1e-6:
                        set_scalar_float_prop(p401[1], disk_dist_val)
                    else:
                        set_empty_prop(p401[1], 0, 0)
                f401 = n401.findall("Fields1/FFXField")
                if len(f401) > 0:
                    f401[0].set("Value", str(em_dir_mode))
                pos = list(actions_el).index(act)
                actions_el.remove(act)
                actions_el.insert(pos, n401)
            elif xid == 400 and use_sphere:
                n403 = copy.deepcopy(tmpl_403)
                p403 = n403.findall("Properties1/FFXProperty")
                encode_bb_scalar_or_curve(p403[0], sphere_radius_prop)
                f403 = n403.findall("Fields1/FFXField")
                if len(f403) > 0:
                    f403[0].set("Value", "1" if sphere_emit_inside else "0")
                pos = list(actions_el).index(act)
                actions_el.remove(act)
                actions_el.insert(pos, n403)
            elif xid == 400:
                if len(f1) > 0:
                    f1[0].set("Value", str(em_dir_mode))
            elif xid == 501:
                if use_single_spawn and tmpl_a500 is not None:
                    pos = list(actions_el).index(act)
                    actions_el.remove(act)
                    actions_el.insert(pos, copy.deepcopy(tmpl_a500))
                elif spread_angle > 1e-4 and (abs(speed) > 1e-6 or speed_prop.get("type") != "empty") and len(p1) > 0:
                    set_scalar_float_prop(p1[0], spread_angle)
                elif len(p1) > 0:
                    set_empty_prop(p1[0], 0, 0)
            elif xid == 35:
                if rand_tr is not None and tmpl_a36 is not None and not (node_kind == "spawner_child" and aid in (61, 108) and is_rot_only_a36(rand_tr)):
                    n36 = copy.deepcopy(tmpl_a36)
                    set_a36_fields(n36, rand_tr)
                    pos = list(actions_el).index(act)
                    actions_el.remove(act)
                    actions_el.insert(pos, n36)
                else:
                    set_a35_fields(act, tr)
            elif xid == 1:
                slot2_act = None
                if mov is not None and mov["aid"] == 106 and tmpl_a106 is not None:
                    slot2_act = build_movement_action(mov, tmpl_a105, tmpl_a64, tmpl_a55, tmpl_a60, tmpl_a84, tmpl_a83, tmpl_a106)
                elif use_single_spawn and mov is not None and mov["aid"] == 83 and tmpl_a83 is not None:
                    slot2_act = build_movement_action(mov, tmpl_a105, tmpl_a64, tmpl_a55, tmpl_a60, tmpl_a84, tmpl_a83, tmpl_a106)
                elif sp_rot is not None and tmpl_a34 is not None:
                    slot2_act = build_a34_action(sp_rot, tmpl_a34)
                elif node_rot is not None and aid not in (61, 108) and tmpl_a113 is not None:
                    slot2_act = build_a113_action(node_rot, tmpl_a113)
                if slot2_act is not None:
                    pos = list(actions_el).index(act)
                    actions_el.remove(act)
                    actions_el.insert(pos, slot2_act)
            elif xid == 131:
                if speed_prop.get("type") == "empty":
                    set_scalar_float_prop(p1[0], 0.0)
                else:
                    encode_bb_scalar_or_curve(p1[0], speed_prop)
                for pi, sprop in ((1, sx_prop), (2, sy_prop), (3, sz_prop)):
                    if len(p1) > pi:
                        if sprop.get("type") == "empty":
                            set_scalar_float_prop(p1[pi], 1.0)
                        else:
                            encode_bb_scalar_or_curve(p1[pi], sprop)
                if em_color.get("type") in ("rgba_linear", "rgba"):
                    encode_bb_rgba(p1[4], em_color)
                else:
                    set_rgba_const_prop(p1[4], 1.0, 1.0, 1.0, 1.0)
                f1[0].set("Value", "1" if em_uniform_scale else "0")
            elif xid == 55:
                if use_single_spawn and tmpl_a0 is not None:
                    new_mov = copy.deepcopy(tmpl_a0)
                elif mov is not None and mov["aid"] == 83 and tmpl_a84 is not None:
                    # Convert node A83 -> cluster A84 (gravity=A83[1], accel=A83[3], mult=A83[2], maxTurn=A83[6], f1_0=A83[5], f1_1=A83[7])
                    ma = mov["args"]
                    conv_mov = {
                        "aid": 84,
                        "args": [
                            ma[1] if len(ma) > 1 else {"type": "empty"},
                            ma[3] if len(ma) > 3 else {"type": "empty"},
                            ma[2] if len(ma) > 2 else {"type": "empty"},
                            ma[5] if len(ma) > 5 else {"type": "float", "val": 0.0},
                            ma[6] if len(ma) > 6 else {"type": "empty"},
                            ma[7] if len(ma) > 7 else {"type": "int", "val": 0},
                        ],
                    }
                    new_mov = build_movement_action(conv_mov, tmpl_a105, tmpl_a64, tmpl_a55, tmpl_a60, tmpl_a84, tmpl_a83, tmpl_a106)
                elif mov is not None and mov["aid"] == 106:
                    # Node-level A106 lives in slot[2]; keep cluster slot[10] as neutral A55
                    new_mov = copy.deepcopy(tmpl_a55)
                else:
                    new_mov = build_movement_action(mov, tmpl_a105, tmpl_a64, tmpl_a55, tmpl_a60, tmpl_a84, tmpl_a83, tmpl_a106)
                pos = list(actions_el).index(act)
                actions_el.remove(act)
                actions_el.insert(pos, new_mov)
            elif xid == 603:
                if aid in (71, 59):
                    is_p = (aid == 59)
                    tail_start = 47 if is_p else (55 if len(args) == 62 else 60)
                    bb_tex = get_int(args[0 if is_p else 1], 0)
                    ds3_tex = tpf_remap.get(bb_tex, bb_tex)
                    bb_blend = get_int(args[7 if is_p else 5], 4)
                    blend = BB_TO_DS3_BLEND.get(bb_blend, bb_blend)
                    cols = get_int(args[9 if is_p else 6], 1)
                    frames = get_int(args[10 if is_p else 7], 1)
                    orient = get_int(args[6 if is_p else 4], 1)
                    b_sx = get_scalar(args[3 if is_p else 37], 1.0) if len(args) > (3 if is_p else 37) else 1.0
                    b_sy = get_scalar(args[4 if is_p else 38], 1.0) if len(args) > (4 if is_p else 38) else 1.0
                    unif = get_int(args[5 if is_p else 39], 0) if len(args) > (5 if is_p else 39) else 0
                    sbr = get_int(args[19 if is_p else 31], 0) if len(args) > (19 if is_p else 31) else 0
                    interp = get_int(args[15 if is_p else 43], 1) if len(args) > (15 if is_p else 43) else 1
                    dfade = get_scalar(args[24 if is_p else 30], -1.0) if len(args) > (24 if is_p else 30) else -1.0
                    octa = get_int(args[18 if is_p else 29], 0) if len(args) > (18 if is_p else 29) else 0

                    f1[0].set("Value", str(orient))
                    f1[1].set("Value", str(ds3_tex))
                    f1[3].set("Value", str(blend))
                    f1[4].set(f"{{{XSI_NS}}}type", "FFXFieldFloat")
                    f1[4].set("Value", str(b_sx))
                    f1[5].set(f"{{{XSI_NS}}}type", "FFXFieldFloat")
                    f1[5].set("Value", str(b_sy))
                    f1[6].set("Value", "1" if unif != 0 else "0")
                    f1[7].set("Value", "1" if sbr != 0 else "0")
                    f1[8].set("Value", str(cols))
                    f1[9].set("Value", str(frames))
                    f1[10].set("Value", "1" if interp != 0 else "0")
                    f1[14].set("Value", "1" if dfade >= 0.0 else "0")
                    f1[15].set("Value", "1" if octa != 0 else "0")
                    f1[16].set("Value", "0")

                    f2 = act.findall("Fields2/FFXField")
                    p2 = act.findall("Properties2/FFXProperty")
                    for clr_i in (1, 11, 16, 17, 18, 19):
                        if len(p1) > clr_i:
                            set_empty_prop(p1[clr_i], 0, 0)

                    encode_bb_scalar_or_curve(p1[3], args[1 if is_p else 10])
                    encode_bb_scalar_or_curve(p1[4], args[2 if is_p else 11])
                    col_bm_idx = tail_start + 19
                    col_bm = get_int(args[col_bm_idx], 0) if len(args) > col_bm_idx else 0
                    set_empty_prop(p1[6], 19, 7)
                    rgba_arg = args[8 if is_p else 12]
                    rand_rgba_arg = None if is_p else (args[13] if len(args) > 13 else None)
                    encode_bb_rgba_for_ds3_ps(p1[5], p1[7], rgba_arg, col_bm, rand_rgba=rand_rgba_arg)

                    if not is_p:
                        for p_idx, a_idx, seed in ((9, 14, 1560486719), (10, 15, 1560486720), (11, 16, 1560486721)):
                            if len(args) > a_idx and args[a_idx].get("type") == "float_random_single":
                                fl = args[a_idx].get("floats", [0.0, 0.0])
                                lo_deg, hi_deg = fl[0] * 180.0 / math.pi, fl[1] * 180.0 / math.pi
                                if abs(lo_deg) > 1e-5 or abs(hi_deg) > 1e-5:
                                    encode_float_random_prop(p1[p_idx], lo_deg, hi_deg, seed=seed)
                        if len(args) > 21 and abs(get_scalar(args[21], 0.0)) > 1e-6:
                            set_scalar_float_prop(p1[16], get_scalar(args[21], 0.0) * 180.0 / math.pi)
                        if len(args) > 22 and args[22].get("type") == "float_random_single":
                            fl2 = args[22].get("floats", [1.0, 1.0])
                            if abs(fl2[1] - fl2[0]) > 1e-5:
                                encode_float_random_prop(p1[17], fl2[0], fl2[1], seed=347101246)
                    else:
                        if len(args) > 21 and args[21].get("type") == "float_random_single":
                            fl = args[21].get("floats", [0.0, 0.0])
                            lo_deg, hi_deg = fl[0] * 180.0 / math.pi, fl[1] * 180.0 / math.pi
                            if abs(lo_deg) > 1e-5 or abs(hi_deg) > 1e-5:
                                encode_float_random_prop(p1[11], lo_deg, hi_deg, seed=1560486721)
                        if len(args) > 22 and _is_nondefault_prop(args[22], 0.0):
                            encode_scaled_scalar_or_curve(p1[16], args[22], 180.0 / math.pi)
                        if len(args) > 23 and args[23].get("type") == "float_random_single":
                            fl2 = args[23].get("floats", [1.0, 1.0])
                            if abs(fl2[1] - fl2[0]) > 1e-5:
                                encode_float_random_prop(p1[17], fl2[0], fl2[1], seed=347101246)

                    sf_idx = 20 if is_p else 8
                    fi_idx = 11 if is_p else 9
                    if frames > 1 and len(args) > sf_idx and args[sf_idx].get("type") == "int_random_single":
                        ints8 = args[sf_idx].get("ints", [0, 0])
                        if ints8[1] > ints8[0]:
                            encode_float_random_prop(p1[19], float(ints8[0]), float(ints8[1]), seed=1430153981)
                    if frames > 1 and len(args) > fi_idx and args[fi_idx].get("type") == "int_linear":
                        encode_bb_scalar_or_curve(p1[20], args[fi_idx], is_int_zero=True)
                    elif frames > 1:
                        encode_linear64_prop(p1[20], [0.0, eff_life], [0.0, float(frames - 1)], is_int_zero=True)
                    else:
                        set_empty_prop(p1[20], 0, 0)

                    apply_fxr2_tail_to_f2_p2(args, tail_start, f2, p2)
                    summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A{aid}->A603 tex={bb_tex}->{ds3_tex} blend={bb_blend}->{blend} sb={sort_bias:+.1f}")
                elif aid == 66 and tmpl_a602 is not None:
                    a602 = copy.deepcopy(tmpl_a602)
                    mf1 = a602.findall("Fields1/FFXField")
                    mf2 = a602.findall("Fields2/FFXField")
                    mp1 = a602.findall("Properties1/FFXProperty")
                    mp2 = a602.findall("Properties2/FFXProperty")
                    bb_blend = get_int(args[2], 4) if len(args) > 2 else 4
                    blend = BB_TO_DS3_BLEND.get(bb_blend, bb_blend)
                    mf1[0].set("Value", str(blend))
                    mf1[1].set("Value", "-1")
                    if len(args) > 3 and _is_nondefault_prop(args[3], 1.0):
                        encode_bb_scalar_or_curve(mp1[0], args[3])
                    else:
                        set_empty_prop(mp1[0], 16, 4)
                    if len(args) > 4 and _is_nondefault_prop(args[4], 1.0):
                        encode_bb_scalar_or_curve(mp1[1], args[4])
                    else:
                        set_empty_prop(mp1[1], 16, 4)
                    encode_bb_rgba(mp1[2], args[5] if len(args) > 5 else None)
                    set_empty_prop(mp1[3], 19, 7)
                    set_empty_prop(mp1[4], 19, 7)
                    if len(args) > 11 and args[11].get("type") in ("rgba_linear", "rgba"):
                        encode_bb_rgba(mp1[5], args[11])
                    else:
                        set_rgba_const_prop(mp1[5], 0.0, 0.0, 0.0, 1.0)
                    if len(args) > 9 and args[9].get("type") != "empty":
                        encode_bb_scalar_or_curve(mp1[6], args[9])
                    if len(args) > 10 and args[10].get("type") != "empty":
                        encode_bb_scalar_or_curve(mp1[7], args[10])
                    set_empty_prop(mp1[8], 19, 7)
                    apply_fxr2_tail_to_f2_p2(args, 21, mf2, mp2)
                    pos = list(actions_el).index(act)
                    actions_el.remove(act)
                    actions_el.insert(pos, a602)
                    summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A66->A602 blend={bb_blend}->{blend} sb={sort_bias:+.1f}")
                elif aid == 27:
                    bb_tex = get_int(args[1], 0) if len(args) > 1 else 0
                    ds3_tex = tpf_remap.get(bb_tex, bb_tex)
                    bb_blend = get_int(args[3], 4) if len(args) > 3 else 4
                    blend = BB_TO_DS3_BLEND.get(bb_blend, bb_blend)
                    dfade = get_scalar(args[15], -1.0) if len(args) > 15 else -1.0

                    f1[0].set("Value", "1")
                    f1[1].set("Value", str(ds3_tex))
                    f1[3].set("Value", str(blend))
                    f1[4].set(f"{{{XSI_NS}}}type", "FFXFieldFloat")
                    f1[4].set("Value", "1.0")
                    f1[5].set(f"{{{XSI_NS}}}type", "FFXFieldFloat")
                    f1[5].set("Value", "1.0")
                    f1[6].set("Value", "1")
                    f1[7].set("Value", "0")
                    f1[8].set("Value", "1")
                    f1[9].set("Value", "1")
                    f1[10].set("Value", "0")
                    f1[14].set("Value", "1" if dfade >= 0.0 else "0")
                    f1[15].set("Value", "0")
                    f1[16].set("Value", "0")

                    f2 = act.findall("Fields2/FFXField")
                    p2 = act.findall("Properties2/FFXProperty")
                    for clr_i in (1, 11, 16, 17, 18, 19, 20):
                        if len(p1) > clr_i:
                            set_empty_prop(p1[clr_i], 0, 0)
                    size_arg = args[4] if len(args) > 4 else {"type": "empty"}
                    encode_bb_scalar_or_curve(p1[3], size_arg)
                    encode_bb_scalar_or_curve(p1[4], size_arg)
                    col_bm = get_int(args[41], 0) if len(args) > 41 else 0
                    set_empty_prop(p1[6], 19, 7)
                    rgba_arg = args[6] if len(args) > 6 else None
                    rand_rgba_arg = args[7] if len(args) > 7 else None
                    encode_bb_rgba_for_ds3_ps(p1[5], p1[7], rgba_arg, col_bm, rand_rgba=rand_rgba_arg)
                    apply_fxr2_tail_to_f2_p2(args, 22, f2, p2)
                    summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A27->A603 tex={bb_tex}->{ds3_tex} blend={bb_blend}->{blend} sb={sort_bias:+.1f}")
                elif aid == 20:
                    tail_start = 28 if len(args) >= 48 else 23
                    bb_tex = get_int(args[0], 0) if len(args) > 0 else 0
                    ds3_tex = tpf_remap.get(bb_tex, bb_tex)
                    orient = get_int(args[3], 1) if len(args) > 3 else 1
                    bb_blend = get_int(args[4], 4) if len(args) > 4 else 4
                    blend = BB_TO_DS3_BLEND.get(bb_blend, bb_blend)
                    cols = get_int(args[6], 1) if len(args) > 6 else 1
                    frames = get_int(args[7], 1) if len(args) > 7 else 1
                    interp = get_int(args[12], 1) if len(args) > 12 else 1

                    f1[0].set("Value", str(orient))
                    f1[1].set("Value", str(ds3_tex))
                    f1[3].set("Value", str(blend))
                    f1[4].set(f"{{{XSI_NS}}}type", "FFXFieldFloat")
                    f1[4].set("Value", "1.0")
                    f1[5].set(f"{{{XSI_NS}}}type", "FFXFieldFloat")
                    f1[5].set("Value", "1.0")
                    f1[6].set("Value", "0")
                    f1[7].set("Value", "0")
                    f1[8].set("Value", str(cols))
                    f1[9].set("Value", str(frames))
                    f1[10].set("Value", "1" if interp != 0 else "0")
                    f1[14].set("Value", "0")
                    f1[15].set("Value", "0")
                    f1[16].set("Value", "0")

                    f2 = act.findall("Fields2/FFXField")
                    p2 = act.findall("Properties2/FFXProperty")
                    for clr_i in (1, 11, 16, 17, 18, 19):
                        if len(p1) > clr_i:
                            set_empty_prop(p1[clr_i], 0, 0)
                    encode_bb_scalar_or_curve(p1[3], args[1] if len(args) > 1 else {"type": "empty"})
                    encode_bb_scalar_or_curve(p1[4], args[2] if len(args) > 2 else {"type": "empty"})
                    col_bm_idx = tail_start + 19
                    col_bm = get_int(args[col_bm_idx], 0) if len(args) > col_bm_idx else 0
                    set_empty_prop(p1[6], 19, 7)
                    encode_bb_rgba_for_ds3_ps(p1[5], p1[7], args[5] if len(args) > 5 else None, col_bm)
                    if frames > 1 and len(args) > 8 and args[8].get("type") == "int_linear":
                        encode_bb_scalar_or_curve(p1[20], args[8], is_int_zero=True)
                    elif frames > 1:
                        encode_linear64_prop(p1[20], [0.0, eff_life], [0.0, float(frames - 1)], is_int_zero=True)
                    else:
                        set_empty_prop(p1[20], 0, 0)
                    apply_fxr2_tail_to_f2_p2(args, tail_start, f2, p2)
                    summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A20->A603 tex={bb_tex}->{ds3_tex} blend={bb_blend}->{blend} sb={sort_bias:+.1f}")
                elif aid == 70:
                    a604 = copy.deepcopy(tmpl_a604)
                    bb_tex1, bb_tex2 = get_int(args[1], 0), get_int(args[2], 0)
                    bb_tex3 = get_int(args[3], 0) if len(args) > 3 else 0
                    t1 = tpf_remap.get(bb_tex1, bb_tex1) if bb_tex1 > 0 else 0
                    t2 = tpf_remap.get(bb_tex2, bb_tex2) if bb_tex2 > 0 else 0
                    t3 = tpf_remap.get(bb_tex3, bb_tex3) if bb_tex3 > 0 else 0
                    bb_blend = get_int(args[6], 0)
                    blend = BB_TO_DS3_BLEND.get(bb_blend, bb_blend)
                    mf1 = a604.findall("Fields1/FFXField")
                    mf1[0].set("Value", str(get_int(args[5], 1)))
                    mf1[1].set("Value", str(t1))
                    mf1[2].set("Value", str(t2))
                    mf1[3].set("Value", str(t3))
                    mf1[4].set("Value", str(blend))
                    mf1[5].set("Value", "1" if (len(args) > 55 and get_int(args[55], 0) != 0) else "0")
                    mf1[6].set("Value", "1" if (len(args) > 42 and get_int(args[42], 0) != 0) else "0")
                    mf1[7].set("Value", "1")
                    mf1[8].set("Value", "1")
                    mf1[9].set("Value", "0")
                    if len(mf1) > 12:
                        mf1[12].set("Value", "1" if (len(args) > 41 and get_scalar(args[41], -1.0) >= 0.0) else "0")
                    if len(mf1) > 13:
                        mf1[13].set("Value", "1" if (len(args) > 40 and get_int(args[40], 0) != 0) else "0")

                    mf2 = a604.findall("Fields2/FFXField")
                    mp1 = a604.findall("Properties1/FFXProperty")
                    mp2 = a604.findall("Properties2/FFXProperty")
                    for clr_idx in (7, 12, 13, 21, 22, 23, 24, 25, 26, 29, 30, 31, 32, 35, 36, 37, 38):
                        if len(mp1) > clr_idx:
                            set_empty_prop(mp1[clr_idx], 0, 0)
                    for sc_idx in (27, 28, 33, 34, 39, 40):
                        if len(mp1) > sc_idx:
                            set_empty_prop(mp1[sc_idx], 16, 4)
                    encode_bb_scalar_or_curve(mp1[3], args[19])
                    encode_bb_scalar_or_curve(mp1[4], args[20])
                    if len(args) > 27 and args[27].get("type") == "float_random_single":
                        fl_rot = args[27].get("floats", [0.0, 0.0])
                        if abs(fl_rot[0]) > 1e-5 or abs(fl_rot[1]) > 1e-5:
                            encode_float_random_prop(mp1[7], fl_rot[0], fl_rot[1], seed=987654321)
                    col_bm = get_int(args[86], 0) if len(args) > 86 else 0
                    set_empty_prop(mp1[15], 19, 7)
                    encode_bb_rgba_for_ds3_ps(mp1[14], mp1[16], args[22], col_bm, rand_rgba=args[23] if len(args) > 23 else None)
                    for p_idx, a_idx in ((23, 7), (24, 8), (25, 9), (26, 10), (29, 11), (30, 12), (31, 13), (32, 14), (35, 15), (36, 16), (37, 17), (38, 18)):
                        if len(args) > a_idx and len(mp1) > p_idx and _is_nondefault_prop(args[a_idx], 0.0):
                            encode_bb_scalar_or_curve(mp1[p_idx], args[a_idx])
                    for p_idx, a_idx in ((27, 59), (28, 60), (33, 61), (34, 62), (39, 63), (40, 64)):
                        if len(args) > a_idx and len(mp1) > p_idx and _is_nondefault_prop(args[a_idx], 1.0):
                            encode_bb_scalar_or_curve(mp1[p_idx], args[a_idx])
                    apply_fxr2_tail_to_f2_p2(args, 67, mf2, mp2)
                    pos = list(actions_el).index(act)
                    actions_el.remove(act)
                    actions_el.insert(pos, a604)
                    summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A70->A604 tex1={bb_tex1}->{t1} tex2={bb_tex2}->{t2} blend={bb_blend}->{blend} sb={sort_bias:+.1f}")
                elif aid in (61, 108) and tmpl_a605 is not None:
                    a605 = copy.deepcopy(tmpl_a605)
                    mf1 = a605.findall("Fields1/FFXField")
                    mf2 = a605.findall("Fields2/FFXField")
                    mp1 = a605.findall("Properties1/FFXProperty")
                    mp2 = a605.findall("Properties2/FFXProperty")
                    for ci in range(len(mp1)):
                        if ci in (12, 13, 14):
                            set_empty_prop(mp1[ci], 19, 7)
                        elif ci in (0, 1, 2, 7, 9, 11, 21, 23):
                            set_empty_prop(mp1[ci], 16, 4)
                        else:
                            set_empty_prop(mp1[ci], 0, 0)
                    r2d = 180.0 / math.pi
                    tr_has_rot = (
                        tr is not None
                        and any(abs(get_scalar(tr["args"][i], 0.0)) > 1e-4 for i in range(3, min(6, len(tr["args"]))))
                    )
                    if aid == 108:
                        bb_mdl = get_int(args[1], 0) if len(args) > 1 else 0
                        ds3_mdl = flver_remap.get(bb_mdl, bb_mdl)
                        bb_blend = get_int(args[23], 2) if len(args) > 23 else 2
                        blend = BB_TO_DS3_BLEND.get(bb_blend, bb_blend)
                        raw_orient = get_int(args[28], 2) if len(args) > 28 else 2
                        orient = 2 if (raw_orient == 4 and tr_has_rot) else raw_orient
                        mf1[0].set("Value", str(orient))
                        mf1[1].set("Value", str(ds3_mdl))
                        is_compact_108 = (len(args) < 42)
                        if is_compact_108:
                            for fi in (2, 3, 4):
                                _set_num_field_elem(mf1[fi], 1.0, int_if_exact=(0.0, 1.0))
                            mf1[5].set("Value", "0")
                        else:
                            for fi, ai in ((2, 38), (3, 39), (4, 40)):
                                _set_num_field_elem(mf1[fi], get_scalar(args[ai], 1.0), int_if_exact=(0.0, 1.0))
                            mf1[5].set("Value", str(get_int(args[41], 0)))
                        mf1[6].set("Value", str(blend))
                        mf1[7].set("Value", str(get_int(args[17], 1) if len(args) > 17 else 1))
                        mf1[8].set("Value", str(get_int(args[18], 1) if len(args) > 18 else 1))
                        for pi, ai in ((0, 3), (1, 4), (2, 5)):
                            if ai < len(args):
                                encode_bb_scalar_or_curve(mp1[pi], args[ai])
                        for pi, ai in ((3, 14), (4, 15), (5, 16)):
                            if ai < len(args):
                                encode_scaled_scalar_or_curve(mp1[pi], args[ai], r2d)
                        for pi, ai, sc in ((6, 8, r2d), (7, 9, 1.0), (8, 10, r2d), (9, 11, 1.0), (10, 12, r2d), (11, 13, 1.0)):
                            if ai < len(args) and _is_nondefault_prop(args[ai], 0.0 if sc != 1.0 else 1.0):
                                encode_scaled_scalar_or_curve(mp1[pi], args[ai], sc)
                        if len(args) > 6:
                            encode_bb_rgba(mp1[12], args[6])
                        _attach_rgba_random_s8(mp1[14], args[7] if len(args) > 7 else None)
                        if len(args) > 20:
                            encode_bb_scalar_or_curve(mp1[15], args[20], is_int_zero=True)
                        if len(args) > 19:
                            encode_bb_scalar_or_curve(mp1[16], args[19], is_int_zero=True)
                        tail_108 = 38 if is_compact_108 else 62
                        apply_fxr2_tail_to_f2_p2(args, tail_108, mf2, mp2, preserve_f2_end=True)
                        rgba_arg = args[6] if len(args) > 6 else {"type": "empty"}
                        a_mult = get_scalar(args[tail_108 + 1], 1.0) if len(args) > (tail_108 + 1) else 1.0
                    else:  # A61 (71 args)
                        bb_mdl = get_int(args[0], 0)
                        ds3_mdl = flver_remap.get(bb_mdl, bb_mdl)
                        bb_blend = get_int(args[8], 2)
                        blend = BB_TO_DS3_BLEND.get(bb_blend, bb_blend)
                        mf1[0].set("Value", str(get_int(args[21], 2)))
                        mf1[1].set("Value", str(ds3_mdl))
                        for fi, ai in ((2, 4), (3, 5), (4, 6)):
                            _set_num_field_elem(mf1[fi], get_scalar(args[ai], 1.0), int_if_exact=(0.0, 1.0))
                        mf1[5].set("Value", str(get_int(args[7], 0)))
                        mf1[6].set("Value", str(blend))
                        mf1[7].set("Value", str(get_int(args[16], 1)))
                        mf1[8].set("Value", str(get_int(args[17], 1)))
                        for pi, ai in ((0, 1), (1, 2), (2, 3)):
                            encode_bb_scalar_or_curve(mp1[pi], args[ai])
                        if node_rot is not None:
                            nr_args = node_rot["args"]
                            for pi, ai, sc in ((6, 6, r2d), (7, 7, 1.0), (8, 8, r2d), (9, 9, 1.0), (10, 10, r2d), (11, 11, 1.0)):
                                if ai < len(nr_args) and _is_nondefault_prop(nr_args[ai], 0.0 if sc != 1.0 else 1.0):
                                    encode_scaled_scalar_or_curve(mp1[pi], nr_args[ai], sc)
                        encode_bb_rgba(mp1[12], args[9])
                        encode_bb_scalar_or_curve(mp1[15], args[18], is_int_zero=True)
                        encode_bb_scalar_or_curve(mp1[16], args[15], is_int_zero=True)
                        apply_fxr2_tail_to_f2_p2(args, 45, mf2, mp2, preserve_f2_end=True)
                        rgba_arg = args[9]
                        a_mult = get_scalar(args[46], 1.0) if len(args) > 46 else 1.0

                    # Fold rotation-only A36 into A605 P1[3..5] for spawner_child models
                    if node_kind == "spawner_child" and is_rot_only_a36(rand_tr):
                        rargs = rand_tr["args"]
                        for ax in range(3):
                            base_ax = get_scalar(args[14 + ax], 0.0) * r2d if aid == 108 else 0.0
                            ang = get_scalar(rargs[3 + ax], 0.0) if 3 + ax < len(rargs) else 0.0
                            pct = get_scalar(rargs[9 + ax], 0.0) if 9 + ax < len(rargs) else 0.0
                            span = abs(ang) * (pct / 100.0)
                            if span > 1e-5:
                                encode_float_random_prop(mp1[3 + ax], base_ax + ang - span, base_ax + ang + span, seed=1560486730 + ax)
                            elif abs(ang) > 1e-5:
                                set_scalar_float_prop(mp1[3 + ax], base_ax + ang)

                    # Transparent/additive A605 F1[11..12] depth/cull flags matching vanilla DS3
                    if rgba_arg.get("type") == "rgba_linear" and rgba_arg.get("values"):
                        max_a = max(float(c[3]) for c in rgba_arg["values"]) * a_mult
                    elif rgba_arg.get("type") == "rgba":
                        max_a = float(rgba_arg["val"][3]) * a_mult
                    else:
                        max_a = a_mult
                    if len(mf1) > 12:
                        if blend in (0, 3, 4, 5, 7) or (blend == 2 and max_a < 0.5):
                            mf1[11].set("Value", "0")
                            mf1[12].set("Value", "0")
                        elif blend == 2:
                            mf1[11].set("Value", "0")
                            mf1[12].set("Value", "1")
                    pos = list(actions_el).index(act)
                    actions_el.remove(act)
                    actions_el.insert(pos, a605)
                    summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A{aid}->A605 model={bb_mdl}->{ds3_mdl} blend={bb_blend}->{blend}")
                elif aid == 43 and tmpl_a607 is not None:
                    a607 = copy.deepcopy(tmpl_a607)
                    mf1 = a607.findall("Fields1/FFXField")
                    mf2 = a607.findall("Fields2/FFXField")
                    mp1 = a607.findall("Properties1/FFXProperty")
                    mp2 = a607.findall("Properties2/FFXProperty")
                    for ci in range(len(mp1)):
                        if ci in (6, 7):
                            set_empty_prop(mp1[ci], 19, 7)
                        elif ci in (4, 5, 9, 10, 11):
                            set_empty_prop(mp1[ci], 16, 4)
                        else:
                            set_empty_prop(mp1[ci], 0, 0)
                    bb_t1 = get_int(args[14], 0)
                    bb_t2 = get_int(args[18], 0)
                    t1 = tpf_remap.get(bb_t1, bb_t1) if bb_t1 > 0 else 0
                    t2 = tpf_remap.get(bb_t2, bb_t2) if bb_t2 > 0 else 0
                    bb_blend = get_int(args[17], 0)
                    blend = 0 if bb_blend == 0 else BB_TO_DS3_BLEND.get(bb_blend, bb_blend)
                    mf1[0].set("Value", str(get_int(args[0], 1)))
                    mf1[1].set("Value", str(get_int(args[1], 0)))
                    mf1[2].set("Value", str(get_int(args[2], 1)))
                    mf1[4].set("Value", str(t1))
                    mf1[5].set("Value", str(t2))
                    mf1[6].set("Value", str(blend))
                    for fi, ai in ((7, 3), (8, 4), (9, 5)):
                        _set_num_field_elem(mf1[fi], get_scalar(args[ai], 1.0), int_if_exact=(0.0, 1.0))
                    encode_bb_scalar_or_curve(mp1[3], args[6])
                    encode_bb_scalar_or_curve(mp1[4], args[7])
                    encode_bb_scalar_or_curve(mp1[5], args[8])
                    encode_bb_rgba(mp1[6], args[16])
                    encode_bb_scalar_or_curve(mp1[8], args[9])
                    for pi, ai in ((9, 10), (10, 11)):
                        if len(args) > ai and _is_nondefault_prop(args[ai], 1.0):
                            encode_bb_scalar_or_curve(mp1[pi], args[ai])
                    for pi, ai in ((14, 12), (15, 13)):
                        if len(args) > ai and len(mp1) > pi and _is_nondefault_prop(args[ai], 0.0):
                            encode_bb_scalar_or_curve(mp1[pi], args[ai])
                    if len(mp2) > 0:
                        if len(args) > 20 and args[20].get("type") != "empty":
                            encode_bb_scalar_or_curve(mp2[0], args[20])
                        else:
                            set_scalar_float_prop(mp2[0], 1.0)
                    if len(mp2) > 1:
                        set_scalar_float_prop(mp2[1], 1.0)
                    if len(mf2) > 27:
                        mf2[27].set(f"{{{XSI_NS}}}type", "FFXFieldInt")
                        mf2[27].set("Value", "0")
                    pos = list(actions_el).index(act)
                    actions_el.remove(act)
                    actions_el.insert(pos, a607)
                    summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A43->A607 tex1={bb_t1}->{t1} tex2={bb_t2}->{t2} blend={bb_blend}->{blend}")
                elif aid == 107 and tmpl_a608 is not None:
                    a608 = copy.deepcopy(tmpl_a608)
                    mf1 = a608.findall("Fields1/FFXField")
                    mf2 = a608.findall("Fields2/FFXField")
                    mp1 = a608.findall("Properties1/FFXProperty")
                    mp2 = a608.findall("Properties2/FFXProperty")
                    bb_blend = get_int(args[0], 4)
                    blend = BB_TO_DS3_BLEND.get(bb_blend, bb_blend)
                    bb_tex = get_int(args[2], 0)
                    ds3_tex = tpf_remap.get(bb_tex, bb_tex) if bb_tex > 0 else 0
                    mf1[0].set("Value", str(blend))
                    mf1[1].set("Value", str(ds3_tex))
                    mf1[3].set("Value", str(get_int(args[7], 1)))
                    encode_bb_scalar_or_curve(mp1[3], args[3])
                    encode_bb_scalar_or_curve(mp1[4], args[4])
                    encode_bb_rgba(mp1[5], args[5])
                    encode_bb_scalar_or_curve(mp1[7], args[6])
                    apply_fxr2_tail_to_f2_p2(args, 21, mf2, mp2)
                    pos = list(actions_el).index(act)
                    actions_el.remove(act)
                    actions_el.insert(pos, a608)
                    summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A107->A608 tex={bb_tex}->{ds3_tex} blend={bb_blend}->{blend}")
                elif aid == 40 and tmpl_a606 is not None:
                    a606 = copy.deepcopy(tmpl_a606)
                    mf1 = a606.findall("Fields1/FFXField")
                    mf2 = a606.findall("Fields2/FFXField")
                    mp1 = a606.findall("Properties1/FFXProperty")
                    mp2 = a606.findall("Properties2/FFXProperty")
                    for ci in range(len(mp1)):
                        if ci in (4, 5, 6):
                            set_empty_prop(mp1[ci], 19, 7)
                        elif ci in (1, 10):
                            set_empty_prop(mp1[ci], 16, 4)
                        else:
                            set_empty_prop(mp1[ci], 0, 0)
                    bb_t1, bb_t2 = get_int(args[0], 0), get_int(args[1], 0)
                    t1 = tpf_remap.get(bb_t1, bb_t1) if bb_t1 > 0 else 0
                    t2 = tpf_remap.get(bb_t2, bb_t2) if bb_t2 > 0 else 0
                    bb_blend = get_int(args[6], 4)
                    blend = BB_TO_DS3_BLEND.get(bb_blend, bb_blend)
                    mf1[0].set("Value", str(get_int(args[11], 4)))
                    mf1[1].set("Value", str(t1))
                    mf1[2].set("Value", str(t2))
                    mf1[3].set("Value", str(blend))
                    _set_num_field_elem(mf1[5], get_scalar(args[10], 0.5), int_if_exact=(0.0, 1.0))
                    mf1[11].set("Value", str(get_int(args[2], 1)))
                    encode_bb_scalar_or_curve(mp1[0], args[7])
                    encode_bb_scalar_or_curve(mp1[1], args[8])
                    encode_bb_scalar_or_curve(mp1[2], args[13])
                    encode_bb_scalar_or_curve(mp1[3], args[14])
                    encode_bb_rgba(mp1[4], args[16])
                    _attach_rgba_random_s8(mp1[6], args[17] if len(args) > 17 else None)
                    encode_bb_scalar_or_curve(mp1[9], args[3], is_int_zero=True)
                    set_scalar_float_prop(mp1[13], get_scalar(args[18], -1.0))
                    apply_fxr2_tail_to_f2_p2(args, 44, mf2, mp2)
                    pos = list(actions_el).index(act)
                    actions_el.remove(act)
                    actions_el.insert(pos, a606)
                    summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A40->A606 tex1={bb_t1}->{t1} blend={bb_blend}->{blend}")
                elif aid == 10000 and tmpl_a10000 is not None:
                    a10k = copy.deepcopy(tmpl_a10000)
                    mf1 = a10k.findall("Fields1/FFXField")
                    mf2 = a10k.findall("Fields2/FFXField")
                    mp1 = a10k.findall("Properties1/FFXProperty")
                    mp2 = a10k.findall("Properties2/FFXProperty")
                    bb_t1 = get_int(args[2], 0)
                    bb_t2 = get_int(args[205], 0) if len(args) > 205 else 0
                    t1 = tpf_remap.get(bb_t1, bb_t1) if bb_t1 > 0 else 0
                    t2 = tpf_remap.get(bb_t2, bb_t2) if bb_t2 > 0 else 0
                    bb_blend = get_int(args[149], 4) if len(args) > 149 else 4
                    blend = BB_TO_DS3_BLEND.get(bb_blend, bb_blend)
                    mf1[0].set("Value", str(get_int(args[1], 100)))
                    mf1[1].set("Value", str(t1))
                    mf1[2].set("Value", str(t2))
                    mf1[4].set("Value", "3")
                    if len(mf1) > 5 and len(args) > 6:
                        mf1[5].set("Value", str(get_int(args[6], 0)))
                    for fi, ai in ((6, 7), (7, 8), (8, 9), (12, 13), (13, 14), (14, 15), (15, 16), (16, 17), (17, 18)):
                        if fi < len(mf1) and ai < len(args):
                            _set_num_field_elem(mf1[fi], get_scalar(args[ai], 0.0), int_if_exact=(0.0, 1.0))
                    emit_dur = get_int(args[20], -1) if len(args) > 20 else -1
                    if len(mf1) > 18:
                        mf1[18].set("Value", str(emit_dur))
                    if len(mf1) > 19:
                        mf1[19].set("Value", "0" if emit_dur < 0 else "1")
                    if len(mf1) > 21 and len(args) > 26:
                        mf1[21].set("Value", str(get_int(args[26], 100)))
                    if len(mf1) > 22 and len(args) > 27:
                        mf1[22].set("Value", str(get_int(args[27], 10)))
                    for fi, ai in ((25, 34), (26, 35), (27, 36), (31, 41), (32, 42), (33, 43)):
                        if fi < len(mf1) and ai < len(args):
                            mf1[fi].set("Value", str(get_int(args[ai], 0)))
                    for fi, ai in (
                        (44, 56), (45, 57), (46, 58), (47, 59), (48, 60), (49, 61), (50, 62), (51, 63),
                        (71, 104), (72, 105), (73, 106), (74, 107), (75, 108), (76, 109), (77, 110), (78, 111), (79, 112),
                        (80, 113), (81, 114), (82, 115), (95, 137), (96, 138),
                    ):
                        if fi < len(mf1) and ai < len(args):
                            _set_num_field_elem(mf1[fi], get_scalar(args[ai], 0.0), int_if_exact=(0.0, 1.0))
                    if len(mf1) > 60 and len(args) > 82:
                        ang_rng = get_scalar(args[82], 180.0) - get_scalar(args[79], -180.0)
                        _set_num_field_elem(mf1[60], ang_rng, int_if_exact=(0.0, 1.0))
                    if len(mf1) > 70 and len(args) > 103:
                        mf1[70].set("Value", str(get_int(args[103], 1)))
                    if len(mf1) > 105 and len(args) > 149:
                        mf1[105].set("Value", str(blend))
                    for fi, ai in ((106, 150), (107, 151), (108, 152), (110, 154), (111, 156), (112, 157)):
                        if fi < len(mf1) and ai < len(args):
                            mf1[fi].set("Value", str(get_int(args[ai], 0)))
                    for fi, ai in (
                        (117, 163), (118, 164), (119, 165), (120, 166), (121, 167),
                        (122, 168), (123, 169), (124, 170), (125, 171), (126, 172),
                        (128, 174), (129, 175), (130, 176), (131, 177),
                    ):
                        if fi < len(mf1) and ai < len(args):
                            _set_num_field_elem(mf1[fi], get_scalar(args[ai], 0.0), int_if_exact=(0.0, 1.0))
                    for fi, ai in ((146, 191), (147, 193), (148, 194)):
                        if fi < len(mf1) and ai < len(args):
                            mf1[fi].set("Value", str(get_int(args[ai], 1)))
                    for fi, ai in ((149, 195), (150, 196)):
                        if fi < len(mf1) and ai < len(args):
                            _set_num_field_elem(mf1[fi], get_scalar(args[ai], 0.0), int_if_exact=(0.0, 1.0))
                    prop_map = (
                        (0, 23), (1, 24), (2, 25), (3, 64), (4, 65), (5, 66),
                        (6, 93), (7, 94), (8, 95), (9, 123), (10, 124), (11, 125),
                        (12, 133), (14, 148), (15, 155), (16, 181), (17, 182),
                        (18, 190), (19, 192), (20, 201),
                    )
                    for pi, ai in prop_map:
                        if pi < len(mp1) and ai < len(args):
                            if _is_nondefault_prop(args[ai], 0.0):
                                encode_bb_scalar_or_curve(mp1[pi], args[ai], is_int_zero=(pi == 15))
                            else:
                                set_empty_prop(mp1[pi], 0, 0)
                    if len(mp1) > 13 and len(args) > 136:
                        encode_bb_rgba(mp1[13], args[136])
                    if len(args) >= 215:
                        if len(mf2) > 2:
                            mf2[2].set("Value", str(get_int(args[207], 8)))
                        if len(mf2) > 4:
                            mf2[4].set("Value", "1" if get_int(args[210], 0) != 0 else "0")
                        for i, fi in enumerate((5, 6, 7, 8)):
                            if len(mf2) > fi and len(args) > 211 + i:
                                mf2[fi].set(f"{{{XSI_NS}}}type", "FFXFieldFloat")
                                mf2[fi].set("Value", str(get_scalar(args[211 + i], 1.0)))
                    pos = list(actions_el).index(act)
                    actions_el.remove(act)
                    actions_el.insert(pos, a10k)
                    summary.append(f"[{out_idx:02d}/bb{orig_idx:02d}] A10000->A10000 cnt={get_int(args[1],100)} tex1={bb_t1}->{t1} blend={bb_blend}->{blend}")
        assert len(actions_el.findall("FFXActionCall")) == 13, f"EB=1004 must have 13 slots, got {len(actions_el.findall('FFXActionCall'))}"
        eas_el.append(ba)

    raw_bytes = fxr3_codec.compile_xml_element(skel_root)
    rt_fxr = fxr3_codec.read_fxr3(raw_bytes)
    val_res = fxr3_codec.validate_fxr3(rt_fxr)
    raw_xml = ET.tostring(skel_root, encoding="unicode")
    return {
        "bytes": raw_bytes,
        "size": len(raw_bytes),
        "layers": len(summary),
        "val": val_res,
        "summary": summary,
        "xml_root": skel_root,
        "raw_xml": raw_xml,
        "fxr": rt_fxr,
        "bb_layers": layers,
    }


def translate_fxr2_to_fxr3(
    bb_fxr_path: Path,
    ds3_id: int,
    out_fxr_path: Path,
    tpf_remap: dict[int, int] | None = None,
    fxr_id_remap: dict[int, int] | None = None,
    flver_remap: dict[int, int] | None = None,
    sound_remap: dict[int, int] | None = None,
) -> dict:
    res = translate_fxr2_bytes(
        bb_fxr_path.read_bytes(),
        ds3_id,
        tpf_remap=tpf_remap,
        fxr_id_remap=fxr_id_remap,
        flver_remap=flver_remap,
        sound_remap=sound_remap,
    )
    out_fxr_path.parent.mkdir(parents=True, exist_ok=True)
    out_fxr_path.write_bytes(res["bytes"])
    return res
