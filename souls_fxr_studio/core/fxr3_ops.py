"""Pure-Python FXR3 inspection, JSON serialization, and global transformation ops."""

from __future__ import annotations

import colorsys
import copy
from typing import Any

from .fxr3_codec import (
    FFXActionCall,
    FFXEffectCallA,
    FFXEffectCallB,
    FFXField,
    FFXProperty,
    FFXState,
    FFXTransition,
    FXR3File,
    Section8,
    Section9,
    Section10,
)

RENDER_AIDS = {603, 604, 605, 606, 607, 608, 609, 10000, 10003, 132}

TEXTURE_SLOTS: dict[int, tuple[int, ...]] = {
    603: (1,),
    604: (1, 2),
    606: (1,),
    607: (4, 5),
    608: (1,),
    10000: (1, 2),
    10003: (0,),
}
MODEL_SLOTS: dict[int, tuple[int, ...]] = {605: (1,)}
SOUND_SLOTS: dict[int, tuple[int, ...]] = {75: (0,)}
SUB_FXR_SLOTS: dict[int, tuple[int, ...]] = {132: (0,)}

COLOR_PROP_SLOTS: dict[int, tuple[int, ...]] = {
    603: (5, 6, 7),
    604: (14, 15, 16, 17, 18, 19),
    605: (12, 13, 14),
    606: (4, 5, 6),
    607: (6, 7),
    608: (5, 6),
    609: (0, 1),
    10000: (13,),
    10003: (2, 3, 4),
}

BLOOM_AIDS = {603, 604, 605, 606, 607, 608, 10000}


def _fval(f: FFXField) -> float:
    return float(f.value)


def _set_fnum(f: FFXField, v: float, keep_int_zero: bool = False) -> None:
    if keep_int_zero and abs(v) < 1e-7:
        f.is_float = False
        f.value = 0
    else:
        f.is_float = True
        f.value = float(v)


def _hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    h = (hex_color or "#ffffff").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return (1.0, 1.0, 1.0)
    try:
        return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)
    except ValueError:
        return (1.0, 1.0, 1.0)


def _rgb01_to_hex(r: float, g: float, b: float) -> str:
    ri = max(0, min(255, round(r * 255.0)))
    gi = max(0, min(255, round(g * 255.0)))
    bi = max(0, min(255, round(b * 255.0)))
    return f"#{ri:02x}{gi:02x}{bi:02x}"


# --- Lossless FXR3File <-> JSON dict ---

def _field_to_dict(f: FFXField) -> dict[str, Any]:
    return {"f": float(f.value)} if f.is_float else {"i": int(f.value)}


def _dict_to_field(d: dict[str, Any]) -> FFXField:
    if "f" in d:
        return FFXField(True, float(d["f"]))
    return FFXField(False, int(d.get("i", 0)))


def _s9_to_dict(s9: Section9) -> dict[str, Any]:
    return {"unk00": s9.unk00, "unk04": s9.unk04, "fields": [_field_to_dict(f) for f in s9.fields]}


def _dict_to_s9(d: dict[str, Any]) -> Section9:
    return Section9(
        unk00=int(d.get("unk00", 0)),
        unk04=int(d.get("unk04", 0)),
        fields=[_dict_to_field(x) for x in d.get("fields", [])],
    )


def _s8_to_dict(s8: Section8) -> dict[str, Any]:
    return {
        "unk00": s8.unk00,
        "unk04": s8.unk04,
        "fields": [_field_to_dict(f) for f in s8.fields],
        "section9s": [_s9_to_dict(x) for x in s8.section9s],
    }


def _dict_to_s8(d: dict[str, Any]) -> Section8:
    return Section8(
        unk00=int(d.get("unk00", 0)),
        unk04=int(d.get("unk04", 0)),
        fields=[_dict_to_field(x) for x in d.get("fields", [])],
        section9s=[_dict_to_s9(x) for x in d.get("section9s", [])],
    )


def _prop_to_dict(p: FFXProperty) -> dict[str, Any]:
    return {
        "type_enum_a": p.type_enum_a,
        "type_enum_b": p.type_enum_b,
        "fields": [_field_to_dict(f) for f in p.fields],
        "section8s": [_s8_to_dict(x) for x in p.section8s],
    }


