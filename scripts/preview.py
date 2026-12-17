#!/usr/bin/env python3
"""Live preview: rebuild the resume on save and auto-refresh it in the browser.

Run via `make watch`. Opens http://localhost:8000, which shows the PDF and
reloads it after every successful rebuild. If the build fails, the last good
PDF stays on screen with the error shown on top of it.

Standard library only; stop with Ctrl-C.
"""
import argparse
import json
import subprocess
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WATCH_GLOBS = ["*.tex", "*.cls", "*.sty", "*.bib", "*.png", "*.jpg", "*.jpeg",
               "Makefile", "scripts/tex2md.py"]


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.version = 0  # bumps on every successful build
        self.ok = True
        self.building = False
        self.log = ""
        self.built_at = None


state = State()


def snapshot():
    files = {}
    for pattern in WATCH_GLOBS:
        for p in ROOT.glob(pattern):
            try:
                files[p] = p.stat().st_mtime_ns
            except FileNotFoundError:
                pass
    return files


def summarize(out):
    """Put the lines that say what went wrong first, then the tail of the log."""
    lines = out.splitlines()
    key = []
    for i, l in enumerate(lines):
        if (l.startswith("error: ") and "unrecoverable" not in l
                and "something bad happened" not in l and "halted on" not in l) \
                or l.startswith("Missing character") or l.startswith("Traceback") \
                or l.startswith("ValueError") or l.startswith("make: ***"):
            key.append(l)
        elif l.startswith("! "):  # TeX error and the source line it points at
            key.extend(x for x in lines[i : i + 4] if x.strip())
    tail = "\n".join(lines[-25:])
    return ("\n".join(dict.fromkeys(key)) + "\n\n── full output (tail) ──\n" + tail).strip()


def build():
    with state.lock:
        state.building = True
    start = time.time()
    # -B: also rebuild when a file make doesn't track (e.g. a .cls) changed.
    p = subprocess.run(["make", "-B", "pdf", "readme"], cwd=ROOT,
                       capture_output=True, text=True)
    out = "\n".join(l for l in (p.stdout + p.stderr).splitlines()
                    if not l.startswith("note: downloading"))
    secs = time.time() - start
    with state.lock:
        state.building = False
        state.ok = p.returncode == 0
        if state.ok:
            state.version += 1
            state.log = ""
            state.built_at = time.strftime("%H:%M:%S")
        else:
            state.log = summarize(out)
    stamp = time.strftime("%H:%M:%S")
    print(f"[{stamp}] {'built' if state.ok else 'BUILD FAILED'} in {secs:.1f}s", flush=True)
    if not state.ok:
        print(state.log, flush=True)


