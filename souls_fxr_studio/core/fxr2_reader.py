"""Read-only binary parser & parameter decoder for Bloodborne FXR2 (64-bit FXR1)."""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any


class FXR2:
    def __init__(self, path: str | Path = "<memory>", *, data: bytes | None = None):
        self.path = Path(path)
        self.data = self.path.read_bytes() if data is None else bytes(data)
        if len(self.data) < 48 or self.data[:8] != b"FXR\0\0\0\2\0":
            raise ValueError("Expected little-endian Bloodborne FXR2 header")
        self.root = self.u64(8)
        self.table, self.pointer_count, self.function_count = self.unpack("<III", 16)
        end = self.table + (self.pointer_count + self.function_count) * 8
        if end != len(self.data):
            raise ValueError("Unsupported FXR2 table bounds / trailing data")
        self.pointers = self.array(self.table, self.pointer_count)
        self.functions = self.array(self.table + self.pointer_count * 8, self.function_count)
        if len(set(self.pointers)) != self.pointer_count or len(set(self.functions)) != self.function_count:
            raise ValueError("Repeated table address")
        for slot in self.pointers:
            target = self.u64(slot)
            if target >= self.table or target == 0:
                raise ValueError("Invalid relocation target")
        self.classes = {addr: self.u64(addr) for addr in self.functions}
        if self.classes.get(self.root) != 133:
            raise ValueError("Unsupported FXR2 root")

    def unpack(self, fmt: str, address: int):
        if address < 0 or address + struct.calcsize(fmt) > len(self.data):
            raise ValueError(f"Read outside FXR2: {address:#x}")
        return struct.unpack_from(fmt, self.data, address)

    def u64(self, address: int) -> int:
        return self.unpack("<Q", address)[0]

    def array(self, address: int, count: int) -> list[int]:
        if not 0 <= count <= 100000:
            raise ValueError("Unbounded array count")
        return list(self.unpack(f"<{count}Q", address)) if count else []

    def container(self, address: int) -> dict[str, Any] | None:
        if not address:
            return None
        pointer, count, other_count, flags, modifier = self.unpack("<QIIQQ", address)
        params = self.array(pointer, count)
        if any(p not in self.classes for p in params):
            raise ValueError(f"Container {address:#x} references a non-function parameter")
        return {
            "offset": address,
            "parameter_offsets": params,
            "parameter_count": count,
            "other_count_uninterpreted": other_count,
            "flags_uninterpreted": flags,
            "modifier_pointer_uninterpreted": modifier,
        }

    def state(self, address: int) -> dict[str, Any]:
        edges, actions, edge_count, action_count = self.unpack("<QQII", address)
        if edge_count > 10000 or action_count > 10000:
            raise ValueError("Unbounded state")
        return {
            "offset": address,
            "transitions_uninterpreted": [
                {
                    "target_state_offset": self.u64(edges + i * 16),
                    "condition_function_offset": self.u64(edges + i * 16 + 8),
                }
                for i in range(edge_count)
            ],
            "actions": [
                {
                    "opcode_uninterpreted": self.u64(actions + i * 40),
                    "arguments": self.container(actions + i * 40 + 8),
                }
                for i in range(action_count)
            ],
        }

    def report(self) -> dict[str, Any]:
        nodes = []
        for address, kind in sorted(self.classes.items()):
            n: dict[str, Any] = {"offset": address, "class": kind}
            if kind in (37, 38):
                ident = self.unpack("<i", address + 8)[0]
                pointer = self.u64(address + 16)
                n.update(id=ident, arguments=self.container(pointer), unknown=self.u64(address + 24))
            elif kind == 1:
                n["int_value"] = self.unpack("<i", address + 8)[0]
            elif kind in (7, 70):
                n["float_value"] = self.unpack("<f", address + 8)[0]
            nodes.append(n)
        state_array = self.u64(self.root + 72)
        state_count = self.u64(self.root + 80)
        if state_count > 10000:
            raise ValueError("Unbounded state count")
        return {
            "effect_id": self.u64(self.root + 8),
            "root_offset": self.root,
            "root_arguments": self.container(self.root + 40),
            "states": [self.state(state_array + i * 24) for i in range(state_count)],
            "functions": nodes,
        }