def _dict_to_prop(d: dict[str, Any]) -> FFXProperty:
    return FFXProperty(
        type_enum_a=int(d.get("type_enum_a", 0)),
        type_enum_b=int(d.get("type_enum_b", 0)),
        fields=[_dict_to_field(x) for x in d.get("fields", [])],
        section8s=[_dict_to_s8(x) for x in d.get("section8s", [])],
    )


def _act_to_dict(a: FFXActionCall) -> dict[str, Any]:
    return {
        "action_id": a.action_id,
        "unk02": a.unk02,
        "unk03": a.unk03,
        "unk04": a.unk04,
        "properties1": [_prop_to_dict(p) for p in a.properties1],
        "properties2": [_prop_to_dict(p) for p in a.properties2],
        "section10s": [{"fields": [_field_to_dict(f) for f in s.fields]} for s in a.section10s],
        "fields1": [_field_to_dict(f) for f in a.fields1],
        "fields2": [_field_to_dict(f) for f in a.fields2],
    }


def _dict_to_act(d: dict[str, Any]) -> FFXActionCall:
    return FFXActionCall(
        action_id=int(d.get("action_id", 0)),
        unk02=bool(d.get("unk02", False)),
        unk03=bool(d.get("unk03", True)),
        unk04=int(d.get("unk04", 0)),
        properties1=[_dict_to_prop(p) for p in d.get("properties1", [])],
        properties2=[_dict_to_prop(p) for p in d.get("properties2", [])],
        section10s=[Section10(fields=[_dict_to_field(f) for f in s.get("fields", [])]) for s in d.get("section10s", [])],
        fields1=[_dict_to_field(f) for f in d.get("fields1", [])],
        fields2=[_dict_to_field(f) for f in d.get("fields2", [])],
    )


def _eb_to_dict(eb: FFXEffectCallB) -> dict[str, Any]:
    return {"effect_id": eb.effect_id, "actions": [_act_to_dict(a) for a in eb.actions]}


def _dict_to_eb(d: dict[str, Any]) -> FFXEffectCallB:
    return FFXEffectCallB(
        effect_id=int(d.get("effect_id", 0)),
        actions=[_dict_to_act(a) for a in d.get("actions", [])],
    )


def _ea_to_dict(ea: FFXEffectCallA) -> dict[str, Any]:
    return {
        "effect_id": ea.effect_id,
        "actions": [_act_to_dict(a) for a in ea.actions],
        "effect_bs": [_eb_to_dict(b) for b in ea.effect_bs],
        "effect_as": [_ea_to_dict(c) for c in ea.effect_as],
    }


def _dict_to_ea(d: dict[str, Any]) -> FFXEffectCallA:
    return FFXEffectCallA(
        effect_id=int(d.get("effect_id", 0)),
        actions=[_dict_to_act(a) for a in d.get("actions", [])],
        effect_bs=[_dict_to_eb(b) for b in d.get("effect_bs", [])],
        effect_as=[_dict_to_ea(c) for c in d.get("effect_as", [])],
    )


def fxr3_to_dict(fxr: FXR3File) -> dict[str, Any]:
    out: dict[str, Any] = {
        "version": fxr.version,
        "fxr_id": fxr.fxr_id,
        "states": [
            {
                "transitions": [
                    {
                        "target_state_index": t.target_state_index,
                        "unk10": t.unk10,
                        "unk38": t.unk38,
                        "section11_data1": t.section11_data1,
                        "section11_data2": t.section11_data2,
                        "op_id": t.op_id,
                    }
                    for t in st.transitions
                ]
            }
            for st in fxr.states
        ],
        "root_effect_call": _ea_to_dict(fxr.root_effect_call),
    }
    if fxr.version == 5:
        out["section12s"] = list(fxr.section12s)
        out["section13s"] = list(fxr.section13s)
        out["section14s"] = list(fxr.section14s)
    return out