def watch_loop():
    seen = snapshot()
    while True:
        time.sleep(0.3)
        now = snapshot()
        if now != seen:
            time.sleep(0.15)  # let editors finish writing (atomic saves, etc.)
            seen = snapshot()
            build()


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Resume preview</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root { --bg: #e9e9ec; --bar: #ffffff; --text: #1d1d1f; --muted: #6e6e73;
          --ok: #1f883d; --busy: #9a6700; --err: #cf222e; --errbg: #fff1f0; }
  @media (prefers-color-scheme: dark) {
    :root { --bg: #1b1b1d; --bar: #2a2a2d; --text: #f2f2f2; --muted: #a1a1a6;
            --ok: #3fb950; --busy: #d29922; --err: #f85149; --errbg: #2d1517; }
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; background: var(--bg); color: var(--text);
               font: 13px/1.4 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
  body { display: flex; flex-direction: column; }
  header { display: flex; align-items: center; gap: 12px; padding: 8px 16px;
           background: var(--bar); border-bottom: 1px solid rgba(127,127,127,.25); }
  header b { font-weight: 600; }
  #status { display: flex; align-items: center; gap: 6px; color: var(--muted); }
  #dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); }
  #status.busy #dot { background: var(--busy); }
  #status.err #dot { background: var(--err); }
  header a { margin-left: auto; color: var(--muted); }
  main { position: relative; flex: 1; }
  iframe { position: absolute; inset: 0; width: 100%; height: 100%; border: 0; }
  #error { display: none; position: absolute; left: 16px; right: 16px; top: 16px; z-index: 2;
           max-height: 45%; overflow: auto; padding: 12px 16px; border-radius: 8px;
           background: var(--errbg); color: var(--text); border: 1px solid var(--err);
           box-shadow: 0 8px 24px rgba(0,0,0,.2); }
  #error h2 { margin: 0 0 8px; font-size: 14px; color: var(--err); }
  #error details { margin-top: 8px; color: var(--muted); }
  #error summary { cursor: pointer; }
  #error pre { margin: 0; white-space: pre-wrap; font: 12px/1.45 ui-monospace, Menlo, monospace; }
</style>
</head>
<body>
<header>
  <b>Resume preview</b>
  <span id="status"><span id="dot"></span><span id="msg">Loading…</span></span>
  <a href="/resume.pdf" target="_blank">Open PDF</a>
</header>
<main>
  <div id="error"><h2>Build failed — showing the last good version</h2><pre id="log"></pre>
    <details><summary>Full output</summary><pre id="full"></pre></details></div>
  <iframe id="pdf" title="Resume PDF"></iframe>
</main>
<script>
  let shown = -1;
  const $ = id => document.getElementById(id);

  function swap(version) {
    // Load the new PDF in a hidden frame, then replace the old one (no flash).
    const old = $("pdf");
    const next = document.createElement("iframe");
    next.title = "Resume PDF";
    next.style.visibility = "hidden";
    next.src = "/resume.pdf?v=" + version + "#view=FitH";
    next.onload = () => { next.style.visibility = ""; old.remove(); next.id = "pdf"; };
    old.after(next);
    setTimeout(() => { if (old.isConnected) next.onload(); }, 1500);
  }

  async function poll() {
    try {
      const s = await (await fetch("/status", {cache: "no-store"})).json();
      const st = $("status");
      st.className = s.building ? "busy" : (s.ok ? "" : "err");
      $("msg").textContent = s.building ? "Building…"
        : s.ok ? (s.built_at ? "Updated " + s.built_at : "Ready")
        : "Build failed";
      $("error").style.display = (!s.ok && !s.building) ? "block" : "none";
      const [summary, full = ""] = s.log.split("\\n\\n── full output (tail) ──\\n");
      $("log").textContent = summary;
      $("full").textContent = full;
      if (s.version !== shown && s.version > 0) { shown = s.version; swap(s.version); }
    } catch (e) {
      $("status").className = "err";
      $("msg").textContent = "Preview server stopped";
    }
    setTimeout(poll, 500);
  }
  poll();
</script>
</body>
</html>
"""


def make_handler(pdf_path):
    class Handler(BaseHTTPRequestHandler):
        def send(self, code, ctype, body):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/":
                self.send(200, "text/html; charset=utf-8", PAGE.encode())
            elif path == "/status":
                with state.lock:
                    body = json.dumps({"version": state.version, "ok": state.ok,
                                       "building": state.building, "log": state.log,
                                       "built_at": state.built_at})
                self.send(200, "application/json", body.encode())
            elif path == "/resume.pdf" and pdf_path.exists():
                self.send(200, "application/pdf", pdf_path.read_bytes())
            else:
                self.send(404, "text/plain", b"not found")

        def log_message(self, *args):
            pass

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pdf", default="build/Salman_Jaher_Resume.pdf")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-open", action="store_true", help="don't open a browser")
    args = ap.parse_args()

    handler = make_handler(ROOT / args.pdf)
    if (ROOT / args.pdf).exists():
        state.version = 1  # show the last good PDF even if the first build fails
    for port in range(args.port, args.port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), handler)
            break
        except OSError:
            continue
    else:
        raise SystemExit(f"No free port in {args.port}-{args.port + 19}")

    url = f"http://localhost:{port}/"
    print(f"Live preview at {url}  (watching main.tex; Ctrl-C to stop)", flush=True)
    build()
    threading.Thread(target=watch_loop, daemon=True).start()
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
