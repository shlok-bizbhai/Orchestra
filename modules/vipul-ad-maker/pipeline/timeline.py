"""Decide when each scene and each voice line starts, so the voice and the scenes stay in time."""
from dataclasses import dataclass

START, GAP, LEAD, END_HOLD, MIN_TOTAL = 0.35, 0.32, 0.15, 2.4, 15.0
# how long each scene's own animation needs (from the in-scene timings of gen_ads_v4.scene_js)
MIN_LEN = {"hook": 2.8, "circle": 2.8, "phone": 3.2, "chat": 6.2, "pills": 2.9, "end": 3.4}


@dataclass
class Timeline:
    scene_starts: list
    line_starts: list
    total: float


def plan(scene_types, line_durs):
    assert len(scene_types) == len(line_durs)
    scene_starts, line_starts = [], []
    prev_start = prev_type = None
    last_end = 0.0
    for typ, durs in zip(scene_types, line_durs):
        if prev_type is None:
            s, t = 0.0, START
        else:
            s = round(max(prev_start + MIN_LEN[prev_type], last_end + GAP), 2)
            t = s + LEAD
        starts = []
        for d in durs:
            starts.append(round(t, 2))
            last_end = t + d
            t = last_end + GAP
        scene_starts.append(s)
        line_starts.append(starts)
        prev_start, prev_type = s, typ
    total = max(MIN_TOTAL, prev_start + MIN_LEN[prev_type], last_end + END_HOLD)
    return Timeline(scene_starts, line_starts, round(total, 2))