def dict_to_fxr3(d: dict[str, Any]) -> FXR3File:
    states = [
        FFXState(
            transitions=[
                FFXTransition(
                    target_state_index=int(t.get("target_state_index", -1)),
                    unk10=int(t.get("unk10", 16842748)),
                    unk38=int(t.get("unk38", 16842749)),
                    section11_data1=int(t.get("section11_data1", 1065353216)),
                    section11_data2=int(t.get("section11_data2", 0)),
                    op_id=int(t.get("op_id", 11)),
                )
                for t in st.get("transitions", [])
            ]
        )
        for st in d.get("states", [])
    ]
    return FXR3File(
        version=int(d.get("version", 4)),
        fxr_id=int(d.get("fxr_id", 0)),
        states=states,
        root_effect_call=_dict_to_ea(d.get("root_effect_call", {"effect_id": 2000})),
        section12s=[int(x) for x in d.get("section12s", [])],
        section13s=[int(x) for x in d.get("section13s", [])],
        section14s=[int(x) for x in d.get("section14s", [])],
    )


# --- Layer enumeration matching server._parse_ds3_layers ---

def _iter_render_ebs(fxr: FXR3File):
    idx = 0

    def _walk(ea: FFXEffectCallA):
        nonlocal idx
        for eb in ea.effect_bs:
            if eb.effect_id == 1004:
                r_act = next((a for a in eb.actions if a.action_id in RENDER_AIDS), None)
                if r_act is not None:
                    yield idx, ea, eb, r_act
                    idx += 1
            else:
                for a in eb.actions:
                    if a.action_id in RENDER_AIDS:
                        yield idx, ea, eb, a
                        idx += 1
                        break
        for c in ea.effect_as:
            yield from _walk(c)

    yield from _walk(fxr.root_effect_call)


def _read_rgba_samples(p: FFXProperty) -> list[list[float]]:
    ta = p.type_enum_a
    fs = p.fields
    if ta == 35 and len(fs) >= 4:
        return [[_fval(fs[i]) for i in range(4)]]
    if ta == 67 and len(fs) >= 14:
        n = int(fs[0].value)
        base = 9 + n
        out = []
        for i in range(n):
            off = base + i * 4
            if off + 3 < len(fs):
                out.append([_fval(fs[off + k]) for k in range(4)])
        return out
    if ta == 99 and len(fs) >= 14:
        n = int(fs[0].value)
        base = 9 + n
        out = []
        for i in range(n):
            off = base + i * 4
            if off + 3 < len(fs):
                out.append([_fval(fs[off + k]) for k in range(4)])
        return out
    return []