def decode_seq(fxr: FXR2, addr: int, val_fmt: str) -> dict[str, Any]:
    times_ptr = fxr.u64(addr + 8)
    vals_ptr = fxr.u64(addr + 16)
    count = fxr.unpack("<I", addr + 24)[0]
    times = list(fxr.unpack(f"<{count}f", times_ptr)) if count and times_ptr else []
    vals: list[Any] = []
    if count and vals_ptr:
        if val_fmt == "rgba":
            for i in range(count):
                r, g, b, a = fxr.unpack("<4f", vals_ptr + i * 16)
                vals.append([round(r, 6), round(g, 6), round(b, 6), round(a, 6)])
        elif val_fmt == "f":
            vals = [round(x, 6) for x in fxr.unpack(f"<{count}f", vals_ptr)]
        else:
            vals = list(fxr.unpack(f"<{count}{val_fmt}", vals_ptr))
    return {"count": count, "times": [round(t, 6) for t in times], "values": vals}


def decode_node(fxr: FXR2, addr: int) -> dict[str, Any]:
    cls = fxr.classes[addr]
    if cls == 1:
        return {"cls": cls, "type": "int", "val": fxr.unpack("<i", addr + 8)[0]}
    if cls == 7:
        return {"cls": cls, "type": "float", "val": round(fxr.unpack("<f", addr + 8)[0], 6)}
    if cls == 70:
        return {"cls": cls, "type": "tick", "val": round(fxr.unpack("<f", addr + 8)[0], 6)}
    if cls == 40:
        return {"cls": cls, "type": "billboard_res", "val": fxr.u64(addr + 8)}
    if cls == 44:
        t, idx = fxr.unpack("<Hh", addr + 8)
        return {"cls": cls, "type": "int_ref", "ref_type": t, "ref_idx": idx}
    if cls == 2:
        cnt = fxr.unpack("<I", addr + 8)[0]
        ptr = fxr.u64(addr + 16)
        vals = list(fxr.unpack(f"<{cnt}i", ptr)) if cnt and ptr else []
        return {"cls": cls, "type": "int_array", "vals": vals}
    if cls == 5:
        return {"cls": cls, "type": "int_linear", **decode_seq(fxr, addr, "i")}
    if cls == 11:
        return {"cls": cls, "type": "float_linear", **decode_seq(fxr, addr, "f")}
    if cls == 19:
        return {"cls": cls, "type": "rgba_linear", **decode_seq(fxr, addr, "rgba")}
    if cls == 85:
        v1, v2 = fxr.unpack("<2f", addr + 8)
        return {"cls": cls, "type": "tick_random", "min": round(v1, 6), "max": round(v2, 6)}
    if cls == 82:
        seq_ptr = fxr.u64(addr + 8)
        amp = fxr.unpack("<f", addr + 16)[0]
        sub = decode_node(fxr, seq_ptr) if seq_ptr in fxr.classes else None
        return {"cls": cls, "type": "float_seq_random", "amp": round(amp, 6), "base": sub}
    if cls == 83:
        rgba1 = [round(x, 6) for x in fxr.unpack("<4f", addr + 16)]
        rgba2 = [round(x, 6) for x in fxr.unpack("<4f", addr + 32)]
        return {"cls": cls, "type": "rgba_random", "c1": rgba1, "c2": rgba2}
    if cls == 81:
        fvals = [round(x, 6) for x in fxr.unpack("<8f", addr + 8)]
        return {"cls": cls, "type": "float_random_single", "floats": fvals}
    if cls == 79:
        ivals = list(fxr.unpack("<4i", addr + 8))
        return {"cls": cls, "type": "int_random_single", "ints": ivals}
    return {"cls": cls, "raw_hex": fxr.data[addr + 8 : min(addr + 32, fxr.table)].hex()}
