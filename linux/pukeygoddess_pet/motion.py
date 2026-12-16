"""Window position history: riding a moving window + shake-to-drop detection.

Port of ``src/FxePet/Core/WindowMotionTracker.cs``.
"""
from __future__ import annotations

from .geometry import PixelRect, TrackedWindow


class _WindowHistory:
    __slots__ = ("samples", "previous_rect", "current_rect", "has_previous", "last_shake_trigger_sec")

    def __init__(self, rect: PixelRect):
        self.samples: list[tuple[float, PixelRect]] = []
        self.previous_rect = rect
        self.current_rect = rect
        self.has_previous = False
        self.last_shake_trigger_sec = -10.0


class WindowMotionTracker:
    def __init__(self) -> None:
        self._histories: dict[str, _WindowHistory] = {}
        self._seen_this_tick: set[str] = set()

    def update(self, windows: list[TrackedWindow], now_sec: float) -> None:
        self._seen_this_tick = set()
        for w in windows:
            self._seen_this_tick.add(w.id)
            h = self._histories.get(w.id)
            if h is None:
                h = _WindowHistory(w.rect)
                self._histories[w.id] = h
            else:
                h.previous_rect = h.current_rect
                h.current_rect = w.rect
                h.has_previous = True
            h.samples.append((now_sec, w.rect))
            prune = 0
            while prune < len(h.samples) and now_sec - h.samples[prune][0] > 0.65:
                prune += 1
            if prune:
                del h.samples[:prune]

        if len(self._histories) > len(self._seen_this_tick):
            for wid in [k for k in self._histories if k not in self._seen_this_tick]:
                del self._histories[wid]

    def is_window_present(self, window_id: str) -> bool:
        return window_id in self._seen_this_tick

    def try_get_rect_delta(self, window_id: str):
        h = self._histories.get(window_id)
        if h is None or not h.has_previous:
            return None
        return (
            h.current_rect.left - h.previous_rect.left,
            h.current_rect.top - h.previous_rect.top,
            h.current_rect.right - h.previous_rect.right,
            h.current_rect.bottom - h.previous_rect.bottom,
        )

    def try_consume_shake_event(self, window_id: str, now_sec: float):
        """Returns (triggered, throw_vx)."""
        h = self._histories.get(window_id)
        if h is None:
            return (False, 0.0)
        if now_sec - h.last_shake_trigger_sec < 1.8:
            return (False, 0.0)
        if len(h.samples) < 5:
            return (False, 0.0)
        rev_x, travel_x, last_vx = self._count_reversals(h.samples, now_sec, True)
        rev_y, travel_y, _ = self._count_reversals(h.samples, now_sec, False)
        shaken_x = rev_x >= 3 and travel_x >= 170
        shaken_y = rev_y >= 3 and travel_y >= 140
        if shaken_x or shaken_y:
            h.last_shake_trigger_sec = now_sec
            throw_vx = min(240.0, max(-240.0, last_vx * 0.25))
            return (True, throw_vx)
        return (False, 0.0)

    @staticmethod
    def _count_reversals(samples, now_sec: float, horizontal: bool):
        reversals = 0
        total_travel = 0.0
        last_dir = 0
        anchor = 0.0
        prev = 0.0
        prev_time = 0.0
        last_vel = 0.0
        initialized = False
        threshold = 22.0

        for t, rect in samples:
            if now_sec - t > 0.55:
                continue
            c = (rect.left + rect.right) * 0.5 if horizontal else (rect.top + rect.bottom) * 0.5
            if not initialized:
                anchor = prev = c
                prev_time = t
                initialized = True
                continue
            dt = t - prev_time
            if dt > 1e-4:
                last_vel = (c - prev) / dt
            total_travel += abs(c - prev)
            delta_from_anchor = c - anchor
            if last_dir == 0:
                if abs(delta_from_anchor) >= threshold:
                    last_dir = 1 if delta_from_anchor > 0 else -1
                    anchor = c
            elif last_dir > 0:
                if c > anchor:
                    anchor = c
                elif anchor - c >= threshold:
                    reversals += 1
                    last_dir = -1
                    anchor = c
            else:
                if c < anchor:
                    anchor = c
                elif c - anchor >= threshold:
                    reversals += 1
                    last_dir = 1
                    anchor = c
            prev = c
            prev_time = t
        return reversals, total_travel, last_vel
