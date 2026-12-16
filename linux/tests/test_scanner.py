from pukeygoddess_pet.scanner import ScreenInfo, records_to_snapshot
from pukeygoddess_pet.geometry import PixelRect


def _rec(**kw):
    base = dict(id="w1", x=100, y=100, w=500, h=400, normal=True, dialog=False, dock=False,
                desktop=False, popup=False, utility=False, splash=False, toolbar=False,
                menu=False, notification=False, minimized=False, hidden=False, deleted=False,
                fullscreen=False, active=False, onDesk=True, onActivity=True, pid=42,
                caption="t", cls="", desktopFile="", stack=0)
    base.update(kw)
    return base


SCREENS = [ScreenInfo("eDP-1", PixelRect(0, 0, 1000, 800))]


def test_basic_filtering():
    recs = [
        _rec(id="ok"),
        _rec(id="min", minimized=True),
        _rec(id="hid", hidden=True),
        _rec(id="offdesk", onDesk=False),
        _rec(id="own", pid=999),  # own pid given below
        _rec(id="tiny", x=0, y=0, w=20, h=20),
    ]
    snap = records_to_snapshot(recs, SCREENS, own_pid=999)
    ids = {w.id for w in snap.windows}
    assert ids == {"ok"}


def test_dock_subtracts_work_area():
    recs = [_rec(id="panel", dock=True, x=0, y=760, w=1000, h=40, normal=False)]
    snap = records_to_snapshot(recs, SCREENS, own_pid=999)
    assert snap.work_areas == [PixelRect(0, 0, 1000, 760)]
    assert snap.windows == []


def test_fullscreen_rect_and_all_ids():
    recs = [_rec(id="fs", fullscreen=True, x=0, y=0, w=1000, h=800)]
    snap = records_to_snapshot(recs, SCREENS, own_pid=999)
    assert snap.fullscreen_rects == [PixelRect(0, 0, 1000, 800)]
    assert "fs" in snap.all_window_ids


def test_z_order_sorted_by_stack():
    # KWin stackingOrder is bottom-to-top: later index covers earlier ones.
    recs = [_rec(id="bottom", stack=0), _rec(id="top", stack=5)]
    snap = records_to_snapshot(recs, SCREENS, own_pid=999)
    assert [w.id for w in snap.windows] == ["top", "bottom"]
    assert snap.windows[0].z_order == 0


def test_topmost_window_owns_contour_boundary_not_covered_one():
    from pukeygoddess_pet.geometry import build_multi_monitor
    top = _rec(id="top", x=100, y=100, w=800, h=600, stack=5)
    bottom = _rec(id="bottom", x=200, y=200, w=600, h=400, stack=0)
    snap = records_to_snapshot([bottom, top], SCREENS, own_pid=999)
    assert [w.id for w in snap.windows] == ["top", "bottom"]
    c = build_multi_monitor(snap.work_areas, snap.windows, 60)
    owners = {s.owner for lp in c.loops for s in lp.segments if s.owner}
    assert "top" in owners and "bottom" not in owners


def test_hidden_dock_does_not_subtract_work_area():
    # Auto-hidden taskbar: KWin still lists the dock window (hidden=True)
    # but it must not shrink the work area.
    recs = [_rec(id="panel", dock=True, hidden=True, x=0, y=1175, w=1969, h=56, normal=False)]
    snap = records_to_snapshot(recs, SCREENS, own_pid=999)
    assert snap.work_areas == [PixelRect(0, 0, 1000, 800)]


def test_kwin_work_area_is_authoritative():
    recs = [_rec(id="panel", dock=True, hidden=False, x=0, y=760, w=1000, h=40, normal=False)]
    areas = [{"name": "eDP-1", "x": 0, "y": 0, "w": 1000, "h": 800}]
    snap = records_to_snapshot(recs, SCREENS, own_pid=999, kwin_work_areas=areas)
    assert snap.work_areas == [PixelRect(0, 0, 1000, 800)]  # dock ignored, KWin area used
    assert snap.windows == []
