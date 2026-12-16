"""Application entry point for the Linux Wayland port."""
from __future__ import annotations

import sys
import time

from PySide6.QtCore import QPoint
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from .audio import AudioMonitor
from .clips import ClipLibrary, find_assets_dir
from .config import Settings
from .controller import PetController
from .pet_window import PetWindow
from .scanner import KWinScanner, fallback_snapshot
from .settings_dialog import SettingsDialog

_MENU_CSS = """
QMenu { background-color: #1a1418; color: #ffd9e8; border: 1px solid #5a2b43; }
QMenu::item:selected { background-color: #5a2b43; }
QMenu::item:disabled { color: #7a6570; }
"""


class PetApp:
    def __init__(self, argv):
        self.qapp = QApplication(argv)
        self.qapp.setApplicationName("pukeygoddess-pet")
        self.qapp.setDesktopFileName("pukeygoddess-pet")
        self.qapp.setQuitOnLastWindowClosed(False)

        self.settings = Settings.load()
        self.clips = ClipLibrary()

        self._pending_snapshots = []
        self._controller = None
        self.scanner = KWinScanner(self._on_snapshot)
        try:
            self.scanner.start()
        except Exception:
            pass
        initial = self._wait_initial_snapshot(1.2)

        self.controller = PetController(self.settings, self.clips, initial)
        self._controller = self.controller
        if self._pending_snapshots:
            self.controller.set_desktop_snapshot(self._pending_snapshots[-1])

        self.window = PetWindow(self.controller, self.settings, self.clips,
                                on_context_menu=self.show_context_menu)
        self.window.start()

        self.audio = AudioMonitor(self.settings, self._on_audio)
        self.audio.start()

        self.tray = None
        self._setup_tray()

    # ------------------------------------------------------------------
    def _on_snapshot(self, snap) -> None:
        self._pending_snapshots.append(snap)
        if self._controller is not None:
            self._controller.set_desktop_snapshot(snap)

    def _wait_initial_snapshot(self, timeout_sec: float):
        t0 = time.time()
        while not self._pending_snapshots and time.time() - t0 < timeout_sec:
            self.qapp.processEvents()
            time.sleep(0.01)
        if self._pending_snapshots:
            return self._pending_snapshots[-1]
        return fallback_snapshot()

    def _on_audio(self, playing: bool, source) -> None:
        self.controller.set_music_state(playing, source, None)

    # ------------------------------------------------------------------
    def _setup_tray(self) -> None:
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return
            icon = QIcon(str(find_assets_dir() / "app.ico"))
            if icon.isNull():
                icon = QIcon(str(find_assets_dir() / "frame_0.png"))
            self.tray = QSystemTrayIcon(icon, self.qapp)
            self.tray.setToolTip("pukeygoddess-pet")
            menu = QMenu()
            menu.setStyleSheet(_MENU_CSS)
            menu.aboutToShow.connect(lambda: self._fill_menu(menu))
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(self._on_tray_activated)
            self.tray.show()
        except Exception:
            self.tray = None

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.controller.set_manual_hidden(not self.controller.is_manually_hidden)

    # ------------------------------------------------------------------
    def _fill_menu(self, menu: QMenu) -> None:
        menu.clear()
        s, c = self.settings, self.controller

        menu.addAction("请她喝一杯", c.trigger_drink_together)
        menu.addAction("想喝酒了", c.trigger_thirsty_now)
        menu.addSeparator()

        a_pause = menu.addAction("暂停")
        a_pause.setCheckable(True)
        a_pause.setChecked(s.Paused)
        a_pause.triggered.connect(self._toggle_pause)

        a_hide = menu.addAction("显示桌宠" if c.is_manually_hidden else "隐藏桌宠")
        a_hide.triggered.connect(self._toggle_hidden)

        menu.addAction("调头", c.reverse_direction)
        menu.addAction("随机换位置", c.respawn_random)
        menu.addSeparator()

        a_ct = menu.addAction("完全鼠标穿透")
        a_ct.setCheckable(True)
        a_ct.setChecked(s.ClickThrough)
        a_ct.toggled.connect(self._set_click_through)

        menu.addAction("设置…", self.open_settings)
        menu.addAction("检查更新…", self._check_updates)
        menu.addSeparator()
        menu.addAction("退出", self._quit)

    def show_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self.window)
        menu.setStyleSheet(_MENU_CSS)
        self._fill_menu(menu)
        self.window.pause_ticking()
        try:
            menu.exec(global_pos)
        finally:
            self.window.resume_ticking()

    # ------------------------------------------------------------------
    def _toggle_pause(self) -> None:
        self.settings.Paused = not self.settings.Paused
        self.settings.save()

    def _toggle_hidden(self) -> None:
        self.controller.set_manual_hidden(not self.controller.is_manually_hidden)

    def _set_click_through(self, value: bool) -> None:
        self.settings.ClickThrough = bool(value)
        self.settings.save()
        self.window._mask_key = None

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.settings, on_apply=self._on_settings_applied)
        dlg.exec()

    def _on_settings_applied(self) -> None:
        self.window._mask_key = None
        self.settings.save()

    def _check_updates(self) -> None:
        try:
            from .updater import check_for_updates
            res = check_for_updates()
            QMessageBox.information(self.window, "检查更新", res.message)
        except Exception as exc:
            QMessageBox.warning(self.window, "检查更新", f"检查失败: {exc}")

    def _quit(self) -> None:
        self.controller.request_shutdown(self._real_quit)

    def _real_quit(self) -> None:
        try:
            self.scanner.stop()
        except Exception:
            pass
        try:
            self.audio.stop()
        except Exception:
            pass
        if self.tray is not None:
            self.tray.hide()
        self.qapp.quit()

    def run(self) -> int:
        return self.qapp.exec()


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv
    app = PetApp(argv)
    return app.run()


if __name__ == "__main__":
    raise SystemExit(main())
