import base64
import json
import threading
import urllib.request

from lightshow.analysis import track_slug
from lightshow.audience import info, stored_wave
from lightshow.grid import Grid
from lightshow.live import Live, make_live_server
from lightshow.show import Show
from lightshow.waveform import DISPLAY_VERSION


def encoded(row):
    return base64.b64encode(row).decode("ascii")


def test_audience_counts_down_at_the_playing_tempo_and_hides_filenames():
    grid = Grid(120, 0)
    show = Show({"sections": [
        {"kind": "groove", "start_bar": 1, "end_bar": 5},
        {"kind": "groove", "start_bar": 5, "end_bar": 9},
        {"kind": "drop", "start_bar": 9, "end_bar": 17},
    ]}, grid, [])
    section, audience = info(show, grid, 4, 150, 32, r"C:\Music\First.wav", True, "Second.wav")
    assert section["kind"] == "groove"
    assert audience == {"title": "First", "other": "Second", "bpm": 150, "playing": True, "remaining_s": 22.4,
                        "next": {"kind": "drop", "seconds": 9.6}}
    _, unknown = info(None, grid, 4, None, None, None, False)
    assert not unknown["playing"] and unknown["title"] is unknown["remaining_s"] is unknown["next"] is None


def test_status_stream_has_track_clock_without_sending_a_frame(rig, cal):
    song = Show({"path": r"C:\Music\First.wav", "length_s": 32, "sections": [
        {"kind": "intro", "start_bar": 1, "end_bar": 5}, {"kind": "groove", "start_bar": 5, "end_bar": 17},
    ]}, Grid(120, 0), [])
    live = Live(song, rig, cal)
    live.transport.set(3.0, True, 10.0)
    status = json.loads(live.event(10.0, None))
    assert "dmx" not in status and status["visual"]["section"] == "intro"
    assert status["visual"]["audience"]["title"] == "First"
    assert status["visual"]["audience"]["next"] == {"kind": "groove", "seconds": 5.0}


def test_wave_endpoint_returns_only_the_cached_envelope(rig, cal, tmp_path):
    song = Show({"path": r"C:\Music\Missing.wav", "length_s": 12}, Grid(120, 0), [])
    live = Live(song, rig, cal)
    live.analysis_dir = tmp_path
    status = json.loads(live.event(10.0, None))
    token = status["visual"]["audience"]["wave_id"]
    assert "Missing" not in token
    cache = tmp_path / f"{track_slug(song.track['path'])}.wave.json"
    peaks = bytes(range(200)) * 9
    display = {"version": DISPLAY_VERSION, "low": encoded(bytes([190]) * len(peaks)),
               "mid": encoded(bytes([80]) * len(peaks)), "high": encoded(bytes([30]) * len(peaks))}
    original = json.dumps({"wave": {"rate": 150, "peak": encoded(peaks), "display": display}})
    cache.write_text(original, encoding="utf-8")
    server = make_live_server(live, port=0)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/live/audience/wave?id={token}", timeout=5) as reply:
            data = json.loads(reply.read())
        assert data["length_s"] == 12 and len(base64.b64decode(data["peak"])) == 1260
        assert max(base64.b64decode(data["peak"])) == max(peaks)
        assert data["band_scale"] == "common"
        assert {k: base64.b64decode(row) for k, row in data["bands"].items()} == {
            "low": bytes([190]) * 1260, "mid": bytes([80]) * 1260, "high": bytes([30]) * 1260,
        }
        assert cache.read_text(encoding="utf-8") == original
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_wave_can_use_existing_energy_when_detailed_cache_is_missing(tmp_path):
    path = "synthetic.wav"
    cache = tmp_path / f"{track_slug(path)}.energy.json"
    cache.write_text(json.dumps({"energy": {"step": 0.25, "rms": [0.0, 0.4, 0.8, 1.0]}}))
    wave = stored_wave(tmp_path, path, Grid(120, 0), 2)
    assert base64.b64decode(wave["peak"]) == bytes((0, 102, 204, 255))
    assert set(wave) == {"peak", "length_s"}


def test_stored_wave_preserves_maxima_and_averages_band_power_in_matching_time_buckets(tmp_path):
    path = "synthetic.wav"
    cache = tmp_path / f"{track_slug(path)}.wave.json"
    wave = {"rate": 210, "peak": encoded(bytes((38, 200, 150, 8)))}
    wave["display"] = {"version": DISPLAY_VERSION, "low": encoded(bytes((30, 40, 0, 0))),
                       "mid": encoded(bytes((0, 0, 40, 80))), "high": encoded(bytes(4))}
    cache.write_text(json.dumps({"wave": wave}), encoding="utf-8")
    picture = stored_wave(tmp_path, path, Grid(120, 0), 0)
    assert picture["length_s"] == 4 / 210
    assert base64.b64decode(picture["peak"]) == bytes((200, 150))
    assert {k: base64.b64decode(row) for k, row in picture["bands"].items()} == {
        "low": bytes((35, 0)), "mid": bytes((0, 63)), "high": bytes(2),
    }


def test_stored_wave_accepts_legacy_bands_and_ignores_damaged_optional_rows(tmp_path):
    path = "synthetic.wav"
    cache = tmp_path / f"{track_slug(path)}.wave.json"
    wave = {"rate": 210, "peak": encoded(bytes((0, 200))), "low": encoded(bytes((0, 100))),
            "mid": encoded(bytes((0, 50))), "high": encoded(bytes((0, 10))),
            "display": {"version": DISPLAY_VERSION, "low": "not Base64"}}
    cache.write_text(json.dumps({"wave": wave}), encoding="utf-8")
    picture = stored_wave(tmp_path, path, Grid(120, 0), 0)
    assert picture["band_scale"] == "relative"
    assert base64.b64decode(picture["bands"]["low"]) == bytes((84,))

    wave["high"] = encoded(bytes(1))
    cache.write_text(json.dumps({"wave": wave}), encoding="utf-8")
    picture = stored_wave(tmp_path, path, Grid(120, 0), 0)
    assert set(picture) == {"peak", "length_s"}
    assert base64.b64decode(picture["peak"]) == bytes((200,))


def test_stored_wave_limits_long_tracks_and_keeps_sparse_caches_at_source_size(tmp_path):
    path = "synthetic.wav"
    cache = tmp_path / f"{track_slug(path)}.wave.json"
    for rate, source, expected in ((105, bytes(45000), 40000), (25, bytes(450), 450)):
        cache.write_text(json.dumps({"wave": {"rate": rate, "peak": encoded(source)}}), encoding="utf-8")
        picture = stored_wave(tmp_path, path, Grid(120, 0), 0)
        assert len(base64.b64decode(picture["peak"])) == expected


def test_stored_wave_falls_back_to_energy_when_peak_is_malformed(tmp_path):
    path = "synthetic.wav"
    slug = track_slug(path)
    detailed = tmp_path / f"{slug}.wave.json"
    detailed.write_text(json.dumps({"wave": {"peak": "%", "rate": 150}}), encoding="utf-8")
    assert stored_wave(tmp_path, path, Grid(120, 0), 2) is None
    energy = tmp_path / f"{slug}.energy.json"
    energy.write_text(json.dumps({"energy": {"step": 0.25, "rms": [0.0, 1.0]}}), encoding="utf-8")
    picture = stored_wave(tmp_path, path, Grid(120, 0), 1)
    assert base64.b64decode(picture["peak"]) == bytes((0, 255))
