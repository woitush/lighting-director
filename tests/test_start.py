"""The desktop shortcut: one click opens the program, starting it only when it is not running yet."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from lightshow import start


def server(body: bytes):
    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


@pytest.fixture
def seen(monkeypatch):
    calls = {"opened": [], "said": [], "ran": []}
    monkeypatch.setattr(start, "open_page", lambda url: calls["opened"].append(url))
    monkeypatch.setattr(start, "say", lambda text: calls["said"].append(text))
    monkeypatch.setattr(start, "first_instance", lambda port: True)
    return calls


def test_a_running_program_is_only_opened(seen):
    s = server("<title>Lighting Director · Edycja</title>".encode())
    port = s.server_address[1]
    start.run(port, serve=lambda argv: seen["ran"].append(argv))
    s.shutdown(); s.server_close()
    assert seen["opened"] == [f"http://127.0.0.1:{port}/edytor.html"]
    assert seen["ran"] == [] and seen["said"] == []


def test_another_program_on_the_port_is_named_and_nothing_starts(seen):
    s = server(b"<title>Something else</title>")
    start.run(s.server_address[1], serve=lambda argv: seen["ran"].append(argv))
    s.shutdown(); s.server_close()
    assert seen["ran"] == [] and seen["opened"] == []
    assert "inny program" in seen["said"][0]


def test_starts_without_lamps_and_opens_when_ready(seen, monkeypatch):
    probe = server(b""); port = probe.server_address[1]
    probe.shutdown(); probe.server_close()                    # a port that is free now
    opened = threading.Event()
    monkeypatch.setattr(start, "open_page", lambda url: (seen["opened"].append(url), opened.set()))

    def serve(argv):
        seen["ran"].append(argv)
        assert seen["opened"] == []                           # not before it answers
        class Page(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(b"Lighting Director")
            def log_message(self, *_): pass
        s = ThreadingHTTPServer(("127.0.0.1", port), Page)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        assert opened.wait(10)
        s.shutdown(); s.server_close()

    start.run(port, serve=serve)
    assert seen["ran"] == [["--port", str(port)]]
    assert "--lamps" not in seen["ran"][0] and "--lan" not in seen["ran"][0]
    assert len(seen["opened"]) == 1


def test_a_failed_start_says_why(seen):
    probe = server(b""); port = probe.server_address[1]
    probe.shutdown(); probe.server_close()

    def serve(argv):
        raise SystemExit("nie ma portu MIDI „VDJ2Lightshow” — dodaj go w loopMIDI")

    start.run(port, serve=serve)
    assert "loopMIDI" in seen["said"][0] and seen["opened"] == []


def test_a_second_click_while_starting_waits_and_does_not_start_twice(seen, monkeypatch):
    monkeypatch.setattr(start, "first_instance", lambda port: False)
    answers = iter([None, None, True])
    monkeypatch.setattr(start, "answering", lambda port: next(answers))
    start.run(1, serve=lambda argv: seen["ran"].append(argv))
    assert seen["ran"] == [] and len(seen["opened"]) == 1


# ---- the second shortcut: the real lamps
def test_the_lamps_shortcut_starts_every_real_lamp_and_opens_the_show_page(seen, monkeypatch):
    answers = iter([None])
    monkeypatch.setattr(start, "answering", lambda port: next(answers, True))
    opened = threading.Event()
    monkeypatch.setattr(start, "open_page", lambda url: (seen["opened"].append(url), opened.set()))
    start.run(8765, serve=lambda argv: (seen["ran"].append(argv), opened.wait(5)), lamps=True)
    assert seen["ran"] == [["--port", "8765", "--lamps", "--home", "--ha"]]
    assert seen["opened"] == ["http://127.0.0.1:8765/wystep.html"]


def test_the_lamps_start_lights_nothing_the_settings_do_not_switch_on(seen, monkeypatch):
    from lightshow import settings
    monkeypatch.setattr(start, "answering", lambda port: None)
    monkeypatch.setattr(settings, "OUTPUT", dict.fromkeys(settings.OUTPUTS, False))
    start.run(1, serve=lambda argv: seen["ran"].append(argv), lamps=True)
    assert seen["ran"] == [] and seen["opened"] == [] and "wyłączone" in seen["said"][0]
    monkeypatch.setattr(settings, "OUTPUT", dict.fromkeys(settings.OUTPUTS, False) | {"stage": True})
    assert start.wanted() == ["--lamps"]


def test_the_lamps_shortcut_over_a_running_simulator_says_what_to_do(seen, monkeypatch):
    monkeypatch.setattr(start, "answering", lambda port: True)
    monkeypatch.setattr(start, "lamps_on", lambda port: False)
    start.run(1, serve=lambda argv: seen["ran"].append(argv), lamps=True)
    assert "symulator" in seen["said"][0] and seen["ran"] == [] and seen["opened"] == []


@pytest.mark.parametrize("body,on", [(b'{"lamps": true, "lines": []}', True), (b'{"lamps": false}', False), (b"stary program", False)])
def test_the_running_program_tells_whether_it_drives_lamps(body, on):
    s = server(body)
    assert start.lamps_on(s.server_address[1]) is on
    s.shutdown(); s.server_close()


def test_the_lamps_shortcut_only_opens_a_program_that_already_drives_them(seen, monkeypatch):
    monkeypatch.setattr(start, "answering", lambda port: True)
    monkeypatch.setattr(start, "lamps_on", lambda port: True)
    start.run(1, serve=lambda argv: seen["ran"].append(argv), lamps=True)
    assert seen["opened"] == ["http://127.0.0.1:1/wystep.html"] and seen["ran"] == []
