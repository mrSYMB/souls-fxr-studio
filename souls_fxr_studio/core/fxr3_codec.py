"""Pure-Python binary FXR3 codec (DS3 v4 / Sekiro v5) with FXR3 XML XML bridge."""

from __future__ import annotations

import math
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
XSD_NS = "http://www.w3.org/2001/XMLSchema"

_STRUCT_S01 = struct.Struct("<IIII")
_STRUCT_S02 = struct.Struct("<IIII")
_STRUCT_S03 = struct.Struct("<HBBiiiIiiiQQQIiiiQQQ")
_STRUCT_S04 = struct.Struct("<HBBIIIIIQQQ")
_STRUCT_S05 = struct.Struct("<HBBIIIIIQ")
_STRUCT_S06 = struct.Struct("<HBBIIIIIIIQQQQ")
_STRUCT_S07 = struct.Struct("<HBBIIIQQQ")
_STRUCT_S08 = struct.Struct("<HBBIIIQQ")
_STRUCT_S09 = struct.Struct("<HBBIIIQ")
_STRUCT_S10 = struct.Struct("<QQ")

assert _STRUCT_S03.size == 0x60
assert _STRUCT_S04.size == 0x30
assert _STRUCT_S05.size == 0x20
assert _STRUCT_S06.size == 0x40
assert _STRUCT_S07.size == 0x28
assert _STRUCT_S08.size == 0x20
assert _STRUCT_S09.size == 0x18
assert _STRUCT_S10.size == 0x10


def _pad16_len(n: int) -> int:
    return (16 - (n % 16)) % 16


def _align16(n: int) -> int:
    return (n + 15) & ~15


@dataclass
class FFXField:
    is_float: bool
    value: int | float

    def pack_bytes(self) -> bytes:
        if self.is_float:
            return struct.pack("<f", float(self.value))
        iv = int(self.value)
        if iv < 0:
            return struct.pack("<i", iv)
        if iv <= 0x7FFFFFFF:
            return struct.pack("<i", iv)
        return struct.pack("<I", iv & 0xFFFFFFFF)

    @staticmethod
    def from_raw_bytes(raw4: bytes) -> "FFXField":
        i_val = struct.unpack("<i", raw4)[0]
        if i_val == 0:
            return FFXField(False, 0)
        f_val = struct.unpack("<f", raw4)[0]
        if math.isfinite(f_val) and 0.0001 <= abs(f_val) < 1_000_000.0:
            return FFXField(True, f_val)
        return FFXField(False, i_val)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, FFXField):
            return NotImplemented
        return self.pack_bytes() == other.pack_bytes()


@dataclass
class FFXTransition:
    target_state_index: int = -1
    unk10: int = 16842748
    unk38: int = 16842749
    section11_data1: int = 1065353216
    section11_data2: int = 0
    op_id: int = 11


@dataclass
class FFXState:
    transitions: list[FFXTransition] = field(default_factory=list)


@dataclass
class Section9:
    unk00: int = 0
    unk04: int = 0
    fields: list[FFXField] = field(default_factory=list)


@dataclass
class Section8:
    unk00: int = 0
    unk04: int = 0
    fields: list[FFXField] = field(default_factory=list)
    section9s: list[Section9] = field(default_factory=list)


@dataclass
class Section10:
    fields: list[FFXField] = field(default_factory=list)


@dataclass
class FFXProperty:
    type_enum_a: int = 0
    type_enum_b: int = 0
    fields: list[FFXField] = field(default_factory=list)
    section8s: list[Section8] = field(default_factory=list)


@dataclass
class FFXActionCall:
    action_id: int = 0
    unk02: bool = False
    unk03: bool = True
    unk04: int = 0
    properties1: list[FFXProperty] = field(default_factory=list)
    properties2: list[FFXProperty] = field(default_factory=list)
    section10s: list[Section10] = field(default_factory=list)
    fields1: list[FFXField] = field(default_factory=list)
    fields2: list[FFXField] = field(default_factory=list)


@dataclass
class FFXEffectCallB:
    effect_id: int = 0
    actions: list[FFXActionCall] = field(default_factory=list)


@dataclass
class FFXEffectCallA:
    effect_id: int = 0
    effect_as: list["FFXEffectCallA"] = field(default_factory=list)
    effect_bs: list[FFXEffectCallB] = field(default_factory=list)
    actions: list[FFXActionCall] = field(default_factory=list)


@dataclass
class FXR3File:
    version: int = 4
    fxr_id: int = 0
    states: list[FFXState] = field(default_factory=list)
    root_effect_call: FFXEffectCallA = field(default_factory=lambda: FFXEffectCallA(effect_id=2000))
    section12s: list[int] = field(default_factory=list)
    section13s: list[int] = field(default_factory=list)
    section14s: list[int] = field(default_factory=list)


