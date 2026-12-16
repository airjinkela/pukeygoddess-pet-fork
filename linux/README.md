# pukeygoddess-pet — Linux Wayland 版

适用于 **KDE Plasma 6 / KWin Wayland** 的桌面宠物移植版（Python + PySide6/Qt 6 + LayerShellQt）。
它与 Windows 版共用 `src/FxePet/Assets/` 的全部精灵素材，行为规则（爬行、拐角、掉落、讨酒、共饮、音乐律动）移植自 `src/FxePet/Core/PetController.cs`。

## 依赖

```bash
# Arch Linux
sudo pacman -S python python-pyside6 qt6-base layer-shell-qt
```

- **Python 3.10+**、**PySide6**（Qt 6）
- **LayerShellQt**（`libLayerShellQtInterface`，KDE 自带，用于无边框置顶的 overlay 层表面）
- 构建 shim 需要 `g++`、`Qt6` 头文件（`qt6-base`）
- 音频律动依赖 `pactl`（`libpulse`/pipewire-pulse，系统自带）

## 构建与运行

```bash
linux/build.sh      # 编译 LayerShellQt ctypes shim → linux/pukeygoddess_pet/_layershell.so
linux/run.sh        # 启动（缺 shim 时会自动 build）
```

首次运行前的完整步骤：

```bash
cd linux
./build.sh
python3 -m pukeygoddess_pet
```

## 与 Windows 版的对应关系 / 平台差异

| 能力 | Wayland 实现 |
| --- | --- |
| 透明置顶、无任务栏窗口 | `wlr-layer-shell`（LayerShellQt，overlay 层） + `QWidget` 透明背景 |
| 透明像素鼠标穿透 | `QWindow.setMask(QRegion)` → `wl_surface` input region（按精灵 alpha 生成） |
| 完全鼠标穿透 | `Qt.WindowTransparentForInput` |
| 窗口几何扫描 | KWin 脚本（`kwin_script.js`，经 `org.kde.kwin.Scripting.loadScript` 临时加载，不写盘）→ 信号驱动（几何变化 / 切换桌面等）→ D-Bus 回调 `org.pukeygoddess.Pet.Geometry.UpdateWindows` |
| 屏幕/工作区 | `QScreen.geometry()`（逻辑像素，已自动处理缩放）；工作区优先用 KWin 的 `workspace.clientArea(WorkArea)`，缺省时从 KWin 窗口列表的非 hidden dock 窗口推算（自动隐藏任务栏 dock `hidden=true` 不会占工作区） |
| 系统音频律动 | `pactl -f json list sink-inputs`（存在未静音/未暂停的 sink-input 即视为在播放；支持白名单） |
| 设置持久化 | `$XDG_CONFIG_HOME/pukeygoddess-pet/settings.json`（字段名与 Windows `AppSettings` 一致，可直接拷贝） |
| 开机自启 | `$XDG_CONFIG_HOME/autostart/pukeygoddess-pet.desktop` |
| 托盘图标 | `QSystemTrayIcon`（StatusNotifierItem） |
| 更新检查 | 同 Windows：请求 `releases/latest` 的 302 Location 取 tag，无 API 限流 |
| 直播模式 | 未移植：Wayland 下 OBS 用 PipeWire 屏幕捕获即可，无需镜像窗 |
| BPM 踩点 | 未移植：`BpmSyncEnabled` 仍可设，但只按普通帧循环播放（原版亦为实验性） |

**Wayland 的固有限制**：跨应用的窗口几何只能通过合成器协议读取。当前只在 **KWin (KDE Plasma 6)** 上实现了窗口轮廓爬行；
其他合成器（Hyprland / sway 等）启动时会自动退化为「仅屏幕边缘」爬行（仍然可用）。

## 设置（`settings.json`）

与 Windows 版 `AppSettings` 同名同义（PascalCase），例如：

```json
{
  "PetHeightPx": 72,
  "CrawlSpeedPxPerSec": 135,
  "BoundaryMode": 0,
  "MusicDanceEnabled": true,
  ...
}
```

右键桌宠或托盘图标可打开同款菜单：“请她喝一杯 / 想喝酒了 / 暂停 / 隐藏 / 调头 / 随机换位置 / 完全鼠标穿透 / 设置… / 检查更新… / 退出”。
「设置…」提供 3 个标签页：移动、窗口、互动。

## 代码结构

```text
linux/
├── build.sh                 # 编译 layer-shell C shim
├── run.sh                   # 启动脚本
├── pukeygoddess_pet/
│   ├── app.py               # QApplication / 托盘 / 菜单 / 主循环
│   ├── config.py            # Settings（XDG JSON）、XDG 自启
│   ├── clips.py             # clips.json + 精灵图集加载
│   ├── geometry.py          # ContourBuilder 移植（坐标压缩 + 边界追踪）
│   ├── motion.py            # 窗口位移/晃动检测
│   ├── controller.py        # PetController 状态机移植（爬行/物理/讨酒/音乐）
│   ├── scanner.py           # KWin 脚本 + D-Bus → DesktopSnapshot
│   ├── kwin_script.js       # 运行期加载的 KWin 几何上报脚本
│   ├── pet_window.py        # layer-shell 窗口、tick、鼠标、input region
│   ├── renderer.py          # 精灵绘制（旋转/压扁/裁剪/亮度/眩晕星）
│   ├── layershell.py        # LayerShellQt ctypes 包装
│   ├── layershell_shim.cpp  # LayerShellQt 的 C ABI 薄封装
│   ├── settings_dialog.py   # Qt 设置对话框
│   ├── audio.py             # pactl sink-input 轮询（音频律动）
│   └── updater.py           # GitHub Releases 更新检查
└── tests/                   # pytest 单元测试（几何/状态机/扫描器/配置）
```

## 测试

```bash
cd linux
python3 -m pytest tests -q
```
