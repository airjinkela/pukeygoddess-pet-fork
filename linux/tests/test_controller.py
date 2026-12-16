
from pukeygoddess_pet.clips import ClipLibrary
from pukeygoddess_pet.config import Settings
from pukeygoddess_pet.controller import DesktopSnapshot, PetController, PetState
from pukeygoddess_pet.geometry import PixelRect, TrackedWindow


def make(settings=None, work_areas=None, windows=None):
    s = settings or Settings()
    snap = DesktopSnapshot(work_areas or [PixelRect(0, 0, 1920, 1080)], windows or [], [])
    return PetController(s, ClipLibrary(), snap)


def tick_seconds(c, sec, dt=0.05):
    n = int(sec / dt)
    snap = None
    for _ in range(n):
        snap = c.tick(dt)
    return snap


def test_startup_clip_finishes_into_crawling():
    c = make()
    assert c.state == PetState.STARTUP
    snap = tick_seconds(c, 3.0)
    assert snap.state == PetState.CRAWLING
    assert snap.visible


def test_crawl_moves_along_floor_edge():
    c = make()
    tick_seconds(c, 3.0)
    x0, y0 = c.anchor
    snap = tick_seconds(c, 1.0)
    assert snap.state == PetState.CRAWLING
    assert (c.anchor[0], c.anchor[1]) != (x0, y0)
    # anchor remains on the screen boundary rectangle
    assert c.anchor[1] in (0.0, 1080.0) or c.anchor[0] in (0.0, 1920.0)


def test_thirsty_click_and_drink_cycle():
    s = Settings()
    s.ThirstyEventEnabled = True
    c = make(s)
    tick_seconds(c, 3.0)
    c.trigger_thirsty_now()
    assert c.state == PetState.THIRSTY
    assert c.handle_single_click() is True
    assert c.state == PetState.DRINKING_TOAST
    assert s.TodayDrinkCount == 1
    snap = tick_seconds(c, 15.0)
    assert snap.state == PetState.CRAWLING


def test_drag_and_snap():
    c = make()
    tick_seconds(c, 3.0)
    c.begin_drag(500, 500)
    assert c.state == PetState.DRAGGING
    for i in range(5):
        c.update_drag(500 + i, 500, 0.02)
        c.tick(0.02)
    c.end_drag(504, 500)
    # gentle drop near the floor -> snaps to the boundary and resumes crawling
    assert c.state in (PetState.CRAWLING, PetState.FALLING, PetState.DIZZY)


def test_window_outline_crawl():
    win = TrackedWindow("w1", PixelRect(300, 200, 900, 700), False, 0)
    # spawn is random: retry until the pet starts on the window's top edge loop
    attached = False
    for _ in range(200):
        c = make(windows=[win])
        tick_seconds(c, 3.0)
        if c._attached_window == "w1":
            attached = True
            break
    assert attached
    snap = tick_seconds(c, 1.0)
    assert snap.state == PetState.CRAWLING
    assert c._attached_window == "w1"


def _drag_slow(c, x0, y0, x1, y1):
    c.begin_drag(x0, y0)
    steps = 60
    for i in range(1, steps + 1):
        c.tick(0.016)
        c.update_drag(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps, 0.016)
    for _ in range(10):
        c.tick(0.016)
    c.end_drag(x1, y1)


def test_drop_inside_window_snaps_to_window_edge():
    win = TrackedWindow("w1", PixelRect(300, 200, 900, 700), False, 0)
    c = make(windows=[win])
    tick_seconds(c, 3.0)
    # anchor = cursor + 0.45 * crawl height -> drop at window centre
    _drag_slow(c, 500, 300, 600, 450 - c.crawl_height * 0.45)
    assert c.state == PetState.CRAWLING
    assert c._attached_window == "w1"


def test_drop_near_window_snaps_to_window_edge():
    win = TrackedWindow("w1", PixelRect(300, 200, 900, 700), False, 0)
    c = make(windows=[win])
    tick_seconds(c, 3.0)
    # anchor 100px above the window top (beyond old 0.85h snap radius, within 1.5h)
    _drag_slow(c, 500, 300, 500, 100 - c.crawl_height * 0.45)
    assert c.state == PetState.CRAWLING
    assert c._attached_window == "w1"
    assert c._attached_edge_kind == 0  # EdgeKind.FLOOR (window top edge)


def test_drop_far_from_window_still_falls():
    win = TrackedWindow("w1", PixelRect(300, 200, 900, 700), False, 0)
    c = make(windows=[win])
    tick_seconds(c, 3.0)
    _drag_slow(c, 500, 300, 1400, 800)
    assert c.state == PetState.FALLING


def test_flick_over_window_throws_instead_of_snapping():
    """A fast flick (>=300px/s) over a window must THROW, not snap: the
    snap branches are gated by is_flick only (slow/soft release)."""
    win = TrackedWindow("w1", PixelRect(300, 200, 900, 700), False, 0)
    c = make(windows=[win])
    tick_seconds(c, 3.0)
    tx, ty = 600, 450 - c.crawl_height * 0.45  # window centre anchor
    c.begin_drag(500, 300)
    x, y = 500.0, 300.0
    for _ in range(11):  # reach the target at ~15px/16ms and release immediately
        c.tick(0.016)
        dx, dy = tx - x, ty - y
        d = (dx * dx + dy * dy) ** 0.5
        if d <= 15:
            x, y = tx, ty
        else:
            x += dx / d * 15
            y += dy / d * 15
        c.update_drag(x, y, 0.016)
    c.end_drag(x, y)
    assert c.state == PetState.FALLING
