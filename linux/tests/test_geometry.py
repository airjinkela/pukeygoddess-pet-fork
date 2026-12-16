from pukeygoddess_pet.geometry import (
    EdgeKind, PixelRect,
    TrackedWindow, build, build_multi_monitor, find_closest, find_landing_floor_below,
)


def _loop_kinds(loop):
    return [s.kind for s in loop.segments]


def test_single_screen_no_windows_is_the_full_rectangle():
    wa = PixelRect(0, 0, 1920, 1080)
    c = build(wa, [], 80)
    assert len(c.loops) == 1
    loop = c.loops[0]
    assert loop.total_length == 2 * (1920 + 1080)
    kinds = set(_loop_kinds(loop))
    assert kinds == {EdgeKind.FLOOR, EdgeKind.CEILING, EdgeKind.LEFT_WALL, EdgeKind.RIGHT_WALL}
    # The floor edge is the bottom screen edge, crawling leftwards (forward tangent -x).
    floors = [s for s in loop.segments if s.kind == EdgeKind.FLOOR]
    assert len(floors) == 1
    assert floors[0].y1 == floors[0].y2 == 1080
    assert floors[0].x1 > floors[0].x2
    assert floors[0].is_screen_edge


def test_window_creates_an_inner_loop():
    wa = PixelRect(0, 0, 1920, 1080)
    win = TrackedWindow("w1", PixelRect(400, 200, 1200, 800), False, 0)
    c = build(wa, [win], 80)
    assert len(c.loops) == 2
    inner = min(c.loops, key=lambda l: l.total_length)
    assert inner.total_length == 2 * (800 + 600)
    # The window's TOP edge is a Floor edge (solid below, empty above), owned by the window.
    floor = [s for s in inner.segments if s.kind == EdgeKind.FLOOR][0]
    assert floor.owner == "w1"
    assert floor.y1 == 200 and floor.x1 > floor.x2
    # The window's BOTTOM edge is a Ceiling edge owned by the window.
    ceil = [s for s in inner.segments if s.kind == EdgeKind.CEILING][0]
    assert ceil.owner == "w1" and ceil.y1 == 800 and ceil.x2 > ceil.x1


def test_find_closest_and_landing_floor():
    wa = PixelRect(0, 0, 1000, 800)
    win = TrackedWindow("w1", PixelRect(200, 300, 600, 500), False, 0)
    c = build(wa, [win], 60)
    hit = find_closest(c, 400, 280)
    assert hit is not None
    loop, seg, loop_dist, x, y, dist = hit
    assert seg.kind == EdgeKind.FLOOR and abs(y - 300) < 1e-6 and dist < 30

    # Just below the window is its underside (Ceiling edge).
    hit2 = find_closest(c, 400, 520)
    assert hit2 is not None and hit2[1].kind == EdgeKind.CEILING and abs(hit2[4] - 500) < 1e-6

    floor_y, loop2, seg2, _ = find_landing_floor_below(c, 400, 100)
    assert floor_y == 300  # window top edge
    assert seg2 is not None and seg2.owner == "w1"

    floor_y2, _, _, _ = find_landing_floor_below(c, 900, 100)
    assert floor_y2 == 800  # bottom screen edge when no window below


def test_narrow_gap_is_closed():
    wa = PixelRect(0, 0, 1000, 800)
    # two windows with a 30px vertical corridor -> gap threshold 80 closes it
    w1 = TrackedWindow("a", PixelRect(100, 100, 500, 500), False, 0)
    w2 = TrackedWindow("b", PixelRect(530, 100, 900, 500), False, 1)
    c = build(wa, [w1, w2], 80)
    # corridor gone -> a single merged obstacle outline (only outer screen + merged block)
    assert len(c.loops) == 2
    inner = min(c.loops, key=lambda l: l.total_length)
    assert inner.total_length == 2 * (900 - 100 + 400)


def test_maximized_window_falls_back_to_screen_union():
    wa = PixelRect(0, 0, 1000, 800)
    win = TrackedWindow("w", PixelRect(0, 0, 1000, 800), True, 0)
    c = build(wa, [win], 80)
    assert c.is_maximized_fallback is True
    assert len(c.loops) == 1
    assert c.loops[0].total_length == 2 * (1000 + 800)


def test_negative_coordinates_and_two_monitors():
    left = PixelRect(-1920, 0, 0, 1080)
    right = PixelRect(0, 0, 1920, 1080)
    c = build_multi_monitor([left, right], [], 80)
    assert len(c.loops) == 1  # seam dissolved
    assert c.loops[0].total_length == 2 * (3840 + 1080)
    assert c.contains_point_in_any_screen(-1000, 500)
    assert not c.contains_point_in_any_screen(2000, 500)


def test_loop_sample_at_roundtrip():
    wa = PixelRect(0, 0, 100, 100)
    c = build(wa, [], 40)
    loop = c.loops[0]
    seg, idx, local, x, y = loop.sample_at(0)
    assert (x, y) == (seg.x1, seg.y1)
    seg2, idx2, local2, x2, y2 = loop.sample_at(loop.total_length * 0.999999)
    assert 0 <= idx2 < len(loop.segments)
    # wrap_distance is periodic
    assert abs(loop.wrap_distance(loop.total_length + 5) - 5) < 1e-9