def read_fxr3(data: bytes) -> FXR3File:
    if len(data) < 0x70 or data[:4] != b"FXR\x00":
        raise ValueError("Invalid FXR3 header")

    _u04, version, _u08, fxr_id = struct.unpack_from("<HHII", data, 4)
    if version not in (4, 5):
        raise ValueError(f"Unsupported FXR3 version: {version}")

    secs = [struct.unpack_from("<II", data, 0x10 + i * 8) for i in range(11)]
    s1_off, s1_cnt = secs[0]
    s2_off, s2_cnt = secs[1]
    s3_off, s3_cnt = secs[2]
    s4_off, s4_cnt = secs[3]
    s5_off, s5_cnt = secs[4]
    s6_off, s6_cnt = secs[5]
    s7_off, s7_cnt = secs[6]
    s8_off, s8_cnt = secs[7]
    s9_off, s9_cnt = secs[8]
    s10_off, s10_cnt = secs[9]
    s11_off, s11_cnt = secs[10]

    def read_fields(offset: int, count: int) -> list[FFXField]:
        if count <= 0 or offset == 0:
            return []
        return [
            FFXField.from_raw_bytes(data[offset + i * 4 : offset + (i + 1) * 4])
            for i in range(count)
        ]

    def read_s9(offset: int) -> Section9:
        unk00, _u2, _u3, unk04, f_cnt, _z1, f_off = _STRUCT_S09.unpack_from(data, offset)
        return Section9(unk00=unk00, unk04=unk04, fields=read_fields(f_off, f_cnt))

    def read_s8(offset: int) -> Section8:
        unk00, _u2, _u3, unk04, f_cnt, s9_cnt_local, f_off, s9_off_local = _STRUCT_S08.unpack_from(data, offset)
        s9s = [read_s9(s9_off_local + i * _STRUCT_S09.size) for i in range(s9_cnt_local)] if s9_cnt_local > 0 else []
        return Section8(unk00=unk00, unk04=unk04, fields=read_fields(f_off, f_cnt), section9s=s9s)

    def read_s7(offset: int) -> FFXProperty:
        ta, _u2, _u3, tb, f_cnt, _z1, f_off, m_off, m_cnt = _STRUCT_S07.unpack_from(data, offset)
        s8s = [read_s8(m_off + i * _STRUCT_S08.size) for i in range(m_cnt)] if m_cnt > 0 else []
        return FFXProperty(type_enum_a=ta, type_enum_b=tb, fields=read_fields(f_off, f_cnt), section8s=s8s)

    def read_s10(offset: int) -> Section10:
        f_off, f_cnt = _STRUCT_S10.unpack_from(data, offset)
        return Section10(fields=read_fields(f_off, f_cnt))

    def read_s6(offset: int) -> FFXActionCall:
        (
            aid,
            u2,
            u3,
            u4,
            f1_cnt,
            s10_cnt_local,
            p1_cnt,
            f2_cnt,
            _z1,
            p2_cnt,
            f_off,
            s10_off_local,
            p_off,
            _z2,
        ) = _STRUCT_S06.unpack_from(data, offset)
        all_fields = read_fields(f_off, f1_cnt + f2_cnt)
        f1 = all_fields[:f1_cnt]
        f2 = all_fields[f1_cnt : f1_cnt + f2_cnt]
        s10s = [read_s10(s10_off_local + i * _STRUCT_S10.size) for i in range(s10_cnt_local)] if s10_cnt_local > 0 else []
        p1 = [read_s7(p_off + i * _STRUCT_S07.size) for i in range(p1_cnt)] if p1_cnt > 0 else []
        p2 = [read_s7(p_off + (p1_cnt + i) * _STRUCT_S07.size) for i in range(p2_cnt)] if p2_cnt > 0 else []
        return FFXActionCall(
            action_id=aid,
            unk02=bool(u2),
            unk03=bool(u3),
            unk04=u4,
            properties1=p1,
            properties2=p2,
            section10s=s10s,
            fields1=f1,
            fields2=f2,
        )

    def read_s5(offset: int) -> FFXEffectCallB:
        eid, _u2, _u3, _u4, _z1, a_cnt, _z2, _z3, a_off = _STRUCT_S05.unpack_from(data, offset)
        acts = [read_s6(a_off + i * _STRUCT_S06.size) for i in range(a_cnt)] if a_cnt > 0 else []
        return FFXEffectCallB(effect_id=eid, actions=acts)

    def read_s4(offset: int) -> FFXEffectCallA:
        eid, _u2, _u3, _u4, eb_cnt, a_cnt, ch_cnt, _pad, eb_off, a_off, ch_off = _STRUCT_S04.unpack_from(data, offset)
        ebs = [read_s5(eb_off + i * _STRUCT_S05.size) for i in range(eb_cnt)] if eb_cnt > 0 else []
        acts = [read_s6(a_off + i * _STRUCT_S06.size) for i in range(a_cnt)] if a_cnt > 0 else []
        chs = [read_s4(ch_off + i * _STRUCT_S04.size) for i in range(ch_cnt)] if ch_cnt > 0 else []
        return FFXEffectCallA(effect_id=eid, effect_as=chs, effect_bs=ebs, actions=acts)

    # Read StateMap -> States -> Transitions
    states: list[FFXState] = []
    if s1_cnt > 0 and s1_off > 0:
        _sm_z0, st_cnt, st_off, _sm_z3 = _STRUCT_S01.unpack_from(data, s1_off)
        for i in range(st_cnt):
            _st_z0, tr_cnt, tr_off, _st_z3 = _STRUCT_S02.unpack_from(data, st_off + i * _STRUCT_S02.size)
            transitions: list[FFXTransition] = []
            for j in range(tr_cnt):
                (
                    op_id,
                    _tu2,
                    _tu3,
                    _tz0,
                    target_idx,
                    _tz1,
                    unk10,
                    _tz2,
                    _has_f1,
                    _tz3,
                    f1_off,
                    _tz4,
                    _tz5,
                    unk38,
                    _tz6,
                    _has_f2,
                    _tz7,
                    f2_off,
                    _tz8,
                    _tz9,
                ) = _STRUCT_S03.unpack_from(data, tr_off + j * _STRUCT_S03.size)
                d1 = struct.unpack_from("<i", data, f1_off)[0] if f1_off else 0
                d2 = struct.unpack_from("<i", data, f2_off)[0] if f2_off else 0
                transitions.append(
                    FFXTransition(
                        target_state_index=target_idx,
                        unk10=unk10,
                        unk38=unk38,
                        section11_data1=d1,
                        section11_data2=d2,
                        op_id=op_id,
                    )
                )
            states.append(FFXState(transitions=transitions))

    root = read_s4(s4_off) if s4_cnt > 0 else FFXEffectCallA(effect_id=2000)

    s12s: list[int] = []
    s13s: list[int] = []
    s14s: list[int] = []
    if version == 5 and len(data) >= 0x90:
        s12_off, s12_cnt = struct.unpack_from("<II", data, 0x70)
        s13_off, s13_cnt = struct.unpack_from("<II", data, 0x78)
        s14_off, s14_cnt = struct.unpack_from("<II", data, 0x80)
        if s12_cnt > 0 and s12_off > 0:
            s12s = list(struct.unpack_from(f"<{s12_cnt}i", data, s12_off))
        if s13_cnt > 0 and s13_off > 0:
            s13s = list(struct.unpack_from(f"<{s13_cnt}i", data, s13_off))
        if s14_cnt > 0 and s14_off > 0:
            s14s = list(struct.unpack_from(f"<{s14_cnt}i", data, s14_off))

    return FXR3File(
        version=version,
        fxr_id=fxr_id,
        states=states,
        root_effect_call=root,
        section12s=s12s,
        section13s=s13s,
        section14s=s14s,
    )


