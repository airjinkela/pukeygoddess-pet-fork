// pukeygoddess-pet KWin (Plasma 6) geometry reporter.
// Loaded at runtime through org.kde.kwin.Scripting.loadScript(); the app calls
// Script.run() on a timer. Sends all windows' frameGeometry (logical px) over
// D-Bus to the pet process.
(function () {
    var SERVICE = "org.pukeygoddess.Pet";
    var PATH = "/Geometry";
    var IFACE = "org.pukeygoddess.Pet.Geometry";
    try {
        var wl = workspace.windowList();
        var active = workspace.activeWindow;
        var cur = workspace.currentDesktop;
        var curAct = workspace.currentActivity;
        var stacking = (typeof workspace.stackingOrder !== "undefined") ? workspace.stackingOrder : null;
        var arr = [];
        for (var i = 0; i < wl.length; i++) {
            var w = wl[i];
            if (w.deleted) continue;
            var g = w.frameGeometry;
            var onDesk = w.onAllDesktops || (w.desktops && w.desktops.indexOf(cur) >= 0);
            var onAct = true;
            if (w.activities && w.activities.length && curAct !== undefined) onAct = w.activities.indexOf(curAct) >= 0;
            var stackIdx = -1;
            if (stacking) { stackIdx = stacking.indexOf(w); }
            arr.push({
                id: String(w.uuid || w.internalId || ("w" + i)),
                x: g.x, y: g.y, w: g.width, h: g.height,
                normal: !!w.normalWindow, dialog: !!w.dialog, dock: !!w.dock,
                desktop: !!w.desktopWindow, popup: !!w.popupWindow, utility: !!w.utility,
                splash: !!w.splash, toolbar: !!w.toolbar, menu: !!w.menu, notification: !!w.notification,
                minimized: !!w.minimized, hidden: !!w.hidden, deleted: !!w.deleted,
                fullscreen: !!w.fullScreen, active: w === active,
                onDesk: !!onDesk, onActivity: !!onAct,
                pid: w.pid, caption: String(w.caption || ""),
                cls: String(w.resourceClass || ""), desktopFile: String(w.desktopFileName || ""),
                stack: stackIdx
            });
        }
        // KWin's own strut-aware work area (workspace.clientArea(WorkArea=5)).
        // This respects auto-hidden panels correctly: a hidden taskbar is still
        // a dock window in windowList() but does not reduce the work area.
        var areas = [];
        try {
            var screens = workspace.screens || [];
            for (var si = 0; si < screens.length; si++) {
                var scr = screens[si];
                var area = workspace.clientArea(5, scr, workspace.currentDesktop);
                areas.push({ name: String(scr.name || ""), x: area.x, y: area.y,
                             w: area.width, h: area.height });
            }
        } catch (e) {}
        callDBus(SERVICE, PATH, IFACE, "UpdateWindows", JSON.stringify({ windows: arr, workAreas: areas }));
    } catch (e) {
        try { callDBus(SERVICE, PATH, IFACE, "ScannerError", String(e)); } catch (e2) {}
    }
})();
