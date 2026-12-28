"""The stage lamps' line: sends the newest frame, and comes back by itself after the USB interface was lost.

The interface serves one program at a time and may be pulled out in the middle of a show. That is no reason to stop
the show: this thread keeps trying to open it, and says in `why` what is wrong. A frame older than SILENCE_S is never
repeated: if the lights' loop hangs or ends, the lamps go dark instead of freezing.
"""

from __future__ import annotations

import threading
import time

RETRY_S, SILENCE_S, REPEAT_S = 2.0, 1.0, 0.03
LATE_S = 0.2               # smoke and lasers wait for no late frame


def reason(error: Exception) -> str:
    """What to do about it, in the owner's words; what Windows said goes to the program's window."""
    text = str(error)
    if "SoundSwitch is running" in text:
        return "SoundSwitch jest włączony, zamknij go"
    if "error 121" in text:                           # time-out: it is there and takes nothing any more
        return "interfejs nie przyjmuje danych: wyjmij go z USB na 10 sekund i włóż z powrotem"
    if "WinUsb_Initialize" in text:
        return "Windows używa dla interfejsu innego sterownika niż WinUSB"
    if ("opening the interface" in text or "CreateFile" in text) and "error 5 " in text:
        return "interfejs trzyma inny program, zamknij go"
    if isinstance(error, OSError):
        return "sieć nie przyjmuje danych: sprawdź połączenie i adres w „artnet”"
    return "sprawdź kabel USB od lamp"


class StageLine:
    def __init__(self, connect, say=print, clock=time.monotonic, retry_s: float = RETRY_S, risky=()):
        """`risky`: the addresses of smoke and lasers (safety.risky), which wait for no late frame."""
        self._risky = tuple(risky)
        self._connect, self._say, self._clock, self._retry_s = connect, say, clock, retry_s
        self.working, self.why = False, ""
        self.joining = True              # the first try is not over yet
        self._frame, self._at = bytes(512), -1e9
        self._fresh, self._quit = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="lampy sceny")

    def start(self) -> "StageLine":
        self._thread.start()
        return self

    def send(self, frame: bytes, at: float | None = None) -> None:
        """Called by the lights' loop with every frame; never waits, never fails. `at`: the moment the frame is of
        (a loop that hung while working it out hands over an old one)."""
        self._frame, self._at = frame, self._clock() if at is None else at
        self._fresh.set()

    def _now(self) -> bytes:
        age = self._clock() - self._at
        if age >= SILENCE_S:
            return bytes(512)
        if age < LATE_S:
            return self._frame
        out = bytearray(self._frame)
        for addresses in self._risky:
            out[addresses.start - 1:addresses.stop - 1] = bytes(len(addresses))
        return bytes(out)

    def _run(self) -> None:
        told = None
        while not self._quit.is_set():
            try:
                with self._connect() as lamps:
                    self.working, self.joining, self.why, told = True, False, "", None
                    self._say("Lampy sceny: połączone.")
                    while not self._quit.is_set():
                        self._fresh.wait(REPEAT_S)
                        self._fresh.clear()
                        if self._quit.is_set():       # closing: nothing lit goes out any more
                            break
                        lamps.send(self._now())
            except Exception as error:                # noqa: BLE001 — whatever it is, the show goes on and we try again
                self.working = False
                self.why = reason(error)
                if told != self.why:
                    told = self.why
                    self._say(f"Lampy sceny: {self.why}. Próbuję dalej. [{error}]")
                self.joining = False
                self._quit.wait(self._retry_s)
        self.working = False

    def close(self, wait: float = 2.0) -> None:
        """Dark (the interface sends zeros as it closes) and free for another program."""
        self._quit.set()
        self._fresh.set()
        if self._thread.ident:
            self._thread.join(wait)
