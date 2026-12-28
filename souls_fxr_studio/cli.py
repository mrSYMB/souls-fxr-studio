"""Standalone CLI for Souls FXR Studio (convert, inspect, transform, JSON)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .core import bb_to_ds3, fxr3_codec, fxr3_ops


def _load_fxr3_any(path: Path) -> fxr3_codec.FXR3File:
    data = path.read_bytes()
    if data[:8] == b"FXR\0\0\0\2\0":
        raise ValueError(f"{path.name} is Bloodborne FXR2; run 'convert' first to translate to FXR3.")
    return fxr3_codec.read_fxr3(data)


def run_cli(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="souls-fxr-studio", description="Souls FXR Studio CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_conv = sub.add_parser("convert", help="Translate Bloodborne FXR2 -> DS3 FXR3")
    p_conv.add_argument("input", type=Path)
    p_conv.add_argument("output", type=Path)
    p_conv.add_argument("--id", type=int, required=True, help="Target DS3 FXR ID")
    p_conv.add_argument("--tpf-remap", type=Path, default=None, help="Optional JSON texture ID remap")

    p_ins = sub.add_parser("inspect", help="Inspect FXR3 structure, resources, and color swatches")
    p_ins.add_argument("input", type=Path)

    p_rec = sub.add_parser("recolor", help="Globally recolor FXR3")
    p_rec.add_argument("input", type=Path)
    p_rec.add_argument("output", type=Path)
    p_rec.add_argument("--mode", choices=["replace", "shift", "tint"], default="replace")
    p_rec.add_argument("--color", default="#ff8800")
    p_rec.add_argument("--hue-shift", type=float, default=0.0)
    p_rec.add_argument("--sat", type=float, default=1.0)
    p_rec.add_argument("--val", type=float, default=1.0)
    p_rec.add_argument("--alpha", type=float, default=1.0)

    p_sc = sub.add_parser("scale", help="Globally scale FXR3 particle sizes, emitters, speeds, and lights")
    p_sc.add_argument("input", type=Path)
    p_sc.add_argument("output", type=Path)
    p_sc.add_argument("--factor", type=float, required=True)

    p_rt = sub.add_parser("retime", help="Adjust FXR3 playback rate (rate > 1 = faster)")
    p_rt.add_argument("input", type=Path)
    p_rt.add_argument("output", type=Path)
    p_rt.add_argument("--rate", type=float, required=True)

    p_rep = sub.add_parser("replace-resources", help="Replace texture/model/sound/sub-FXR IDs in FXR3")
    p_rep.add_argument("input", type=Path)
    p_rep.add_argument("output", type=Path)
    p_rep.add_argument("--type", choices=["texture", "model", "sound", "sub_fxr"], default="texture")
    p_rep.add_argument("--old-id", type=int, required=True)
    p_rep.add_argument("--new-id", type=int, required=True)

    p_tj = sub.add_parser("to-json", help="Export FXR3 to lossless JSON")
    p_tj.add_argument("input", type=Path)
    p_tj.add_argument("output", type=Path)

    p_fj = sub.add_parser("from-json", help="Compile lossless JSON back to FXR3 binary")
    p_fj.add_argument("input", type=Path)
    p_fj.add_argument("output", type=Path)

    args = ap.parse_args(argv)

    if args.cmd == "convert":
        tpf_remap = {}
        if args.tpf_remap is not None:
            tpf_remap = {int(k): int(v) for k, v in json.loads(args.tpf_remap.read_text(encoding="utf-8")).items()}
        res = bb_to_ds3.translate_fxr2_to_fxr3(args.input, args.id, args.output, tpf_remap)
        print(f"CONVERTED {args.input.name} -> {args.output} ({res['size']} B, {res['layers']} layers)")
        return 0

    if args.cmd == "inspect":
        fxr = _load_fxr3_any(args.input)
        info = fxr3_ops.inspect_fxr3(fxr)
        print(json.dumps(info, indent=2))
        return 0

    if args.cmd == "recolor":
        fxr = _load_fxr3_any(args.input)
        out_fxr, ch = fxr3_ops.recolor_fxr3(
            fxr,
            mode=args.mode,
            hex_color=args.color,
            hue_shift=args.hue_shift,
            sat_mult=args.sat,
            val_mult=args.val,
            alpha_mult=args.alpha,
        )
        args.output.write_bytes(fxr3_codec.write_fxr3(out_fxr))
        print(f"RECOLORED {args.output} ({ch} props updated)")
        return 0

    if args.cmd == "scale":
        fxr = _load_fxr3_any(args.input)
        out_fxr, ch = fxr3_ops.scale_fxr3(fxr, factor=args.factor)
        args.output.write_bytes(fxr3_codec.write_fxr3(out_fxr))
        print(f"SCALED {args.output} ({ch} props updated)")
        return 0

    if args.cmd == "retime":
        fxr = _load_fxr3_any(args.input)
        out_fxr, ch = fxr3_ops.retime_fxr3(fxr, rate=args.rate)
        args.output.write_bytes(fxr3_codec.write_fxr3(out_fxr))
        print(f"RETIMED {args.output} ({ch} props updated)")
        return 0

    if args.cmd == "replace-resources":
        fxr = _load_fxr3_any(args.input)
        out_fxr, ch = fxr3_ops.replace_resources_fxr3(
            fxr, [{"type": args.type, "old_id": args.old_id, "new_id": args.new_id}]
        )
        args.output.write_bytes(fxr3_codec.write_fxr3(out_fxr))
        print(f"REPLACED {args.output} ({ch} slots updated)")
        return 0

    if args.cmd == "to-json":
        fxr = _load_fxr3_any(args.input)
        args.output.write_text(json.dumps(fxr3_ops.fxr3_to_dict(fxr), indent=2), encoding="utf-8")
        print(f"EXPORTED {args.output}")
        return 0

    if args.cmd == "from-json":
        fxr = fxr3_ops.dict_to_fxr3(json.loads(args.input.read_text(encoding="utf-8")))
        fxr3_codec.validate_fxr3(fxr)
        args.output.write_bytes(fxr3_codec.write_fxr3(fxr))
        print(f"COMPILED {args.output}")
        return 0

    return 1
