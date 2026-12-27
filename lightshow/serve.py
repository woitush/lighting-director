"""Local server for the simulator: static files, exported show data and the track audio."""

from __future__ import annotations

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re

SIM = Path(__file__).resolve().parent.parent / "sim"


class Handler(SimpleHTTPRequestHandler):
    data_dir: Path
    audio_path: Path

    def log_message(self, *_args) -> None:
        pass

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/audio":
            return self._send_file(self.audio_path, "audio/mpeg")
        if path.startswith("/data/"):
            target = (self.data_dir / path[len("/data/"):]).resolve()
            if self.data_dir.resolve() not in target.parents or not target.is_file():
                return self.send_error(404)
            kind = "application/json" if target.suffix == ".json" else "application/octet-stream"
            return self._send_file(target, kind)
        return super().do_GET()

    def _send_file(self, path: Path, kind: str) -> None:
        if not path.is_file():
            return self.send_error(404, "file not found")
        size = path.stat().st_size
        start, end = 0, size - 1
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if match and (match.group(1) or match.group(2)):
            if match.group(1):
                start = int(match.group(1))
                end = int(match.group(2)) if match.group(2) else size - 1
            else:
                start = max(0, size - int(match.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                return self.end_headers()
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        with open(path, "rb") as handle:
            handle.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                chunk = handle.read(min(65536, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return
                remaining -= len(chunk)


def make_server(show: str, port: int = 8765, sim_dir: Path = SIM, data_dir: Path | None = None):
    data_dir = Path(data_dir) if data_dir else Path(sim_dir) / "data"
    show_dir = data_dir / show
    meta = json.loads((show_dir / "meta.json").read_text(encoding="utf-8"))
    handler = type("ShowHandler", (Handler,), {"data_dir": show_dir, "audio_path": Path(meta["audio_path"])})
    return ThreadingHTTPServer(("127.0.0.1", port), partial(handler, directory=str(sim_dir)))


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Symulator pokazu w przeglądarce")
    parser.add_argument("--show", required=True, help="nazwa folderu w sim/data, zrobionego przez lightshow.export")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    server = make_server(args.show, args.port)
    print(f"Symulator: http://127.0.0.1:{server.server_address[1]}/", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
