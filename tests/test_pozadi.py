"""Ikonka u hodin a okno: akce z menu ikonky nečekají na okno, okno se ukazuje jednou, Ukončit má pojistku.

Samotné zamrzání ve 2.2.0–2.2.2 (vytahování okna dopředu přes pythonnet) zkouší na Windows
tests/windows/okno_zatez.py se skutečným oknem."""

import threading
import time
import types

import pozadi
import pytest


class SlowWindow:
    """Okno, které se ukazuje, dokud test neřekne (jako okno, jehož vlákno zrovna čeká)."""

    def __init__(self):
        self.release = threading.Event()
        self.calls: list[tuple[str, str]] = []

    def _note(self, what):
        self.calls.append((what, threading.current_thread().name))

    def show(self):
        self._note("show")
        self.release.wait(5)

    def restore(self):
        self._note("restore")

    def destroy(self):
        self._note("destroy")
        self.release.wait(5)


class Item:
    def __init__(self, text, action=None, **kw):
        self.text, self.action, self.kw = text, action, kw


class Menu:
    SEPARATOR = object()

    def __init__(self, *items):
        self.items = items


FAKE_PYSTRAY = types.SimpleNamespace(Menu=Menu, MenuItem=Item)


def make_app(window):
    app = pozadi.App.__new__(pozadi.App)      # bez __init__ (ten chce ikonky, pystray, signály Windows)
    app.ui = True
    app.window = window
    app.hwnd = None
    app.icon = None
    app.status = ("wait", "Čekám na Dead by Daylight")
    app.paused = False
    app.pending_tab = None
    app.quitting = False
    app.run_stop = None
    app.stop_all = threading.Event()
    app._show_lock = threading.Lock()
    app._exit_timer = None
    return app


def menu_item(app, text):
    return next(i for i in app._menu(FAKE_PYSTRAY).items if isinstance(i, Item) and i.text == text)


@pytest.mark.parametrize("text, tab", [("Statistiky", "stats"), ("Nastavení", "settings"), ("Otevřít", None)])
def test_menu_returns_at_once_and_window_is_shown_elsewhere(text, tab):
    w = SlowWindow()
    app = make_app(w)
    item = menu_item(app, text)
    t = time.monotonic()
    item.action(None, item)                    # tohle volá pystray ve vlákně ikonky
    assert time.monotonic() - t < 0.5          # vlákno ikonky se hned vrátí ke zprávám
    deadline = time.monotonic() + 2
    while not w.calls and time.monotonic() < deadline:
        time.sleep(0.01)
    assert w.calls and w.calls[0][0] == "show"
    assert w.calls[0][1] == "akce" and w.calls[0][1] != threading.current_thread().name
    assert app.pending_tab == tab
    w.release.set()


def test_window_is_shown_once_even_when_asked_twice():
    w = SlowWindow()
    app = make_app(w)
    first = threading.Thread(target=app.show_window, args=("stats",))
    first.start()
    time.sleep(0.1)
    t = time.monotonic()
    app.show_window("settings")                # zatímco první ještě běží
    assert time.monotonic() - t < 0.5
    w.release.set()
    first.join(2)
    assert [c[0] for c in w.calls].count("show") == 1
    assert app.pending_tab == "settings"       # okno si vyzvedne poslední přání


def test_quit_from_menu_returns_at_once_and_has_a_safety_exit(monkeypatch):
    w = SlowWindow()
    app = make_app(w)
    forced = threading.Event()
    monkeypatch.setattr(pozadi, "FORCE_EXIT_AFTER", 0.2)
    monkeypatch.setattr(pozadi.App, "_force_exit", staticmethod(forced.set))
    item = menu_item(app, "Ukončit")
    t = time.monotonic()
    item.action(None, item)
    assert time.monotonic() - t < 0.5
    assert forced.wait(3)                      # okno se nezavřelo -> pojistka program ukončí
    assert app.stop_all.is_set() and app.quitting
    w.release.set()
