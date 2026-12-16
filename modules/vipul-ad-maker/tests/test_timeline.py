from pipeline.timeline import plan


def test_short_line_waits_for_min_len():
    t = plan(["hook", "chat"], [[2.0], [1.0]])
    assert t.scene_starts == [0.0, 2.8] and t.line_starts == [[0.35], [2.95]]


def test_long_line_pushes_next_scene():
    t = plan(["hook", "end"], [[3.0], [1.0]])
    assert t.scene_starts[1] == 3.67


def test_two_lines_in_one_scene():
    t = plan(["hook", "chat", "end"], [[1.0], [1.5, 1.5], [1.0]])
    assert t.line_starts[1] == [2.95, 4.77]


def test_total_has_floor_and_end_hold():
    assert plan(["hook"], [[1.0]]).total == 15.0
    assert plan(["hook"] * 6, [[2.6]] * 6).total > 15.0
