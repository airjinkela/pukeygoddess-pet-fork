"""Rectilinear empty-desktop contour geometry.

Faithful port of ``src/FxePet/Geometry/ContourModels.cs`` and
``ContourBuilder.cs`` (coordinate compression + boundary tracing).  Window
identities are opaque strings (KWin window uuid on Linux) instead of HWND
pointers; the empty string means "screen edge".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Optional


@dataclass(frozen=True)
class PixelRect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def is_empty(self) -> bool:
        return self.width <= 0 or self.height <= 0

    def intersect(self, other: "PixelRect") -> "PixelRect":
        return PixelRect(
            max(self.left, other.left),
            max(self.top, other.top),
            min(self.right, other.right),
            min(self.bottom, other.bottom),
        )

    def contains(self, x: float, y: float) -> bool:
        return self.left <= x <= self.right and self.top <= y <= self.bottom


@dataclass
class TrackedWindow:
    id: str
    rect: PixelRect
    is_maximized: bool = False
    z_order: int = 0


class EdgeKind(IntEnum):
    """Edge orientation: which side is SOLID.

    Floor       solid below, empty above  -> rotation   0 deg
    RightWall   solid left,  empty right  -> rotation  90 deg
    Ceiling     solid above, empty below  -> rotation 180 deg
    LeftWall    solid right, empty left   -> rotation 270 deg
    """

    FLOOR = 0
    RIGHT_WALL = 1
    CEILING = 2
    LEFT_WALL = 3

    @property
    def rotation_degrees(self) -> float:
        return (0.0, 90.0, 180.0, 270.0)[int(self)]

    @property
    def inward_normal(self) -> tuple[float, float]:
        # Unit vector pointing INTO the empty space (direction of the pet's head).
        return ((0.0, -1.0), (1.0, 0.0), (0.0, 1.0), (-1.0, 0.0))[int(self)]

    @property
    def forward_tangent(self) -> tuple[float, float]:
        # Unit forward (+1) tangent keeping Empty on the right side in screen coords.
        return ((-1.0, 0.0), (0.0, -1.0), (1.0, 0.0), (0.0, 1.0))[int(self)]


@dataclass
class BoundarySegment:
    x1: float
    y1: float
    x2: float
    y2: float
    kind: EdgeKind
    owner: str = ""  # "" = screen edge
    loop_start_dist: float = 0.0

    def __post_init__(self) -> None:
        dx = self.x2 - self.x1
        dy = self.y2 - self.y1
        self.length = (dx * dx + dy * dy) ** 0.5

    @property
    def is_screen_edge(self) -> bool:
        return self.owner == ""

    @property
    def rotation_degrees(self) -> float:
        return self.kind.rotation_degrees

    @property
    def inward_normal(self) -> tuple[float, float]:
        return self.kind.inward_normal

    @property
    def forward_tangent(self) -> tuple[float, float]:
        return self.kind.forward_tangent

    def point_at(self, t: float) -> tuple[float, float]:
        t = min(1.0, max(0.0, t))
        return (self.x1 + (self.x2 - self.x1) * t, self.y1 + (self.y2 - self.y1) * t)

    def closest_point(self, px: float, py: float) -> tuple[float, float, float, float]:
        dx = self.x2 - self.x1
        dy = self.y2 - self.y1
        len_sq = dx * dx + dy * dy
        t = 0.0 if len_sq < 1e-6 else min(1.0, max(0.0, ((px - self.x1) * dx + (py - self.y1) * dy) / len_sq))
        cx = self.x1 + dx * t
        cy = self.y1 + dy * t
        ddx = px - cx
        ddy = py - cy
        return (cx, cy, t, ddx * ddx + ddy * ddy)


class BoundaryLoop:
    def __init__(self, segments: list[BoundarySegment]):
        self.segments = segments
        acc = 0.0
        for seg in segments:
            seg.loop_start_dist = acc
            acc += seg.length
        self.total_length = acc

    def wrap_distance(self, dist: float) -> float:
        if self.total_length <= 1e-6:
            return 0.0
        m = dist % self.total_length
        return m + self.total_length if m < 0 else m

    def sample_at(self, dist: float):
        d = self.wrap_distance(dist)
        for i, seg in enumerate(self.segments):
            if d <= seg.loop_start_dist + seg.length or i == len(self.segments) - 1:
                local = min(seg.length, max(0.0, d - seg.loop_start_dist))
                t = local / seg.length if seg.length > 1e-6 else 0.0
                x, y = seg.point_at(t)
                return (seg, i, local, x, y)
        last = self.segments[-1]
        return (last, len(self.segments) - 1, 0.0, last.x1, last.y1)


@dataclass
class DesktopContourResult:
    work_area: PixelRect = field(default_factory=lambda: PixelRect(0, 0, 0, 0))
    work_areas: list[PixelRect] = field(default_factory=list)
    loops: list[BoundaryLoop] = field(default_factory=list)
    windows: list[TrackedWindow] = field(default_factory=list)
    is_maximized_fallback: bool = False

    def contains_point_in_any_screen(self, x: float, y: float, margin: float = 0.0) -> bool:
        if not self.work_areas:
            wa = self.work_area
            return wa.left - margin <= x <= wa.right + margin and wa.top - margin <= y <= wa.bottom + margin
        for wa in self.work_areas:
            if wa.left - margin <= x <= wa.right + margin and wa.top - margin <= y <= wa.bottom + margin:
                return True
        return False

    def get_monitor_work_area_for_point(self, x: float, y: float) -> PixelRect:
        if not self.work_areas:
            return self.work_area
        for wa in self.work_areas:
            if wa.contains(x, y):
                return wa
        best = self.work_areas[0]
        best_d2 = float("inf")
        for wa in self.work_areas:
            cx = min(wa.right, max(wa.left, x))
            cy = min(wa.bottom, max(wa.top, y))
            d2 = (x - cx) ** 2 + (y - cy) ** 2
            if d2 < best_d2:
                best_d2 = d2
                best = wa
        return best


# ---------------------------------------------------------------------------
# ContourBuilder port
# ---------------------------------------------------------------------------

@dataclass
class _GridEdge:
    x1: int
    y1: int
    x2: int
    y2: int
    kind: EdgeKind
    owner: str


_CARDINAL_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def _emit_boundary_edges(occupied, owner, nx: int, ny: int) -> list[_GridEdge]:
    raw: list[_GridEdge] = []
    for ix in range(nx):
        for iy in range(ny):
            if occupied[ix][iy]:
                continue
            # Top boundary -> Ceiling, forward = Right (+X)
            if iy == 0 or occupied[ix][iy - 1]:
                seg_owner = "" if iy == 0 else owner[ix][iy - 1]
                raw.append(_GridEdge(ix, iy, ix + 1, iy, EdgeKind.CEILING, seg_owner))
            # Bottom boundary -> Floor, forward = Left (-X)
            if iy == ny - 1 or occupied[ix][iy + 1]:
                seg_owner = "" if iy == ny - 1 else owner[ix][iy + 1]
                raw.append(_GridEdge(ix + 1, iy + 1, ix, iy + 1, EdgeKind.FLOOR, seg_owner))
            # Left boundary -> RightWall, forward = Up (-Y)
            if ix == 0 or occupied[ix - 1][iy]:
                seg_owner = "" if ix == 0 else owner[ix - 1][iy]
                raw.append(_GridEdge(ix, iy + 1, ix, iy, EdgeKind.RIGHT_WALL, seg_owner))
            # Right boundary -> LeftWall, forward = Down (+Y)
            if ix == nx - 1 or occupied[ix + 1][iy]:
                seg_owner = "" if ix == nx - 1 else owner[ix + 1][iy]
                raw.append(_GridEdge(ix + 1, iy, ix + 1, iy + 1, EdgeKind.LEFT_WALL, seg_owner))
    return raw


def _pick_next_edge(curr: _GridEdge, candidates: list[int], raw_edges: list[_GridEdge], used: list[bool]) -> int:
    best = -1
    best_score = 1 << 30
    in_dx = (curr.x2 > curr.x1) - (curr.x2 < curr.x1)
    in_dy = (curr.y2 > curr.y1) - (curr.y2 < curr.y1)
    for idx in candidates:
        if used[idx]:
            continue
        cand = raw_edges[idx]
        out_dx = (cand.x2 > cand.x1) - (cand.x2 < cand.x1)
        out_dy = (cand.y2 > cand.y1) - (cand.y2 < cand.y1)
        cross = in_dx * out_dy - in_dy * out_dx
        dot = in_dx * out_dx + in_dy * out_dy
        score = 0 if cross > 0 else (1 if dot > 0 else (2 if cross < 0 else 3))
        if score < best_score:
            best_score = score
            best = idx
    return best


def _merge_collinear(chain: list[_GridEdge], xs: list[int], ys: list[int]) -> list[BoundarySegment]:
    segs: list[BoundarySegment] = []
    n = len(chain)
    i = 0
    while i < n:
        first = chain[i]
        x1, y1 = xs[first.x1], ys[first.y1]
        x2, y2 = xs[first.x2], ys[first.y2]
        j = i + 1
        while j < n and chain[j].kind == first.kind and chain[j].owner == first.owner:
            x2, y2 = xs[chain[j].x2], ys[chain[j].y2]
            j += 1
        if x1 != x2 or y1 != y2:
            segs.append(BoundarySegment(x1, y1, x2, y2, first.kind, first.owner))
        i = j

    if len(segs) >= 2 and segs[-1].kind == segs[0].kind and segs[-1].owner == segs[0].owner:
        merged_first = BoundarySegment(segs[-1].x1, segs[-1].y1, segs[0].x2, segs[0].y2, segs[0].kind, segs[0].owner)
        segs[0] = merged_first
        segs.pop()
    return segs


def _trace_loops(raw_edges: list[_GridEdge], xs: list[int], ys: list[int]) -> list[BoundaryLoop]:
    outgoing: dict[tuple[int, int], list[int]] = {}
    for i, e in enumerate(raw_edges):
        outgoing.setdefault((e.x1, e.y1), []).append(i)

    used = [False] * len(raw_edges)
    loops: list[BoundaryLoop] = []
    for i in range(len(raw_edges)):
        if used[i]:
            continue
        chain: list[_GridEdge] = []
        curr_idx = i
        while not used[curr_idx]:
            used[curr_idx] = True
            curr = raw_edges[curr_idx]
            chain.append(curr)
            next_key = (curr.x2, curr.y2)
            candidates = outgoing.get(next_key)
            if not candidates:
                break
            next_idx = _pick_next_edge(curr, candidates, raw_edges, used)
            if next_idx < 0:
                break
            curr_idx = next_idx

        if len(chain) >= 4:
            merged = _merge_collinear(chain, xs, ys)
            if len(merged) >= 4:
                loop = BoundaryLoop(merged)
                if loop.total_length >= 40:
                    loops.append(loop)
    return loops


def _remove_tiny_empty_components(occupied, owner, xs, ys, nx, ny, gap):
    visited = [[False] * ny for _ in range(nx)]
    for sx in range(nx):
        for sy in range(ny):
            if occupied[sx][sy] or visited[sx][sy]:
                continue
            cells = [(sx, sy)]
            visited[sx][sy] = True
            head = 0
            min_x = min_y = 1 << 30
            max_x = max_y = -(1 << 30)
            border_owner = ""
            while head < len(cells):
                cx, cy = cells[head]
                head += 1
                if xs[cx] < min_x:
                    min_x = xs[cx]
                if xs[cx + 1] > max_x:
                    max_x = xs[cx + 1]
                if ys[cy] < min_y:
                    min_y = ys[cy]
                if ys[cy + 1] > max_y:
                    max_y = ys[cy + 1]
                for dx, dy in _CARDINAL_DIRS:
                    tx, ty = cx + dx, cy + dy
                    if tx < 0 or tx >= nx or ty < 0 or ty >= ny:
                        continue
                    if occupied[tx][ty]:
                        if border_owner == "" and owner[tx][ty] != "":
                            border_owner = owner[tx][ty]
                        continue
                    if not visited[tx][ty]:
                        visited[tx][ty] = True
                        cells.append((tx, ty))
            if (max_x - min_x) < gap or (max_y - min_y) < gap:
                for cx, cy in cells:
                    occupied[cx][cy] = True
                    owner[cx][cy] = border_owner


def _build_screen_union_fallback(virtual_bounds, work_areas, xs, ys, in_any_screen, windows):
    nx = len(xs) - 1
    ny = len(ys) - 1
    solid_outside = [[not in_any_screen[ix][iy] for iy in range(ny)] for ix in range(nx)]
    zero_owner = [[""] * ny for _ in range(nx)]
    raw = _emit_boundary_edges(solid_outside, zero_owner, nx, ny)
    loops = _trace_loops(raw, xs, ys)
    if not loops:
        return _build_single_rect_fallback(work_areas[0], work_areas, windows)
    return DesktopContourResult(
        work_area=virtual_bounds,
        work_areas=list(work_areas),
        loops=loops,
        windows=list(windows),
        is_maximized_fallback=True,
    )


def _build_single_rect_fallback(work_area: PixelRect, work_areas, windows) -> DesktopContourResult:
    segs = [
        BoundarySegment(work_area.left, work_area.top, work_area.right, work_area.top, EdgeKind.CEILING, ""),
        BoundarySegment(work_area.right, work_area.top, work_area.right, work_area.bottom, EdgeKind.LEFT_WALL, ""),
        BoundarySegment(work_area.right, work_area.bottom, work_area.left, work_area.bottom, EdgeKind.FLOOR, ""),
        BoundarySegment(work_area.left, work_area.bottom, work_area.left, work_area.top, EdgeKind.RIGHT_WALL, ""),
    ]
    return DesktopContourResult(
        work_area=work_area,
        work_areas=list(work_areas),
        loops=[BoundaryLoop(segs)],
        windows=list(windows),
        is_maximized_fallback=True,
    )


def build_multi_monitor(work_areas: list[PixelRect], windows: list[TrackedWindow], gap_threshold_px: float) -> DesktopContourResult:
    if not work_areas:
        return DesktopContourResult()

    gap = max(16, int(-(-gap_threshold_px // 1)))  # ceil

    vleft = min(wa.left for wa in work_areas)
    vtop = min(wa.top for wa in work_areas)
    vright = max(wa.right for wa in work_areas)
    vbottom = max(wa.bottom for wa in work_areas)
    virtual_bounds = PixelRect(vleft, vtop, vright, vbottom)

    # Which monitor edges touch another monitor (internal seams should NOT snap windows).
    outer_snap_mask = []
    for i, a in enumerate(work_areas):
        has_l = has_t = has_r = has_b = False
        for j, b in enumerate(work_areas):
            if i == j:
                continue
            v_overlap = b.bottom > a.top and b.top < a.bottom
            h_overlap = b.right > a.left and b.left < a.right
            if v_overlap and abs(b.right - a.left) <= gap:
                has_l = True
            if v_overlap and abs(b.left - a.right) <= gap:
                has_r = True
            if h_overlap and abs(b.bottom - a.top) <= gap:
                has_t = True
            if h_overlap and abs(b.top - a.bottom) <= gap:
                has_b = True
        outer_snap_mask.append((not has_l, not has_t, not has_r, not has_b))

    # 1. Clamp & snap windows per overlapping monitor.
    snapped: list[tuple[str, PixelRect, int]] = []
    for w in windows:
        for i, wa in enumerate(work_areas):
            inter = w.rect.intersect(wa)
            if inter.is_empty:
                continue
            snap_l, snap_t, snap_r, snap_b = outer_snap_mask[i]
            l = wa.left if (snap_l and (inter.left - wa.left) < gap) else inter.left
            t = wa.top if (snap_t and (inter.top - wa.top) < gap) else inter.top
            r = wa.right if (snap_r and (wa.right - inter.right) < gap) else inter.right
            b = wa.bottom if (snap_b and (wa.bottom - inter.bottom) < gap) else inter.bottom
            snapped.append((w.id, PixelRect(l, t, r, b), w.z_order))

    # 2. Coordinate compression.
    x_set = set()
    y_set = set()
    for wa in work_areas:
        x_set.update((wa.left, wa.right))
        y_set.update((wa.top, wa.bottom))
    for _, rect, _ in snapped:
        x_set.update((rect.left, rect.right))
        y_set.update((rect.top, rect.bottom))
    xs = sorted(x_set)
    ys = sorted(y_set)
    nx = len(xs) - 1
    ny = len(ys) - 1
    if nx <= 0 or ny <= 0:
        return _build_single_rect_fallback(work_areas[0], work_areas, windows)

    x_index = {v: i for i, v in enumerate(xs)}
    y_index = {v: i for i, v in enumerate(ys)}

    in_any_screen = [[False] * ny for _ in range(nx)]
    occupied = [[True] * ny for _ in range(nx)]
    owner = [[""] * ny for _ in range(nx)]

    for wa in work_areas:
        ix0, ix1 = x_index[wa.left], x_index[wa.right]
        iy0, iy1 = y_index[wa.top], y_index[wa.bottom]
        for ix in range(ix0, ix1):
            for iy in range(iy0, iy1):
                in_any_screen[ix][iy] = True
                occupied[ix][iy] = False

    for wh, rect, _ in snapped:
        ix0, ix1 = x_index[rect.left], x_index[rect.right]
        iy0, iy1 = y_index[rect.top], y_index[rect.bottom]
        for ix in range(ix0, ix1):
            for iy in range(iy0, iy1):
                if in_any_screen[ix][iy] and not occupied[ix][iy]:
                    occupied[ix][iy] = True
                    owner[ix][iy] = wh

    # 3. Narrow-gap corridor closing.
    for _pass in range(2):
        changed = False
        for iy in range(ny):
            ix = 0
            while ix < nx:
                if occupied[ix][iy]:
                    ix += 1
                    continue
                start = ix
                while ix < nx and not occupied[ix][iy]:
                    ix += 1
                end = ix
                run_width = xs[end] - xs[start]
                if run_width < gap:
                    fill_owner = owner[start - 1][iy] if start > 0 and owner[start - 1][iy] != "" else (
                        owner[end][iy] if end < nx else "")
                    for k in range(start, end):
                        occupied[k][iy] = True
                        owner[k][iy] = fill_owner
                    changed = True
        for ix in range(nx):
            iy = 0
            while iy < ny:
                if occupied[ix][iy]:
                    iy += 1
                    continue
                start = iy
                while iy < ny and not occupied[ix][iy]:
                    iy += 1
                end = iy
                run_height = ys[end] - ys[start]
                if run_height < gap:
                    fill_owner = owner[ix][start - 1] if start > 0 and owner[ix][start - 1] != "" else (
                        owner[ix][end] if end < ny else "")
                    for k in range(start, end):
                        occupied[ix][k] = True
                        owner[ix][k] = fill_owner
                    changed = True
        if not changed:
            break

    # 4. Filter out tiny enclosed empty pockets.
    _remove_tiny_empty_components(occupied, owner, xs, ys, nx, ny, gap)

    # 5. No empty space at all -> screen union fallback.
    has_empty = any(not occupied[ix][iy] for ix in range(nx) for iy in range(ny))
    if not has_empty:
        return _build_screen_union_fallback(virtual_bounds, work_areas, xs, ys, in_any_screen, windows)

    raw_edges = _emit_boundary_edges(occupied, owner, nx, ny)
    loops = _trace_loops(raw_edges, xs, ys)
    if not loops:
        return _build_screen_union_fallback(virtual_bounds, work_areas, xs, ys, in_any_screen, windows)

    return DesktopContourResult(
        work_area=virtual_bounds,
        work_areas=list(work_areas),
        loops=loops,
        windows=list(windows),
        is_maximized_fallback=False,
    )


def build(work_area: PixelRect, windows: list[TrackedWindow], gap_threshold_px: float) -> DesktopContourResult:
    return build_multi_monitor([work_area], windows, gap_threshold_px)


def find_closest(contour: DesktopContourResult, px: float, py: float,
                 prefer_owner: Optional[str] = None,
                 prefer_kind: Optional[EdgeKind] = None):
    best = None
    best_score = float("inf")
    for loop in contour.loops:
        for seg in loop.segments:
            cx, cy, t, dist_sq = seg.closest_point(px, py)
            dist = dist_sq ** 0.5
            penalty = 0.0
            if prefer_owner is not None and seg.owner != prefer_owner:
                penalty += 14
            if prefer_kind is not None and seg.kind != prefer_kind:
                penalty += 10
            score = dist + penalty
            if score < best_score:
                best_score = score
                loop_dist = seg.loop_start_dist + seg.length * t
                best = (loop, seg, loop_dist, cx, cy, dist)
    return best


def find_landing_floor_below(contour: DesktopContourResult, x: float, y: float,
                             ignore_window_floors: bool = False,
                             ignore_owner: str = ""):
    screen_bottom = contour.get_monitor_work_area_for_point(x, y).bottom
    best_y = float(screen_bottom)
    best_loop = None
    best_seg = None
    best_loop_dist = 0.0

    for loop in contour.loops:
        for seg in loop.segments:
            if seg.kind != EdgeKind.FLOOR:
                continue
            if not seg.is_screen_edge:
                if ignore_window_floors:
                    continue
                if ignore_owner != "" and seg.owner == ignore_owner:
                    continue
            min_x = min(seg.x1, seg.x2)
            max_x = max(seg.x1, seg.x2)
            seg_y = seg.y1
            if x >= min_x - 4 and x <= max_x + 4 and seg_y >= y - 4 and seg_y <= best_y + 1:
                if best_seg is None or seg_y < best_y:
                    best_y = float(seg_y)
                    best_loop = loop
                    best_seg = seg
                    clamped_x = min(max_x, max(min_x, x))
                    t = abs(clamped_x - seg.x1) / seg.length if seg.length > 1e-6 else 0.0
                    best_loop_dist = seg.loop_start_dist + seg.length * t

    return (best_y, best_loop, best_seg, best_loop_dist)
