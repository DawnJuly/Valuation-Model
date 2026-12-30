# -*- coding: utf-8 -*-
"""Download selected HKEX reports into 财报/{行业}/{代码+公司}/{年份}/.

Downloads are written to a temporary directory first, validated as PDFs, then
copied atomically into the archive.  Existing files with the same name are
compared by hash; a differing old file is preserved under 历史披露版本/.
"""
import argparse
import csv
import hashlib
import os
import re
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import fitz
import requests

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
ARCHIVE = PROJECT / "财报"
WORK = PROJECT / "采集" / "数据" / "采集缓存" / "hk_reports"
CAND = Path(os.environ.get("HK_CAND", WORK / "out" / "港交所报告候选.csv"))
TMP = Path(os.environ.get("HK_TMP", WORK / "tmp"))
LOG = Path(os.environ.get("HK_LOG", WORK / "download_log.csv"))
FAIL = Path(os.environ.get("HK_FAIL", WORK / "download_failed.txt"))
WORKERS = 16
TIMEOUT = (20, 120)
RETRIES = 3
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "application/pdf,*/*",
    "Referer": "https://www1.hkexnews.hk/",
}


def dirs():
    TMP.mkdir(parents=True, exist_ok=True)
    return None


def info_size_mb(s):
    m = re.search(r"([\d.]+)\s*([KMG]?)B", s or "")
    if not m:
        return 0.0
    return float(m.group(1)) * {"": 1 / 1048576, "K": 1 / 1024, "M": 1, "G": 1024}[m.group(2)]


def validate(path):
    size = path.stat().st_size
    if size < 10_000:
        raise ValueError(f"文件过小: {size}")
    with open(path, "rb") as f:
        head = f.read(1024)
        f.seek(max(0, size - 4096))
        tail = f.read()
    if b"%PDF-" not in head:
        raise ValueError("缺少 %PDF- 文件头")
    if b"%%EOF" not in tail:
        raise ValueError("缺少 %%EOF 文件尾")
    doc = fitz.open(path)
    try:
        pages = doc.page_count
    finally:
        doc.close()
    if pages < 1:
        raise ValueError("PDF 无页面")
    return size, pages