def inspect_fxr3(fxr: FXR3File, action_names: dict[int, str] | None = None) -> dict[str, Any]:
    anames = action_names or {}
    res_map: dict[tuple[str, int], set[int]] = {}
    res_uses: dict[tuple[str, int], int] = {}
    swatches_seen: dict[str, dict[str, Any]] = {}

    ea_count = 0
    eb_count = 0
    eb1004_count = 0
    action_count = 0
    layer_counter = 0

    def _add_res(rtype: str, rid: int, lidx: int) -> None:
        if rid <= 0:
            return
        key = (rtype, rid)
        res_uses[key] = res_uses.get(key, 0) + 1
        res_map.setdefault(key, set()).add(lidx)

    def _add_swatch(rgba: list[float], lidx: int, src: str) -> None:
        r, g, b, a = rgba
        if max(r, g, b) < 1e-4 or a < 1e-4:
            return
        hx = _rgb01_to_hex(min(1.0, r), min(1.0, g), min(1.0, b))
        if hx not in swatches_seen:
            swatches_seen[hx] = {"hex": hx, "rgba": [round(x, 4) for x in rgba], "layer_idx": lidx, "source": src}

    def _walk_tree(ea: FFXEffectCallA, path: str) -> dict[str, Any]:
        nonlocal ea_count, eb_count, eb1004_count, action_count, layer_counter
        ea_count += 1
        node_acts = []
        for a in ea.actions:
            action_count += 1
            if a.action_id != 0:
                node_acts.append({"aid": a.action_id, "name": anames.get(a.action_id, f"A{a.action_id}")})

        eb_id = ea.effect_bs[0].effect_id if ea.effect_bs else None
        layer_idx = None
        render_aid = None

        for eb in ea.effect_bs:
            eb_count += 1
            if eb.effect_id == 1004:
                eb1004_count += 1
            r_act = next((a for a in eb.actions if a.action_id in RENDER_AIDS), None)
            if r_act is not None:
                layer_idx = layer_counter
                render_aid = r_act.action_id
                layer_counter += 1
            cur_lidx = layer_idx if layer_idx is not None else -1

            for a in eb.actions:
                action_count += 1
                if a.action_id != 0:
                    node_acts.append({"aid": a.action_id, "name": anames.get(a.action_id, f"A{a.action_id}")})
                aid = a.action_id
                for idx_f in TEXTURE_SLOTS.get(aid, ()):
                    if idx_f < len(a.fields1):
                        _add_res("texture", int(a.fields1[idx_f].value), cur_lidx)
                for idx_f in MODEL_SLOTS.get(aid, ()):
                    if idx_f < len(a.fields1):
                        _add_res("model", int(a.fields1[idx_f].value), cur_lidx)
                for idx_f in SOUND_SLOTS.get(aid, ()):
                    if idx_f < len(a.fields1):
                        _add_res("sound", int(a.fields1[idx_f].value), cur_lidx)
                for idx_f in SUB_FXR_SLOTS.get(aid, ()):
                    if idx_f < len(a.fields1):
                        _add_res("sub_fxr", int(a.fields1[idx_f].value), cur_lidx)

                if aid in COLOR_PROP_SLOTS:
                    for pi in COLOR_PROP_SLOTS[aid]:
                        if pi < len(a.properties1):
                            for rgba in _read_rgba_samples(a.properties1[pi]):
                                _add_swatch(rgba, cur_lidx, f"A{aid}.P1[{pi}]")
                if aid in BLOOM_AIDS and len(a.fields2) > 7 and int(a.fields2[4].value) == 1:
                    _add_swatch(
                        [_fval(a.fields2[5]), _fval(a.fields2[6]), _fval(a.fields2[7]), 1.0],
                        cur_lidx,
                        f"A{aid}.Bloom",
                    )

        children = [_walk_tree(c, f"{path}/{i}") for i, c in enumerate(ea.effect_as)]
        if path == "root":
            kind = "root"
            label = f"Root EA={ea.effect_id}"
        elif layer_idx is not None:
            kind = "layer"
            rname = anames.get(render_aid, f"A{render_aid}") if render_aid is not None else "EB"
            label = f"L{layer_idx:02d} · {rname} ({render_aid})"
        elif eb_id == 1002:
            kind = "state_group"
            label = f"Group EA={ea.effect_id} (EB=1002)"
        else:
            kind = "container"
            label = f"Node EA={ea.effect_id}"

        return {
            "id": path,
            "kind": kind,
            "effect_id": ea.effect_id,
            "eb_id": eb_id,
            "layer_idx": layer_idx,
            "render_aid": render_aid,
            "label": label,
            "actions": node_acts,
            "children": children,
        }

    tree = _walk_tree(fxr.root_effect_call, "root")
    resources = [
        {
            "type": rtype,
            "id": rid,
            "uses": res_uses[(rtype, rid)],
            "layers": sorted(x for x in lset if x >= 0),
        }
        for (rtype, rid), lset in sorted(res_map.items(), key=lambda kv: (kv[0][0], kv[0][1]))
    ]

    return {
        "summary": {
            "fxr_id": fxr.fxr_id,
            "version": fxr.version,
            "states_count": len(fxr.states),
            "ea_count": ea_count,
            "eb_count": eb_count,
            "eb1004_count": eb1004_count,
            "render_layer_count": layer_counter,
            "action_count": action_count,
        },
        "resources": resources,
        "swatches": list(swatches_seen.values())[:24],
        "tree": tree,
    }


# --- Property-level transforms ---

def _transform_rgba_tuple(
    r: float,
    g: float,
    b: float,
    a: float,
    mode: str,
    target_rgb: tuple[float, float, float],
    hue_shift_deg: float,
    sat_mult: float,
    val_mult: float,
    alpha_mult: float,
) -> tuple[float, float, float, float]:
    na = max(0.0, a * alpha_mult)
    if mode == "tint":
        return (
            max(0.0, r * target_rgb[0] * val_mult),
            max(0.0, g * target_rgb[1] * val_mult),
            max(0.0, b * target_rgb[2] * val_mult),
            na,
        )
    peak = max(r, g, b, 1.0)
    h, s, v = colorsys.rgb_to_hsv(max(0.0, r) / peak, max(0.0, g) / peak, max(0.0, b) / peak)
    v_hdr = v * peak
    if mode == "replace":
        th, ts, _tv = colorsys.rgb_to_hsv(*target_rgb)
        nh = th
        ns = max(0.0, min(1.0, ts * sat_mult))
        nv = max(0.0, v_hdr * val_mult)
    else:  # shift
        nh = (h + (hue_shift_deg / 360.0)) % 1.0
        ns = max(0.0, min(1.0, s * sat_mult))
        nv = max(0.0, v_hdr * val_mult)
    nr, ng, nb = colorsys.hsv_to_rgb(nh, ns, 1.0)
    return (nr * nv, ng * nv, nb * nv, na)


