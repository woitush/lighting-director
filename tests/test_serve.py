import threading
import urllib.request

from lightshow.serve import make_server


def test_audio_supports_range_requests(tmp_path):
    audio = tmp_path / "a.mp3"
    audio.write_bytes(bytes(range(256)) * 4)
    data = tmp_path / "data" / "x"
    data.mkdir(parents=True)
    (data / "meta.json").write_text('{"audio_path": "%s"}' % str(audio).replace("\\", "\\\\"), encoding="utf-8")
    server = make_server("x", port=0, sim_dir=tmp_path, data_dir=tmp_path / "data")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        request = urllib.request.Request(f"http://127.0.0.1:{port}/audio", headers={"Range": "bytes=10-19"})
        with urllib.request.urlopen(request) as response:
            assert response.status == 206
            assert response.read() == bytes(range(10, 20))
            assert response.headers["Content-Range"] == "bytes 10-19/1024"
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/data/meta.json") as response:
            assert b"audio_path" in response.read()
    finally:
        server.shutdown()