def download_one(task, session):
    rid, url, tmp, expected = task
    last = None
    for attempt in range(1, RETRIES + 1):
        try:
            r = session.get(url, timeout=TIMEOUT, headers=HEADERS)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            data = r.content
            if len(data) < 10_000:
                raise RuntimeError(f"响应过短 {len(data)}")
            # reject obvious HTML error pages
            if b"<html" in data[:2048].lower() and b"%PDF-" not in data[:1024]:
                raise RuntimeError("返回 HTML 而非 PDF")
            tmp.write_bytes(data)
            size, pages = validate(tmp)
            if expected and size < expected * 0.45:
                raise RuntimeError(f"字节数 {size} 明显小于公告文件信息 {expected:.0f}")
            return {"status": "ok", "size": size, "pages": pages}
        except Exception as e:  # noqa: BLE001
            last = f"attempt {attempt}/{RETRIES}: {type(e).__name__}: {e}"
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            time.sleep(1.5 * attempt)
    return {"status": "error", "error": last or "unknown"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def install(src, dest, row):
    """Install validated src at dest; preserve an existing different file."""
    notes = []
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        old_hash = sha256(dest)
        new_hash = sha256(src)
        if old_hash == new_hash:
            src.unlink()
            return f"已存在-相同({new_hash[:12]})", new_hash
        hist = dest.parent / "历史披露版本"
        hist.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d", time.localtime(dest.stat().st_mtime))
        stem = dest.stem
        backup = hist / f"{stem}_旧稿{stamp}.pdf"
        n = 2
        while backup.exists():
            backup = hist / f"{stem}_旧稿{stamp}_{n}.pdf"
            n += 1
        shutil.copy2(dest, backup)
        notes.append(f"旧稿移入历史披露版本/{backup.name}")
        old_hash = old_hash
    else:
        new_hash = sha256(src)
        old_hash = ""
    tmp_dest = dest.with_name(dest.name + ".part")
    shutil.copyfile(src, tmp_dest)
    os.replace(tmp_dest, dest)
    src.unlink()
    note = "新下载" if not old_hash else ("替换-旧稿已保存" if notes else "替换")
    return note + ("；" + "；".join(notes) if notes else ""), new_hash


def verified_local(row, prior):
    # 仅在公告身份、路径和本地原件均未变化时复用，避免每次下载整个历史档案。
    relative = Path("财报") / row["行业"] / (row["证券代码"][:6] + row["公司"]) / row["报告期"][:4] / row["建议文件名"]
    old = prior.get(relative)
    if not old or not row.get("NEWS_ID") or (row["NEWS_ID"], row["url"], row["date"][:10], row["title"]) != (
            old["公告编号"], old["来源"], old["披露日期"], old["公告标题"]):
        return None
    path = PROJECT / relative
    if not path.is_file() or str(path.stat().st_size) != old["字节数"] or sha256(path) != old["sha256"]:
        return None
    return {"status":"ok", "reuse":old, "size":old["字节数"], "pages":old["页数"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reuse-verified", action="store_true")
    prior = {}
    manifest = PROJECT / "采集/数据/港股采集清单.csv"
    if parser.parse_args().reuse_verified and manifest.is_file():
        with manifest.open(encoding="utf-8-sig", newline="") as stream:
            prior = {Path(r["本地文件"]):r for r in csv.DictReader(stream)}
    rows = [r for r in csv.DictReader(open(CAND, encoding="utf-8-sig")) if r["下载"] == "是"]
    dirs()
    tasks = []
    by_id = {}
    for i, r in enumerate(rows):
        rid = str(r["NEWS_ID"] or f"{r['证券代码']}_{r['报告期']}_{r['建议文件名']}")
        rid = re.sub(r"[^0-9A-Za-z_-]", "_", rid)
        if rid in by_id:
            rid = f"{rid}_{i}"
        by_id[rid] = r
        tmp = TMP / f"{rid}.pdf"
        tasks.append((rid, r["url"], tmp, info_size_mb(r["FILE_INFO"])))
    # Resume: skip a file already downloaded and validated in tmp (unlikely after crash) by keeping it.
    print(f"tasks={len(tasks)} workers={WORKERS}", flush=True)
    local = threading.local()
    def get_session():
        if not hasattr(local, "session"):
            s = requests.Session()
            s.headers.update(HEADERS)
            local.session = s
        return local.session

    def run(task):
        rid, url, tmp, expected = task
        return rid, verified_local(by_id[rid], prior) or download_one(task, get_session())

    done = 0
    results = {}
    started = time.time()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futs = [pool.submit(run, t) for t in tasks]
        for fut in as_completed(futs):
            rid, res = fut.result()
            results[rid] = res
            done += 1
            if done % 25 == 0 or done == len(tasks):
                ok = sum(1 for x in results.values() if x["status"] == "ok")
                bad = done - ok
                print(f"[{done}/{len(tasks)}] ok={ok} bad={bad} elapsed={int(time.time()-started)}s", flush=True)
    log_rows = []
    failures = []
    for rid, res in results.items():
        r = by_id[rid]
        rec = {k: r.get(k, "") for k in ("证券代码", "公司", "行业", "H股代码", "报告期", "报告类型", "类型", "文档性质", "来源偏好", "title", "date", "url", "NEWS_ID", "FILE_INFO", "建议文件名", "下载", "说明")}
        rec["建议文件名"] = r["建议文件名"]
        rec["报告类型"] = r["类型"]
        if res["status"] != "ok":
            rec["状态"] = "下载失败"
            rec["说明"] = res.get("error", "")
            failures.append((rid, r["公司"], r["报告期"], r["建议文件名"], r["url"], res.get("error", "")))
            log_rows.append(rec)
            continue
        if "reuse" in res:
            old = res["reuse"]
            rec.update({"状态":"本地校验通过", "字节数":res["size"], "页数":res["pages"],
                        "sha256":old["sha256"], "本地文件":old["本地文件"]})
            log_rows.append(rec)
            continue
        tmp = TMP / f"{rid}.pdf"
        dest = ARCHIVE / r["行业"] / f"{r['证券代码'][:6]}{r['公司']}" / r["报告期"][:4] / r["建议文件名"]
        try:
            note, h = install(tmp, dest, r)
            rec.update({"状态": note, "字节数": res["size"], "页数": res["pages"], "sha256": h, "本地文件": str(dest.relative_to(PROJECT))})
        except Exception as e:  # noqa: BLE001
            rec["状态"] = "落盘失败"
            rec["说明"] = f"{type(e).__name__}: {e}"
            failures.append((rid, r["公司"], r["报告期"], r["建议文件名"], r["url"], rec["说明"]))
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
        log_rows.append(rec)
    cols = ["证券代码", "公司", "行业", "H股代码", "报告期", "报告类型", "文档性质", "来源偏好", "title", "date", "url", "NEWS_ID", "FILE_INFO", "建议文件名", "字节数", "页数", "sha256", "状态", "说明", "本地文件"]
    with open(LOG, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in log_rows:
            w.writerow({c: r.get(c, "") for c in cols})
    with open(FAIL, "w", encoding="utf-8") as f:
        for x in failures:
            f.write("\t".join(str(v).replace("\t", " ") for v in x) + "\n")
    print(f"DONE ok={sum(1 for x in log_rows if x['状态'] not in ('下载失败','落盘失败'))} fail={len(failures)} elapsed={int(time.time()-started)}s", flush=True)


if __name__ == "__main__":
    main()