def _transform_rgba_prop(
    p: FFXProperty,
    mode: str,
    target_rgb: tuple[float, float, float],
    hue_shift_deg: float,
    sat_mult: float,
    val_mult: float,
    alpha_mult: float,
) -> bool:
    ta = p.type_enum_a
    fs = p.fields
    if ta == 35 and len(fs) >= 4:
        nr, ng, nb, na = _transform_rgba_tuple(
            _fval(fs[0]), _fval(fs[1]), _fval(fs[2]), _fval(fs[3]),
            mode, target_rgb, hue_shift_deg, sat_mult, val_mult, alpha_mult,
        )
        for i, val in enumerate((nr, ng, nb, na)):
            _set_fnum(fs[i], val)
        return True

    if ta in (67, 99) and len(fs) >= 14:
        n = int(fs[0].value)
        base = 9 + n
        if base + 4 * n > len(fs):
            return False
        cols = []
        for i in range(n):
            off = base + i * 4
            c = _transform_rgba_tuple(
                _fval(fs[off]), _fval(fs[off + 1]), _fval(fs[off + 2]), _fval(fs[off + 3]),
                mode, target_rgb, hue_shift_deg, sat_mult, val_mult, alpha_mult,
            )
            cols.append(c)
            for k in range(4):
                _set_fnum(fs[off + k], c[k])
        for k in range(4):
            _set_fnum(fs[1 + k], min(c[k] for c in cols))
            _set_fnum(fs[5 + k], max(c[k] for c in cols))
        return True
    return False


def _scale_scalar_prop(p: FFXProperty, factor: float) -> bool:
    ta = p.type_enum_a
    fs = p.fields
    changed = False
    if ta == 32 and len(fs) >= 1:
        _set_fnum(fs[0], _fval(fs[0]) * factor)
        changed = True
    elif ta == 64 and len(fs) >= 5:
        n = int(fs[0].value)
        if 3 + 2 * n <= len(fs):
            vals = [_fval(fs[3 + n + i]) * factor for i in range(n)]
            for i, v in enumerate(vals):
                _set_fnum(fs[3 + n + i], v)
            _set_fnum(fs[1], min(vals))
            _set_fnum(fs[2], max(vals))
            changed = True
    elif ta == 80 and len(fs) >= 5:
        n = int(fs[0].value)
        if 3 + 4 * n <= len(fs):
            vals = [_fval(fs[3 + n + i]) * factor for i in range(n)]
            for i in range(n):
                _set_fnum(fs[3 + n + i], vals[i])
                _set_fnum(fs[3 + 2 * n + i], _fval(fs[3 + 2 * n + i]) * factor)
                _set_fnum(fs[3 + 3 * n + i], _fval(fs[3 + 3 * n + i]) * factor)
            _set_fnum(fs[1], min(vals))
            _set_fnum(fs[2], max(vals))
            changed = True
    for s8 in p.section8s:
        if s8.unk00 == 53328 and len(s8.fields) >= 2:
            _set_fnum(s8.fields[1], _fval(s8.fields[1]) * factor)
            changed = True
    return changed


def _retime_prop_timestamps(p: FFXProperty, time_scale: float) -> bool:
    ta = p.type_enum_a
    fs = p.fields
    if ta in (64, 80) and len(fs) >= 5:
        n = int(fs[0].value)
        if 3 + n <= len(fs):
            for i in range(n):
                _set_fnum(fs[3 + i], _fval(fs[3 + i]) * time_scale)
            return True
    if ta in (67, 99) and len(fs) >= 14:
        n = int(fs[0].value)
        if 9 + n <= len(fs):
            for i in range(n):
                _set_fnum(fs[9 + i], _fval(fs[9 + i]) * time_scale)
            return True
    return False