def write_fxr3(fxr: FXR3File) -> bytes:
    version = fxr.version
    if version not in (4, 5):
        raise ValueError(f"Unsupported FXR3 version: {version}")

    # Pass 1: Flatten all sections in exact FXR3 XML / SoulsFormatsNEXT order
    s2_list = fxr.states
    s3_list: list[FFXTransition] = []
    s2_tr_start: list[int] = []
    for st in s2_list:
        s2_tr_start.append(len(s3_list))
        s3_list.extend(st.transitions)

    # S4: root, then for each parent: all direct children, then recurse children
    s4_list: list[FFXEffectCallA] = [fxr.root_effect_call]

    def _collect_children(node: FFXEffectCallA) -> None:
        if node.effect_as:
            s4_list.extend(node.effect_as)
            for c in node.effect_as:
                _collect_children(c)

    _collect_children(fxr.root_effect_call)
    s4_id_to_idx = {id(n): idx for idx, n in enumerate(s4_list)}

    s5_list: list[FFXEffectCallB] = []
    s6_list: list[FFXActionCall] = []
    s4_eb_start: dict[int, int] = {}
    s4_act_start: dict[int, int] = {}
    s5_act_start: dict[int, int] = {}

    for s4 in s4_list:
        s4_eb_start[id(s4)] = len(s5_list)
        s5_list.extend(s4.effect_bs)

    for s4 in s4_list:
        s4_act_start[id(s4)] = len(s6_list)
        s6_list.extend(s4.actions)
        for eb in s4.effect_bs:
            s5_act_start[id(eb)] = len(s6_list)
            s6_list.extend(eb.actions)

    s7_list: list[FFXProperty] = []
    s10_list: list[Section10] = []
    s6_prop_cursor: list[int] = []
    s6_s10_cursor: list[int] = []
    for act in s6_list:
        s6_s10_cursor.append(len(s10_list))
        s10_list.extend(act.section10s)
        s6_prop_cursor.append(len(s7_list))
        s7_list.extend(act.properties1)
        s7_list.extend(act.properties2)

    s8_list: list[Section8] = []
    s7_mod_cursor: list[int] = []
    for prop in s7_list:
        s7_mod_cursor.append(len(s8_list))
        s8_list.extend(prop.section8s)

    s9_list: list[Section9] = []
    s8_s9_cursor: list[int] = []
    for s8 in s8_list:
        s8_s9_cursor.append(len(s9_list))
        s9_list.extend(s8.section9s)

    # Compute exact section base offsets
    header_size = 0x70 if version == 4 else 0x90
    s1_off = header_size
    s2_off = _align16(s1_off + _STRUCT_S01.size)
    s3_off = _align16(s2_off + len(s2_list) * _STRUCT_S02.size)
    s4_off = _align16(s3_off + len(s3_list) * _STRUCT_S03.size)
    s5_off = _align16(s4_off + len(s4_list) * _STRUCT_S04.size)
    s6_off = _align16(s5_off + len(s5_list) * _STRUCT_S05.size)
    s7_off = _align16(s6_off + len(s6_list) * _STRUCT_S06.size)
    s8_off = _align16(s7_off + len(s7_list) * _STRUCT_S07.size)
    s9_off = _align16(s8_off + len(s8_list) * _STRUCT_S08.size)
    s10_off = _align16(s9_off + len(s9_list) * _STRUCT_S09.size)
    s11_off = _align16(s10_off + len(s10_list) * _STRUCT_S10.size)

    # Build S11 field pool in exact order:
    # transitions -> actions (f1+f2) -> properties -> modifiers (s8) -> cond props (s9) -> field lists (s10)
    s11_chunks: list[bytes] = []
    s11_count = 0

    def _emit_raw_i32(val: int) -> int:
        nonlocal s11_count
        off = s11_off + s11_count * 4
        s11_chunks.append(struct.pack("<i", int(val)))
        s11_count += 1
        return off

    def _emit_fields(fields: list[FFXField]) -> int:
        nonlocal s11_count
        if not fields:
            return 0
        off = s11_off + s11_count * 4
        for f in fields:
            s11_chunks.append(f.pack_bytes())
        s11_count += len(fields)
        return off

    s3_f1_offs: list[int] = []
    s3_f2_offs: list[int] = []
    for tr in s3_list:
        s3_f1_offs.append(_emit_raw_i32(tr.section11_data1))
        s3_f2_offs.append(_emit_raw_i32(tr.section11_data2))

    s6_field_offs: list[int] = []
    for act in s6_list:
        combined = act.fields1 + act.fields2
        s6_field_offs.append(_emit_fields(combined))

    s7_field_offs = [_emit_fields(p.fields) for p in s7_list]
    s8_field_offs = [_emit_fields(s8.fields) for s8 in s8_list]
    s9_field_offs = [_emit_fields(s9.fields) for s9 in s9_list]
    s10_field_offs = [_emit_fields(s10.fields) for s10 in s10_list]

    s11_end_aligned = _align16(s11_off + s11_count * 4)

    s12_off = s11_end_aligned
    s13_off = _align16(s12_off + len(fxr.section12s) * 4) if version == 5 else 0
    s14_off = _align16(s13_off + len(fxr.section13s) * 4) if version == 5 else 0
    total_size = _align16(s14_off + len(fxr.section14s) * 4) if version == 5 else s11_end_aligned

    out = bytearray(total_size)

    # Header
    out[0:4] = b"FXR\x00"
    struct.pack_into("<HHII", out, 4, 0, version, 1, fxr.fxr_id)
    sec_meta = [
        (s1_off, 1),
        (s2_off, len(s2_list)),
        (s3_off, len(s3_list)),
        (s4_off, len(s4_list)),
        (s5_off, len(s5_list)),
        (s6_off, len(s6_list)),
        (s7_off, len(s7_list)),
        (s8_off, len(s8_list)),
        (s9_off, len(s9_list)),
        (s10_off, len(s10_list)),
        (s11_off, s11_count),
    ]
    for i, (off, cnt) in enumerate(sec_meta):
        struct.pack_into("<II", out, 0x10 + i * 8, off, cnt)
    struct.pack_into("<II", out, 0x68, 1, 0)
    if version == 5:
        struct.pack_into("<II", out, 0x70, s12_off, len(fxr.section12s))
        struct.pack_into("<II", out, 0x78, s13_off, len(fxr.section13s))
        struct.pack_into("<II", out, 0x80, s14_off, len(fxr.section14s))
        struct.pack_into("<II", out, 0x88, 0, 0)

    # S01
    _STRUCT_S01.pack_into(out, s1_off, 0, len(s2_list), s2_off if s2_list else 0, 0)

    # S02
    for i, st in enumerate(s2_list):
        tr_cnt = len(st.transitions)
        tr_ptr = (s3_off + s2_tr_start[i] * _STRUCT_S03.size) if tr_cnt > 0 else 0
        _STRUCT_S02.pack_into(out, s2_off + i * _STRUCT_S02.size, 0, tr_cnt, tr_ptr, 0)

    # S03
    for i, tr in enumerate(s3_list):
        _STRUCT_S03.pack_into(
            out,
            s3_off + i * _STRUCT_S03.size,
            tr.op_id,
            0,
            1,
            0,
            tr.target_state_index,
            0,
            tr.unk10 & 0xFFFFFFFF,
            0,
            1,
            0,
            s3_f1_offs[i],
            0,
            0,
            tr.unk38 & 0xFFFFFFFF,
            0,
            1,
            0,
            s3_f2_offs[i],
            0,
            0,
        )

    # S04
    for i, s4 in enumerate(s4_list):
        eb_cnt = len(s4.effect_bs)
        a_cnt = len(s4.actions)
        ch_cnt = len(s4.effect_as)
        eb_ptr = (s5_off + s4_eb_start[id(s4)] * _STRUCT_S05.size) if eb_cnt > 0 else 0
        a_ptr = (s6_off + s4_act_start[id(s4)] * _STRUCT_S06.size) if a_cnt > 0 else 0
        ch_ptr = (s4_off + s4_id_to_idx[id(s4.effect_as[0])] * _STRUCT_S04.size) if ch_cnt > 0 else 0
        _STRUCT_S04.pack_into(
            out,
            s4_off + i * _STRUCT_S04.size,
            s4.effect_id,
            0,
            1,
            0,
            eb_cnt,
            a_cnt,
            ch_cnt,
            0,
            eb_ptr,
            a_ptr,
            ch_ptr,
        )

    # S05
    for i, s5 in enumerate(s5_list):
        a_cnt = len(s5.actions)
        a_ptr = (s6_off + s5_act_start[id(s5)] * _STRUCT_S06.size) if a_cnt > 0 else 0
        _STRUCT_S05.pack_into(out, s5_off + i * _STRUCT_S05.size, s5.effect_id, 0, 1, 0, 0, a_cnt, 0, 0, a_ptr)

    # S06
    for i, act in enumerate(s6_list):
        _STRUCT_S06.pack_into(
            out,
            s6_off + i * _STRUCT_S06.size,
            act.action_id,
            1 if act.unk02 else 0,
            1 if act.unk03 else 0,
            act.unk04,
            len(act.fields1),
            len(act.section10s),
            len(act.properties1),
            len(act.fields2),
            0,
            len(act.properties2),
            s6_field_offs[i],
            s10_off + s6_s10_cursor[i] * _STRUCT_S10.size,
            s7_off + s6_prop_cursor[i] * _STRUCT_S07.size,
            0,
        )

    # S07
    for i, prop in enumerate(s7_list):
        _STRUCT_S07.pack_into(
            out,
            s7_off + i * _STRUCT_S07.size,
            prop.type_enum_a,
            0,
            1,
            prop.type_enum_b,
            len(prop.fields),
            0,
            s7_field_offs[i],
            s8_off + s7_mod_cursor[i] * _STRUCT_S08.size,
            len(prop.section8s),
        )

    # S08
    for i, s8 in enumerate(s8_list):
        _STRUCT_S08.pack_into(
            out,
            s8_off + i * _STRUCT_S08.size,
            s8.unk00,
            0,
            1,
            s8.unk04,
            len(s8.fields),
            len(s8.section9s),
            s8_field_offs[i],
            s9_off + s8_s9_cursor[i] * _STRUCT_S09.size,
        )

    # S09
    for i, s9 in enumerate(s9_list):
        _STRUCT_S09.pack_into(
            out,
            s9_off + i * _STRUCT_S09.size,
            s9.unk00,
            0,
            1,
            s9.unk04,
            len(s9.fields),
            0,
            s9_field_offs[i],
        )

    # S10
    for i, s10 in enumerate(s10_list):
        _STRUCT_S10.pack_into(out, s10_off + i * _STRUCT_S10.size, s10_field_offs[i], len(s10.fields))

    # S11
    if s11_chunks:
        s11_bytes = b"".join(s11_chunks)
        out[s11_off : s11_off + len(s11_bytes)] = s11_bytes

    if version == 5:
        for i, v in enumerate(fxr.section12s):
            struct.pack_into("<i", out, s12_off + i * 4, int(v))
        for i, v in enumerate(fxr.section13s):
            struct.pack_into("<i", out, s13_off + i * 4, int(v))
        for i, v in enumerate(fxr.section14s):
            struct.pack_into("<i", out, s14_off + i * 4, int(v))

    return bytes(out)


