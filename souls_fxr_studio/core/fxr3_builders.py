"""Pure-Python DS3 FXR3 v4 action & graph constructors (zero vanilla XML templates)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Iterable

from .fxr3_codec import (
    FFXActionCall,
    FFXEffectCallA,
    FFXEffectCallB,
    FFXField,
    FFXProperty,
    FFXState,
    FFXTransition,
    FXR3File,
    Section10,
    _append_action_el,
    _append_effect_a_el,
    fxr3_to_xml,
)


def f_int(v: int = 0) -> FFXField:
    return FFXField(False, int(v))


def f_flt(v: float = 0.0) -> FFXField:
    return FFXField(True, float(v))


def p_empty(ta: int = 0, tb: int = 0) -> FFXProperty:
    return FFXProperty(type_enum_a=ta, type_enum_b=tb)


def p_flt(v: float) -> FFXProperty:
    return FFXProperty(type_enum_a=32, type_enum_b=8, fields=[f_flt(v)])


def p_rgba(r: float, g: float, b: float, a: float) -> FFXProperty:
    return FFXProperty(
        type_enum_a=35,
        type_enum_b=11,
        fields=[f_flt(r), f_flt(g), f_flt(b), f_flt(a)],
    )


def _int_fields(n: int, overrides: dict[int, FFXField] | None = None) -> list[FFXField]:
    out = [f_int(0) for _ in range(n)]
    if overrides:
        for idx, val in overrides.items():
            out[idx] = val
    return out


def _empty_props(n: int, overrides: dict[int, FFXProperty] | None = None, default_ta: int = 0, default_tb: int = 0) -> list[FFXProperty]:
    out = [p_empty(default_ta, default_tb) for _ in range(n)]
    if overrides:
        for idx, prop in overrides.items():
            out[idx] = prop
    return out


def _std_f2(n: int, overrides: dict[int, FFXField] | None = None) -> list[FFXField]:
    base: dict[int, FFXField] = {
        2: f_int(8),
        5: f_flt(1.0),
        6: f_flt(1.0),
        7: f_flt(1.0),
        8: f_flt(1.0),
        14: f_flt(-1.0),
        15: f_flt(-1.0),
        16: f_flt(-1.0),
        17: f_flt(-1.0),
        18: f_flt(-1.0),
        19: f_flt(-1.0),
        25: f_flt(1.0),
    }
    if overrides:
        base.update(overrides)
    return _int_fields(n, base)


def _std_p2(n: int = 7) -> list[FFXProperty]:
    return _empty_props(
        n,
        {
            0: p_empty(16, 4),
            1: p_empty(16, 4),
            3: p_empty(19, 7),
            4: p_empty(19, 7),
            5: p_empty(19, 7),
        },
    )


def build_action(action_id: int) -> FFXActionCall:
    aid = int(action_id)

    if aid == 0:
        return FFXActionCall(action_id=0, unk02=False, unk03=True, unk04=0)

    if aid == 1:
        return FFXActionCall(
            action_id=1,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(4, {2: p_empty(16, 4)}),
            fields1=_int_fields(3),
        )

    if aid == 34:
        return FFXActionCall(
            action_id=34,
            unk02=False,
            unk03=True,
            unk04=3,
            properties1=_empty_props(6, {1: p_empty(16, 4), 3: p_empty(16, 4), 5: p_empty(16, 4)}),
            fields1=_int_fields(1),
        )

    if aid == 35:
        return FFXActionCall(
            action_id=35,
            unk02=False,
            unk03=True,
            unk04=0,
            fields1=_int_fields(6),
        )

    if aid == 36:
        return FFXActionCall(
            action_id=36,
            unk02=False,
            unk03=True,
            unk04=1,
            fields1=_int_fields(12, {9: f_flt(360.0), 10: f_flt(360.0), 11: f_flt(360.0)}),
        )

    if aid == 55:
        return FFXActionCall(
            action_id=55,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(3, {2: p_empty(16, 4)}),
            fields1=_int_fields(2),
        )

    if aid == 60:
        return FFXActionCall(
            action_id=60,
            unk02=False,
            unk03=True,
            unk04=1,
            properties1=_empty_props(3, {1: p_empty(16, 4), 2: p_empty(16, 4)}),
            fields1=_int_fields(2),
        )

    if aid == 64:
        return FFXActionCall(
            action_id=64,
            unk02=False,
            unk03=True,
            unk04=2,
            properties1=_empty_props(4, {2: p_empty(16, 4)}),
            fields1=_int_fields(2),
        )

    if aid == 75:
        return FFXActionCall(
            action_id=75,
            unk02=False,
            unk03=True,
            unk04=0,
            fields1=[f_int(0), f_flt(1.0), f_int(0)],
        )

    if aid == 83:
        return FFXActionCall(
            action_id=83,
            unk02=False,
            unk03=True,
            unk04=5,
            properties1=_empty_props(5, {0: p_empty(16, 4), 2: p_empty(16, 4)}),
            fields1=_int_fields(3),
        )

    if aid == 84:
        return FFXActionCall(
            action_id=84,
            unk02=False,
            unk03=True,
            unk04=4,
            properties1=_empty_props(4, {2: p_empty(16, 4)}),
            fields1=_int_fields(2),
        )

    if aid == 105:
        return FFXActionCall(
            action_id=105,
            unk02=False,
            unk03=True,
            unk04=5,
            properties1=_empty_props(5, {2: p_empty(16, 4)}),
            fields1=_int_fields(3),
        )

    if aid == 106:
        return FFXActionCall(
            action_id=106,
            unk02=False,
            unk03=True,
            unk04=6,
            properties1=_empty_props(6, {2: p_empty(16, 4)}),
            fields1=_int_fields(4),
        )

    if aid == 113:
        return FFXActionCall(
            action_id=113,
            unk02=False,
            unk03=True,
            unk04=7,
            properties1=_empty_props(10, {2: p_empty(16, 4), 5: p_empty(16, 4), 7: p_empty(16, 4), 9: p_empty(16, 4)}),
            fields1=_int_fields(4),
        )

    if aid == 128:
        return FFXActionCall(
            action_id=128,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=[p_flt(-0.0333333351)],
            fields1=[f_int(0), f_int(1), f_int(1), f_int(0)],
        )

    if aid == 129:
        return FFXActionCall(
            action_id=129,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=[p_flt(-0.0333333351)],
            fields1=[f_int(1)],
        )

    if aid == 130:
        return FFXActionCall(
            action_id=130,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(8),
            fields1=_int_fields(9),
        )

    if aid == 131:
        return FFXActionCall(
            action_id=131,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=[
                p_empty(0, 0),
                p_empty(16, 4),
                p_empty(16, 4),
                p_empty(16, 4),
                p_empty(19, 7),
            ],
            fields1=[f_int(0)],
        )

    if aid == 132:
        return FFXActionCall(
            action_id=132,
            unk02=True,
            unk03=False,
            unk04=0,
            fields1=[f_int(0)],
        )

    if aid == 133:
        return FFXActionCall(
            action_id=133,
            unk02=True,
            unk03=False,
            unk04=0,
            properties1=[p_flt(-0.0333333351)],
            fields1=[f_int(1), f_int(100), f_int(1000), f_int(1000), f_int(1000)],
        )

    if aid == 199:
        return FFXActionCall(
            action_id=199,
            unk02=True,
            unk03=False,
            unk04=0,
            section10s=[Section10(fields=[f_int(0)])],
        )

    if aid == 300:
        return FFXActionCall(
            action_id=300,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=[p_flt(1.0), p_empty(16, 4), p_flt(-1.0)],
            fields1=[f_int(1), f_int(1)],
        )

    if aid == 301:
        return FFXActionCall(
            action_id=301,
            unk02=False,
            unk03=True,
            unk04=1,
            properties1=[p_flt(0.25), p_empty(16, 4), p_flt(-1.0)],
            fields1=[f_int(-1), f_int(1)],
        )

    if aid == 399:
        return FFXActionCall(action_id=399, unk02=False, unk03=True, unk04=2)

    if aid == 400:
        return FFXActionCall(action_id=400, unk02=False, unk03=True, unk04=0, fields1=[f_int(0)])

    if aid == 401:
        return FFXActionCall(
            action_id=401,
            unk02=False,
            unk03=True,
            unk04=1,
            properties1=[p_flt(0.2), p_empty(0, 0)],
            fields1=[f_int(0)],
        )

    if aid == 403:
        return FFXActionCall(
            action_id=403,
            unk02=False,
            unk03=True,
            unk04=3,
            properties1=[p_empty(16, 4)],
            fields1=[f_int(0)],
        )

    if aid == 404:
        return FFXActionCall(
            action_id=404,
            unk02=False,
            unk03=True,
            unk04=4,
            properties1=[p_flt(1.0), p_empty(16, 4), p_flt(1.0)],
            fields1=[f_int(0), f_int(1)],
        )

    if aid == 500:
        return FFXActionCall(action_id=500, unk02=False, unk03=True, unk04=0)

    if aid == 501:
        return FFXActionCall(
            action_id=501,
            unk02=False,
            unk03=True,
            unk04=1,
            properties1=[p_empty(0, 0), p_empty(0, 0)],
        )

    if aid == 602:
        return FFXActionCall(
            action_id=602,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(
                9,
                {
                    0: p_empty(16, 4),
                    1: p_empty(16, 4),
                    2: p_rgba(1.0, 1.0, 1.0, 1.0),
                    3: p_empty(19, 7),
                    4: p_empty(19, 7),
                    5: p_rgba(0.0, 0.0, 0.0, 1.0),
                    6: p_flt(0.005),
                    7: p_flt(0.1),
                    8: p_empty(19, 7),
                },
            ),
            properties2=_std_p2(7),
            fields1=[f_int(4), f_int(-1)],
            fields2=_std_f2(30),
        )

    if aid == 603:
        return FFXActionCall(
            action_id=603,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(
                23,
                {
                    3: p_flt(1.0),
                    4: p_flt(1.0),
                    5: p_rgba(1.0, 1.0, 1.0, 1.0),
                    6: p_empty(19, 7),
                    7: p_empty(19, 7),
                    13: p_empty(16, 4),
                    15: p_empty(16, 4),
                    20: p_empty(16, 4),
                },
            ),
            properties2=_std_p2(7),
            fields1=_int_fields(
                17,
                {
                    0: f_int(1),
                    3: f_int(4),
                    4: f_flt(1.0),
                    5: f_flt(1.0),
                    8: f_int(8),
                    9: f_int(64),
                    10: f_int(1),
                    11: f_int(-1),
                    12: f_int(-1),
                    13: f_flt(-1.0),
                    14: f_int(1),
                },
            ),
            fields2=_std_f2(28, {13: f_int(2), 25: f_flt(0.25)}),
        )

    if aid == 604:
        return FFXActionCall(
            action_id=604,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(
                41,
                {
                    3: p_empty(16, 4),
                    4: p_empty(16, 4),
                    9: p_empty(16, 4),
                    11: p_empty(16, 4),
                    14: p_rgba(1.0, 1.0, 1.0, 1.0),
                    15: p_empty(19, 7),
                    16: p_empty(19, 7),
                    17: p_empty(19, 7),
                    18: p_empty(19, 7),
                    19: p_empty(19, 7),
                    22: p_empty(16, 4),
                    27: p_empty(16, 4),
                    28: p_empty(16, 4),
                    31: p_flt(1.0),
                    32: p_flt(1.0),
                    33: p_empty(16, 4),
                    34: p_empty(16, 4),
                    39: p_empty(16, 4),
                    40: p_empty(16, 4),
                },
            ),
            properties2=_std_p2(7),
            fields1=_int_fields(
                15,
                {
                    0: f_int(1),
                    4: f_int(4),
                    5: f_int(1),
                    7: f_int(8),
                    8: f_int(64),
                    9: f_int(1),
                    10: f_int(-1),
                    11: f_int(-1),
                    12: f_int(1),
                },
            ),
            fields2=_std_f2(30),
        )

    if aid == 605:
        return FFXActionCall(
            action_id=605,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(
                25,
                {
                    0: p_empty(16, 4),
                    1: p_empty(16, 4),
                    2: p_empty(16, 4),
                    7: p_empty(16, 4),
                    9: p_empty(16, 4),
                    11: p_empty(16, 4),
                    12: p_rgba(1.0, 1.0, 1.0, 1.0),
                    13: p_empty(19, 7),
                    14: p_empty(19, 7),
                    21: p_empty(16, 4),
                    23: p_empty(16, 4),
                },
            ),
            properties2=_std_p2(8),
            fields1=_int_fields(
                19,
                {
                    0: f_int(2),
                    2: f_flt(1.0),
                    3: f_flt(1.0),
                    4: f_flt(1.0),
                    6: f_int(1),
                    7: f_int(1),
                    8: f_int(1),
                    9: f_int(-1),
                    10: f_int(-1),
                    11: f_int(1),
                    12: f_int(1),
                    13: f_int(1),
                    16: f_int(1),
                    17: f_flt(1.0),
                },
            ),
            fields2=_std_f2(29, {24: f_flt(1.0), 26: f_int(1)}),
        )

    if aid == 606:
        return FFXActionCall(
            action_id=606,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(
                14,
                {
                    0: p_empty(16, 4),
                    1: p_empty(16, 4),
                    4: p_rgba(1.0, 1.0, 1.0, 1.0),
                    5: p_empty(19, 7),
                    6: p_empty(19, 7),
                    9: p_empty(16, 4),
                    10: p_empty(16, 4),
                    13: p_flt(-1.0),
                },
            ),
            properties2=_std_p2(7),
            fields1=_int_fields(
                16,
                {
                    0: f_int(4),
                    5: f_flt(1.0),
                    6: f_int(1),
                    7: f_int(1),
                    9: f_flt(1.0),
                    11: f_int(32),
                    12: f_int(1),
                    13: f_int(-1),
                    14: f_int(-1),
                },
            ),
            fields2=_std_f2(29, {21: f_int(1), 27: f_int(1)}),
        )

    if aid == 607:
        return FFXActionCall(
            action_id=607,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(
                16,
                {
                    3: p_empty(16, 4),
                    4: p_empty(16, 4),
                    5: p_empty(16, 4),
                    6: p_rgba(1.0, 1.0, 1.0, 1.0),
                    7: p_empty(19, 7),
                    8: p_flt(0.25),
                    9: p_empty(16, 4),
                    10: p_empty(16, 4),
                    11: p_empty(16, 4),
                },
            ),
            properties2=_std_p2(7),
            fields1=_int_fields(
                13,
                {
                    0: f_int(1),
                    2: f_int(1),
                    6: f_int(2),
                    7: f_flt(1.0),
                    8: f_flt(1.0),
                    9: f_flt(1.0),
                    10: f_int(1),
                    11: f_int(-1),
                },
            ),
            fields2=_std_f2(30, {3: f_flt(1.0), 21: f_int(1), 27: f_int(1)}),
        )

    if aid == 608:
        return FFXActionCall(
            action_id=608,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(
                8,
                {
                    5: p_rgba(1.0, 1.0, 1.0, 1.0),
                    6: p_empty(19, 7),
                    7: p_flt(0.01),
                },
            ),
            properties2=_std_p2(7),
            fields1=_int_fields(5, {0: f_int(4), 3: f_int(1)}),
            fields2=_std_f2(
                28,
                {
                    3: f_flt(1.0),
                    16: f_flt(15.0),
                    17: f_flt(20.0),
                    19: f_flt(20.0),
                    20: f_flt(0.5),
                    21: f_int(1),
                    27: f_int(1),
                },
            ),
        )

    if aid == 609:
        return FFXActionCall(
            action_id=609,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(
                10,
                {
                    0: p_rgba(1.0, 1.0, 1.0, 1.0),
                    1: p_rgba(1.0, 1.0, 1.0, 1.0),
                    2: p_flt(4.0),
                    4: p_empty(16, 4),
                    5: p_empty(16, 4),
                    6: p_empty(16, 4),
                    7: p_flt(1.0),
                    8: p_flt(1.0),
                    9: p_flt(1.0),
                },
            ),
            properties2=_empty_props(2, {0: p_empty(16, 4), 1: p_empty(16, 4)}),
            fields1=[f_int(1), f_int(0)],
            fields2=_int_fields(
                24,
                {
                    0: f_int(1),
                    1: f_int(1),
                    2: f_flt(1.0),
                    3: f_flt(0.5),
                    7: f_flt(0.25),
                    8: f_flt(0.5),
                    9: f_flt(0.875),
                    11: f_int(1),
                    12: f_flt(1.0),
                    13: f_int(150),
                    14: f_flt(1.0),
                    16: f_int(2),
                    17: f_int(1),
                    22: f_int(100),
                },
            ),
        )

    if aid == 10000:
        return FFXActionCall(
            action_id=10000,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(
                21,
                {
                    13: p_rgba(1.0, 1.0, 1.0, 1.0),
                    14: p_empty(16, 4),
                },
            ),
            properties2=_std_p2(7),
            fields1=_int_fields(
                161,
                {
                    0: f_int(100),
                    4: f_int(3),
                    6: f_flt(0.1),
                    7: f_flt(0.1),
                    8: f_flt(0.1),
                    12: f_flt(1.0),
                    13: f_flt(1.0),
                    14: f_flt(1.0),
                    18: f_int(30),
                    19: f_int(1),
                    21: f_int(100),
                    22: f_int(50),
                    25: f_int(1),
                    27: f_int(2),
                    31: f_int(120),
                    60: f_flt(360.0),
                    70: f_int(1),
                    71: f_flt(0.05),
                    72: f_flt(0.05),
                    73: f_flt(1.0),
                    77: f_flt(0.05),
                    78: f_flt(0.05),
                    95: f_flt(1.0),
                    96: f_flt(1.0),
                    105: f_int(4),
                    106: f_int(8),
                    107: f_int(32),
                    108: f_int(1),
                    110: f_int(32),
                    111: f_int(-1),
                    112: f_int(-1),
                    114: f_int(1),
                    117: f_flt(1.0),
                    118: f_flt(1.0),
                    119: f_flt(1.0),
                    120: f_flt(1.0),
                    121: f_flt(1.0),
                    122: f_flt(1.0),
                    123: f_flt(1.0),
                    124: f_flt(1.0),
                    125: f_flt(1.0),
                    126: f_flt(1.0),
                    128: f_flt(1.0),
                    129: f_flt(1.0),
                    130: f_flt(1.0),
                    131: f_flt(1.0),
                    138: f_int(8),
                    146: f_int(1),
                    147: f_int(2),
                    148: f_int(1),
                    156: f_flt(0.0001),
                    157: f_flt(0.0001),
                    158: f_flt(0.0001),
                    159: f_flt(1.0),
                },
            ),
            fields2=_std_f2(30),
        )

    if aid == 10003:
        return FFXActionCall(
            action_id=10003,
            unk02=False,
            unk03=True,
            unk04=0,
            properties1=_empty_props(
                10,
                {
                    0: p_flt(1.0),
                    1: p_flt(1.0),
                    2: p_rgba(1.0, 1.0, 1.0, 1.0),
                    3: p_rgba(1.0, 1.0, 1.0, 1.0),
                    4: p_rgba(1.0, 1.0, 1.0, 1.0),
                    8: p_flt(0.5),
                    9: p_flt(0.5),
                },
            ),
            fields1=_int_fields(
                30,
                {
                    1: f_int(4),
                    2: f_flt(1.0),
                    3: f_flt(0.3),
                    4: f_flt(1.0),
                    5: f_flt(1.0),
                    6: f_flt(1.0),
                    7: f_flt(1.0),
                    8: f_int(200),
                    9: f_flt(1.0),
                    10: f_flt(1.0),
                    11: f_flt(1.0),
                    13: f_flt(-5000.0),
                    15: f_flt(1.0),
                    18: f_flt(1.0),
                    19: f_flt(1.0),
                    20: f_flt(1.0),
                    21: f_flt(1.0),
                    22: f_flt(-1.0),
                    23: f_flt(-1.0),
                    25: f_flt(1.0),
                    26: f_flt(1.0),
                    27: f_flt(1.0),
                    28: f_flt(-1.0),
                },
            ),
        )

    if aid == 10100:
        return FFXActionCall(
            action_id=10100,
            unk02=False,
            unk03=True,
            unk04=0,
            fields1=_int_fields(56, {1: f_int(1), 2: f_int(1), 3: f_int(1), 23: f_int(-1)}),
        )

    if aid == 10400:
        return FFXActionCall(
            action_id=10400,
            unk02=False,
            unk03=True,
            unk04=0,
            fields1=[f_int(1) for _ in range(65)],
        )

    if aid == 10500:
        return FFXActionCall(
            action_id=10500,
            unk02=False,
            unk03=True,
            unk04=0,
            fields1=_int_fields(9),
        )

    raise KeyError(f"Unsupported DS3 FXR3 ActionID: {aid}")


def action_to_xml(act: FFXActionCall) -> ET.Element:
    tmp = ET.Element("_Tmp")
    _append_action_el(tmp, act)
    return tmp[0]


def build_action_xml(action_id: int) -> ET.Element:
    return action_to_xml(build_action(action_id))


def _build_layer_node(slot_ids: Iterable[int]) -> FFXEffectCallA:
    return FFXEffectCallA(
        effect_id=2200,
        actions=[build_action(199)],
        effect_bs=[FFXEffectCallB(effect_id=1004, actions=[build_action(sid) for sid in slot_ids])],
    )


def effect_a_to_xml(ea: FFXEffectCallA) -> ET.Element:
    el = ET.Element("FFXEffectCallA", {"EffectID": str(ea.effect_id)})
    _append_effect_a_el(el, ea)
    return el


def build_light_layer_node_xml() -> ET.Element:
    return effect_a_to_xml(_build_layer_node((128, 35, 1, 0, 399, 400, 500, 131, 129, 609, 0, 0, 130)))


def build_billboard_layer_node_xml() -> ET.Element:
    return effect_a_to_xml(_build_layer_node((128, 35, 1, 0, 300, 400, 501, 131, 129, 603, 55, 0, 130)))


def build_sound_layer_node_xml() -> ET.Element:
    return effect_a_to_xml(_build_layer_node((128, 35, 1, 75, 399, 400, 500, 131, 129, 0, 0, 0, 130)))


def build_gpu_layer_node_xml() -> ET.Element:
    return effect_a_to_xml(_build_layer_node((128, 35, 0, 0, 399, 400, 500, 131, 129, 10003, 0, 0, 130)))


def build_skeleton_xml(ds3_id: int) -> ET.ElementTree:
    root_ea = FFXEffectCallA(
        effect_id=2000,
        actions=[build_action(10100), build_action(10400), build_action(10500)],
        effect_as=[
            FFXEffectCallA(
                effect_id=2002,
                actions=[build_action(199)],
                effect_bs=[FFXEffectCallB(effect_id=1002, actions=[build_action(133)])],
                effect_as=[
                    FFXEffectCallA(
                        effect_id=2200,
                        actions=[build_action(199)],
                        effect_bs=[
                            FFXEffectCallB(
                                effect_id=1004,
                                actions=[
                                    build_action(128),
                                    build_action(35),
                                    build_action(1),
                                    build_action(0),
                                    build_action(399),
                                    build_action(400),
                                    build_action(500),
                                    build_action(131),
                                    build_action(129),
                                    build_action(0),
                                    build_action(0),
                                    build_action(0),
                                    build_action(130),
                                ],
                            )
                        ],
                        effect_as=[
                            FFXEffectCallA(
                                effect_id=2200,
                                actions=[build_action(199)],
                                effect_bs=[
                                    FFXEffectCallB(
                                        effect_id=1004,
                                        actions=[
                                            build_action(128),
                                            build_action(35),
                                            build_action(1),
                                            build_action(0),
                                            build_action(399),
                                            build_action(400),
                                            build_action(500),
                                            build_action(131),
                                            build_action(129),
                                            build_action(0),
                                            build_action(0),
                                            build_action(0),
                                            build_action(130),
                                        ],
                                    )
                                ],
                                effect_as=[],
                            )
                        ],
                    )
                ],
            )
        ],
    )
    fxr = FXR3File(
        version=4,
        fxr_id=int(ds3_id),
        states=[FFXState(transitions=[FFXTransition()])],
        root_effect_call=root_ea,
    )
    return ET.ElementTree(fxr3_to_xml(fxr))