# --- Public global operations ---

def recolor_fxr3(
    fxr: FXR3File,
    mode: str = "replace",
    hex_color: str = "#ff8800",
    hue_shift: float = 0.0,
    sat_mult: float = 1.0,
    val_mult: float = 1.0,
    alpha_mult: float = 1.0,
    include_bloom: bool = True,
    include_lights: bool = True,
    layer_idxs: list[int] | None = None,
) -> tuple[FXR3File, int]:
    out = copy.deepcopy(fxr)
    target_rgb = _hex_to_rgb01(hex_color)
    sel = set(layer_idxs) if layer_idxs is not None else None
    changed = 0

    for lidx, _ea, eb, _r_act in _iter_render_ebs(out):
        if sel is not None and lidx not in sel:
            continue
        for a in eb.actions:
            aid = a.action_id
            if aid == 609 and not include_lights:
                continue
            if aid in COLOR_PROP_SLOTS:
                for pi in COLOR_PROP_SLOTS[aid]:
                    if pi < len(a.properties1):
                        if _transform_rgba_prop(
                            a.properties1[pi],
                            mode,
                            target_rgb,
                            hue_shift,
                            sat_mult,
                            val_mult,
                            alpha_mult,
                        ):
                            changed += 1
            if include_bloom and aid in BLOOM_AIDS and len(a.fields2) > 7 and int(a.fields2[4].value) == 1:
                nr, ng, nb, _ = _transform_rgba_tuple(
                    _fval(a.fields2[5]), _fval(a.fields2[6]), _fval(a.fields2[7]), 1.0,
                    mode, target_rgb, hue_shift, sat_mult, val_mult, 1.0,
                )
                _set_fnum(a.fields2[5], nr)
                _set_fnum(a.fields2[6], ng)
                _set_fnum(a.fields2[7], nb)
                changed += 1

    return out, changed


def scale_fxr3(
    fxr: FXR3File,
    factor: float = 1.0,
    scale_positions: bool = True,
    scale_emitters: bool = True,
    scale_speeds: bool = True,
    scale_lights: bool = True,
    layer_idxs: list[int] | None = None,
) -> tuple[FXR3File, int]:
    out = copy.deepcopy(fxr)
    k = max(0.001, float(factor))
    sel = set(layer_idxs) if layer_idxs is not None else None
    changed = 0

    for lidx, _ea, eb, _r_act in _iter_render_ebs(out):
        if sel is not None and lidx not in sel:
            continue
        for a in eb.actions:
            aid = a.action_id
            if aid in (603, 604, 607):
                for pi in (3, 4):
                    if pi < len(a.properties1) and _scale_scalar_prop(a.properties1[pi], k):
                        changed += 1
            elif aid == 605:
                for fi in (2, 3, 4):
                    if fi < len(a.fields1):
                        _set_fnum(a.fields1[fi], _fval(a.fields1[fi]) * k)
                        changed += 1
                for pi in (0, 1, 2):
                    if pi < len(a.properties1) and _scale_scalar_prop(a.properties1[pi], k):
                        changed += 1
            elif aid == 606 and len(a.properties1) > 0:
                if _scale_scalar_prop(a.properties1[0], k):
                    changed += 1
            elif aid == 608:
                for pi in (3, 4):
                    if pi < len(a.properties1) and _scale_scalar_prop(a.properties1[pi], k):
                        changed += 1
            elif aid == 10000:
                for fi in (71, 72, 77, 78):
                    if fi < len(a.fields1):
                        _set_fnum(a.fields1[fi], _fval(a.fields1[fi]) * k)
                        changed += 1
            elif aid == 10003:
                for pi in (0, 1):
                    if pi < len(a.properties1) and _scale_scalar_prop(a.properties1[pi], k):
                        changed += 1
            elif scale_positions and aid == 35:
                for fi in range(min(3, len(a.fields1))):
                    _set_fnum(a.fields1[fi], _fval(a.fields1[fi]) * k, keep_int_zero=True)
                changed += 1
            elif scale_positions and aid == 36:
                for fi in range(min(6, len(a.fields1))):
                    _set_fnum(a.fields1[fi], _fval(a.fields1[fi]) * k, keep_int_zero=True)
                changed += 1
            elif scale_emitters and aid in (401, 403) and len(a.properties1) > 0:
                if _scale_scalar_prop(a.properties1[0], k):
                    changed += 1
            elif scale_emitters and aid == 404:
                for pi in range(min(3, len(a.properties1))):
                    if _scale_scalar_prop(a.properties1[pi], k):
                        changed += 1
            elif scale_speeds and aid == 131 and len(a.properties1) > 0:
                if _scale_scalar_prop(a.properties1[0], k):
                    changed += 1
            elif scale_speeds and aid in (55, 60, 64, 83, 84, 105, 106):
                if len(a.properties1) > 0 and _scale_scalar_prop(a.properties1[0], k):
                    changed += 1
                if aid == 64 and len(a.properties1) > 1 and _scale_scalar_prop(a.properties1[1], k):
                    changed += 1
            elif scale_lights and aid == 609:
                if len(a.properties1) > 2 and _scale_scalar_prop(a.properties1[2], k):
                    changed += 1
                if len(a.fields2) >= 21:
                    for fi in (18, 19, 20):
                        _set_fnum(a.fields2[fi], _fval(a.fields2[fi]) * k, keep_int_zero=True)
                    changed += 1

    return out, changed


