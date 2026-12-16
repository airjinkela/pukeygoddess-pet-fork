// Tiny C ABI shim around LayerShellQt::Window (C++ API) for ctypes use from Python.
// Build:  g++ -std=c++17 -shared -fPIC layershell_shim.cpp $(pkg-config --cflags --libs Qt6Gui Qt6Core) \
//         -I/usr/include/LayerShellQt -lLayerShellQtInterface -o _layershell.so
#include <QMargins>
#include <QScreen>
#include <QWindow>


#include <LayerShellQt/window.h>

extern "C" {

void *pukey_lsw_get(void *qwindow)
{
    if (!qwindow)
        return nullptr;
    return static_cast<void *>(LayerShellQt::Window::get(static_cast<QWindow *>(qwindow)));
}

void pukey_lsw_set_anchors(void *w, int anchors)
{
    static_cast<LayerShellQt::Window *>(w)->setAnchors(LayerShellQt::Window::Anchors(anchors));
}

void pukey_lsw_set_margins(void *w, int left, int top, int right, int bottom)
{
    static_cast<LayerShellQt::Window *>(w)->setMargins(QMargins(left, top, right, bottom));
}

void pukey_lsw_set_layer(void *w, int layer)
{
    static_cast<LayerShellQt::Window *>(w)->setLayer(static_cast<LayerShellQt::Window::Layer>(layer));
}

void pukey_lsw_set_keyboard_interactivity(void *w, int mode)
{
    static_cast<LayerShellQt::Window *>(w)->setKeyboardInteractivity(
        static_cast<LayerShellQt::Window::KeyboardInteractivity>(mode));
}

void pukey_lsw_set_desired_size(void *w, int width, int height)
{
    static_cast<LayerShellQt::Window *>(w)->setDesiredSize(QSize(width, height));
}

void pukey_lsw_set_exclusive_zone(void *w, int zone)
{
    static_cast<LayerShellQt::Window *>(w)->setExclusiveZone(zone);
}

void pukey_lsw_set_scope(void *w, const char *scope)
{
    static_cast<LayerShellQt::Window *>(w)->setScope(QString::fromUtf8(scope));
}

void pukey_lsw_set_screen(void *w, void *qscreen)
{
    static_cast<LayerShellQt::Window *>(w)->setScreen(static_cast<QScreen *>(qscreen));
}

void pukey_lsw_set_wants_to_be_on_active_screen(void *w, bool value)
{
    static_cast<LayerShellQt::Window *>(w)->setWantsToBeOnActiveScreen(value);
}

void pukey_lsw_set_activate_on_show(void *w, bool value)
{
    static_cast<LayerShellQt::Window *>(w)->setActivateOnShow(value);
}
}

