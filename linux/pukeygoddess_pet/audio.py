"""System audio activity detection for the Wayland port.

On Linux we read PipeWire/PulseAudio sink inputs (``pactl -f json list
sink-inputs``).  A sink input that is not corked/muted means some application
is playing audio.  Optional whitelist matching mirrors the Windows setting.
"""
from __future__ import annotations

import json
import subprocess

from PySide6.QtCore import QObject, QTimer


def list_sink_inputs() -> list[dict]:
    try:
        out = subprocess.run(
            ["pactl", "-f", "json", "list", "sink-inputs"],
            capture_output=True, timeout=1.5,
        )
        if out.returncode != 0 or not out.stdout:
            return []
        data = json.loads(out.stdout)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _matches_whitelist(props: dict, whitelist: list[str]) -> bool:
    hay = " ".join(str(props.get(k, "")) for k in (
        "application.name", "application.process.binary", "media.name", "node.name")).lower()
    for item in whitelist:
        it = str(item).strip().lower()
        if it and it in hay:
            return True
    return False


class AudioMonitor(QObject):
    """Polls sink inputs and calls ``on_state(playing, source_name)`` on changes."""

    def __init__(self, settings, on_state):
        super().__init__()
        self._settings = settings
        self._on_state = on_state
        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self.poll)
        self._last = (False, None)

    def start(self) -> None:
        self.poll()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def poll(self) -> None:
        if not self._settings.MusicDanceEnabled:
            self._emit(False, None)
            return
        inputs = list_sink_inputs()
        playing = False
        source = None
        for si in inputs:
            if si.get("corked") or si.get("mute"):
                continue
            props = si.get("properties") or {}
            name = str(props.get("application.name") or props.get("media.name") or "")
            if self._settings.AudioWhitelistEnabled and not _matches_whitelist(
                    props, self._settings.AudioWhitelistApps):
                continue
            playing = True
            source = name
            break
        self._emit(playing, source)

    def _emit(self, playing: bool, source) -> None:
        key = (playing, source)
        if key != self._last:
            self._last = key
            try:
                self._on_state(playing, source)
            except Exception:
                pass
