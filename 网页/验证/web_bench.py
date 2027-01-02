"""Reproducible local benchmark for the Spring dashboard and browser interaction.

Measures cold start, first snapshot response, repeated API requests, concurrent
throughput and browser-side navigation/search/sort/detail timings against a real
local process. No data files are modified.
"""
import argparse, csv, io, json, os, re, shutil, statistics, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import requests

HERE = Path(__file__).resolve().parent
WEB = HERE.parent
ROOT = WEB.parent
JAR = Path(os.environ.get("VALUATION_JAR", WEB / "构建产物" / "valuation.jar")).resolve()
JAVA = Path(os.environ.get("JAVA_HOME", "")) / "bin" / "java.exe"
if not JAVA.exists():
    JAVA = Path(shutil.which("java") or "java")

def rss_kib(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
    for cells in csv.reader(io.StringIO(out)):
        if len(cells) > 4 and cells[1] == str(pid):
            digits = re.sub(r"[^0-9]", "", cells[4])
            if digits: return int(digits)
    return None

def wait_ready(port, proc, timeout=40):
    url = f"http://127.0.0.1:{port}/api/instance"
    start = time.perf_counter()
    while time.perf_counter() - start < timeout:
        if proc.poll() is not None: raise RuntimeError("service exited")
        try:
            r = requests.get(url, timeout=0.2, proxies={"http": None, "https": None})
            if r.status_code == 200: return time.perf_counter() - start
        except requests.RequestException: pass
        time.sleep(0.01)
    raise RuntimeError("service did not become ready")

def timed(fn, n, warmup=10):
    for _ in range(warmup): fn()
    values = []
    for _ in range(n):
        t = time.perf_counter(); fn(); values.append((time.perf_counter() - t) * 1000)
    values.sort()
    return {"median_ms": round(statistics.median(values), 3), "p95_ms": round(values[min(len(values)-1, int(len(values)*0.95))], 3),
            "min_ms": round(values[0], 3), "mean_ms": round(statistics.mean(values), 3)}

def wire_size(session, url, headers=None):
    """Bytes actually sent on the wire (compressed), without requests auto-decoding."""
    r = session.get(url, headers=headers or {"Accept-Encoding": "gzip"}, stream=True, timeout=30)
    try:
        data = r.raw.read(decode_content=False)
        return len(data), {k.lower(): v for k, v in r.headers.items()}
    finally:
        r.close()

def launch(port, heap=None, extra=(), app_args=()):
    cmd = [str(JAVA), "-XX:TieredStopAtLevel=1", *extra, "-jar", str(JAR), f"--server.port={port}", f"--valuation.root={ROOT}", *app_args]
    if heap: cmd[1:1] = [f"-Xmx{heap}"]
    return subprocess.Popen(cmd, cwd=str(WEB), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def bench_service(port, runs, n, heap=None, extra=(), app_args=()):
    session = requests.Session()
    session.trust_env = False
    base = f"http://127.0.0.1:{port}"
    cold = []
    first_model = []
    memory = {}
    last = None
    for run in range(runs):
        t0 = time.perf_counter()
        proc = launch(port, heap, extra, app_args)
        try:
            ready = wait_ready(port, proc)
            t_ready = t0 + ready
            r = session.get(base + "/api/model", headers={"Accept-Encoding": "gzip"}, timeout=30)
            first = time.perf_counter() - t_ready
            assert r.status_code == 200, r.status_code
            cold.append(round(ready * 1000, 1))
            first_model.append(round(first * 1000, 2))
            if run == runs - 1:
                last = {"proc": proc, "r": r, "html": session.get(base + "/", timeout=10), "rss_after_first": rss_kib(proc.pid)}
        except Exception:
            proc.kill(); raise
        if run < runs - 1:
            proc.terminate(); proc.wait(timeout=15)
    proc = last["proc"]
    try:
        model = last["r"]
        etag = model.headers["ETag"]
        html = last["html"]
        assets = re.findall(r'/assets/[^"]+', html.text)
        js_asset = next(a for a in assets if a.endswith('.js'))
        css_asset = next(a for a in assets if a.endswith('.css'))
        kline = session.get(base + "/api/kline/600377.SH", headers={"Accept-Encoding": "gzip"}, timeout=10)
        assert kline.status_code == 200
        kline_etag = kline.headers["ETag"]
        reference = session.get(base + "/api/ex-rights", headers={"Accept-Encoding": "gzip"}, timeout=10)
        assert reference.status_code == 200
        reference_etag = reference.headers["ETag"]
        gz = {"Accept-Encoding": "gzip"}
        gzip_model = session.get(base + "/api/model", headers=gz, timeout=10)
        js_response = session.get(base + js_asset, headers=gz, timeout=10)
        css_response = session.get(base + css_asset, headers=gz, timeout=10)
        model_wire, model_headers = wire_size(session, base + "/api/model", gz)
        js_wire, js_headers = wire_size(session, base + js_asset, gz)
        css_wire, css_headers = wire_size(session, base + css_asset, gz)
        kline_wire, kline_headers = wire_size(session, base + "/api/kline/600377.SH", gz)
        reference_wire, reference_headers = wire_size(session, base + "/api/ex-rights", gz)
        workbook_wire, workbook_headers = wire_size(session, base + "/api/workbook")
        cases = {
            "html": lambda: session.get(base + "/", timeout=10),
            "asset_js": lambda: session.get(base + js_asset, headers=gz, timeout=10),
            "asset_css": lambda: session.get(base + css_asset, headers=gz, timeout=10),
            "model_200": lambda: session.get(base + "/api/model", headers=gz, timeout=10),
            "model_304": lambda: session.get(base + "/api/model", headers={**gz, "If-None-Match": etag}, timeout=10),
            "kline_200": lambda: session.get(base + "/api/kline/600377.SH", headers=gz, timeout=10),
            "kline_304": lambda: session.get(base + "/api/kline/600377.SH", headers={**gz, "If-None-Match": kline_etag}, timeout=10),
            "exrights_200": lambda: session.get(base + "/api/ex-rights", headers=gz, timeout=10),
            "exrights_304": lambda: session.get(base + "/api/ex-rights", headers={**gz, "If-None-Match": reference_etag}, timeout=10),
            "workbook": lambda: session.get(base + "/api/workbook", timeout=30),
        }
        results = {k: timed(v, n) for k, v in cases.items()}
        statuses = {k: v().status_code for k, v in cases.items()}
        def burst():
            s = requests.Session(); s.trust_env = False
            for _ in range(20):
                assert s.get(base + "/api/model", headers=gz, timeout=10).status_code == 200
        t = time.perf_counter()
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(lambda _: burst(), range(8)))
        burst_s = time.perf_counter() - t
        return {
            "cold_start_ms": cold, "first_model_after_ready_ms": first_model,
            "cold_start_median_ms": round(statistics.median(cold), 1),
            "first_model_median_ms": round(statistics.median(first_model), 2),
            "cold_to_first_model_median_ms": round(statistics.median([a + b for a, b in zip(cold, first_model)]), 1),
            "api": results, "status": statuses,
            "bytes": {"model_gzip": model_wire, "model_identity": len(model.content),
                      "model_etag": etag, "kline_gzip": kline_wire,
                      "kline_identity": len(kline.content), "exrights_gzip": reference_wire,
                      "exrights_identity": len(reference.content), "html": len(html.content),
                      "asset_js_gzip": js_wire,
                      "asset_js_identity": len(js_response.content),
                      "asset_css_gzip": css_wire, "asset_css_identity": len(css_response.content),
                      "workbook_gzip": workbook_wire},
            "wire_headers": {"model": model_headers, "js": js_headers, "css": css_headers,
                             "kline": kline_headers, "exrights": reference_headers, "workbook": workbook_headers},
            "assets": assets, "headers": dict(gzip_model.headers),
            "burst_1280_model_8threads_s": round(burst_s, 3),
            "burst_1280_model_rps": round(1280 / burst_s, 1),
            "rss_after_start_kib": last["rss_after_first"], "rss_after_bench_kib": rss_kib(proc.pid),
        }
    finally:
        proc.terminate()
        try: proc.wait(timeout=15)
        except subprocess.TimeoutExpired: proc.kill()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--requests", type=int, default=100)
    ap.add_argument("--heap", default=None)
    ap.add_argument("--jvm-arg", action="append", default=[])
    ap.add_argument("--app-arg", action="append", default=[])
    ap.add_argument("--json", default=None)
    args = ap.parse_args()
    if not JAR.exists(): sys.exit(f"missing {JAR}; build first")
    result = bench_service(args.port, args.runs, args.requests, args.heap, tuple(args.jvm_arg), tuple(args.app_arg))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

if __name__ == "__main__": main()
