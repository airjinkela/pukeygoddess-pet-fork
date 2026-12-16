"""KWin (KDE Plasma Wayland) window geometry provider.

There is no cross-compositor Wayland API for reading other windows'
geometry.  On KDE Plasma 6 / KWin we load a tiny KWin script
(``kwin_script.js``) at runtime with ``org.kde.kwin.Scripting`` and run it
once; the script then re-reports on KWin signals (window geometry change,
desktop switch, ...) and calls back over D-Bus with every window's
``frameGeometry``.  If KWin scripting is unavailable the scanner degrades
to screen-edge-only crawling.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage, QDBusVirtualObject
from PySide6.QtGui import QGuiApplication

from .controller import DesktopSnapshot
from .geometry import PixelRect, TrackedWindow

SERVICE = "org.pukeygoddess.Pet"
PATH = "/Geometry"
IFACE = "org.pukeygoddess.Pet.Geometry"
SCRIPT_NAME = "pukeygoddess-pet-geometry"


@dataclass
class ScreenInfo:
    name: str
    rect: PixelRect


def _qscreen_rects() -> list[ScreenInfo]:
    out: list[ScreenInfo] = []
    for s in QGuiApplication.screens():
        g = s.geometry()
        out.append(ScreenInfo(s.name(), PixelRect(g.x(), g.y(), g.x() + g.width(), g.y() + g.height())))
    return out


class GeometryServer(QDBusVirtualObject):
    """D-Bus receiver for the KWin script callback.

    Implemented with QDBusVirtualObject because PySide6's normal ``@Slot``
    export produces class-qualified method names that a KWin script cannot
    address.
    """

    _INTROSPECT = (
        '<interface name="org.pukeygoddess.Pet.Geometry">'
        '<method name="UpdateWindows"><arg name="payload" type="s" direction="in"/></method>'
        '<method name="ScannerError"><arg name="message" type="s" direction="in"/></method>'
        "</interface>"
    )

    def __init__(self, on_records):
        super().__init__()
        self._on_records = on_records
        self.received = 0
        self.last_error = ""

    def introspect(self, path):  # noqa: N802 (Qt override)
        return self._INTROSPECT

    def handleMessage(self, message, connection):  # noqa: N802 (Qt override)
        try:
            if message.member() == "UpdateWindows":
                args = message.arguments()
                if args:
                    payload = json.loads(args[0])
                    if isinstance(payload, list):
                        # legacy payload: plain window list
                        self.received += 1
                        self._on_records(payload, None)
                    elif isinstance(payload, dict):
                        recs = payload.get("windows") or []
                        areas = payload.get("workAreas")
                        self.received += 1
                        self._on_records(recs, areas)
                connection.send(message.createReply())
                return True
            if message.member() == "ScannerError":
                args = message.arguments()
                self.last_error = args[0] if args else ""
                connection.send(message.createReply())
                return True
        except Exception:
            return False
        return False


def _parse_kwin_work_areas(kwin_work_areas) -> list[PixelRect]:
    """Convert the workArea rectangles reported by KWin (workspace.clientArea)."""
    out: list[PixelRect] = []
    if not kwin_work_areas:
        return out
    for a in kwin_work_areas:
        try:
            x = float(a["x"])
            y = float(a["y"])
            w = float(a["w"] if "w" in a else a["width"])
            h = float(a["h"] if "h" in a else a["height"])
            rect = PixelRect(int(round(x)), int(round(y)), int(round(x + w)), int(round(y + h)))
            if not rect.is_empty:
                out.append(rect)
        except Exception:
            continue
    return out


def records_to_snapshot(records: list[dict], screens: list[ScreenInfo] | None = None,
                        own_pid: int | None = None, kwin_work_areas=None) -> DesktopSnapshot:
    """Filter the raw KWin script records into the snapshot the controller wants.

    ``kwin_work_areas`` comes from ``workspace.clientArea(WorkArea, ...)`` —
    KWin's own strut-aware work area.  It is authoritative because an
    auto-hidden (隐藏) taskbar is still a `dock` window in ``windowList()``
    (with ``hidden: true``) yet must NOT reduce the usable area.  Only when
    KWin's work area is unavailable do we fall back to subtracting *visible*
    dock windows from the screen geometry.
    """
    screens = screens if screens is not None else _qscreen_rects()
    own_pid = os.getpid() if own_pid is None else own_pid

    kwin_areas = _parse_kwin_work_areas(kwin_work_areas)
    work_areas = kwin_areas if kwin_areas else [s.rect for s in screens]
    docks: list[PixelRect] = []
    fullscreen_rects: list[PixelRect] = []
    all_ids: set[str] = set()
    windows: list[TrackedWindow] = []

    for r in records:
        try:
            rect = PixelRect(int(round(r["x"])), int(round(r["y"])),
                             int(round(r["x"] + r["w"])), int(round(r["y"] + r["h"])))
            wid = str(r.get("id", ""))
            if wid:
                all_ids.add(wid)
            if r.get("dock"):
                # A hidden/auto-hidden panel is still a dock window but must
                # not eat work area (it is not on-screen unless hovered).
                if not r.get("hidden"):
                    docks.append(rect)
                continue
            if r.get("desktop") or r.get("popup") or r.get("toolbar") or r.get("menu") \
                    or r.get("notification") or r.get("splash") or r.get("utility"):
                continue
            if r.get("minimized") or r.get("hidden") or r.get("deleted"):
                continue
            if not (r.get("normal") or r.get("dialog")):
                continue
            if r.get("pid") == own_pid:
                continue
            if not r.get("onDesk", True) or not r.get("onActivity", True):
                continue
            if r.get("fullscreen"):
                fullscreen_rects.append(rect)
            if rect.width < 80 or rect.height < 50:
                continue
            if not any(rect.intersect(wa).width >= 30 and rect.intersect(wa).height >= 30 for wa in work_areas):
                continue
            stack = r.get("stack", -1)
            z = int(stack) if stack is not None and stack >= 0 else 1000
            windows.append(TrackedWindow(wid, rect, False, z))
        except Exception:
            continue

    # KWin stackingOrder: "ordered by their visibility (later ones cover
    # earlier ones)" -> the *last* index is topmost.  build_multi_monitor
    # stamps windows in list order with first-wins, so put topmost first.
    windows.sort(key=lambda w: w.z_order, reverse=True)
    for i, w in enumerate(windows):
        w.z_order = i

    if kwin_areas:
        adjusted = kwin_areas
    else:
        # Fallback: subtract visible docks (panels) from the screen geometry.
        adjusted = []
        for s in screens:
            wa = s.rect
            for d in docks:
                if d.intersect(wa).is_empty:
                    continue
                if d.width >= d.height:  # horizontal dock
                    if (d.top + d.bottom) / 2 < (wa.top + wa.bottom) / 2:
                        wa = PixelRect(wa.left, max(wa.top, d.bottom), wa.right, wa.bottom)
                    else:
                        wa = PixelRect(wa.left, wa.top, wa.right, min(wa.bottom, d.top))
                else:  # vertical dock
                    if (d.left + d.right) / 2 < (wa.left + wa.right) / 2:
                        wa = PixelRect(max(wa.left, d.right), wa.top, wa.right, wa.bottom)
                    else:
                        wa = PixelRect(wa.left, wa.top, min(wa.right, d.left), wa.bottom)
            if not wa.is_empty:
                adjusted.append(wa)
        if not adjusted:
            adjusted = work_areas

    return DesktopSnapshot(work_areas=adjusted, windows=windows,
                           fullscreen_rects=fullscreen_rects, all_window_ids=all_ids)


class KWinScanner:
    """Loads the KWin script and turns its callbacks into DesktopSnapshots."""

    def __init__(self, on_snapshot):
        self._on_snapshot = on_snapshot
        self._server = None
        self._iface = None
        self._script_path = None
        self._script_id = -1
        self.available = False
        self._last_screens = None

    def start(self) -> bool:
        conn = QDBusConnection.sessionBus()
        if not conn.isConnected():
            return False

        self._server = GeometryServer(self._handle_records)
        conn.registerVirtualObject(PATH, self._server)
        conn.registerService(SERVICE)

        script = Path(__file__).resolve().parent / "kwin_script.js"
        self._script_path = str(script)
        iface = QDBusInterface("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", conn)
        if not iface.isValid():
            return False
        self._iface = iface
        try:
            loaded = iface.call("isScriptLoaded", SCRIPT_NAME)
            args = loaded.arguments()
            if args and bool(args[0]):
                iface.call("unloadScript", SCRIPT_NAME)
        except Exception:
            pass

        reply = iface.call("loadScript", self._script_path, SCRIPT_NAME)
        if reply.type() != QDBusMessage.MessageType.ReplyMessage:
            return False
        args = reply.arguments()
        if not args:
            return False
        self._script_id = int(args[0])
        self.available = True
        # Script.run() executes the script's top level exactly once; the
        # script then re-reports on KWin signals (desktop switch, geometry
        # changes, ...).  Do NOT poll Script.run() -- later calls are no-ops.
        self._run_script()
        return True

    def stop(self) -> None:
        try:
            if self._iface is not None:
                self._iface.call("unloadScript", SCRIPT_NAME)
        except Exception:
            pass
        self.available = False

    def _run_script(self) -> None:
        try:
            conn = QDBusConnection.sessionBus()
            script_obj = QDBusInterface("org.kde.KWin", f"/Scripting/Script{self._script_id}",
                                        "org.kde.kwin.Script", conn)
            if script_obj.isValid():
                script_obj.call("run")
        except Exception:
            pass

    def _handle_records(self, records, work_areas=None) -> None:
        try:
            self._on_snapshot(records_to_snapshot(records, kwin_work_areas=work_areas))
        except Exception:
            pass

    def poke(self) -> None:
        """For tests / manual refresh."""
        self._run_script()


def fallback_snapshot() -> DesktopSnapshot:
    """Screen-edge-only snapshot used when KWin scripting is unavailable."""
    rects = _qscreen_rects()
    return DesktopSnapshot(work_areas=[s.rect for s in rects], windows=[],
                           fullscreen_rects=[], all_window_ids=set())