# --- FXR3 XML XML <-> FXR3File bridge ---

_XSI_TYPE_ATTR = f"{{{XSI_NS}}}type"


def _parse_bool(text: str | None, default: bool = False) -> bool:
    if text is None:
        return default
    return text.strip().lower() in ("true", "1", "yes")


def _parse_field_el(el: ET.Element) -> FFXField:
    ftype = el.attrib.get(_XSI_TYPE_ATTR)
    if ftype is None:
        for k, v in el.attrib.items():
            if k.endswith("type"):
                ftype = v
                break
    val_str = el.attrib.get("Value", "0")
    if ftype == "FFXFieldFloat":
        return FFXField(True, float(val_str))
    return FFXField(False, int(val_str))


def _parse_fields_container(parent: ET.Element | None) -> list[FFXField]:
    if parent is None:
        return []
    return [_parse_field_el(el) for el in parent.findall("FFXField")]


def _parse_s9_el(el: ET.Element) -> Section9:
    unk00 = int(el.attrib.get("Unk00", "0"))
    unk04_el = el.find("Unk04")
    unk04 = int(unk04_el.text) if (unk04_el is not None and unk04_el.text) else 0
    return Section9(unk00=unk00, unk04=unk04, fields=_parse_fields_container(el.find("Fields")))


