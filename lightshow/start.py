"""The way in: opens Lighting Director in the browser, starting it when it is not running yet.

    python -m lightshow.start              simulator only
    python -m lightshow.start --lampy      the real lamps too, those switched on in the settings ("output")

Two starts on purpose: the plain one never lights a lamp, and the other one lights nothing that the settings file does not
switch on. Neither passes --lan. Another port, when 8765 is taken: --port 8766.
The console window it runs in is the switch: closing it turns the program off.
"""
from __future__ import annotations

import ctypes
import json
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

PORT = 8765
NAME = "Lighting Director"
START_S = 60        # reading VirtualDJ's databases takes a few seconds, more on a sleeping disk


def answering(port: int) -> bool | None:
    """True: Lighting Director answers there; False: something else does; None: nothing does."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/edytor.html", timeout=2) as reply:
            return NAME in reply.read(4096).decode("utf-8", "replace")
    except urllib.error.HTTPError:
        return False
    except OSError:
        return None


def lamps_on(port: int) -> bool:
    """Whether the running program was started for the real lamps."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/live/lines", timeout=2) as reply:
            return json.loads(reply.read()).get("lamps") is True
    except (OSError, ValueError, AttributeError):
        return False


def open_page(url: str) -> None:
    webbrowser.open(url)


def say(text: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, NAME, 0x30 | 0x10000)     # warning icon, brought to the front


def first_instance(port: int) -> bool:
    """False when another click is already starting the program (the mutex lives as long as its process)."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    first_instance.handle = kernel.CreateMutexW(None, False, f"LightingDirector-{port}")
    return ctypes.get_last_error() != 183                                  # ERROR_ALREADY_EXISTS


def open_when_ready(port: int, stop: threading.Event | None = None, page: str = "edytor.html") -> bool:
    until = time.monotonic() + START_S
    while time.monotonic() < until and not (stop and stop.is_set()):
        if answering(port):
            open_page(f"http://127.0.0.1:{port}/{page}")
            return True
        time.sleep(0.3)
    return False


def wanted() -> list[str]:
    """The real lamps switched on in the settings, as the program's own flags."""
    from .settings import OUTPUT
    return [*(["--lamps"] if OUTPUT["stage"] or OUTPUT["artnet"] else []), *(["--home"] if OUTPUT["hue"] or OUTPUT["govee"] else []), *(["--ha"] if OUTPUT["home_assistant"] else [])]


def run(port: int = PORT, serve=None, lamps: bool = False) -> None:
    try:
        from . import settings
        settings.begin()
        flags = wanted() if lamps else []
    except SystemExit as error:                            # the settings file cannot be read: say which line
        return say(f"{error}")
    if lamps and not flags:
        return say(f"W ustawieniach wszystkie prawdziwe lampy są wyłączone, więc nic nie włączam.\n\n"
                   f"Włączysz je w części „output” pliku:\n{settings.FILE}")
    page = "wystep.html" if lamps else "edytor.html"
    there = answering(port)
    if there and lamps and not lamps_on(port):
        return say("Lighting Director działa teraz jako sam symulator.\n\n"
                   "Zamknij jego okno na pasku zadań i uruchom program z lampami jeszcze raz.")
    if there:
        return open_page(f"http://127.0.0.1:{port}/{page}")
    if there is False:
        return say(f"Port {port} zajął inny program, więc Lighting Director nie może wystartować.")
    if not first_instance(port):
        if not open_when_ready(port, page=page):
            say("Program już się włącza, ale nie odpowiada. Zamknij jego okno na pasku zadań i uruchom go jeszcze raz.")
        return
    if serve is None:
        from .live import main as serve
    failed = threading.Event()
    threading.Thread(target=open_when_ready, args=(port, failed, page), daemon=True).start()
    try:
        serve(["--port", str(port), *flags])
    except (SystemExit, Exception) as error:
        failed.set()
        say(f"Lighting Director nie wystartował:\n\n{error}")


def prepare_console(lamps: bool = False) -> None:
    kernel = ctypes.windll.kernel32
    kernel.SetConsoleTitleW(f"{NAME}{' LAMPY' if lamps else ''} (zamknij to okno, żeby wyłączyć)")
    # Quick Edit off: one click in the window would otherwise freeze every print, and the lights with it.
    kernel.GetStdHandle.restype = ctypes.c_void_p
    window, mode = ctypes.c_void_p(kernel.GetStdHandle(-10)), ctypes.c_uint32()
    if kernel.GetConsoleMode(window, ctypes.byref(mode)):
        kernel.SetConsoleMode(window, (mode.value & ~0x40) | 0x80)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Lighting Director: pokazy świateł do muzyki")
    parser.add_argument("--lampy", action="store_true", help="także prawdziwe lampy, te włączone w ustawieniach")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    prepare_console(args.lampy)
    run(args.port, lamps=args.lampy)