def retime_fxr3(
    fxr: FXR3File,
    rate: float = 1.0,
    layer_idxs: list[int] | None = None,
) -> tuple[FXR3File, int]:
    out = copy.deepcopy(fxr)
    r = max(0.01, float(rate))
    t_scale = 1.0 / r
    sel = set(layer_idxs) if layer_idxs is not None else None
    changed = 0

    for lidx, _ea, eb, _r_act in _iter_render_ebs(out):
        if sel is not None and lidx not in sel:
            continue
        for a in eb.actions:
            aid = a.action_id
            if aid in (128, 129, 300) and len(a.properties1) > 0:
                p0 = a.properties1[0]
                if p0.type_enum_a == 32 and p0.fields and _fval(p0.fields[0]) > 0.0:
                    _scale_scalar_prop(p0, t_scale)
                    changed += 1
                elif p0.type_enum_a in (64, 80):
                    _scale_scalar_prop(p0, t_scale)
                    changed += 1
            elif aid == 131 and len(a.properties1) > 0:
                if _scale_scalar_prop(a.properties1[0], r):
                    changed += 1
            elif aid in (55, 60, 64, 83, 84, 105, 106):
                if len(a.properties1) > 0 and _scale_scalar_prop(a.properties1[0], r * r):
                    changed += 1
                if aid == 64 and len(a.properties1) > 1 and _scale_scalar_prop(a.properties1[1], r):
                    changed += 1

            for p in a.properties1:
                if _retime_prop_timestamps(p, t_scale):
                    changed += 1
            for p in a.properties2:
                if _retime_prop_timestamps(p, t_scale):
                    changed += 1

    return out, changed


def replace_resources_fxr3(fxr: FXR3File, replacements: list[dict[str, Any]]) -> tuple[FXR3File, int]:
    out = copy.deepcopy(fxr)
    remap: dict[tuple[str, int], int] = {}
    for item in replacements:
        rtype = str(item.get("type", "")).strip()
        old_id = int(item.get("old_id", 0))
        new_id = int(item.get("new_id", 0))
        if rtype and old_id != new_id and new_id >= 0:
            remap[(rtype, old_id)] = new_id

    if not remap:
        return out, 0

    replaced = 0

    def _walk(ea: FFXEffectCallA) -> None:
        nonlocal replaced
        for eb in ea.effect_bs:
            for a in eb.actions:
                aid = a.action_id
                for rtype, table in (
                    ("texture", TEXTURE_SLOTS),
                    ("model", MODEL_SLOTS),
                    ("sound", SOUND_SLOTS),
                    ("sub_fxr", SUB_FXR_SLOTS),
                ):
                    for idx_f in table.get(aid, ()):
                        if idx_f < len(a.fields1):
                            cur = int(a.fields1[idx_f].value)
                            if (rtype, cur) in remap:
                                a.fields1[idx_f].is_float = False
                                a.fields1[idx_f].value = remap[(rtype, cur)]
                                replaced += 1
        for c in ea.effect_as:
            _walk(c)

    _walk(out.root_effect_call)
    return out, replaced
