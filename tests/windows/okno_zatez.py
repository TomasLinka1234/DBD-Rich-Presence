"""Windows (CI): zamrzne okno při vytahování dopředu, když má Python zrovna plno práce?

Okno se opakovaně schová a znovu ukáže (jako z menu ikonky nebo po druhém spuštění),
zatímco okno samo pořád volá Python (dotazy na stav) a další vlákno vytěžuje Python
(jako čtení obrazovky ve hře). Ve verzi 2.2.2 se okno vytahovalo dopředu přes vlastnost
TopMost z pywebview: pythonnet při nastavení vlastnosti drží zámek Pythonu (GIL)
a Windows mezitím čeká, až vlákno okna zprávu zpracuje. Když vlákno okna zrovna čekalo
na zámek Pythonu, zablokovala se navzájem a zamrzl celý program.

    python tests/windows/okno_zatez.py nova    # současný kód: musí projít
    python tests/windows/okno_zatez.py stara   # chování verze 2.2.2, jen pro porovnání

Průběh se vypisuje hned (zamrzlý program už nic nevypíše, hlídá ho časový limit v CI).
"""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))
os.environ.setdefault("DBD_RP_DATA", tempfile.mkdtemp(prefix="dbd-rp-zatez-"))   # nesahat na %APPDATA%

import okno  # noqa: E402
import pozadi  # noqa: E402

MODE = sys.argv[1] if len(sys.argv) > 1 else "nova"
ROUNDS = 40
WM_NULL = 0x0000
SMTO_ABORTIFHUNG = 0x0002

u32 = ctypes.WinDLL("user32", use_last_error=True)
u32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
u32.SendMessageTimeoutW.restype = ctypes.c_size_t


def say(text: str) -> None:
    print(f"[{MODE}] {text}", flush=True)


def responsive(hwnd, ms: int = 3000) -> bool:
    out = ctypes.c_size_t(0)
    return bool(u32.SendMessageTimeoutW(hwnd, WM_NULL, 0, 0, SMTO_ABORTIFHUNG, ms, ctypes.byref(out)))


def old_show_window(self, tab=None) -> None:
    """show_window z verze 2.2.2."""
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
    pozadi.App.show_window = old_show_window

app = pozadi.App({}, first_run=False, autostarted=True, config_error=None)
app.ui = True
stop = threading.Event()


def busy_python() -> None:
    """Jako čtení obrazovky: Python pořád něco počítá a o zámek (GIL) se dělí s oknem."""
    while not stop.is_set():
        sum(i * i for i in range(20000))


def busy_window(w) -> None:
    """Vlákno okna pořád spouští Python (jako odpovědi na dotazy stránky)."""
    while not stop.is_set():
        try:
            w.evaluate_js("1 + 1")
        except Exception:
            pass


def scenario() -> None:
    w = app.window
    if not w.events.loaded.wait(60):
        say("stránka okna se nenačetla")
        os._exit(3)
    time.sleep(1.0)
    threading.Thread(target=busy_python, daemon=True).start()
    threading.Thread(target=busy_window, args=(w,), daemon=True).start()
    t0 = time.monotonic()
    for n in range(1, ROUNDS + 1):
        app.hide_window()
        time.sleep(0.05)
        app.show_window("stats")
        if not responsive(app.hwnd):
            say(f"kolo {n}: okno nereaguje")
            os._exit(1)
        if n % 10 == 0:
            say(f"kolo {n}/{ROUNDS} v pořádku ({time.monotonic() - t0:.1f} s)")
    stop.set()
    say("hotovo, okno reagovalo ve všech kolech")
    os._exit(0)


okno.run_window(app, hidden=False, on_start=scenario)
os._exit(4)