def _parse_s8_el(el: ET.Element) -> Section8:
    unk00 = int(el.attrib.get("Unk00", "0"))
    unk04_el = el.find("Unk04")
    unk04 = int(unk04_el.text) if (unk04_el is not None and unk04_el.text) else 0
    s9s = [_parse_s9_el(s9) for s9 in el.findall("Section9s/Section9")]
    return Section8(unk00=unk00, unk04=unk04, fields=_parse_fields_container(el.find("Fields")), section9s=s9s)


def _parse_prop_el(el: ET.Element) -> FFXProperty:
    ta = int(el.attrib.get("TypeEnumA", "0"))
    tb = int(el.attrib.get("TypeEnumB", "0"))
    s8s = [_parse_s8_el(s8) for s8 in el.findall("Section8s/Section8")]
    return FFXProperty(type_enum_a=ta, type_enum_b=tb, fields=_parse_fields_container(el.find("Fields")), section8s=s8s)


def _parse_s10_el(el: ET.Element) -> Section10:
    return Section10(fields=_parse_fields_container(el.find("Fields")))


def _parse_action_el(el: ET.Element) -> FFXActionCall:
    aid = int(el.attrib.get("ActionID", "0"))
    u2_el = el.find("Unk02")
    u3_el = el.find("Unk03")
    u4_el = el.find("Unk04")
    unk02 = _parse_bool(u2_el.text if u2_el is not None else None, False)
    unk03 = _parse_bool(u3_el.text if u3_el is not None else None, True)
    unk04 = int(u4_el.text) if (u4_el is not None and u4_el.text) else 0
    p1 = [_parse_prop_el(p) for p in el.findall("Properties1/FFXProperty")]
    p2 = [_parse_prop_el(p) for p in el.findall("Properties2/FFXProperty")]
    s10s = [_parse_s10_el(s) for s in el.findall("Section10s/Section10")]
    f1 = _parse_fields_container(el.find("Fields1"))
    f2 = _parse_fields_container(el.find("Fields2"))
    return FFXActionCall(
        action_id=aid,
        unk02=unk02,
        unk03=unk03,
        unk04=unk04,
        properties1=p1,
        properties2=p2,
        section10s=s10s,
        fields1=f1,
        fields2=f2,
    )


