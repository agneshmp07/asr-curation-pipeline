"""Dashboard app: rebuilds the dashboard, serves it with its audio on this computer only, opens the browser.

  python dashboard_app.py [out]        (or double-click "Open Dashboard.bat")

Spot-check marks are saved to out/spot_marks.json and transcript / language fixes to out/corrections.json,
so they survive a browser change or cleared cache. pipeline.py applies corrections.json as ground truth.
"Check new audio": an uploaded file is saved to %TEMP%/asr_uploads/<job>/in (or ASR_UPLOADS) and run through pipeline.py --mode fast
(one job at a time, it needs ~2.5 GB RAM); the result is read back from that job's manifest.jsonl.
Run this with the Python that has the pipeline's packages (or set ASR_PYTHON to it).
Standard library only. Stop with Ctrl+C or by closing the window.
"""
import http.server, json, os, re, secrets, socket, subprocess, sys, tempfile, threading, time, urllib.parse, webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = (HERE / (sys.argv[1] if len(sys.argv) > 1 else "out")).resolve()
LOCK = threading.Lock()
UP = Path(os.environ.get("ASR_UPLOADS") or Path(tempfile.gettempdir()) / "asr_uploads")  # short path: Windows 260-char limit
AUDIO_EXT = (".wav", ".flac", ".ogg", ".mp3")
MAX_UPLOAD = 200_000_000
JOBS, RUN = {}, threading.Lock()  # RUN: one pipeline job at a time
PIPE_PY = os.environ.get("ASR_PYTHON", sys.executable)
KEEP = ("id", "audio_path", "start_s", "end_s", "duration_s", "speaker_id", "language", "transcript",
        "status", "reasons", "asr_confidence", "code_mixed")


def run_job(jid):
    job, d = JOBS[jid], UP / jid
    try:
        p = subprocess.Popen([PIPE_PY, "-X", "utf8", str(HERE / "pipeline.py"), "--input", str(d / "in"), "--out", str(d / "out"),
                              "--mode", "fast", "--max-minutes", "10"], cwd=str(HERE), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        for line in p.stdout:
            job["log"] = (job["log"] + [line.rstrip()])[-15:]
        job["state"] = "done" if p.wait() == 0 and (d / "out" / "manifest.jsonl").exists() else "error"
    except OSError as e:
        job["log"].append(str(e)); job["state"] = "error"
    finally:
        job["secs"] = round(time.time() - job["started"])
        (d / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        RUN.release()


def job_view(jid):
    d = UP / jid
    job = JOBS.get(jid) or (json.loads((d / "job.json").read_text(encoding="utf-8")) if (d / "job.json").exists() else None)
    if not job:
        return None
    job = dict(job, id=jid, elapsed=job.get("secs") or round(time.time() - job["started"]))
    if job["state"] == "done":
        rows = [json.loads(l) for l in open(d / "out" / "manifest.jsonl", encoding="utf-8")]
        job["clips"] = [{k: r.get(k) for k in KEEP} | {"audio_path": f"uploads/{jid}/out/{r['audio_path']}"} for r in rows]
    return job


def past_jobs():
    return [v for j in sorted(UP.glob("*/job.json"), reverse=True)[:10]
            if (v := job_view(j.parent.name))] + [job_view(k) for k, v in JOBS.items() if v["state"] == "running"]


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

    def translate_path(self, path):  # /uploads/... is served from UP, with the same ".." protection
        if not path.startswith("/uploads/"):
            return super().translate_path(path)
        d, self.directory = self.directory, str(UP)
        try:
            return super().translate_path(path[len("/uploads"):])
        finally:
            self.directory = d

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
        if self.path == "/api/uploads":
            return self.send_json(past_jobs())
        if m := re.fullmatch(r"/api/upload/([\w-]{1,40})", self.path):
            v = job_view(m[1])
            return self.send_json(v or {"error": "no such job"}, 200 if v else 404)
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

    def upload(self):
        name = re.sub(r"[^\w.-]", "_", urllib.parse.unquote(urllib.parse.urlparse(self.path).query.partition("name=")[2]))[-80:]
        n = int(self.headers.get("Content-Length", 0))
        if not name.lower().endswith(AUDIO_EXT):
            return self.send_json({"error": "Use a .wav, .mp3, .flac or .ogg file."}, 400)
        if not 0 < n <= MAX_UPLOAD:
            return self.send_json({"error": "The file must be under 200 MB."}, 400)
        if not RUN.acquire(blocking=False):
            return self.send_json({"error": "Another file is being checked. Wait for it to finish."}, 409)
        try:
            jid = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
            (UP / jid / "in").mkdir(parents=True)
            with open(UP / jid / "in" / name, "wb") as f:
                while n:
                    chunk = self.rfile.read(min(n, 1 << 20))
                    if not chunk:
                        raise ValueError("upload cut off")
                    f.write(chunk); n -= len(chunk)
        except (OSError, ValueError) as e:
            RUN.release()
            return self.send_json({"error": str(e)}, 400)
        JOBS[jid] = {"state": "running", "file": name, "started": time.time(), "log": []}
        threading.Thread(target=run_job, args=(jid,), daemon=True).start()
        self.send_json({"id": jid})

    def do_POST(self):
        if self.path.startswith("/api/upload?"):
            return self.upload()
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
