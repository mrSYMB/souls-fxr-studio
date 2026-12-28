"""Standalone unit & integration tests for Souls FXR Studio (no game files required)."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from souls_fxr_studio import server
from souls_fxr_studio.core import fxr3_builders, fxr3_codec, fxr3_ops


def test_builders_codec_roundtrip() -> None:
    tree = fxr3_builders.build_skeleton_xml(900123)
    fxr1 = fxr3_codec.xml_to_fxr3(tree.getroot())
    fxr3_codec.validate_fxr3(fxr1)
    raw = fxr3_codec.write_fxr3(fxr1)
    fxr2 = fxr3_codec.read_fxr3(raw)
    assert fxr1 == fxr2

    # Lossless JSON round-trip
    d = fxr3_ops.fxr3_to_dict(fxr1)
    fxr3 = fxr3_ops.dict_to_fxr3(d)
    assert fxr3 == fxr1
    assert fxr3_codec.write_fxr3(fxr3) == raw


def test_ops_and_api_handlers() -> None:
    demo = server.new_demo()
    assert demo["ds3_id"] == 900001
    assert len(demo["layers"]) == 2
    raw_xml = demo["raw_xml"]

    # Open FXR3 bytes via open_fxr_b64
    raw_bytes = fxr3_codec.compile_xml_str(raw_xml)
    import base64

    opened = server.open_fxr_b64(
        server.OpenB64Req(filename="demo.fxr", content_b64=base64.b64encode(raw_bytes).decode("ascii"))
    )
    assert opened["format"] == "fxr3"
    assert opened["ds3_id"] == 900001

    # Transform ops
    for op, params in [
        ("recolor", {"mode": "replace", "hex_color": "#00ffaa", "val_mult": 1.2}),
        ("scale", {"factor": 1.5}),
        ("retime", {"rate": 2.0}),
    ]:
        res = asyncio.run(server.transform_fxr(server.TransformReq(ds3_id=900001, raw_xml=raw_xml, op=op, params=params)))
        assert res["changed_count"] > 0
        assert res["compiled_bytes"] > 100

    fj = asyncio.run(server.fxr_from_json(server.FromJsonReq(ds3_id=900001, fxr_json=demo["fxr_json"])))
    assert fj["compiled_bytes"] == len(raw_bytes)

    exp = server.export_fxr(server.ExportReq(ds3_id=900001, raw_xml=raw_xml))
    assert exp.body == raw_bytes


def test_cli_roundtrip() -> None:
    tree = fxr3_builders.build_skeleton_xml(900777)
    raw = fxr3_codec.compile_xml_element(tree.getroot())
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        fxr_in = p / "in.fxr"
        fxr_in.write_bytes(raw)
        json_out = p / "out.json"
        fxr_out = p / "rebuilt.fxr"
        subprocess.run([sys.executable, "-m", "souls_fxr_studio", "to-json", str(fxr_in), str(json_out)], check=True)
        subprocess.run([sys.executable, "-m", "souls_fxr_studio", "from-json", str(json_out), str(fxr_out)], check=True)
        assert fxr_out.read_bytes() == raw
        ins = subprocess.run(
            [sys.executable, "-m", "souls_fxr_studio", "inspect", str(fxr_in)],
            check=True,
            capture_output=True,
            text=True,
        )
        parsed = json.loads(ins.stdout)
        assert parsed["summary"]["fxr_id"] == 900777


if __name__ == "__main__":
    test_builders_codec_roundtrip()
    test_ops_and_api_handlers()
    test_cli_roundtrip()
    print("SOULS_FXR_STUDIO_TESTS: ALL PASSED")