def _parse_effect_b_el(el: ET.Element) -> FFXEffectCallB:
    eid = int(el.attrib.get("EffectID", "0"))
    acts = [_parse_action_el(a) for a in el.findall("Actions/FFXActionCall")]
    return FFXEffectCallB(effect_id=eid, actions=acts)


def _parse_effect_a_el(el: ET.Element) -> FFXEffectCallA:
    eid = int(el.attrib.get("EffectID", "0"))
    eas = [_parse_effect_a_el(c) for c in el.findall("EffectAs/FFXEffectCallA")]
    ebs = [_parse_effect_b_el(b) for b in el.findall("EffectBs/FFXEffectCallB")]
    acts = [_parse_action_el(a) for a in el.findall("Actions/FFXActionCall")]
    return FFXEffectCallA(effect_id=eid, effect_as=eas, effect_bs=ebs, actions=acts)


def xml_to_fxr3(root: ET.Element) -> FXR3File:
    ver_el = root.find("Version")
    ver_text = (ver_el.text or "DarkSouls3").strip() if ver_el is not None else "DarkSouls3"
    version = 5 if ver_text.lower() == "sekiro" else 4
    id_el = root.find("ID")
    fxr_id = int(id_el.text) if (id_el is not None and id_el.text) else 0

    states: list[FFXState] = []
    for st_el in root.findall("RootStateMachine/States/FFXState"):
        transitions: list[FFXTransition] = []
        for tr_el in st_el.findall("Transitions/FFXTransition"):
            tidx = int(tr_el.attrib.get("TargetStateIndex", "-1"))
            u10_el = tr_el.find("Unk10")
            u38_el = tr_el.find("Unk38")
            d1_el = tr_el.find("Section11Data1")
            d2_el = tr_el.find("Section11Data2")
            transitions.append(
                FFXTransition(
                    target_state_index=tidx,
                    unk10=int(u10_el.text) if (u10_el is not None and u10_el.text) else 16842748,
                    unk38=int(u38_el.text) if (u38_el is not None and u38_el.text) else 16842749,
                    section11_data1=int(d1_el.text) if (d1_el is not None and d1_el.text) else 1065353216,
                    section11_data2=int(d2_el.text) if (d2_el is not None and d2_el.text) else 0,
                )
            )
        states.append(FFXState(transitions=transitions))

    root_ea_el = root.find("RootEffectCall")
    root_ea = _parse_effect_a_el(root_ea_el) if root_ea_el is not None else FFXEffectCallA(effect_id=2000)

    s12s = [int(x.text) for x in root.findall("Section12s/*") if x.text]
    s13s = [int(x.text) for x in root.findall("Section13s/*") if x.text]

    return FXR3File(
        version=version,
        fxr_id=fxr_id,
        states=states,
        root_effect_call=root_ea,
        section12s=s12s,
        section13s=s13s,
    )


