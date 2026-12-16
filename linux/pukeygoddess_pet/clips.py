"""Clip library for the Linux port.

Loads the same pre-normalized event sprite sheets as the Windows app
(``src/FxePet/Assets/Clips/*.png`` + ``clips.json``).  Frames are decoded
lazily through QImage and cached; idle entries are evicted periodically.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QRect
from PySide6.QtGui import QImage

MUSIC_CLIP_IDS = ["jump_1", "jump_2", "shake_1", "shake_2", "shake_3"]
CRAWL_FRAME_COUNT = 3


def find_assets_dir() -> Path:
    env = os.environ.get("PUKEYGODDESS_ASSETS")
    if env:
        return Path(env)
    here = Path(__file__).resolve()
    candidates = [
        here.parents[2] / "src" / "FxePet" / "Assets",  # repo layout: linux/pukeygoddess_pet/clips.py
        here.parents[1] / "src" / "FxePet" / "Assets",
        Path.cwd() / "src" / "FxePet" / "Assets",
        Path("/usr/share/pukeygoddess-pet/Assets"),
    ]
    for c in candidates:
        if (c / "Clips" / "clips.json").exists():
            return c
    return candidates[0]


@dataclass
class ClipMetadata:
    id: str = ""
    category: str = ""
    frame_width: int = 0
    frame_height: int = 0
    cols: int = 1
    frame_count: int = 1
    durations_ms: list[int] = field(default_factory=list)
    height_ratio_to_standing: float = 1.0
    beats_per_cycle: int = 1
    accent_frame_index: int = 0

    @property
    def aspect_ratio(self) -> float:
        return (self.frame_width / self.frame_height) if self.frame_height > 0 else 1.0


class LoadedClip:
    def __init__(self, meta: ClipMetadata, frames: list[QImage]):
        self.meta = meta
        self.frames = frames
        n = max(1, len(frames))
        self._cum_norm_end = [0.0] * n
        total_ms = 0.0
        for i in range(n):
            ms = meta.durations_ms[i] if i < len(meta.durations_ms) and meta.durations_ms[i] > 0 else 80
            total_ms += ms
            self._cum_norm_end[i] = total_ms
        for i in range(n):
            self._cum_norm_end[i] /= max(1.0, total_ms)
        accent_idx = min(max(meta.accent_frame_index, 0), n - 1)
        self._accent_norm_start = 0.0 if accent_idx == 0 else self._cum_norm_end[accent_idx - 1]

    def get_frame_duration_sec(self, frame_index: int) -> float:
        if not self.meta.durations_ms:
            return 0.08
        i = min(max(frame_index, 0), len(self.meta.durations_ms) - 1)
        return max(0.03, self.meta.durations_ms[i] / 1000.0)

    def sample_frame_at_beat(self, total_beats: float) -> int:
        n = len(self.frames)
        if n <= 1:
            return 0
        beats_per_cycle = max(1, self.meta.beats_per_cycle)
        cycle_pos = (total_beats / beats_per_cycle) % 1.0
        if cycle_pos < 0:
            cycle_pos += 1.0
        norm_time = (cycle_pos + self._accent_norm_start) % 1.0
        for i in range(n):
            if norm_time < self._cum_norm_end[i]:
                return i
        return n - 1


class _CachedClip:
    __slots__ = ("clip", "last_used")

    def __init__(self, clip: LoadedClip, last_used: float):
        self.clip = clip
        self.last_used = last_used


class ClipLibrary:
    def __init__(self, assets_dir: Path | None = None):
        self.assets_dir = Path(assets_dir) if assets_dir else find_assets_dir()
        self._metadata: dict[str, ClipMetadata] = {}
        self._cache: dict[str, _CachedClip] = {}
        self._crawl_frames: list[QImage] | None = None
        try:
            raw = json.loads((self.assets_dir / "Clips" / "clips.json").read_text(encoding="utf-8"))
            for key, v in raw.items():
                self._metadata[key] = ClipMetadata(
                    id=v.get("id", key),
                    category=v.get("category", ""),
                    frame_width=int(v.get("frameWidth", 0)),
                    frame_height=int(v.get("frameHeight", 0)),
                    cols=max(1, int(v.get("cols", 1))),
                    frame_count=max(1, int(v.get("frameCount", 1))),
                    durations_ms=list(v.get("durationsMs") or []),
                    height_ratio_to_standing=float(v.get("heightRatioToStanding", 1.0)),
                    beats_per_cycle=int(v.get("beatsPerCycle", 1) or 1),
                    accent_frame_index=int(v.get("accentFrameIndex", 0) or 0),
                )
        except Exception:
            self._metadata = {}

    # ---------------------------------------------------------------
    def has_clip(self, clip_id: str) -> bool:
        return clip_id in self._metadata

    def get_metadata(self, clip_id: str) -> ClipMetadata | None:
        return self._metadata.get(clip_id)

    def get_crawl_frames(self) -> list[QImage]:
        if self._crawl_frames is None:
            frames: list[QImage] = []
            for i in range(CRAWL_FRAME_COUNT):
                img = QImage(str(self.assets_dir / f"frame_{i}.png"))
                if not img.isNull():
                    frames.append(img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied))
            self._crawl_frames = frames
        return self._crawl_frames

    def get_clip(self, clip_id: str, now_sec: float = -1.0) -> LoadedClip | None:
        existing = self._cache.get(clip_id)
        if existing is not None:
            if now_sec >= 0:
                existing.last_used = now_sec
            return existing.clip

        meta = self._metadata.get(clip_id)
        if meta is None:
            return None
        try:
            sheet = QImage(str(self.assets_dir / "Clips" / f"{clip_id}.png"))
            if sheet.isNull():
                return None
            sheet = sheet.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            count = max(1, meta.frame_count)
            cols = max(1, meta.cols)
            fw, fh = meta.frame_width, meta.frame_height
            frames = []
            for i in range(count):
                r, c = divmod(i, cols)
                frames.append(sheet.copy(QRect(c * fw, r * fh, fw, fh)))
            loaded = LoadedClip(meta, frames)
            self._cache[clip_id] = _CachedClip(loaded, now_sec if now_sec >= 0 else 0.0)
            return loaded
        except Exception:
            return None

    def evict_idle_clips(self, now_sec: float, idle_seconds: float, keep_clip_id: str | None) -> None:
        if not self._cache:
            return
        to_remove = []
        for key, entry in self._cache.items():
            if key == keep_clip_id:
                entry.last_used = now_sec
                continue
            if now_sec - entry.last_used >= idle_seconds:
                to_remove.append(key)
        for key in to_remove:
            self._cache.pop(key, None)
