"""Qt settings dialog (dark-pink theme) for the Linux Wayland port."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSlider,
    QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

_STYLE = """
QDialog { background: #171217; color: #ffd9e8; }
QTabWidget::pane { border: 1px solid #4a3040; }
QTabBar::tab { background: #241a20; color: #ffd9e8; padding: 5px 14px; }
QTabBar::tab:selected { background: #5a2b43; }
QGroupBox { border: 1px solid #4a3040; border-radius: 4px; margin-top: 8px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; color: #ff9fc4; }
QCheckBox, QLabel { color: #ffd9e8; }
QLineEdit, QSpinBox, QComboBox { background: #22171f; color: #ffd9e8; border: 1px solid #4a3040; padding: 2px 4px; }
QPushButton { background: #3a2230; color: #ffd9e8; border: 1px solid #6a3c52; padding: 4px 10px; border-radius: 3px; }
QPushButton:hover { background: #5a2b43; }
QSlider::groove:horizontal { height: 4px; background: #3a2230; }
QSlider::handle:horizontal { background: #ff8fb8; width: 10px; margin: -4px 0; border-radius: 5px; }
"""


class _SliderRow(QWidget):
    def __init__(self, minimum, maximum, value, suffix="", is_int=True):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(int(minimum * (1 if is_int else 10)), int(maximum * (1 if is_int else 10)))
        self.slider.setValue(int(value * (1 if is_int else 10)))
        self.label = QLabel(f"{value:g}{suffix}")
        self.label.setMinimumWidth(56)
        self._is_int = is_int
        self._suffix = suffix
        self.slider.valueChanged.connect(self._on_value)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.label)

    def _on_value(self, v):
        val = v if self._is_int else v / 10.0
        self.label.setText(f"{val:g}{self._suffix}")

    def value(self):
        v = self.slider.value()
        return float(v) if self._is_int else v / 10.0

    def set_value(self, v):
        self.slider.setValue(int(round(v * (1 if self._is_int else 10))))


def _check(text, checked):
    cb = QCheckBox(text)
    cb.setChecked(checked)
    return cb


class SettingsDialog(QDialog):
    def __init__(self, settings, on_apply=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("pukeygoddess-pet 设置 — Linux Wayland")
        self.setStyleSheet(_STYLE)
        self._s = settings
        self._on_apply = on_apply
        self.resize(520, 560)

        root = QVBoxLayout(self)
        tabs = QTabWidget()
        root.addWidget(tabs)
        tabs.addTab(self._build_move(), "移动")
        tabs.addTab(self._build_window(), "窗口")
        tabs.addTab(self._build_interact(), "互动")

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        root.addWidget(box)

    # ------------------------------------------------------------------
    def _build_move(self):
        w = QWidget()
        form = QFormLayout(w)
        s = self._s
        self.h_height = _SliderRow(28, 260, s.PetHeightPx, " px")
        self.h_crop = _SliderRow(0, 60, s.CrawlBottomCropPercent, " %")
        self.h_bright = _SliderRow(30, 140, s.PetBrightnessPercent, " %")
        self.h_speed = _SliderRow(20, 600, s.CrawlSpeedPxPerSec, " px/s")
        form.addRow("角色高度", self.h_height)
        form.addRow("底部裁切", self.h_crop)
        form.addRow("桌宠亮度", self.h_bright)
        form.addRow("爬行速度", self.h_speed)

        self.cb_rand_speed = _check("随机爬行速度 (20~600 px/s)", s.RandomCrawlSpeedEnabled)
        self.cb_wriggle = _check("蠕动模式（！？区区？！）", s.WriggleCrawlEnabled)
        self.h_wamp = _SliderRow(10, 100, s.WriggleAmplitudePercent, " %")
        self.h_wfreq = _SliderRow(5, 50, s.WriggleFrequencyHz * 10, " Hz", is_int=True)
        self.cb_turn = _check("随机调头", s.RandomTurnaround)
        self.cb_tuck = _check("凸角转角贴边", s.CornerTuckEnabled)
        form.addRow(self.cb_rand_speed)
        form.addRow(self.cb_wriggle)
        form.addRow("蠕动幅度", self.h_wamp)
        form.addRow("蠕动频率", self.h_wfreq)
        form.addRow(self.cb_turn)
        form.addRow(self.cb_tuck)
        return w

    def _build_window(self):
        w = QWidget()
        form = QFormLayout(w)
        s = self._s
        self.cb_multi = _check("多显示器整体爬行", s.MultiMonitorCrawlEnabled)
        self.cb_boundary = QComboBox()
        self.cb_boundary.addItems(["多窗口最外圈", "前景窗口与屏幕"])
        self.cb_boundary.setCurrentIndex(1 if s.BoundaryMode == 1 else 0)
        self.cb_fs = _check("全屏应用时自动隐藏", s.HideOnFullscreen)
        self.cb_shake = _check("晃动窗口掉落", s.ShakeDropEnabled)
        self.cb_clickthrough = _check("完全鼠标穿透", s.ClickThrough)
        self.cb_startup = _check("开机自启 (XDG autostart)", s.StartWithWindows)
        form.addRow(self.cb_multi)
        form.addRow("爬行范围", self.cb_boundary)
        form.addRow(self.cb_fs)
        form.addRow(self.cb_shake)
        form.addRow(self.cb_clickthrough)
        form.addRow(self.cb_startup)
        note = QLabel("Wayland 说明：窗口轮廓来自 KWin 脚本（KDE Plasma 6）。\n"
                      "其他合成器下自动退化为沿屏幕边缘爬行。直播模式在 Wayland 不需要（OBS 用 PipeWire 采集）。")
        note.setWordWrap(True)
        form.addRow(note)
        return w

    def _build_interact(self):
        w = QWidget()
        form = QFormLayout(w)
        s = self._s
        self.cb_music = _check("随系统音频律动", s.MusicDanceEnabled)
        self.cb_bpm = _check("检测 BPM 并同步踩点", s.BpmSyncEnabled)
        self.cb_wl = _check("仅白名单程序", s.AudioWhitelistEnabled)
        self.ed_wl = QLineEdit(", ".join(s.AudioWhitelistApps))
        self.cb_thirsty = _check("定时讨酒", s.ThirstyEventEnabled)
        self.cb_happy = _check("喝酒时总是开心", s.AlwaysHappyDrink)
        self.sp_min = QSpinBox(); self.sp_min.setRange(0.5 * 10, 30 * 10); self.sp_min.setValue(int(s.ThirstyMinMinutes * 10))
        self.sp_max = QSpinBox(); self.sp_max.setRange(0.5 * 10, 60 * 10); self.sp_max.setValue(int(s.ThirstyMaxMinutes * 10))
        self.lbl_drinks = QLabel(f"今日杯数: {s.TodayDrinkCount}")
        self.btn_reset_drinks = QPushButton("清零今日杯数")
        self.btn_reset_drinks.clicked.connect(self._reset_drinks)
        self.btn_update = QPushButton("检查 GitHub Releases 更新")
        self.btn_update.clicked.connect(self._check_update)
        form.addRow(self.cb_music)
        form.addRow(self.cb_bpm)
        form.addRow(self.cb_wl)
        form.addRow("白名单程序", self.ed_wl)
        form.addRow(self.cb_thirsty)
        form.addRow(self.cb_happy)
        form.addRow("讨酒最短 (0.1 分钟)", self.sp_min)
        form.addRow("讨酒最长 (0.1 分钟)", self.sp_max)
        form.addRow(self.lbl_drinks)
        form.addRow(self.btn_reset_drinks)
        form.addRow(self.btn_update)
        note = QLabel("Linux Wayland 1.5.0 — 移植自 Windows 版 pukeygoddess-pet。\n"
                      "BPM 踩点为实验性功能（本移植版暂按普通帧循环播放）。")
        note.setWordWrap(True)
        form.addRow(note)
        return w

    # ------------------------------------------------------------------
    def _reset_drinks(self):
        self._s.reset_drink_count()
        self.lbl_drinks.setText("今日杯数: 0")

    def _check_update(self):
        try:
            from .updater import check_for_updates
            res = check_for_updates()
            QMessageBox.information(self, "检查更新", res.message)
            if res.url:
                QDesktopServices.openUrl(QUrl(res.url))
        except Exception as exc:
            QMessageBox.warning(self, "检查更新", f"检查失败: {exc}")

    def _accept(self):
        s = self._s
        s.PetHeightPx = self.h_height.value()
        s.CrawlBottomCropPercent = self.h_crop.value()
        s.PetBrightnessPercent = self.h_bright.value()
        s.CrawlSpeedPxPerSec = self.h_speed.value()
        s.RandomCrawlSpeedEnabled = self.cb_rand_speed.isChecked()
        s.WriggleCrawlEnabled = self.cb_wriggle.isChecked()
        s.WriggleAmplitudePercent = self.h_wamp.value()
        s.WriggleFrequencyHz = self.h_wfreq.value() / 10.0
        s.RandomTurnaround = self.cb_turn.isChecked()
        s.CornerTuckEnabled = self.cb_tuck.isChecked()
        s.MultiMonitorCrawlEnabled = self.cb_multi.isChecked()
        s.BoundaryMode = 1 if self.cb_boundary.currentIndex() == 1 else 0
        s.HideOnFullscreen = self.cb_fs.isChecked()
        s.ShakeDropEnabled = self.cb_shake.isChecked()
        s.ClickThrough = self.cb_clickthrough.isChecked()
        s.StartWithWindows = self.cb_startup.isChecked()
        s.MusicDanceEnabled = self.cb_music.isChecked()
        s.BpmSyncEnabled = self.cb_bpm.isChecked()
        s.AudioWhitelistEnabled = self.cb_wl.isChecked()
        s.AudioWhitelistApps = [x.strip() for x in self.ed_wl.text().split(",") if x.strip()]
        s.ThirstyEventEnabled = self.cb_thirsty.isChecked()
        s.AlwaysHappyDrink = self.cb_happy.isChecked()
        s.ThirstyMinMinutes = self.sp_min.value() / 10.0
        s.ThirstyMaxMinutes = self.sp_max.value() / 10.0
        s.clamp()
        s.save()
        try:
            s.apply_startup_setting(s.StartWithWindows)
        except Exception:
            pass
        if self._on_apply:
            self._on_apply()
        self.accept()