def _append_field_el(parent: ET.Element, f: FFXField) -> None:
    el = ET.SubElement(parent, "FFXField")
    if f.is_float:
        el.set(_XSI_TYPE_ATTR, "FFXFieldFloat")
        el.set("Value", f"{float(f.value):.9g}")
    else:
        el.set(_XSI_TYPE_ATTR, "FFXFieldInt")
        el.set("Value", str(int(f.value)))


def _append_action_el(parent: ET.Element, act: FFXActionCall) -> None:
    el = ET.SubElement(parent, "FFXActionCall", {"ActionID": str(act.action_id)})
    ET.SubElement(el, "Unk02").text = "true" if act.unk02 else "false"
    ET.SubElement(el, "Unk03").text = "true" if act.unk03 else "false"
    ET.SubElement(el, "Unk04").text = str(act.unk04)

    p1_el = ET.SubElement(el, "Properties1")
    for p in act.properties1:
        _append_prop_el(p1_el, p)

    p2_el = ET.SubElement(el, "Properties2")
    for p in act.properties2:
        _append_prop_el(p2_el, p)

    s10s_el = ET.SubElement(el, "Section10s")
    for s10 in act.section10s:
        s10_el = ET.SubElement(s10s_el, "Section10")
        fs_el = ET.SubElement(s10_el, "Fields")
        for f in s10.fields:
            _append_field_el(fs_el, f)

    f1_el = ET.SubElement(el, "Fields1")
    for f in act.fields1:
        _append_field_el(f1_el, f)

    f2_el = ET.SubElement(el, "Fields2")
    for f in act.fields2:
        _append_field_el(f2_el, f)


def _append_prop_el(parent: ET.Element, p: FFXProperty) -> None:
    el = ET.SubElement(
        parent,
        "FFXProperty",
        {"TypeEnumA": str(p.type_enum_a), "TypeEnumB": str(p.type_enum_b)},
    )
    s8s_el = ET.SubElement(el, "Section8s")
    for s8 in p.section8s:
        s8_el = ET.SubElement(s8s_el, "Section8", {"Unk00": str(s8.unk00)})
        ET.SubElement(s8_el, "Unk04").text = str(s8.unk04)
        s9s_el = ET.SubElement(s8_el, "Section9s")
        for s9 in s8.section9s:
            s9_el = ET.SubElement(s9s_el, "Section9", {"Unk00": str(s9.unk00)})
            ET.SubElement(s9_el, "Unk04").text = str(s9.unk04)
            s9_fs = ET.SubElement(s9_el, "Fields")
            for f in s9.fields:
                _append_field_el(s9_fs, f)
        s8_fs = ET.SubElement(s8_el, "Fields")
        for f in s8.fields:
            _append_field_el(s8_fs, f)
    fs_el = ET.SubElement(el, "Fields")
    for f in p.fields:
        _append_field_el(fs_el, f)


