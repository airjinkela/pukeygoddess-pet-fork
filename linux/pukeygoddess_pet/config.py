"""Persistent settings for the Linux Wayland port.

The JSON schema mirrors the Windows ``AppSettings`` so an existing
``settings.json`` can be copied over unchanged.  Linux-only additions are
kept to the minimum needed (XDG autostart instead of the Run registry key).
"""
from __future__ import annotations

import dataclasses
import datetime as _dt
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

APP_DIR_NAME = "pukeygoddess-pet"

DEFAULT_AUDIO_WHITELIST = [
    "cloudmusic",
    "QQMusic",
    "Spotify",
    "KuGou",
    "KWMusic",
    "AppleMusic",
    "foobar2000",
    "MusicBee",
    "yesplaymusic",
    "netease-cloud-music",
    "cider",
    "elisa",
    "rhythmbox",
    "audacious",
    "lollypop",
    "deadbeef",
    "strawberry",
]


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / APP_DIR_NAME


def settings_path() -> Path:
    return config_dir() / "settings.json"


def autostart_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "autostart" / f"{APP_DIR_NAME}.desktop"


@dataclass
class Settings:
    # --- geometry / motion (same names as Windows AppSettings) ---
    PetHeightPx: float = 72.0
    CrawlBottomCropPercent: float = 0.0
    PetBrightnessPercent: float = 100.0
    CrawlSpeedPxPerSec: float = 135.0
    RandomCrawlSpeedEnabled: bool = False
    WriggleCrawlEnabled: bool = False
    WriggleAmplitudePercent: float = 50.0
    WriggleFrequencyHz: float = 2.0
    CornerTuckEnabled: bool = True
    MultiMonitorCrawlEnabled: bool = False
    BoundaryMode: int = 0  # 0 = AllWindowsOuterEmpty, 1 = ForegroundWindowAndScreen
    ClickThrough: bool = False
    HideOnFullscreen: bool = True
    LiveCaptureEnabled: bool = False  # accepted for schema compat; no-op on Wayland
    RandomTurnaround: bool = True
    ShakeDropEnabled: bool = True
    Paused: bool = False
    StartWithWindows: bool = False  # XDG autostart on Linux

    # --- events ---
    MusicDanceEnabled: bool = True
    BpmSyncEnabled: bool = True
    AudioWhitelistEnabled: bool = False
    AudioWhitelistApps: list = field(default_factory=lambda: list(DEFAULT_AUDIO_WHITELIST))
    ThirstyEventEnabled: bool = True
    AlwaysHappyDrink: bool = False
    ThirstyMinMinutes: float = 3.0
    ThirstyMaxMinutes: float = 6.0

    TodayDrinkCount: int = 0
    LastDrinkDate: str = ""

    # ------------------------------------------------------------------
    @classmethod
    def load(cls) -> "Settings":
        path = settings_path()
        try:
            if path.exists():
                raw = json.loads(path.read_text(encoding="utf-8"))
                known = {f.name for f in dataclasses.fields(cls)}
                data = {k: v for k, v in raw.items() if k in known}
                s = cls(**data)
                s.clamp()
                s.ensure_drink_date_current()
                s.StartWithWindows = is_autostart_enabled()
                return s
        except Exception:
            pass
        s = cls()
        s.ensure_drink_date_current()
        s.StartWithWindows = is_autostart_enabled()
        return s

    def save(self) -> None:
        try:
            self.clamp()
            config_dir().mkdir(parents=True, exist_ok=True)
            settings_path().write_text(
                json.dumps(dataclasses.asdict(self), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    # ------------------------------------------------------------------
    def clamp(self) -> None:
        self.PetHeightPx = min(260.0, max(28.0, float(self.PetHeightPx)))
        self.CrawlBottomCropPercent = min(60.0, max(0.0, float(self.CrawlBottomCropPercent)))
        self.PetBrightnessPercent = min(140.0, max(30.0, float(self.PetBrightnessPercent)))
        self.CrawlSpeedPxPerSec = min(600.0, max(20.0, float(self.CrawlSpeedPxPerSec)))
        self.WriggleAmplitudePercent = min(100.0, max(10.0, float(self.WriggleAmplitudePercent)))
        self.WriggleFrequencyHz = min(5.0, max(0.5, float(self.WriggleFrequencyHz)))
        self.ThirstyMinMinutes = min(30.0, max(0.5, float(self.ThirstyMinMinutes)))
        self.ThirstyMaxMinutes = min(60.0, max(self.ThirstyMinMinutes, float(self.ThirstyMaxMinutes)))
        if self.TodayDrinkCount < 0:
            self.TodayDrinkCount = 0
        if not self.AudioWhitelistApps:
            self.AudioWhitelistApps = list(DEFAULT_AUDIO_WHITELIST)
        if not isinstance(self.AudioWhitelistApps, list):
            self.AudioWhitelistApps = list(DEFAULT_AUDIO_WHITELIST)

    def ensure_drink_date_current(self) -> None:
        today = _dt.date.today().isoformat()
        if self.LastDrinkDate != today:
            self.LastDrinkDate = today
            self.TodayDrinkCount = 0

    def increment_drink_count(self) -> int:
        self.ensure_drink_date_current()
        self.TodayDrinkCount += 1
        self.save()
        return self.TodayDrinkCount

    def reset_drink_count(self) -> None:
        self.LastDrinkDate = _dt.date.today().isoformat()
        self.TodayDrinkCount = 0
        self.save()

    @staticmethod
    def get_drink_tier(cup_number: int) -> int:
        if cup_number <= 3:
            return 1
        if cup_number <= 6:
            return 2
        return 3

    # --- XDG autostart -------------------------------------------------
    def apply_startup_setting(self, enable: bool) -> None:
        self.StartWithWindows = bool(enable)
        try:
            if enable:
                launcher = Path(__file__).resolve().parents[1] / "run.sh"
                cmd = f'"{launcher}"'
                if not launcher.exists():
                    cmd = f'{sys.executable} -m pukeygoddess_pet'
                autostart_path().parent.mkdir(parents=True, exist_ok=True)
                autostart_path().write_text(
                    "[Desktop Entry]\n"
                    "Type=Application\n"
                    "Name=PukeyGoddess Pet\n"
                    "Comment=Desktop pet\n"
                    f"Exec={cmd}\n"
                    "Terminal=false\n"
                    "X-GNOME-Autostart-enabled=true\n",
                    encoding="utf-8",
                )
            else:
                try:
                    autostart_path().unlink()
                except FileNotFoundError:
                    pass
        except Exception:
            pass
        self.save()


def is_autostart_enabled() -> bool:
    try:
        return autostart_path().exists()
    except Exception:
        return False


def get_drink_tier(cup_number: int) -> int:
    return Settings.get_drink_tier(cup_number)
