"""The transparent desktop-pet surface (KDE Wayland layer-shell overlay)."""
from __future__ import annotations

import math

from PySide6.QtCore import QElapsedTimer, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QImage, QRegion
from PySide6.QtWidgets import QWidget

from .controller import PetState
from .layershell import ANCHOR_LEFT, ANCHOR_TOP, LAYER_OVERLAY, LayerShell, LayerShellError
from .renderer import resolve_frame, draw_pet


class PetWindow(QWidget):
    def __init__(self, controller, settings, clips, on_context_menu=None):
        super().__init__(None)
        self._controller = controller
        self._settings = settings
        self._clips = clips
        self._on_context_menu = on_context_menu

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(True)

        self._ls = None
        self._lw = 0
        self._layer_ready = False
        self._screen_name = ""
        self._win_size = 200
        self._win_x = 0
        self._win_y = 0
        self._anchor_local = (100.0, 100.0)
        self._snapshot = None
        self._click_through_applied = False
        self._mask_key = None

        self._clock = QElapsedTimer()
        self._clock.start()
        self._last_tick_ms = 0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._on_tick)

        self._mouse_down = False
        self._drag_started = False
        self._mouse_down_pos = QPoint()

        self._alpha_cache: dict = {}

    # ------------------------------------------------------------------
    def start(self) -> None:
        try:
            self._ls = LayerShell()
        except LayerShellError as exc:
            print(f"[pukeygoddess-pet] layer-shell unavailable: {exc}")
            self._ls = None

        self.resize(self._win_size, self._win_size)
        self.winId()  # force creation of the native QWindow so LayerShellQt can attach
        self._attach_layer()
        self.show()
        self._timer.start()

    def pause_ticking(self) -> None:
        """Freeze the pet while a popup menu is open (Wayland menus are relative
        to the pet's surface, so a moving window would drag the menu along)."""
        self._tick_was_active = self._timer.isActive()
        self._timer.stop()

    def resume_ticking(self) -> None:
        if getattr(self, "_tick_was_active", False) and not self._timer.isActive():
            self._last_tick_ms = self._clock.elapsed()
            self._timer.start()

    def _attach_layer(self) -> None:
        if self._ls is None:
            return
        hw = self.windowHandle()
        if hw is None:
            return
        try:
            self._lw = self._ls.get(hw)
            self._ls.configure(self._lw, anchors=ANCHOR_TOP | ANCHOR_LEFT,
                               layer=LAYER_OVERLAY, keyboard=0, exclusive_zone=0)
            self._ls.set_desired_size(self._lw, self._win_size, self._win_size)
            scr = QGuiApplication.primaryScreen()
            if scr is not None:
                self._ls.set_screen(self._lw, scr)
                self._screen_name = scr.name()
            self._layer_ready = True
        except Exception as exc:  # pragma: no cover - only when compositor lacks layer-shell
            print(f"[pukeygoddess-pet] layer-shell attach failed: {exc}")
            self._layer_ready = False

    # ------------------------------------------------------------------
    def _on_tick(self) -> None:
        now = self._clock.elapsed()
        dt = (now - self._last_tick_ms) / 1000.0
        self._last_tick_ms = now
        if dt < 0.002:
            return
        if dt > 0.1:
            dt = 0.1
        snap = self._controller.tick(dt)
        self._snapshot = snap
        self._apply_snapshot(snap)
        self.update()

    def _apply_snapshot(self, snap) -> None:
        if snap is None:
            return
        if not snap.visible:
            if self.isVisible():
                self.hide()
            return
        if not self.isVisible():
            self.show()

        side = int(math.ceil(max(snap.render_width, snap.render_height) * 2.4 + 24))
        side = max(side, 96)

        qpt = QPoint(int(round(snap.anchor_x)), int(round(snap.anchor_y)))
        screen = QGuiApplication.screenAt(qpt) or QGuiApplication.primaryScreen()
        sg = screen.geometry()

        wx = int(round(snap.anchor_x - side / 2.0))
        wy = int(round(snap.anchor_y - side / 2.0))
        wx = max(sg.left(), min(wx, sg.right() - side))
        wy = max(sg.top(), min(wy, sg.bottom() - side))

        if self._layer_ready and self._ls is not None:
            if screen.name() != self._screen_name:
                self._ls.set_screen(self._lw, screen)
                self._screen_name = screen.name()
            if side != self._win_size:
                self._ls.set_desired_size(self._lw, side, side)
                self.resize(side, side)
                self._win_size = side
            if wx != self._win_x or wy != self._win_y:
                self._ls.set_margins(self._lw, wx - sg.x(), wy - sg.y(), 0, 0)
                self._win_x, self._win_y = wx, wy
        else:
            self.resize(side, side)

        self._anchor_local = (snap.anchor_x - wx, snap.anchor_y - wy)
        self._update_mask(snap)

    # ------------------------------------------------------------------
    def _update_mask(self, snap) -> None:
        """Make transparent sprite pixels click-through (wl_surface input region)."""
        if self._settings.ClickThrough:
            if not self._click_through_applied:
                self._apply_click_through(True)
            self._mask_key = None
            return
        if self._click_through_applied:
            self._apply_click_through(False)

        hw = self.windowHandle()
        if hw is None:
            return

        key = (snap.active_clip_id, snap.frame_index, int(round(snap.render_width)),
               int(round(snap.render_height)), int(round(snap.rotation_deg)),
               round(snap.squash_x, 2), round(snap.squash_y, 2), snap.flip_horizontal,
               round(self._anchor_local[0]), round(self._anchor_local[1]), snap.state == PetState.FALLING,
               snap.bottom_crop_ratio, snap.state == PetState.CRAWLING)
        if key == self._mask_key:
            return
        self._mask_key = key

        frame = resolve_frame(snap, self._clips)
        if frame is None:
            hw.setMask(QRegion())
            return
        try:
            hw.setMask(self._build_mask(snap, frame))
        except Exception:
            try:
                hw.setMask(QRegion())
            except Exception:
                pass

    def _apply_click_through(self, value: bool) -> None:
        """Toggle 完全鼠标穿透 by setting Qt.WindowTransparentForInput on the QWindow.

        QWindow.setFlag() reaches QWaylandWindow::setWindowFlags(), which
        recomputes the wl_surface input region (empty) without recreating the
        layer-shell surface.
        """
        try:
            hw = self.windowHandle()
            if hw is None:
                return
            hw.setFlag(Qt.WindowType.WindowTransparentForInput, bool(value))
            self._click_through_applied = bool(value)
            self._mask_key = None
        except Exception:
            pass

    def _build_mask(self, snap, frame: QImage) -> QRegion:
        w = max(1, int(round(snap.render_width)))
        h = max(1, int(round(snap.render_height)))
        rects = self._base_alpha_rects(frame, w, h)

        # Same transform order as the painter (anchor translate -> rotation -> squash/flip).
        from PySide6.QtGui import QPolygon, QTransform

        t = QTransform()
        t.translate(self._anchor_local[0], self._anchor_local[1])
        if snap.state == PetState.FALLING:
            t.translate(0, -snap.render_height * 0.5)
            t.rotate(snap.rotation_deg)
            t.translate(0, snap.render_height * 0.5)
        else:
            t.rotate(snap.rotation_deg)
        sx = (-1.0 if snap.flip_horizontal else 1.0) * snap.squash_x
        t.scale(sx, snap.squash_y)

        reg = QRegion()
        for r in rects:
            poly = QPolygon([
                t.map(QPoint(r.left(), r.top())),
                t.map(QPoint(r.right() + 1, r.top())),
                t.map(QPoint(r.right() + 1, r.bottom() + 1)),
                t.map(QPoint(r.left(), r.bottom() + 1)),
            ])
            reg = reg.united(QRegion(poly))
        return reg.intersected(QRegion(self.rect()))

    def _base_alpha_rects(self, frame: QImage, w: int, h: int) -> list:
        key = (frame.cacheKey(), w, h)
        cached = self._alpha_cache.get(key)
        if cached is not None:
            return cached

        from PySide6.QtCore import QRect as _QRect

        img = frame.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        alpha = img.convertToFormat(QImage.Format.Format_Alpha8)
        try:
            bits = alpha.constBits()
            stride = alpha.bytesPerLine()
            alphas = bytes(bits)
        except Exception:
            alphas = None

        rects = []
        if alphas is not None:
            for y in range(0, h, 2):
                x = 0
                row = y * stride
                while x < w:
                    if alphas[row + x] > 28:
                        x0 = x
                        while x < w and alphas[row + x] > 28:
                            x += 1
                        rects.append(_QRect(int(-w / 2 + x0), int(y - h), x - x0, 2))
                    else:
                        x += 1
        else:
            for y in range(0, h, 2):
                x = 0
                while x < w:
                    if img.pixelColor(x, y).alpha() > 28:
                        x0 = x
                        while x < w and img.pixelColor(x, y).alpha() > 28:
                            x += 1
                        rects.append(_QRect(int(-w / 2 + x0), int(y - h), x - x0, 2))
                    else:
                        x += 1

        self._alpha_cache[key] = rects
        return rects

    # ------------------------------------------------------------------
    # painting
    # ------------------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802
        from PySide6.QtGui import QPainter

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        snap = self._snapshot
        if snap is not None and snap.visible:
            draw_pet(painter, snap, self._clips,
                     self._anchor_local[0], self._anchor_local[1],
                     float(self.width()), float(self.height()))
        painter.end()

    # ------------------------------------------------------------------
    # mouse interaction
    # ------------------------------------------------------------------
    def _event_screen_pos(self, event) -> QPoint:
        """Screen (virtual-desktop logical) coordinates of a mouse event.

        On Wayland a layer-shell window's QWindow position is not the layer
        position (we position it with layer-shell margins), so
        event.globalPosition() is wrong.  We know the surface's screen origin
        from the margins we set, so compose it with the event's local pos.
        """
        p = event.position()
        return QPoint(int(round(self._win_x + p.x())), int(round(self._win_y + p.y())))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._settings.ClickThrough or self._controller.state == PetState.CLOSING:
            return
        if event.button() == Qt.MouseButton.RightButton:
            if self._on_context_menu is not None:
                self._on_context_menu(self._event_screen_pos(event))
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._mouse_down = True
            self._drag_started = False
            self._mouse_down_pos = self._event_screen_pos(event)
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if not self._mouse_down:
            return
        gp = self._event_screen_pos(event)
        if not self._drag_started:
            if (gp - self._mouse_down_pos).manhattanLength() >= 6:
                self._drag_started = True
                self._controller.begin_drag(gp.x(), gp.y())
        if self._drag_started:
            self._controller.update_drag(gp.x(), gp.y(), 0.016)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if not self._mouse_down:
            return
        was_dragging = self._drag_started
        self._mouse_down = False
        self._drag_started = False
        gp = self._event_screen_pos(event)
        if was_dragging:
            self._controller.end_drag(gp.x(), gp.y())
        elif event.button() == Qt.MouseButton.LeftButton:
            self._controller.handle_single_click()
        event.accept()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().closeEvent(event)
