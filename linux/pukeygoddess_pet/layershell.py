"""ctypes binding to the compiled LayerShellQt shim (``_layershell.so``).

LayerShellQt is a C++ library (used by KDE Plasma); this thin wrapper lets
Python attach a QWindow to the wlr-layer-shell protocol so the pet surface is
a borderless, always-on-top overlay with no taskbar entry.
"""
from __future__ import annotations

import ctypes
from pathlib import Path

ANCHOR_TOP = 1
ANCHOR_BOTTOM = 2
ANCHOR_LEFT = 4
ANCHOR_RIGHT = 8

LAYER_BACKGROUND = 0
LAYER_BOTTOM = 1
LAYER_TOP = 2
LAYER_OVERLAY = 3

KEYBOARD_NONE = 0
KEYBOARD_EXCLUSIVE = 1
KEYBOARD_ON_DEMAND = 2

_SHIM_PATH = Path(__file__).resolve().parent / "_layershell.so"


class LayerShellError(RuntimeError):
    pass


class LayerShell:
    def __init__(self, shim_path: Path | None = None):
        path = Path(shim_path) if shim_path else _SHIM_PATH
        if not path.exists():
            raise LayerShellError(f"layer-shell shim not built: {path} (run linux/build.sh)")
        self._lib = ctypes.CDLL(str(path))
        self._lib.pukey_lsw_get.argtypes = [ctypes.c_void_p]
        self._lib.pukey_lsw_get.restype = ctypes.c_void_p
        for name, args in {
            "pukey_lsw_set_anchors": [ctypes.c_void_p, ctypes.c_int],
            "pukey_lsw_set_margins": [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int],
            "pukey_lsw_set_layer": [ctypes.c_void_p, ctypes.c_int],
            "pukey_lsw_set_keyboard_interactivity": [ctypes.c_void_p, ctypes.c_int],
            "pukey_lsw_set_desired_size": [ctypes.c_void_p, ctypes.c_int, ctypes.c_int],
            "pukey_lsw_set_exclusive_zone": [ctypes.c_void_p, ctypes.c_int],
            "pukey_lsw_set_scope": [ctypes.c_void_p, ctypes.c_char_p],
            "pukey_lsw_set_screen": [ctypes.c_void_p, ctypes.c_void_p],
            "pukey_lsw_set_wants_to_be_on_active_screen": [ctypes.c_void_p, ctypes.c_bool],
            "pukey_lsw_set_activate_on_show": [ctypes.c_void_p, ctypes.c_bool],
        }.items():
            fn = getattr(self._lib, name)
            fn.argtypes = args
            fn.restype = None

    @staticmethod
    def cpp_ptr(obj) -> int:
        import shiboken6

        return shiboken6.getCppPointer(obj)[0]

    def get(self, qwindow) -> int:
        """Return the LayerShellQt::Window* attached to a QWindow."""
        ptr = self._lib.pukey_lsw_get(ctypes.c_void_p(self.cpp_ptr(qwindow)))
        if not ptr:
            raise LayerShellError("LayerShellQt::Window::get returned null")
        return ptr

    def configure(self, lw: int, *, anchors: int = ANCHOR_TOP | ANCHOR_LEFT,
                  layer: int = LAYER_OVERLAY, keyboard: int = KEYBOARD_NONE,
                  exclusive_zone: int = 0, scope: str = "pukeygoddess-pet") -> None:
        self._lib.pukey_lsw_set_anchors(ctypes.c_void_p(lw), anchors)
        self._lib.pukey_lsw_set_layer(ctypes.c_void_p(lw), layer)
        self._lib.pukey_lsw_set_keyboard_interactivity(ctypes.c_void_p(lw), keyboard)
        self._lib.pukey_lsw_set_exclusive_zone(ctypes.c_void_p(lw), exclusive_zone)
        self._lib.pukey_lsw_set_scope(ctypes.c_void_p(lw), scope.encode())
        self._lib.pukey_lsw_set_activate_on_show(ctypes.c_void_p(lw), False)
        self._lib.pukey_lsw_set_wants_to_be_on_active_screen(ctypes.c_void_p(lw), False)

    def set_margins(self, lw: int, left: int, top: int, right: int = 0, bottom: int = 0) -> None:
        self._lib.pukey_lsw_set_margins(ctypes.c_void_p(lw), left, top, right, bottom)

    def set_desired_size(self, lw: int, width: int, height: int) -> None:
        self._lib.pukey_lsw_set_desired_size(ctypes.c_void_p(lw), width, height)

    def set_screen(self, lw: int, qscreen) -> None:
        self._lib.pukey_lsw_set_screen(ctypes.c_void_p(lw), ctypes.c_void_p(self.cpp_ptr(qscreen)))