def _append_effect_a_el(el: ET.Element, ea: FFXEffectCallA) -> None:
    eas_el = ET.SubElement(el, "EffectAs")
    for c in ea.effect_as:
        c_el = ET.SubElement(eas_el, "FFXEffectCallA", {"EffectID": str(c.effect_id)})
        _append_effect_a_el(c_el, c)
    ebs_el = ET.SubElement(el, "EffectBs")
    for eb in ea.effect_bs:
        eb_el = ET.SubElement(ebs_el, "FFXEffectCallB", {"EffectID": str(eb.effect_id)})
        acts_el = ET.SubElement(eb_el, "Actions")
        for a in eb.actions:
            _append_action_el(acts_el, a)
    if ea.actions:
        acts_el = ET.SubElement(el, "Actions")
        for a in ea.actions:
            _append_action_el(acts_el, a)


def fxr3_to_xml(fxr: FXR3File) -> ET.Element:
    ET.register_namespace("xsi", XSI_NS)
    ET.register_namespace("xsd", XSD_NS)
    root = ET.Element("FXR3")
    ET.SubElement(root, "Compression").text = "None"
    ET.SubElement(root, "Version").text = "Sekiro" if fxr.version == 5 else "DarkSouls3"
    ET.SubElement(root, "ID").text = str(fxr.fxr_id)

    rsm = ET.SubElement(root, "RootStateMachine")
    states_el = ET.SubElement(rsm, "States")
    for st in fxr.states:
        st_el = ET.SubElement(states_el, "FFXState")
        trs_el = ET.SubElement(st_el, "Transitions")
        for tr in st.transitions:
            tr_el = ET.SubElement(trs_el, "FFXTransition", {"TargetStateIndex": str(tr.target_state_index)})
            ET.SubElement(tr_el, "Unk10").text = str(tr.unk10)
            ET.SubElement(tr_el, "Unk38").text = str(tr.unk38)
            ET.SubElement(tr_el, "Section11Data1").text = str(tr.section11_data1)
            ET.SubElement(tr_el, "Section11Data2").text = str(tr.section11_data2)

    rec = ET.SubElement(root, "RootEffectCall", {"EffectID": str(fxr.root_effect_call.effect_id)})
    _append_effect_a_el(rec, fxr.root_effect_call)
    return root


def compile_xml_element(root: ET.Element) -> bytes:
    return write_fxr3(xml_to_fxr3(root))


def compile_xml_str(xml_text: str) -> bytes:
    return compile_xml_element(ET.fromstring(xml_text))


def compile_xml_file(xml_path: Path, out_fxr_path: Path | None = None) -> bytes:
    root = ET.parse(xml_path).getroot()
    data = compile_xml_element(root)
    if out_fxr_path is not None:
        out_fxr_path.parent.mkdir(parents=True, exist_ok=True)
        out_fxr_path.write_bytes(data)
    return data


def validate_fxr3(fxr: FXR3File) -> dict[str, Any]:
    if not fxr.states:
        raise ValueError("FXR3 has 0 states")
    if fxr.root_effect_call is None:
        raise ValueError("FXR3 missing root_effect_call")

    checked_maps = 0
    eb1004_count = 0
    total_eas = 0

    def _walk(ea: FFXEffectCallA) -> None:
        nonlocal checked_maps, eb1004_count, total_eas
        total_eas += 1
        eb_cnt = len(ea.effect_bs)
        for a in ea.actions:
            if a.action_id == 199:
                checked_maps += 1
                for s10 in a.section10s:
                    for f in s10.fields:
                        if not f.is_float and int(f.value) >= eb_cnt:
                            raise ValueError(
                                f"ActionID=199 StateConfigMap dangling index in EA={ea.effect_id}: idx={int(f.value)} >= effect_bs={eb_cnt}"
                            )
        for eb in ea.effect_bs:
            if eb.effect_id == 1004:
                eb1004_count += 1
                if len(eb.actions) != 13:
                    raise ValueError(f"EB=1004 must have 13 action slots, got {len(eb.actions)}")
            for a in eb.actions:
                if a.action_id == 199:
                    checked_maps += 1
                    for s10 in a.section10s:
                        for f in s10.fields:
                            if not f.is_float and int(f.value) >= eb_cnt:
                                raise ValueError(
                                    f"ActionID=199 StateConfigMap dangling index in EA={ea.effect_id}/EB={eb.effect_id}: idx={int(f.value)} >= effect_bs={eb_cnt}"
                                )
        for c in ea.effect_as:
            _walk(c)

    _walk(fxr.root_effect_call)
    return {
        "fxr_id": fxr.fxr_id,
        "version": fxr.version,
        "total_eas": total_eas,
        "eb1004_count": eb1004_count,
        "checked_maps": checked_maps,
    }
