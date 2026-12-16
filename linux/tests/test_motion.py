from pukeygoddess_pet.geometry import PixelRect, TrackedWindow
from pukeygoddess_pet.motion import WindowMotionTracker


def _w(rect):
    return TrackedWindow("w1", rect, False, 0)


def test_rect_delta_and_presence():
    t = WindowMotionTracker()
    t.update([_w(PixelRect(100, 100, 300, 200))], 0.0)
    t.update([_w(PixelRect(110, 100, 310, 200))], 0.1)
    assert t.is_window_present("w1")
    assert t.try_get_rect_delta("w1") == (10, 0, 10, 0)
    t.update([], 0.2)
    assert not t.is_window_present("w1")


def test_shake_detection_triggers():
    t = WindowMotionTracker()
    # rapid back-and-forth over ~0.4s
    xs = [100, 200, 80, 220, 70, 230]
    for i, x in enumerate(xs):
        t.update([_w(PixelRect(x, 100, x + 200, 200))], i * 0.08)
    triggered, vx = t.try_consume_shake_event("w1", 0.48)
    assert triggered
    assert abs(vx) <= 240


def test_no_shake_on_slow_move():
    t = WindowMotionTracker()
    for i in range(8):
        t.update([_w(PixelRect(100 + i * 3, 100, 300 + i * 3, 200))], i * 0.08)
    assert t.try_consume_shake_event("w1", 0.64)[0] is False
