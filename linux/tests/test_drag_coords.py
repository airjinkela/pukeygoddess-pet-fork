"""Regression: drag coordinates must use the layer-shell screen origin.

On Wayland a layer-shell window's QWindow position is not its layer position
(we set that with layer margins), so QMouseEvent.globalPosition() is wrong.
"""
from types import SimpleNamespace

from PySide6.QtCore import QPointF

from pukeygoddess_pet.pet_window import PetWindow


class _Ev:
    def __init__(self, x, y):
        self._p = QPointF(x, y)

    def position(self):
        return self._p


def test_event_screen_pos_uses_layer_origin():
    w = SimpleNamespace(_win_x=1000, _win_y=500)
    p = PetWindow._event_screen_pos(w, _Ev(150, 150))
    assert (p.x(), p.y()) == (1150, 650)
