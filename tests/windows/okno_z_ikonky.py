"""Windows (CI): otevře se okno z menu ikonky u hodin a reaguje?

Spustí skutečnou ikonku (pystray) a skutečné okno aplikace (pywebview + WebView2) stejně
jako program a "klikne" v menu ikonky na Statistiky tak, jak to dělá pystray: uvnitř
okenní procedury vlákna ikonky, když je skryté okno ikonky v popředí. (Samotné zamrzání
ve 2.2.2 se tady na čistém počítači neprojeví, to ukazuje okno_zatez.py.)

    python tests/windows/okno_z_ikonky.py nova    # současný kód: okno musí reagovat
    python tests/windows/okno_z_ikonky.py stara   # chování verze 2.2.2, jen pro porovnání

Vypíše JSON s výsledkem. Návratový kód 0 = okno i ikonka reagují a okno ukázalo Statistiky.
Při zamrznutí se může zaseknout celý Python, proto ho CI hlídá i zvenku (časový limit).
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))
os.environ.setdefault("DBD_RP_DATA", tempfile.mkdtemp(prefix="dbd-rp-ikonka-"))   # nesahat na %APPDATA%

import okno  # noqa: E402
import pozadi  # noqa: E402
import pystray  # noqa: E402

MODE = sys.argv[1] if len(sys.argv) > 1 else "nova"
WM_NULL = 0x0000
WM_TEST_CLICK = 0x8000 + 77          # WM_APP + 77
SMTO_ABORTIFHUNG = 0x0002

u32 = ctypes.WinDLL("user32", use_last_error=True)
u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.PostMessageW.restype = wintypes.BOOL
u32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
u32.SendMessageTimeoutW.restype = ctypes.c_size_t
u32.SetForegroundWindow.argtypes = [wintypes.HWND]
u32.SetForegroundWindow.restype = wintypes.BOOL
u32.GetForegroundWindow.argtypes = []
u32.GetForegroundWindow.restype = wintypes.HWND
u32.IsHungAppWindow.argtypes = [wintypes.HWND]
u32.IsHungAppWindow.restype = wintypes.BOOL

result: dict = {"mode": MODE}


def finish(code: int) -> None:
    result["exit"] = code
    print(json.dumps(result, ensure_ascii=True, indent=1), flush=True)
    os._exit(code)


def responsive(hwnd, ms: int = 3000) -> bool:
    out = ctypes.c_size_t(0)
    return bool(u32.SendMessageTimeoutW(hwnd, WM_NULL, 0, 0, SMTO_ABORTIFHUNG, ms, ctypes.byref(out)))


def old_show_window(self, tab=None) -> None:
    """show_window z verze 2.2.2 (volaná přímo z menu ikonky)."""
    if tab:
        self.pending_tab = tab
    w = self.window
    try:
        w.show()
        w.restore()
        w.on_top = True
        w.on_top = False
    except Exception:
        pass


if MODE == "stara":
    pozadi.App._bg = staticmethod(lambda fn, *args: fn(*args))
    pozadi.App.show_window = old_show_window

app = pozadi.App({}, first_run=False, autostarted=True, config_error=None)
app.ui = True
icon = pystray.Icon("dbd_rp_test", app.icons["wait"], "DbD Rich Presence (test)", app._menu(pystray))
app.icon = icon


def click_statistiky(wparam, lparam) -> int:
    """Jako pystray po výběru položky v menu (běží ve vlákně ikonky, v její okenní proceduře)."""
    result["foreground_set"] = bool(u32.SetForegroundWindow(icon._hwnd))
    result["foreground_is_tray"] = u32.GetForegroundWindow() == icon._hwnd
    item = next(i for i in icon.menu.items if getattr(i, "text", None) == "Statistiky")
    t = time.monotonic()
    item(icon)
    result["menu_returned_s"] = round(time.monotonic() - t, 2)
    return 0


icon._message_handlers[WM_TEST_CLICK] = click_statistiky


def tray_setup(ic) -> None:
    try:
        ic.visible = True
    except Exception as e:           # bez oblasti oznámení (CI) ikonka nemusí jít ukázat; okno ano
        result["tray_visible_error"] = repr(e)


threading.Thread(target=icon.run, kwargs={"setup": tray_setup}, name="tray", daemon=True).start()


def scenario() -> None:
    w = app.window
    if not w.events.loaded.wait(60):
        result["error"] = "stránka okna se nenačetla"
        finish(3)
    for _ in range(100):
        if getattr(icon, "_hwnd", None):
            break
        time.sleep(0.1)
    time.sleep(1.5)
    result["hwnd"] = bool(app.hwnd)
    app.hide_window()                  # jako po zavření okna křížkem (běží dál u hodin)
    time.sleep(1.0)
    u32.PostMessageW(icon._hwnd, WM_TEST_CLICK, 0, 0)
    time.sleep(5.0)
    result["window_responsive"] = responsive(app.hwnd) if app.hwnd else None
    result["window_hung"] = bool(u32.IsHungAppWindow(app.hwnd)) if app.hwnd else None
    result["tray_responsive"] = responsive(icon._hwnd)
    page: dict = {}

    def ask() -> None:
        try:
            page["id"] = w.evaluate_js("document.querySelector('.page.active').id")
        except Exception as e:
            page["error"] = repr(e)

    t = threading.Thread(target=ask, daemon=True)
    t.start()
    t.join(10)                         # zamrzlé okno by neodpovědělo nikdy
    result["active_page"] = page.get("id")
    ok = bool(result["window_responsive"]) and result["tray_responsive"] and page.get("id") == "page-stats"
    finish(0 if ok else 1)


watchdog = threading.Timer(120, lambda: (result.setdefault("error", "vypršel čas"), finish(9)))
watchdog.daemon = True
watchdog.start()
okno.run_window(app, hidden=False, on_start=scenario)
finish(4)
