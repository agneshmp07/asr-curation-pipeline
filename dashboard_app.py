"""Dashboard app: rebuilds the dashboard, serves it with its audio on this computer only, opens the browser.

  python dashboard_app.py [out]        (or double-click "Open Dashboard.bat")

Spot-check marks are saved to out/spot_marks.json and transcript / language fixes to out/corrections.json,
so they survive a browser change or cleared cache. pipeline.py applies corrections.json as ground truth.
Standard library only. Stop with Ctrl+C or by closing the window.
"""
import http.server, json, os, re, socket, subprocess, sys, threading, webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = (HERE / (sys.argv[1] if len(sys.argv) > 1 else "out")).resolve()
LOCK = threading.Lock()


def valid_marks(d):
    return all(isinstance(k, str) and v in ("yes", "no") for k, v in d.items())


def valid_fixes(d):
    ok = lambda f: (isinstance(f, dict) and set(f) <= {"transcript", "language", "reject", "at"}
                    and (isinstance(f.get("at", []), list) and all(isinstance(x, (int, float)) for x in f.get("at", [])))
                    and isinstance(f.get("transcript", ""), str) and len(f.get("transcript", "")) <= 2000
                    and re.fullmatch(r"[a-z]{2,3}(-en)?", f.get("language", "xx")) is not None
                    and isinstance(f.get("reject", False), bool))
    return all(isinstance(k, str) and ok(v) for k, v in d.items())


STORES = {"/api/marks": (OUT / "spot_marks.json", valid_marks, "{clip_id: 'yes' | 'no'}"),
          "/api/corrections": (OUT / "corrections.json", valid_fixes,
                               "{clip_id: {transcript?: text, language?: 'kn', reject?: true}}")}


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(OUT), **k)

    def log_message(self, *a):  # keep the console quiet
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in STORES:
            f = STORES[self.path][0]
            return self.send_json(json.loads(f.read_text(encoding="utf-8")) if f.exists() else {})
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", ""))
        path = Path(self.translate_path(self.path))
        if not m or not path.is_file():
            return super().do_GET()
        size = path.stat().st_size  # byte ranges let the audio player seek
        start = int(m[1]) if m[1] else max(0, size - int(m[2] or 0))
        end = min(int(m[2]), size - 1) if m[1] and m[2] else size - 1
        if start >= size or start > end:
            self.send_response(416); self.send_header("Content-Range", f"bytes */{size}"); self.end_headers(); return
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(str(path)))
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            self.wfile.write(f.read(end - start + 1))

    def do_POST(self):
        if self.path not in STORES:
            return self.send_json({"error": "not found"}, 404)
        path, valid, shape = STORES[self.path]
        try:
            n = int(self.headers.get("Content-Length", 0))
            if n > 5_000_000:
                raise ValueError("too large")
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict) or not valid(data):
                raise ValueError(f"expected {shape}")
        except ValueError as e:
            return self.send_json({"error": str(e)}, 400)
        with LOCK:  # write then rename, so a crash never leaves half a file
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
            os.replace(tmp, path)
        self.send_json({"saved": len(data)})


def free_port(start=8765):
    for p in range(start, start + 50):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)):
                return p
    raise SystemExit("no free port")


def main():
    if not (OUT / "manifest.jsonl").exists():
        raise SystemExit(f"No pipeline results in {OUT}. Run pipeline.py first.")
    subprocess.run([sys.executable, str(HERE / "make_dashboard.py"), str(OUT)], check=True)
    port = free_port()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)  # this computer only
    url = f"http://127.0.0.1:{port}/dashboard.html"
    print(f"Dashboard running at {url}\nKeep this window open while you use it. Close it (or Ctrl+C) to stop.")
    threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
