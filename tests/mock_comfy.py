"""A tiny fake ComfyUI server for tests: renders a short test-pattern clip with ffmpeg for each prompt."""
import json, subprocess, tempfile, threading, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs


class State:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp())
        self.prompts = {}
        self.uploads = []


def make_handler(state):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            b = json.dumps(obj).encode()
            self.send_response(code); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path == "/system_stats":
                return self._json({"devices": [{"name": "mock", "vram_total": 16 * 2**30}]})
            if u.path == "/queue":
                return self._json({"queue_running": [], "queue_pending": []})
            if u.path.startswith("/history/"):
                pid = u.path.split("/")[-1]
                return self._json({pid: state.prompts[pid]} if pid in state.prompts else {})
            if u.path == "/view":
                f = state.dir / parse_qs(u.query)["filename"][0]
                b = f.read_bytes()
                self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers()
                self.wfile.write(b); return
            self._json({}, 404)

        def do_POST(self):
            n = int(self.headers["Content-Length"]); body = self.rfile.read(n)
            if self.path == "/upload/image":
                state.uploads.append(len(body))
                return self._json({"name": "up.png", "subfolder": "hht", "type": "input"})
            if self.path == "/prompt":
                g = json.loads(body)["prompt"]
                pid = uuid.uuid4().hex
                name = f"{pid}.mp4"
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                                "testsrc=size=160x96:rate=16", "-t", "1", "-pix_fmt", "yuv420p",
                                str(state.dir / name)], check=True)
                state.prompts[pid] = {"prompt": g, "status": {"status_str": "success", "messages": []},
                                      "outputs": {"61": {"images": [{"filename": name, "subfolder": "", "type": "output"}],
                                                         "animated": [True]}}}
                return self._json({"prompt_id": pid})
            self._json({}, 404)
    return H


def start():
    state = State()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, state
