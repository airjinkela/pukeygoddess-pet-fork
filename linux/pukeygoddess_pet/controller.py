"""Pet behaviour state machine — port of ``src/FxePet/Core/PetController.cs``.

Kept deliberately close to the Windows implementation: same states, same
crawl/corner/physics/drink/music rules, same snapshot shape for the renderer.
Wayland differences: window ids are strings; coordinates are already logical
pixels (Qt), so the Windows mixed-DPI bookkeeping is dropped.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from enum import Enum

from .clips import ClipLibrary, MUSIC_CLIP_IDS
from .geometry import (
    BoundaryLoop,
    BoundarySegment,
    DesktopContourResult,
    EdgeKind,
    PixelRect,
    TrackedWindow,
    build_multi_monitor,
    find_closest,
    find_landing_floor_below,
)
from .motion import WindowMotionTracker


class PetState(Enum):
    STARTUP = "startup"
    CRAWLING = "crawling"
    FALLING = "falling"
    DIZZY = "dizzy"
    DRAGGING = "dragging"
    MUSIC_DANCING = "music_dancing"
    THIRSTY = "thirsty"
    DRINKING_TOAST = "drinking_toast"
    DRINKING_RESULT = "drinking_result"
    CLOSING = "closing"


@dataclass
class ConvexCornerMask:
    vertex_x: float
    vertex_y: float
    solid_dir_x: float
    solid_dir_y: float


@dataclass
class PetRenderSnapshot:
    anchor_x: float = 0.0
    anchor_y: float = 0.0
    active_work_area: PixelRect = field(default_factory=lambda: PixelRect(0, 0, 0, 0))
    render_width: float = 0.0
    render_height: float = 0.0
    bottom_crop_ratio: float = 0.0
    brightness: float = 1.0
    rotation_deg: float = 0.0
    flip_horizontal: bool = False
    squash_x: float = 1.0
    squash_y: float = 1.0
    corner_mask: ConvexCornerMask | None = None
    active_clip_id: str | None = None
    frame_index: int = 0
    state: PetState = PetState.CRAWLING
    dizzy_intensity: float = 0.0
    dizzy_phase_rad: float = 0.0
    visible: bool = True


@dataclass
class DesktopSnapshot:
    """A desktop scan: work areas (logical px), visible windows, fullscreen areas."""

    work_areas: list[PixelRect] = field(default_factory=list)
    windows: list[TrackedWindow] = field(default_factory=list)
    fullscreen_rects: list[PixelRect] = field(default_factory=list)
    # All visible window ids (used to tell "window closed" from "focus switched").
    all_window_ids: set = field(default_factory=set)


class PetController:
    CRAWL_SPRITE_ASPECT_RATIO = 496.0 / 374.0
    EVENT_STANDING_HEIGHT_MULTIPLIER = 1.65
    THIRSTY_TIMEOUT_SEC = 55.0
    DIZZY_DURATION_SEC = 1.65

    def __init__(self, settings, clip_library: ClipLibrary, snapshot: DesktopSnapshot | None = None):
        self._settings = settings
        self._clip_library = clip_library
        self._motion_tracker = WindowMotionTracker()
        self._rng = random.Random()

        self._pending_snapshot: DesktopSnapshot | None = snapshot or DesktopSnapshot()
        self._has_pending_snapshot = snapshot is not None
        self._snap = snapshot or DesktopSnapshot()
        self._contour = DesktopContourResult()

        # Crawling state
        self._current_loop: BoundaryLoop | None = None
        self._current_segment: BoundarySegment | None = None
        self._loop_distance = 0.0
        self._direction = 1
        self._attached_window = ""
        self._attached_edge_kind = EdgeKind.FLOOR

        # World anchor
        self._anchor_x = 0.0
        self._anchor_y = 0.0
        self._render_anchor_x = 0.0
        self._render_anchor_y = 0.0
        self._active_corner_mask: ConvexCornerMask | None = None

        # Wriggle / random speed
        self._wriggle_phase_rad = 0.0
        self._current_random_speed = 135.0
        self._target_random_speed = 135.0
        self._next_random_speed_sec = 0.0

        # Visual transforms
        self._visual_rotation_deg = 0.0
        self._target_rotation_deg = 0.0
        self._squash_x = 1.0
        self._squash_y = 1.0

        # Animation timing
        self._elapsed_sec = 0.0
        self._anim_accum_sec = 0.0
        self._crawl_frame_index = 0
        self._next_random_turn_sec = 0.0

        # Event clip playback
        self._active_clip_id: str | None = None
        self._clip_frame_index = 0
        self._clip_frame_accum_sec = 0.0
        self._clip_loops = False
        self._clip_end_hold_sec = 0.0
        self._clip_end_hold_accum_sec = 0.0
        self._clip_holding_end = False

        # Music
        self._is_music_playing = False
        self._next_music_clip_switch_sec = 0.0
        self._last_cache_evict_sec = 0.0
        self._active_audio_source_name: str | None = None
        self.latest_beat_snapshot = None

        # Thirsty
        self._next_thirsty_sec = 0.0
        self._thirsty_start_sec = 0.0
        self._current_drink_tier = 1
        self._pending_thirsty_on_floor = False

        self._on_shutdown_finished = None

        # Falling & dizzy
        self._vel_x = 0.0
        self._vel_y = 0.0
        self._angular_vel_deg = 0.0
        self._dizzy_timer_sec = 0.0
        self._landing_attached_to_floor = False
        self._fall_ignore_window_floors_until_sec = 0.0
        self._fall_ignore_window = ""

        # Drag
        self._drag_samples: list[tuple[float, float, float]] = []
        self._drag_prev_x = 0.0
        self._drag_prev_time_sec = 0.0
        self._drag_smooth_vel_x = 0.0

        self._manual_hidden = False
        self._fullscreen_hidden = False

        self.state = PetState.CRAWLING
        self._active_work_area = (snapshot.work_areas[0] if snapshot and snapshot.work_areas else PixelRect(0, 0, 1920, 1080))

        if self._has_pending_snapshot:
            self._consume_desktop_snapshot_initial()

        self._spawn_at_random_floor_edge()
        self._schedule_next_random_turn()
        self._schedule_next_random_speed(immediate=True)
        self._schedule_next_thirsty()

        if self._clip_library.has_clip("startup"):
            self._start_clip_state(PetState.STARTUP, "startup", loop=False)
        else:
            self.state = PetState.CRAWLING

    # ------------------------------------------------------------------
    # public properties
    # ------------------------------------------------------------------
    @property
    def crawl_height(self) -> float:
        return self._settings.PetHeightPx

    @property
    def visible_crawl_height(self) -> float:
        return self.crawl_height * (1.0 - self._settings.CrawlBottomCropPercent / 100.0)

    @property
    def crawl_width(self) -> float:
        return self.crawl_height * self.CRAWL_SPRITE_ASPECT_RATIO

    @property
    def event_standing_height(self) -> float:
        return self.crawl_height * self.EVENT_STANDING_HEIGHT_MULTIPLIER

    @property
    def is_manually_hidden(self) -> bool:
        return self._manual_hidden

    @property
    def is_music_detected(self) -> bool:
        return self._is_music_playing

    @property
    def active_audio_source_name(self):
        return self._active_audio_source_name

    @property
    def anchor(self) -> tuple[float, float]:
        return (self._anchor_x, self._anchor_y)

    @property
    def active_work_area(self) -> PixelRect:
        return self._active_work_area

    # ------------------------------------------------------------------
    # desktop snapshot input
    # ------------------------------------------------------------------
    def set_desktop_snapshot(self, snapshot: DesktopSnapshot) -> None:
        self._pending_snapshot = snapshot
        self._has_pending_snapshot = True

    def _consume_desktop_snapshot_initial(self) -> None:
        snap = self._pending_snapshot or DesktopSnapshot()
        self._snap = snap
        self._has_pending_snapshot = False
        if snap.work_areas:
            self._active_work_area = snap.work_areas[0]
        self._motion_tracker.update(snap.windows, self._elapsed_sec)
        gap = max(22.0, self.visible_crawl_height * 1.12)
        self._contour = build_multi_monitor(snap.work_areas or [self._active_work_area], snap.windows, gap)

    # ------------------------------------------------------------------
    # user actions
    # ------------------------------------------------------------------
    def set_manual_hidden(self, hidden: bool) -> None:
        if self.state == PetState.CLOSING:
            return
        self._manual_hidden = hidden

    def reverse_direction(self) -> None:
        self._direction = -self._direction
        self._schedule_next_random_turn()

    def respawn_random(self) -> None:
        if self.state == PetState.CLOSING:
            return
        self._contour = self._scan_current_monitor_sync()
        self._exit_clip_state_to(PetState.CRAWLING)
        self._squash_x = 1.0
        self._squash_y = 1.0
        self._fall_ignore_window = ""
        self._fall_ignore_window_floors_until_sec = 0.0
        self._pending_thirsty_on_floor = False
        self._spawn_at_random_edge()
        self._schedule_next_random_turn()

    def trigger_thirsty_now(self) -> None:
        if self.state in (PetState.CLOSING, PetState.DRINKING_TOAST, PetState.DRINKING_RESULT):
            return
        self._manual_hidden = False
        self._ensure_on_floor_for_event()
        self._pending_thirsty_on_floor = False
        self._thirsty_start_sec = self._elapsed_sec
        self._start_clip_state(PetState.THIRSTY, "thirsty", loop=True)
        self.state_changed()

    def trigger_drink_together(self) -> None:
        if self.state in (PetState.CLOSING, PetState.DRINKING_TOAST, PetState.DRINKING_RESULT):
            return
        self._manual_hidden = False
        self._ensure_on_floor_for_event()
        self._pending_thirsty_on_floor = False
        cup_count = self._settings.increment_drink_count()
        self._current_drink_tier = self._settings.get_drink_tier(cup_count)
        self._start_clip_state(PetState.DRINKING_TOAST, f"toast_{self._current_drink_tier}", loop=False)
        self.state_changed()

    def handle_single_click(self) -> bool:
        if self.state == PetState.THIRSTY:
            self.trigger_drink_together()
            return True
        return False

    def request_shutdown(self, on_finished) -> None:
        if self.state == PetState.CLOSING:
            on_finished()
            return
        self._on_shutdown_finished = on_finished
        self._manual_hidden = False
        self._fullscreen_hidden = False
        self._visual_rotation_deg = 0.0
        self._target_rotation_deg = 0.0
        self._squash_x = 1.0
        self._squash_y = 1.0
        if self._clip_library.has_clip("shutdown"):
            self._start_clip_state(PetState.CLOSING, "shutdown", loop=False)
            self.state_changed()
        else:
            on_finished()

    # Events -----------------------------------------------------------------
    def state_changed(self) -> None:
        cb = getattr(self, "on_state_changed", None)
        if cb:
            cb()

    # Drag ------------------------------------------------------------------
    def begin_drag(self, cursor_x: float, cursor_y: float) -> None:
        if self.state == PetState.CLOSING:
            return
        self._exit_clip_state_to(PetState.DRAGGING)
        self._attached_window = ""
        self._fall_ignore_window = ""
        self._fall_ignore_window_floors_until_sec = 0.0
        self._drag_prev_x = cursor_x
        self._drag_prev_time_sec = self._elapsed_sec
        self._drag_smooth_vel_x = 0.0
        self._drag_samples.clear()
        self._drag_samples.append((self._elapsed_sec, cursor_x, cursor_y))
        self._squash_x = 1.0
        self._squash_y = 1.0
        self._anchor_x = cursor_x
        self._anchor_y = cursor_y + self.crawl_height * 0.45

    def update_drag(self, cursor_x: float, cursor_y: float, dt: float) -> None:
        if self.state != PetState.DRAGGING:
            return
        now = self._elapsed_sec
        real_dt = max(0.004, now - self._drag_prev_time_sec)
        vx = (cursor_x - self._drag_prev_x) / real_dt
        self._drag_smooth_vel_x = self._drag_smooth_vel_x * 0.72 + vx * 0.28
        self._drag_prev_x = cursor_x
        self._drag_prev_time_sec = now

        self._drag_samples.append((now, cursor_x, cursor_y))
        prune = 0
        while prune < len(self._drag_samples) and now - self._drag_samples[prune][0] > 0.068:
            prune += 1
        if prune:
            del self._drag_samples[:prune]

        self._anchor_x = cursor_x
        self._anchor_y = cursor_y + self.crawl_height * 0.45
        self._target_rotation_deg = min(32.0, max(-32.0, -self._drag_smooth_vel_x * 0.025))
        self._update_active_monitor_for_position(cursor_x, cursor_y)

    def end_drag(self, cursor_x: float, cursor_y: float) -> None:
        if self.state != PetState.DRAGGING:
            return
        self._update_active_monitor_for_position(cursor_x, cursor_y)
        self._contour = self._scan_current_monitor_sync()

        throw_vx = 0.0
        throw_vy = 0.0
        if len(self._drag_samples) >= 2:
            oldest = self._drag_samples[0]
            span = max(0.012, self._elapsed_sec - oldest[0])
            idle_time = self._elapsed_sec - self._drag_samples[-1][0]
            if idle_time < 0.085:
                throw_vx = min(2350.0, max(-2350.0, ((cursor_x - oldest[1]) / span) * 1.05))
                throw_vy = min(1450.0, max(-1950.0, ((cursor_y - oldest[2]) / span) * 1.05))
        self._drag_samples.clear()

        throw_speed = math.hypot(throw_vx, throw_vy)
        is_flick = throw_speed >= 300.0

        if not is_flick:
            snap_radius = max(52.0, self.crawl_height * 0.85)
            closest = find_closest(self._contour, self._anchor_x, self._anchor_y)
            if closest is not None and closest[5] <= snap_radius:
                self._attach_to(closest[0], closest[1], closest[2], closest[3], closest[4])
                self.state = PetState.CRAWLING
                self._squash_x = 1.15
                self._squash_y = 0.88
                return

        # Dropped onto a window (anchor inside its rect): always snap to that
        # window's nearest edge.  Must not be gated by is_flick: ordinary drag
        # speeds exceed the 300px/s flick threshold, and then snapping would
        # never happen in real use.  Also allow a near-window snap when the
        # release was not a flick.
        if self._anchor_inside_window() or not is_flick:
            window_snap = self._find_window_snap_target(self._anchor_x, self._anchor_y)
            if window_snap is not None:
                self._attach_to(window_snap[0], window_snap[1], window_snap[2], window_snap[3], window_snap[4])
                self.state = PetState.CRAWLING
                self._squash_x = 1.15
                self._squash_y = 0.88
                return

        self._trigger_fall(
            initial_vx=throw_vx if is_flick else throw_vx * 0.65,
            initial_vy=throw_vy if is_flick else max(0.0, throw_vy * 0.65),
            ignore_window_floors_sec=0.22 if is_flick else 0.0,
        )

    def _anchor_inside_window(self) -> bool:
        for w in self._contour.windows:
            if w.rect.contains(self._anchor_x, self._anchor_y):
                return True
        return False

    def _find_window_snap_target(self, x: float, y: float):
        """Nearest boundary edge of a window the pet was dropped on.

        Only windows that actually have boundary segments in the current
        contour can be snapped to: windows fully covered by a higher z-order
        window have no segments.  So instead of picking the first rect that
        contains the anchor (which may be such a covered window), we search
        the edges of all containing rects.
        """
        if not self._contour.windows:
            return None
        inside_ids = {w.id for w in self._contour.windows if w.rect.contains(x, y)}

        def closest_for(ids, limit):
            best = None
            for loop in self._contour.loops:
                for seg in loop.segments:
                    if not seg.owner or seg.owner not in ids:
                        continue
                    cx, cy, t, d2 = seg.closest_point(x, y)
                    d = d2 ** 0.5
                    if d <= limit and (best is None or d < best[5]):
                        best = (loop, seg, seg.loop_start_dist + seg.length * t, cx, cy, d)
            return best

        if inside_ids:
            found = closest_for(inside_ids, float("inf"))
            if found is not None:
                return found

        all_owners = {w.id for w in self._contour.windows}
        return closest_for(all_owners, max(60.0, self.crawl_height * 1.5))

    # Tick ------------------------------------------------------------------
    def tick(self, dt: float) -> PetRenderSnapshot:
        dt = min(0.05, max(0.001, dt))
        self._elapsed_sec += dt

        if self._has_pending_snapshot:
            self._refresh_desktop_geometry_from_bg()

        if self._elapsed_sec - self._last_cache_evict_sec >= 5.0:
            self._last_cache_evict_sec = self._elapsed_sec
            self._clip_library.evict_idle_clips(self._elapsed_sec, 15.0, self._active_clip_id)

        # Music status is fed by the audio module through `set_music_state`.
        if not self._settings.MusicDanceEnabled or self.state == PetState.CLOSING:
            self._is_music_playing = False
            self._active_audio_source_name = None

        if (
            self._settings.ThirstyEventEnabled
            and not self._settings.Paused
            and not self._manual_hidden
            and not self._fullscreen_hidden
            and self._elapsed_sec >= self._next_thirsty_sec
            and self.state in (PetState.CRAWLING, PetState.MUSIC_DANCING)
        ):
            self._pending_thirsty_on_floor = True

        is_closing = self.state == PetState.CLOSING
        should_simulate = is_closing or (not self._settings.Paused and not self._manual_hidden and not self._fullscreen_hidden)

        if should_simulate:
            if self._active_clip_id is not None:
                self._tick_active_clip(dt)
            else:
                active_speed = self._current_random_speed if self._settings.RandomCrawlSpeedEnabled else self._settings.CrawlSpeedPxPerSec
                if self.state == PetState.CRAWLING:
                    frame_interval = min(0.13, max(0.04, 0.08 * (135.0 / max(60.0, active_speed))))
                elif self.state == PetState.FALLING:
                    frame_interval = 0.05
                elif self.state == PetState.DRAGGING:
                    frame_interval = 0.095
                elif self.state == PetState.DIZZY:
                    frame_interval = 0.22
                else:
                    frame_interval = 0.08
                self._anim_accum_sec += dt
                if self._anim_accum_sec >= frame_interval:
                    self._anim_accum_sec %= frame_interval
                    self._crawl_frame_index = (self._crawl_frame_index + 1) % 3

            if self.state == PetState.CRAWLING:
                self._tick_crawling(dt)
                self._try_enter_floor_events_from_crawling()
            elif self.state == PetState.FALLING:
                self._tick_falling(dt)
            elif self.state == PetState.DIZZY:
                self._tick_dizzy(dt)
            elif self.state == PetState.DRAGGING:
                self._visual_rotation_deg = _slew_angle(self._visual_rotation_deg, self._target_rotation_deg, 540.0 * dt)
            elif self.state == PetState.MUSIC_DANCING:
                self._tick_music_dancing(dt)
            elif self.state == PetState.THIRSTY:
                self._tick_thirsty(dt)
            elif self.state in (PetState.STARTUP, PetState.DRINKING_TOAST, PetState.DRINKING_RESULT, PetState.CLOSING):
                self._visual_rotation_deg = _slew_angle(self._visual_rotation_deg, 0.0, 720.0 * dt)

        if self.state != PetState.DIZZY and not (self.state == PetState.CRAWLING and self._settings.WriggleCrawlEnabled):
            self._squash_x += (1.0 - self._squash_x) * min(1.0, dt * 12.0)
            self._squash_y += (1.0 - self._squash_y) * min(1.0, dt * 12.0)

        if self.state != PetState.CRAWLING:
            self._render_anchor_x = self._anchor_x
            self._render_anchor_y = self._anchor_y
            self._active_corner_mask = None

        dizzy_intensity = 0.0
        if self.state == PetState.DIZZY:
            t = self._dizzy_timer_sec / self.DIZZY_DURATION_SEC
            dizzy_intensity = t / 0.12 if t < 0.12 else ((1.0 - t) / 0.15 if t > 0.85 else 1.0)
            dizzy_intensity = min(1.0, max(0.0, dizzy_intensity))

        render_w = self.crawl_width
        render_h = self.crawl_height
        flip_h = self._direction < 0

        if self._active_clip_id is not None:
            meta = self._clip_library.get_metadata(self._active_clip_id)
            if meta is not None:
                render_h = self.event_standing_height * meta.height_ratio_to_standing
                render_w = render_h * meta.aspect_ratio
            flip_h = False

        bottom_crop_ratio = (
            min(0.60, max(0.0, self._settings.CrawlBottomCropPercent / 100.0))
            if (self._active_clip_id is None and self.state == PetState.CRAWLING)
            else 0.0
        )

        return PetRenderSnapshot(
            anchor_x=self._render_anchor_x,
            anchor_y=self._render_anchor_y,
            active_work_area=self._contour.get_monitor_work_area_for_point(self._render_anchor_x, self._render_anchor_y),
            render_width=render_w,
            render_height=render_h,
            bottom_crop_ratio=bottom_crop_ratio,
            brightness=min(1.40, max(0.30, self._settings.PetBrightnessPercent / 100.0)),
            rotation_deg=self._visual_rotation_deg,
            flip_horizontal=flip_h,
            squash_x=self._squash_x,
            squash_y=self._squash_y,
            corner_mask=self._active_corner_mask,
            active_clip_id=self._active_clip_id,
            frame_index=self._clip_frame_index if self._active_clip_id is not None else self._crawl_frame_index,
            state=self.state,
            dizzy_intensity=dizzy_intensity,
            dizzy_phase_rad=self._dizzy_timer_sec * 6.2,
            visible=is_closing or (not self._manual_hidden and not self._fullscreen_hidden),
        )

    # ------------------------------------------------------------------
    # Clip playback
    # ------------------------------------------------------------------
    def _tick_active_clip(self, dt: float) -> None:
        if self._active_clip_id is None:
            return
        clip = self._clip_library.get_clip(self._active_clip_id, self._elapsed_sec)
        if clip is None or not clip.frames:
            self._on_active_clip_completed()
            return

        if (
            self.state == PetState.MUSIC_DANCING
            and self._settings.BpmSyncEnabled
            and self.latest_beat_snapshot is not None
            and getattr(self.latest_beat_snapshot, "is_beat_locked", False)
        ):
            self._clip_frame_index = clip.sample_frame_at_beat(self.latest_beat_snapshot.total_beats)
            return

        if self._clip_holding_end:
            self._clip_end_hold_accum_sec += dt
            if self._clip_end_hold_accum_sec >= self._clip_end_hold_sec:
                self._clip_holding_end = False
                self._on_active_clip_completed()
            return

        self._clip_frame_accum_sec += dt
        frame_dur = clip.get_frame_duration_sec(self._clip_frame_index)
        while self._clip_frame_accum_sec >= frame_dur:
            self._clip_frame_accum_sec -= frame_dur
            self._clip_frame_index += 1
            if self._clip_frame_index >= len(clip.frames):
                if self._clip_loops:
                    self._clip_frame_index = 0
                else:
                    self._clip_frame_index = len(clip.frames) - 1
                    if self._clip_end_hold_sec > 0:
                        self._clip_holding_end = True
                        self._clip_end_hold_accum_sec = self._clip_frame_accum_sec
                        self._clip_frame_accum_sec = 0.0
                        if self._clip_end_hold_accum_sec >= self._clip_end_hold_sec:
                            self._clip_holding_end = False
                            self._on_active_clip_completed()
                    else:
                        self._on_active_clip_completed()
                    return
            frame_dur = clip.get_frame_duration_sec(self._clip_frame_index)

    def _on_active_clip_completed(self) -> None:
        if self.state == PetState.STARTUP:
            self._exit_clip_state_to(PetState.CRAWLING)
        elif self.state == PetState.DRINKING_TOAST:
            happy = self._settings.AlwaysHappyDrink or self._rng.random() < 0.5
            result_clip = f"drink_{self._current_drink_tier}_{'happy' if happy else 'sad'}"
            self._start_clip_state(PetState.DRINKING_RESULT, result_clip, loop=False, end_hold_sec=0.75)
        elif self.state == PetState.DRINKING_RESULT:
            self._schedule_next_thirsty()
            if self._settings.MusicDanceEnabled and self._is_music_playing:
                self._enter_music_dancing()
            else:
                self._exit_clip_state_to(PetState.CRAWLING)
            self.state_changed()
        elif self.state == PetState.CLOSING:
            cb = self._on_shutdown_finished
            self._on_shutdown_finished = None
            if cb:
                cb()

    def _try_enter_floor_events_from_crawling(self) -> None:
        if (
            self._attached_edge_kind == EdgeKind.FLOOR
            and self._pending_thirsty_on_floor
            and self._settings.ThirstyEventEnabled
        ):
            self._pending_thirsty_on_floor = False
            self._thirsty_start_sec = self._elapsed_sec
            self._start_clip_state(PetState.THIRSTY, "thirsty", loop=True)
            self.state_changed()
            return
        if self._settings.MusicDanceEnabled and self._is_music_playing:
            self._enter_music_dancing()

    def _enter_music_dancing(self) -> None:
        next_clip = self._pick_random_music_clip(exclude_current=True)
        edge_rot = self._current_segment.kind.rotation_degrees if self._current_segment else self._target_rotation_deg
        self._start_clip_state(PetState.MUSIC_DANCING, next_clip, loop=True, target_rotation_deg=edge_rot)
        self._next_music_clip_switch_sec = self._elapsed_sec + 5.5 + self._rng.random() * 5.5
        self.state_changed()

    def _tick_music_dancing(self, dt: float) -> None:
        self._visual_rotation_deg = _slew_angle(self._visual_rotation_deg, self._target_rotation_deg, 720.0 * dt)
        if (
            self._attached_edge_kind == EdgeKind.FLOOR
            and self._pending_thirsty_on_floor
            and self._settings.ThirstyEventEnabled
        ):
            self._pending_thirsty_on_floor = False
            self._thirsty_start_sec = self._elapsed_sec
            self._start_clip_state(PetState.THIRSTY, "thirsty", loop=True)
            self.state_changed()
            return
        if not self._settings.MusicDanceEnabled or not self._is_music_playing:
            self._exit_clip_state_to(PetState.CRAWLING)
            self.state_changed()
            return
        if self._elapsed_sec >= self._next_music_clip_switch_sec:
            next_clip = self._pick_random_music_clip(exclude_current=True)
            edge_rot = self._current_segment.kind.rotation_degrees if self._current_segment else self._target_rotation_deg
            self._start_clip_state(PetState.MUSIC_DANCING, next_clip, loop=True, target_rotation_deg=edge_rot)
            self._next_music_clip_switch_sec = self._elapsed_sec + 5.5 + self._rng.random() * 5.5

    def _tick_thirsty(self, dt: float) -> None:
        self._visual_rotation_deg = _slew_angle(self._visual_rotation_deg, 0.0, 720.0 * dt)
        if not self._settings.ThirstyEventEnabled or (self._elapsed_sec - self._thirsty_start_sec) >= self.THIRSTY_TIMEOUT_SEC:
            self._schedule_next_thirsty()
            if self._settings.MusicDanceEnabled and self._is_music_playing:
                self._enter_music_dancing()
            else:
                self._exit_clip_state_to(PetState.CRAWLING)
            self.state_changed()

    def _pick_random_music_clip(self, exclude_current: bool) -> str:
        ids = MUSIC_CLIP_IDS
        if len(ids) == 1:
            return ids[0]
        chosen = ids[0]
        guard = 0
        while True:
            chosen = ids[self._rng.randrange(len(ids))]
            guard += 1
            if not (exclude_current and chosen == self._active_clip_id) or guard >= 8:
                break
        return chosen

    def _start_clip_state(self, new_state: PetState, clip_id: str, loop: bool,
                          end_hold_sec: float = 0.0, target_rotation_deg: float = 0.0) -> None:
        self.state = new_state
        self._active_clip_id = clip_id
        self._clip_frame_index = 0
        self._clip_frame_accum_sec = 0.0
        self._clip_loops = loop
        self._clip_end_hold_sec = end_hold_sec
        self._clip_end_hold_accum_sec = 0.0
        self._clip_holding_end = False
        self._target_rotation_deg = target_rotation_deg

    def _exit_clip_state_to(self, new_state: PetState) -> None:
        self.state = new_state
        self._active_clip_id = None
        self._clip_frame_index = 0
        self._clip_frame_accum_sec = 0.0
        self._clip_loops = False
        self._clip_end_hold_sec = 0.0
        self._clip_end_hold_accum_sec = 0.0
        self._clip_holding_end = False

    # ------------------------------------------------------------------
    # Desktop geometry refresh
    # ------------------------------------------------------------------
    def _scan_current_monitor_sync(self) -> DesktopContourResult:
        snap = self._snap
        windows = snap.windows
        work_areas = snap.work_areas
        if not work_areas:
            return self._contour
        self._motion_tracker.update(windows, self._elapsed_sec)
        gap = max(22.0, self.visible_crawl_height * 1.12)
        return build_multi_monitor(work_areas, windows, gap)

    def _is_standing_on_edge_state(self) -> bool:
        return self.state in (
            PetState.CRAWLING, PetState.STARTUP, PetState.MUSIC_DANCING,
            PetState.THIRSTY, PetState.DRINKING_TOAST, PetState.DRINKING_RESULT,
        )

    def _refresh_desktop_geometry_from_bg(self) -> None:
        snap = self._pending_snapshot
        self._has_pending_snapshot = False
        if snap is None:
            return
        self._snap = snap

        if self.state == PetState.CLOSING:
            return

        work_areas = list(snap.work_areas)
        if work_areas and not self._settings.MultiMonitorCrawlEnabled and len(work_areas) > 1:
            # Keep only the work area the pet is currently on.
            cur = self._contour.get_monitor_work_area_for_point(self._anchor_x, self._anchor_y) if self._contour.work_areas else work_areas[0]
            if cur in work_areas:
                work_areas = [cur]

        fs_hidden = False
        if self._settings.HideOnFullscreen and snap.fullscreen_rects:
            for wa in work_areas:
                if any(fr.left <= wa.left + 2 and fr.top <= wa.top + 2 and fr.right >= wa.right - 2 and fr.bottom >= wa.bottom - 2
                       for fr in snap.fullscreen_rects):
                    fs_hidden = True
                    break
        self._fullscreen_hidden = bool(self._settings.HideOnFullscreen and fs_hidden)

        if self.state == PetState.DRAGGING:
            return

        was_attached_to_window = self._is_standing_on_edge_state() and self._attached_window != ""
        prev_window = self._attached_window
        prev_edge_kind = self._attached_edge_kind

        self._motion_tracker.update(snap.windows, self._elapsed_sec)
        gap = max(22.0, self.visible_crawl_height * 1.12)
        self._contour = build_multi_monitor(work_areas, snap.windows, gap)

        if self.state == PetState.FALLING:
            return

        if self.state == PetState.DIZZY:
            if self._attached_window != "":
                if not self._motion_tracker.is_window_present(self._attached_window):
                    self._trigger_fall(0.0, 0.0)
                    return
                delta = self._motion_tracker.try_get_rect_delta(self._attached_window)
                if delta is not None:
                    self._anchor_x += (delta[0] + delta[2]) * 0.5
                    self._anchor_y += delta[1]
            return

        if was_attached_to_window:
            if not self._motion_tracker.is_window_present(prev_window):
                # In foreground-only mode a focus switch is not a closed window.
                if self._settings.BoundaryMode == 1:
                    still_open = (prev_window in snap.all_window_ids) if snap.all_window_ids else any(
                        w.id == prev_window for w in snap.windows)
                    genuinely_gone = not still_open
                else:
                    genuinely_gone = True
                if genuinely_gone:
                    self._trigger_fall(initial_vx=self._direction * -40.0, initial_vy=-90.0)
                    return

            if self._settings.ShakeDropEnabled and self.state not in (PetState.DRINKING_TOAST, PetState.DRINKING_RESULT):
                triggered, throw_vx = self._motion_tracker.try_consume_shake_event(prev_window, self._elapsed_sec)
                if triggered:
                    self._trigger_fall(initial_vx=throw_vx, initial_vy=-260.0,
                                       ignore_window_floors_sec=0.45, ignore_window=prev_window)
                    return

            delta = self._motion_tracker.try_get_rect_delta(prev_window)
            if delta is not None:
                dl, dtop, dr, db = delta
                if prev_edge_kind == EdgeKind.FLOOR:
                    self._anchor_x += (dl + dr) * 0.5
                    self._anchor_y += dtop
                elif prev_edge_kind == EdgeKind.CEILING:
                    self._anchor_x += (dl + dr) * 0.5
                    self._anchor_y += db
                elif prev_edge_kind == EdgeKind.RIGHT_WALL:
                    self._anchor_x += dr
                    self._anchor_y += (dtop + db) * 0.5
                elif prev_edge_kind == EdgeKind.LEFT_WALL:
                    self._anchor_x += dl
                    self._anchor_y += (dtop + db) * 0.5

        closest = find_closest(self._contour, self._anchor_x, self._anchor_y, prev_window, prev_edge_kind)
        if closest is None:
            return
        if (
            was_attached_to_window
            and self._motion_tracker.is_window_present(prev_window)
            and closest[5] > max(85.0, self.crawl_height * 1.25)
        ):
            self._trigger_fall(initial_vx=0.0, initial_vy=-60.0)
            return
        self._attach_to(closest[0], closest[1], closest[2], closest[3], closest[4])
        if self.state not in (PetState.CRAWLING, PetState.MUSIC_DANCING):
            self._target_rotation_deg = 0.0

    # ------------------------------------------------------------------
    # Crawling
    # ------------------------------------------------------------------
    def _tick_crawling(self, dt: float) -> None:
        if self._current_loop is None or self._current_loop.total_length <= 1e-3:
            return
        if self._settings.RandomTurnaround and self._elapsed_sec >= self._next_random_turn_sec:
            self._direction = -self._direction
            self._schedule_next_random_turn()

        if self._settings.RandomCrawlSpeedEnabled:
            if self._elapsed_sec >= self._next_random_speed_sec:
                self._schedule_next_random_speed(immediate=False)
            self._current_random_speed += (self._target_random_speed - self._current_random_speed) * min(1.0, dt * 2.4)
            base_speed = self._current_random_speed
        else:
            base_speed = self._settings.CrawlSpeedPxPerSec
            self._current_random_speed = base_speed
            self._target_random_speed = base_speed

        speed_multiplier = 1.0
        if self._settings.WriggleCrawlEnabled:
            amp = min(1.0, max(0.10, self._settings.WriggleAmplitudePercent / 100.0))
            wriggle_hz = min(5.0, max(0.5, self._settings.WriggleFrequencyHz))
            self._wriggle_phase_rad = (self._wriggle_phase_rad + dt * wriggle_hz * math.pi * 2.0) % (math.pi * 2.0)
            s = math.sin(self._wriggle_phase_rad)
            self._squash_y = math.pow(1.0 + 0.42 * amp, s)
            self._squash_x = math.pow(1.0 + 0.34 * amp, -s)
            speed_multiplier = 1.0 + (0.42 * amp) * math.cos(self._wriggle_phase_rad)

        step = base_speed * speed_multiplier * dt * self._direction
        next_dist = self._current_loop.wrap_distance(self._loop_distance + step)

        _, seg_idx, local_dist, _, _ = self._current_loop.sample_at(next_dist)
        seg = self._current_loop.segments[seg_idx]
        n_segs = len(self._current_loop.segments)

        if n_segs >= 2:
            next_seg_idx = (seg_idx + 1) % n_segs if self._direction > 0 else (seg_idx - 1 + n_segs) % n_segs
            next_seg = self._current_loop.segments[next_seg_idx]
            if next_seg.kind != seg.kind:
                tx, ty = seg.forward_tangent
                ux, uy = tx * self._direction, ty * self._direction
                nnx, nny = next_seg.inward_normal
                is_concave = (ux * nnx + uy * nny) < -0.5
                if is_concave:
                    dist_to_corner = (seg.length - local_dist) if self._direction > 0 else local_dist
                    corner_margin = min(self.visible_crawl_height * 0.44, min(seg.length, next_seg.length) * 0.38)
                    if dist_to_corner <= corner_margin:
                        if self._direction > 0:
                            next_dist = self._current_loop.wrap_distance(next_seg.loop_start_dist + corner_margin)
                        else:
                            next_dist = self._current_loop.wrap_distance(next_seg.loop_start_dist + next_seg.length - corner_margin)

        new_seg, new_seg_idx, new_local_dist, x, y = self._current_loop.sample_at(next_dist)
        self._loop_distance = next_dist
        self._current_segment = new_seg
        self._attached_window = new_seg.owner
        self._attached_edge_kind = new_seg.kind
        self._anchor_x = x
        self._anchor_y = y
        self._target_rotation_deg = new_seg.kind.rotation_degrees

        if self._settings.MultiMonitorCrawlEnabled:
            self._update_active_monitor_for_position(x, y)

        if self._settings.CornerTuckEnabled and self._try_compute_convex_corner_pose(
            new_seg, new_seg_idx, new_local_dist
        ):
            pass  # pose fields written inside helper
        else:
            self._render_anchor_x = x
            self._render_anchor_y = y
            self._active_corner_mask = None
            self._visual_rotation_deg = _slew_angle(self._visual_rotation_deg, self._target_rotation_deg, 720.0 * dt)

    def _try_compute_convex_corner_pose(self, seg: BoundarySegment, seg_idx: int, local_dist: float) -> bool:
        if self._current_loop is None or len(self._current_loop.segments) < 2:
            return False
        segs = self._current_loop.segments
        n = len(segs)
        base_half_w = self.crawl_width * 0.44 * max(0.85, self._squash_x)

        exit_seg_idx = (seg_idx + 1) % n if self._direction > 0 else (seg_idx - 1 + n) % n
        exit_seg = segs[exit_seg_idx]
        if exit_seg.kind != seg.kind:
            tx, ty = seg.forward_tangent
            ux, uy = tx * self._direction, ty * self._direction
            nx_b, ny_b = exit_seg.inward_normal
            if ux * nx_b + uy * ny_b > 0.5:
                dist_to_exit = (seg.length - local_dist) if self._direction > 0 else local_dist
                r = min(base_half_w, min(seg.length, exit_seg.length) * 0.45)
                if r > 4.0 and dist_to_exit < r:
                    t = (r - dist_to_exit) / (2.0 * r)
                    vx = seg.x2 if self._direction > 0 else seg.x1
                    vy = seg.y2 if self._direction > 0 else seg.y1
                    self._compute_convex_arc(vx, vy, r, t, seg, exit_seg)
                    return True

        entry_seg_idx = (seg_idx - 1 + n) % n if self._direction > 0 else (seg_idx + 1) % n
        entry_seg = segs[entry_seg_idx]
        if entry_seg.kind != seg.kind:
            ptx, pty = entry_seg.forward_tangent
            pux, puy = ptx * self._direction, pty * self._direction
            nx_b, ny_b = seg.inward_normal
            if pux * nx_b + puy * ny_b > 0.5:
                dist_from_entry = local_dist if self._direction > 0 else (seg.length - local_dist)
                r = min(base_half_w, min(entry_seg.length, seg.length) * 0.45)
                if r > 4.0 and dist_from_entry < r:
                    t = (r + dist_from_entry) / (2.0 * r)
                    vx = seg.x1 if self._direction > 0 else seg.x2
                    vy = seg.y1 if self._direction > 0 else seg.y2
                    self._compute_convex_arc(vx, vy, r, t, entry_seg, seg)
                    return True
        return False

    def _compute_convex_arc(self, vx: float, vy: float, r: float, t: float,
                            seg_a: BoundarySegment, seg_b: BoundarySegment) -> None:
        t = min(1.0, max(0.0, t))
        phi = t * (math.pi * 0.5)
        nx_a, ny_a = seg_a.inward_normal
        nx_b, ny_b = seg_b.inward_normal
        self._render_anchor_x = vx - r * math.cos(phi) * nx_b - r * math.sin(phi) * nx_a
        self._render_anchor_y = vy - r * math.cos(phi) * ny_b - r * math.sin(phi) * ny_a
        rot_a = seg_a.kind.rotation_degrees
        rot_b = seg_b.kind.rotation_degrees
        delta = ((rot_b - rot_a + 540.0) % 360.0) - 180.0
        self._visual_rotation_deg = _normalize_angle(rot_a + delta * t)
        self._active_corner_mask = ConvexCornerMask(vx, vy, -(nx_a + nx_b), -(ny_a + ny_b))

    # Falling / dizzy --------------------------------------------------------
    def _trigger_fall(self, initial_vx: float, initial_vy: float,
                      ignore_window_floors_sec: float = 0.0, ignore_window: str = "") -> None:
        self._exit_clip_state_to(PetState.FALLING)
        self._attached_window = ""
        self._vel_x = initial_vx
        self._vel_y = initial_vy
        spin_sign = (1 if initial_vx > 0 else -1) if abs(initial_vx) > 60 else (-1 if self._direction >= 0 else 1)
        spin_mag = min(960.0, max(380.0, 380.0 + abs(initial_vx) * 0.45))
        self._angular_vel_deg = spin_sign * spin_mag
        self._squash_x = 0.92
        self._squash_y = 1.12
        self._fall_ignore_window_floors_until_sec = self._elapsed_sec + ignore_window_floors_sec
        self._fall_ignore_window = ignore_window

    def _tick_falling(self, dt: float) -> None:
        gravity = 2200.0
        prev_x, prev_y = self._anchor_x, self._anchor_y
        self._vel_y += gravity * dt
        self._vel_x *= math.pow(0.70, dt)
        next_x = self._anchor_x + self._vel_x * dt
        next_y = self._anchor_y + self._vel_y * dt
        self._visual_rotation_deg = _normalize_angle(self._visual_rotation_deg + self._angular_vel_deg * dt)

        half_w = self.crawl_width * 0.5

        if len(self._contour.work_areas) > 1:
            cur_wa = self._contour.get_monitor_work_area_for_point(prev_x, prev_y)
            probe_y = min(cur_wa.bottom - 2, max(cur_wa.top + 2, next_y - self.crawl_height * 0.3))
            edge_probe_x = next_x + (1 if self._vel_x > 0 else -1) * half_w
            if self._vel_x != 0 and not self._contour.contains_point_in_any_screen(edge_probe_x, probe_y):
                next_x = (max(cur_wa.left + half_w, prev_x) if self._vel_x < 0
                          else min(cur_wa.right - half_w, prev_x))
                self._vel_x = -self._vel_x * 0.62
                self._angular_vel_deg = -self._angular_vel_deg * 0.85
        else:
            wa = self._contour.work_area
            if next_x < wa.left + half_w:
                next_x = wa.left + half_w
                self._vel_x = abs(self._vel_x) * 0.62
                self._angular_vel_deg = -self._angular_vel_deg * 0.85
            elif next_x > wa.right - half_w:
                next_x = wa.right - half_w
                self._vel_x = -abs(self._vel_x) * 0.62
                self._angular_vel_deg = -self._angular_vel_deg * 0.85

        col_wa = self._contour.get_monitor_work_area_for_point(next_x, prev_y)
        if next_y < col_wa.top + self.crawl_height and not self._contour.contains_point_in_any_screen(next_x, col_wa.top - 8):
            next_y = col_wa.top + self.crawl_height
            if self._vel_y < 0:
                self._vel_y = abs(self._vel_y) * 0.48

        self._anchor_x = next_x
        self._anchor_y = next_y

        if self._settings.MultiMonitorCrawlEnabled:
            self._update_active_monitor_for_position(self._anchor_x, self._anchor_y)

        if self._vel_y > 0:
            ignore_window_floors = self._elapsed_sec < self._fall_ignore_window_floors_until_sec
            floor_y, loop, seg, loop_dist = find_landing_floor_below(
                self._contour, self._anchor_x, prev_y,
                ignore_window_floors=ignore_window_floors,
                ignore_owner=self._fall_ignore_window,
            )
            if self._anchor_y >= floor_y:
                self._anchor_y = floor_y
                self._vel_x = 0.0
                self._vel_y = 0.0
                self._visual_rotation_deg = 0.0
                self._target_rotation_deg = 0.0
                self._dizzy_timer_sec = 0.0
                self._fall_ignore_window = ""
                self._fall_ignore_window_floors_until_sec = 0.0
                self.state = PetState.DIZZY
                if loop is not None and seg is not None:
                    self._current_loop = loop
                    self._current_segment = seg
                    self._loop_distance = loop_dist
                    self._attached_window = seg.owner
                    self._attached_edge_kind = seg.kind
                    self._landing_attached_to_floor = True
                else:
                    self._attached_window = ""
                    self._landing_attached_to_floor = False

    def _tick_dizzy(self, dt: float) -> None:
        self._dizzy_timer_sec += dt
        t = self._dizzy_timer_sec
        if t < 0.35:
            decay = math.exp(-t * 10.5)
            wave = math.cos(t * 26.0)
            self._squash_x = 1.0 + 0.38 * decay * wave
            self._squash_y = 1.0 - 0.42 * decay * wave
        elif t > self.DIZZY_DURATION_SEC - 0.18:
            wake = (t - (self.DIZZY_DURATION_SEC - 0.18)) / 0.18
            pop = math.sin(wake * math.pi)
            self._squash_x = 1.0 - 0.10 * pop
            self._squash_y = 1.0 + 0.14 * pop
        else:
            self._squash_x = 1.0
            self._squash_y = 1.0

        sway_fade = min(1.0, max(0.0, 1.0 - max(0.0, t - 1.15) / 0.5))
        self._visual_rotation_deg = math.sin(t * 9.5) * 11.0 * sway_fade

        if self._dizzy_timer_sec >= self.DIZZY_DURATION_SEC:
            self._squash_x = 1.0
            self._squash_y = 1.0
            self._visual_rotation_deg = 0.0
            self.state = PetState.CRAWLING
            closest = find_closest(self._contour, self._anchor_x, self._anchor_y, self._attached_window, EdgeKind.FLOOR)
            if closest is not None:
                self._attach_to(closest[0], closest[1], closest[2], closest[3], closest[4])
            elif not self._landing_attached_to_floor:
                self._spawn_at_random_edge()
            self._schedule_next_random_turn()

    # Spawn / attach ---------------------------------------------------------
    def _ensure_on_floor_for_event(self) -> None:
        if self._attached_edge_kind == EdgeKind.FLOOR and self.state not in (PetState.FALLING, PetState.DRAGGING):
            self._visual_rotation_deg = 0.0
            self._target_rotation_deg = 0.0
            return
        self._contour = self._scan_current_monitor_sync()
        floor_y, loop, seg, loop_dist = find_landing_floor_below(self._contour, self._anchor_x, self._anchor_y)
        if loop is not None and seg is not None:
            x = min(max(self._anchor_x, min(seg.x1, seg.x2)), max(seg.x1, seg.x2))
            self._attach_to(loop, seg, loop_dist, x, floor_y)
        else:
            self._spawn_at_random_floor_edge()
        self._visual_rotation_deg = 0.0
        self._target_rotation_deg = 0.0

    def _spawn_at_random_floor_edge(self) -> None:
        floor_segs = []
        for loop in self._contour.loops:
            for seg in loop.segments:
                if seg.kind == EdgeKind.FLOOR and seg.length >= self.crawl_width:
                    floor_segs.append((loop, seg))
        if not floor_segs:
            self._spawn_at_random_edge()
            return

        total_len = sum(seg.length for _, seg in floor_segs)
        pick = self._rng.random() * total_len
        chosen = floor_segs[0]
        for item in floor_segs:
            if pick <= item[1].length:
                chosen = item
                break
            pick -= item[1].length
        loop, seg = chosen
        margin = min(seg.length * 0.25, self.event_standing_height * 0.6)
        local = margin + self._rng.random() * max(1.0, seg.length - margin * 2)
        loop_dist = seg.loop_start_dist + local
        x, y = seg.point_at(local / seg.length if seg.length > 1e-6 else 0.5)
        self._direction = 1 if self._rng.random() < 0.5 else -1
        self._attach_to(loop, seg, loop_dist, x, y)
        self._visual_rotation_deg = 0.0

    def _spawn_at_random_edge(self) -> None:
        if not self._contour.loops:
            return
        total_perimeter = sum(loop.total_length for loop in self._contour.loops)
        pick = self._rng.random() * total_perimeter
        chosen = self._contour.loops[0]
        for loop in self._contour.loops:
            if pick <= loop.total_length:
                chosen = loop
                break
            pick -= loop.total_length
        dist = self._rng.random() * chosen.total_length
        seg, _idx, _local, x, y = chosen.sample_at(dist)
        self._direction = 1 if self._rng.random() < 0.5 else -1
        self._attach_to(chosen, seg, dist, x, y)
        self._visual_rotation_deg = seg.kind.rotation_degrees

    def _attach_to(self, loop: BoundaryLoop, seg: BoundarySegment, loop_dist: float, x: float, y: float) -> None:
        self._current_loop = loop
        self._current_segment = seg
        self._loop_distance = loop_dist
        self._attached_window = seg.owner
        self._attached_edge_kind = seg.kind
        moved = abs(self._anchor_x - x) > 1.0 or abs(self._anchor_y - y) > 1.0
        self._anchor_x = x
        self._anchor_y = y
        if moved or self._active_corner_mask is None:
            self._render_anchor_x = x
            self._render_anchor_y = y
            self._active_corner_mask = None
        self._target_rotation_deg = seg.kind.rotation_degrees

    # Scheduling / helpers ---------------------------------------------------
    def _schedule_next_random_turn(self) -> None:
        self._next_random_turn_sec = self._elapsed_sec + 12.0 + self._rng.random() * 20.0

    def _schedule_next_random_speed(self, immediate: bool) -> None:
        self._target_random_speed = 20.0 + self._rng.random() * 580.0
        if immediate:
            self._current_random_speed = self._target_random_speed
        self._next_random_speed_sec = self._elapsed_sec + 3.5 + self._rng.random() * 6.5

    def _schedule_next_thirsty(self) -> None:
        min_sec = self._settings.ThirstyMinMinutes * 60.0
        max_sec = self._settings.ThirstyMaxMinutes * 60.0
        self._next_thirsty_sec = self._elapsed_sec + min_sec + self._rng.random() * max(0.0, max_sec - min_sec)

    def _update_active_monitor_for_position(self, x: float, y: float) -> None:
        wa = self._contour.get_monitor_work_area_for_point(x, y)
        self._active_work_area = wa

    # Music feed --------------------------------------------------------------
    def set_music_state(self, playing: bool, source_name: str | None = None, beat_snapshot=None) -> None:
        """Called by the audio monitor. `beat_snapshot` optional object."""
        if not self._settings.MusicDanceEnabled:
            playing = False
        self._is_music_playing = playing
        self._active_audio_source_name = source_name if playing else None
        self.latest_beat_snapshot = beat_snapshot


def _normalize_angle(deg: float) -> float:
    m = deg % 360.0
    return m + 360.0 if m < 0 else m


def _slew_angle(current_deg: float, target_deg: float, max_step_deg: float) -> float:
    diff = ((target_deg - current_deg + 540.0) % 360.0) - 180.0
    if abs(diff) <= max_step_deg:
        return _normalize_angle(target_deg)
    return _normalize_angle(current_deg + (1 if diff > 0 else -1) * max_step_deg)
