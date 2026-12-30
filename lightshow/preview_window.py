"""The detached display on Windows. The stage and transport never use this module."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import secrets
import subprocess
import threading
import time
from urllib.parse import urlencode

MODES = {"3d", "plan", "tv"}


class VisualControls:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"hold": False, "black": False, "step": 0, "revision": 0}

    def status(self):
        with self.lock:
            return dict(self.state)

    def action(self, action):
        with self.lock:
            if action == "auto":
                self.state.update(hold=False, black=False, step=0)
            elif action == "next":
                self.state["step"] += 1
            elif action in ("hold", "black"):
                self.state[action] = not self.state[action]
            else:
                raise ValueError("nieznane polecenie ekranu")
            self.state["revision"] += 1
            return dict(self.state)


def fit_bounds(bounds, displays, monitor=None):
    """Keep window size and relative position if that display is still connected."""
    primary = next((d for d in displays if d["primary"]), displays[0])
    display = next((d for d in displays if d["name"] == monitor), primary)
    left, top, right, bottom = display["work"]
    width = max(1, min(right - left, max(320, bounds[2])))
    height = max(1, min(bottom - top, max(240, bounds[3])))
    x, y = bounds[:2] if display["name"] == monitor else (30, 30)
    return left + min(max(0, x), right - left - width), top + min(max(0, y), bottom - top - height), width, height


class _Monitor(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("full", wintypes.RECT), ("work", wintypes.RECT),
                ("flags", wintypes.DWORD), ("device", wintypes.WCHAR * 32)]


class _Placement(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("show", wintypes.UINT),
                ("min", wintypes.POINT), ("max", wintypes.POINT), ("normal", wintypes.RECT)]


class _Windows:
    def __init__(self):
        self.u = ctypes.WinDLL("user32", use_last_error=True)
        hwnd = wintypes.HWND
        hmon = wintypes.HANDLE
        self._windows = ctypes.WINFUNCTYPE(wintypes.BOOL, hwnd, wintypes.LPARAM)
        self._monitors = ctypes.WINFUNCTYPE(wintypes.BOOL, hmon, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
        entry = {
            "EnumWindows": (self._windows, wintypes.LPARAM),
            "EnumDisplayMonitors": (wintypes.HDC, ctypes.c_void_p, self._monitors, wintypes.LPARAM),
            "GetMonitorInfoW": (hmon, ctypes.POINTER(_Monitor)),
            "GetWindowRect": (hwnd, ctypes.POINTER(wintypes.RECT)),
            "GetWindowPlacement": (hwnd, ctypes.POINTER(_Placement)),
            "SetWindowPlacement": (hwnd, ctypes.POINTER(_Placement)),
            "GetWindowTextW": (hwnd, wintypes.LPWSTR, ctypes.c_int),
            "GetClassNameW": (hwnd, wintypes.LPWSTR, ctypes.c_int),
            "IsWindow": (hwnd,), "IsWindowVisible": (hwnd,), "IsIconic": (hwnd,), "IsZoomed": (hwnd,),
            "SetPropW": (hwnd, wintypes.LPCWSTR, wintypes.HANDLE),
            "GetPropW": (hwnd, wintypes.LPCWSTR),
            "SetWindowPos": (hwnd, hwnd, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT),
            "PostMessageW": (hwnd, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM),
        }
        for name, args in entry.items():
            getattr(self.u, name).argtypes = args
        self.u.GetPropW.restype = wintypes.HANDLE

    @staticmethod
    def rect(r):
        return r.left, r.top, r.right, r.bottom

    def find(self, token):
        text, kind, found = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(96), []

        @self._windows
        def remember(window, _):
            if self.u.IsWindowVisible(window):
                self.u.GetClassNameW(window, kind, len(kind))
                self.u.GetWindowTextW(window, text, len(text))
                title = f"Lighting Director [{token}]"
                if kind.value == "Chrome_WidgetWin_1" and (text.value == title or text.value.startswith(title + " - ")):
                    if self.u.SetPropW(window, token, 1):
                        found.append(window)
                        return False
            return True

        self.u.EnumWindows(remember, 0)
        return found[0] if found else None

    def displays(self):
        items = []

        @self._monitors
        def record(handle, _dc, _rect, _context):
            monitor = _Monitor(cbSize=ctypes.sizeof(_Monitor))
            if self.u.GetMonitorInfoW(handle, ctypes.byref(monitor)):
                items.append({"name": monitor.device, "work": self.rect(monitor.work),
                              "full": self.rect(monitor.full), "primary": bool(monitor.flags & 1)})
            return True

        self.u.EnumDisplayMonitors(None, None, record, 0)
        return items

    def bounds(self, hwnd):
        rect = wintypes.RECT()
        return self.rect(rect) if self.u.GetWindowRect(hwnd, ctypes.byref(rect)) else None

    def alive(self, hwnd, token):
        return bool(hwnd and self.u.IsWindow(hwnd) and self.u.GetPropW(hwnd, token))

    def hidden(self, hwnd):
        return not self.u.IsWindowVisible(hwnd) or bool(self.u.IsIconic(hwnd))

    def normal(self, hwnd):
        return not self.hidden(hwnd) and not self.u.IsZoomed(hwnd)

    def set_bounds(self, hwnd, bounds):
        return bool(self.u.SetWindowPos(hwnd, None, *bounds, 0x0014))  # SWP_NOZORDER | SWP_NOACTIVATE

    def recover(self, hwnd, bounds, display):
        if self.normal(hwnd):
            return self.set_bounds(hwnd, bounds)
        existing = _Placement(length=ctypes.sizeof(_Placement))
        if self.u.GetWindowPlacement(hwnd, ctypes.byref(existing)):
            # Normal-position coordinates for a standard window use workspace coordinates.
            x, y, w, h = bounds
            x -= display["work"][0] - display["full"][0]
            y -= display["work"][1] - display["full"][1]
            existing.normal = wintypes.RECT(x, y, x + w, y + h)
            if self.u.IsZoomed(hwnd):
                existing.show = 4           # SW_SHOWNOACTIVATE; rescue an off-screen maximized window
            return bool(self.u.SetWindowPlacement(hwnd, ctypes.byref(existing)))
        return False

    def top(self, hwnd, enabled):
        return bool(self.u.SetWindowPos(hwnd, -1 if enabled else -2, 0, 0, 0, 0, 0x0013))

    def close(self, hwnd):
        self.u.PostMessageW(hwnd, 0x0010, 0, 0)


class PreviewWindow:
    """A shell around a read-only page. Use only a window created and tagged by this instance."""

    def __init__(self, path=None):
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        self.path = Path(path or local / "Lighting Director" / "Podgląd" / "okno.json")
        self.lock = threading.Lock()
        self.windows = None
        self.token, self.hwnd, self.mode = None, None, None
        self.opening, self.opened, self.pinned = False, False, False
        self.saved = {}

    @staticmethod
    def _edge():
        for prefix in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            base = os.environ.get(prefix)
            if base:
                edge = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
                if edge.is_file():
                    return edge
        raise ValueError("Nie znaleziono Microsoft Edge. Otwórz podgląd w przeglądarce.")

    def open(self, port, mode, dj=True, token=None):
        if mode == "off":
            with self.lock:
                if token is None or token == self.token:
                    self._close()
                return self._status(token)
        if mode not in MODES or type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("nieznany tryb podglądu")
        if os.name != "nt":
            raise ValueError("Osobne okno systemowe jest dostępne w Windows.")
        edge = self._edge()
        with self.lock:
            self._close()
            if self.windows is None:
                self.windows = _Windows()
                try:
                    saved = json.loads(self.path.read_text(encoding="utf-8"))
                    self.saved = saved if isinstance(saved, dict) else {}
                except (OSError, ValueError):
                    pass
            token = secrets.token_hex(8)
            self.token, self.mode, self.opening = token, mode, True
            self.pinned = self._settings().get("pinned") is True
            query = urlencode({"mode": mode, "native": token, "quality": "dj" if dj else "full"})
            uri = f"http://127.0.0.1:{port}/podglad.html?{query}"
            profile = self.path.parent / "Edge"
            try:
                subprocess.Popen([str(edge), f"--user-data-dir={profile}", "--no-first-run",
                                  "--no-default-browser-check", f"--app={uri}"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                self.opening = False
                raise
            threading.Thread(target=self._watch, args=(token,), name="okno-podgladu", daemon=True).start()
            return self._status(token)

    def _settings(self):
        saved = self.saved.get("tv" if self.mode == "tv" else "pokój")
        return saved if isinstance(saved, dict) else {}

    def _apply_bounds(self, hwnd):
        saved, displays = self._settings(), self.windows.displays()
        bounds = saved.get("bounds", (30, 30, 900, 560))
        if not (isinstance(bounds, (list, tuple)) and len(bounds) == 4 and all(type(n) is int for n in bounds)):
            bounds = (30, 30, 900, 560)
        if displays:
            self.windows.set_bounds(hwnd, fit_bounds(bounds, displays, saved.get("display")))

    def _watch(self, token):
        seen, until = None, time.monotonic() + 18
        ours = self.windows
        while time.monotonic() < until:
            with self.lock:
                current = self.token == token
                if hwnd := ours.find(token):
                    # A superseded launch may finish opening after the Pult already changed mode.
                    if not current:
                        ours.close(hwnd)
                        return
                    self.hwnd, self.opening, self.opened = hwnd, False, True
                    self._apply_bounds(hwnd)
                    if self.pinned:
                        self.pinned = ours.top(hwnd, True)
                    seen = hwnd
                    break
            time.sleep(.2)
        if not seen:
            with self.lock:
                if self.token == token:
                    self.opening = False
            return
        while True:
            with self.lock:
                if self.token != token or not ours.alive(seen, token):
                    return
                self._save_bounds()
            time.sleep(1)

    def _save_bounds(self):
        if not self.windows.alive(self.hwnd, self.token):
            return
        displays = self.windows.displays()
        if not displays:
            return
        saved = self._settings()
        if saved.get("display") and not any(display["name"] == saved["display"] for display in displays):
            primary = next((display for display in displays if display["primary"]), displays[0])
            bounds = saved.get("bounds", (30, 30, 900, 560))
            if not (isinstance(bounds, (list, tuple)) and len(bounds) == 4 and all(type(n) is int for n in bounds)):
                bounds = (30, 30, 900, 560)
            destination = fit_bounds(bounds, displays, saved["display"])
            if not self.windows.recover(self.hwnd, destination, primary):
                return
            x, y, w, h = destination
            l, t, _, _ = primary["work"]
            self.saved["tv" if self.mode == "tv" else "pokój"] = {
                "display": primary["name"], "bounds": [x - l, y - t, w, h], "pinned": self.pinned,
            }
            self._persist()
            return
        if not self.windows.normal(self.hwnd):
            return
        rect = self.windows.bounds(self.hwnd)
        if rect is None:
            return
        x, y, right, bottom = rect

        def area(display):
            l, t, r, b = display["full"]
            return max(0, min(r, right) - max(l, x)) * max(0, min(b, bottom) - max(t, y))

        display = max(displays, key=area)
        if not area(display):
            self._apply_bounds(self.hwnd)
            return
        if rect == display["full"]:       # full screen keeps the normal restored rectangle
            return
        left, top, _, _ = display["work"]
        value = {"display": display["name"], "bounds": [x - left, y - top, right - x, bottom - y], "pinned": self.pinned}
        if self._settings() != value:
            self.saved["tv" if self.mode == "tv" else "pokój"] = value
            self._persist()

    def _persist(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.saved, ensure_ascii=False), encoding="utf-8")
            temporary.replace(self.path)
        except OSError:
            pass

    def _status(self, token):
        current = token is not None and token == self.token
        alive = bool(current and self.windows.alive(self.hwnd, token))
        return {"id": token, "alive": alive, "opening": bool(current and self.opening),
                "opened": bool(current and self.opened), "pinned": bool(current and self.pinned),
                "hidden": not alive or self.windows.hidden(self.hwnd)}

    def status(self, token):
        with self.lock:
            return self._status(token)

    def pin(self, token, on):
        if type(on) is not bool:
            raise ValueError("wybierz, czy przypiąć okno")
        with self.lock:
            if not self._status(token)["alive"]:
                raise ValueError("okno podglądu jeszcze nie jest gotowe")
            if not self.windows.top(self.hwnd, on):
                raise OSError("Windows nie zmienił położenia podglądu")
            self.pinned = on
            self.saved["tv" if self.mode == "tv" else "pokój"] = self._settings() | {"pinned": on}
            self._persist()
            return self._status(token)

    def _close(self):
        if self._status(self.token)["alive"]:
            self._save_bounds()
            self.windows.close(self.hwnd)
        self.token = self.hwnd = self.mode = None
        self.opening = self.opened = self.pinned = False

    def close(self):
        with self.lock:
            self._close()
