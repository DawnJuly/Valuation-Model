# -*- coding: utf-8 -*-
"""Fetch HKEX announcement titles for the A+H company list (2016 to present).

The official HKEX News title-search endpoint is used.  Only the Chinese
(``lang=ZH``) title list is needed for report selection; each company's full
record set is stored as one JSON file in the local cache.  The output schema is
consumed by ``hk_select.py`` in this directory.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import local
import html
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORK = ROOT / "采集" / "数据" / "采集缓存" / "hk_reports"
RAW = WORK / "raw"
FROM_DATE = "20160101"
TO_DATE = datetime.now(timezone(timedelta(hours=8))).strftime("%Y%m%d")
BASE = "https://www1.hkexnews.hk"
LANDING = "https://www1.hkexnews.hk/search/titlesearch.xhtml?lang=zh"
ENDPOINT = "https://www1.hkexnews.hk/search/titleSearchServlet.do"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Referer": LANDING,
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "application/json, text/javascript, */*; q=0.01",
}


def clean(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def iso_time(value: str) -> str:
    try:
        return datetime.strptime((value or "").strip(), "%d/%m/%Y %H:%M").strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return ""


def query(session, stock_id: str, row_range: int, start=FROM_DATE):
    params = {
        "sortDir": "0", "sortByOptions": "DateTime", "category": "0", "market": "SEHK",
        "stockId": stock_id, "documentType": "-1", "fromDate": start, "toDate": TO_DATE,
        "title": "", "searchType": "0", "t1code": "-2", "t2Gcode": "-2", "t2code": "-2",
        "t1": "", "t2": "", "rowRange": str(row_range), "lang": "ZH",
    }
    last = None
    for attempt in range(1, 4):
        try:
            response = session.get(ENDPOINT, params=params, timeout=120)
            response.raise_for_status()
            payload = response.json()
            if "recordCnt" not in payload or int(payload["recordCnt"]) < 0:
                raise ValueError("港交所缺少有效的公告数量")
            return payload, json.loads(payload.get("result") or "[]")
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.5 * attempt)
    raise RuntimeError(f"HKEX title query failed for stockId={stock_id}: {last}")


def fetch_company(session, company: dict, start=FROM_DATE) -> dict:
    stock_id = str(company["stock_id"])
    payload, items = query(session, stock_id, 100, start)
    count = int(payload["recordCnt"])
    if len(items) < count:
        time.sleep(0.35)
        payload, items = query(session, stock_id, count, start)
        count = max(count,int(payload["recordCnt"]))
    if len(items) < count:
        # Some responses need a few cumulative requests to return everything.
        got = items
        while len(got) < count:
            time.sleep(0.35)
            _, items = query(session, stock_id, len(got) + 100, start)
            if len(items) <= len(got):
                break
            got = items
        items = got
    records = []
    for row in items:
        link = row.get("FILE_LINK") or ""
        if link and not link.startswith("http"):
            link = BASE + (link if link.startswith("/") else "/" + link)
        title = clean(row.get("TITLE") or "")
        long_text = clean(row.get("LONG_TEXT") or "")
        short_text = clean(row.get("SHORT_TEXT") or "")
        records.append({
            **row,
            "a_code": company["a_code"],
            "company": company["a_name"],
            "h_code": company["h_code"],
            "stockId_query": stock_id,
            "title_clean": title,
            "long_text_clean": long_text,
            "short_text_clean": short_text,
            "date_time_iso": iso_time(row.get("DATE_TIME") or ""),
            "file_url": link,
            "category": long_text or short_text,
        })
    return {
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "source": ENDPOINT,
        "query": {"fromDate": start, "toDate": TO_DATE, "lang": "ZH", "stockId": stock_id},
        "company": company,
        "recordCnt": count,
        "loadedRecord": len(records),
        "completed": len(records) >= count,
        "records": records,
    }


def window(previous, company, through):
    try:
        query = previous["query"]
        last = datetime.strptime(query["toDate"], "%Y%m%d")
        full = datetime.strptime(previous.get("fullThrough", query["toDate"]), "%Y%m%d")
        today = datetime.strptime(through, "%Y%m%d")
        if (previous["completed"] and previous["records"] and previous["company"] == company
                and len(previous["records"]) == previous["recordCnt"] and query["fromDate"] == FROM_DATE
                and query["stockId"] == str(company["stock_id"]) and query["lang"] == "ZH"
                and full <= last <= today and (today-full).days < 7):
            return (last-timedelta(days=3)).strftime("%Y%m%d")
    except (KeyError, ValueError, TypeError):
        pass
    return FROM_DATE


def merge_window(previous, data):
    if not data["completed"]:
        raise ValueError("港交所返回的公告不完整")
    if data["query"]["fromDate"] == FROM_DATE:
        return data
    # Never discard an earlier announcement on an empty or delayed response.
    past = {str(r["NEWS_ID"]):r for r in previous["records"]}
    if any(not r.get("NEWS_ID") for r in data["records"]):
        raise ValueError("港交所公告缺少编号")
    past.update((str(r["NEWS_ID"]),r) for r in data["records"])
    records = sorted(past.values(),key=lambda r:r["date_time_iso"],reverse=True)
    return {**data,"query":{**data["query"],"fromDate":FROM_DATE},
            "fullThrough":previous.get("fullThrough",previous["query"]["toDate"]),
            "records":records,"recordCnt":len(records),"loadedRecord":len(records)}


def main() -> None:
    parser = argparse.ArgumentParser(description="抓取 A+H 公司港交所公告标题（2016 年至今）")
    parser.add_argument("--only", default="", help="只抓指定 H 股代码，逗号分隔（如 00941,00728）；默认全部")
    parser.add_argument('--incremental', action='store_true')
    args = parser.parse_args()
    import csv

    with (HERE / "companies_h.csv").open(encoding="utf-8-sig", newline="") as handle:
        companies = list(csv.DictReader(handle))
    wanted = {x.strip().zfill(5) for x in args.only.split(",") if x.strip()}
    if wanted:
        companies = [c for c in companies if c["h_code"] in wanted]
    RAW.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update(HEADERS)
    session.get(LANDING, timeout=40).raise_for_status()
    clients = local()
    def update(company):
        if not hasattr(clients,"session"):
            client = requests.Session()
            client.headers.update(HEADERS)
            client.cookies.update(session.cookies)
            clients.session = client
        target = RAW / f"{company['stock_id']}.json"
        previous = {}
        if args.incremental and target.is_file():
            try:
                previous = json.loads(target.read_bytes())
            except ValueError:
                pass
        start = window(previous, company, TO_DATE)
        data = fetch_company(clients.session, company, start)
        if start != FROM_DATE:
            data = merge_window(previous,data)
        if not wanted and (not data["completed"] or not data["records"]):
            raise RuntimeError(f'{company["h_code"]} 港交所公告目录不完整，停止全量更新')
        tmp = target.with_suffix(".json.part")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(target)
        time.sleep(0.2)
        return company, data["recordCnt"], data["completed"]

    with ThreadPoolExecutor(max_workers=4 if args.incremental else 1) as pool:
        tasks = [pool.submit(update, c) for c in companies]
        for index,task in enumerate(as_completed(tasks),1):
            company,count,complete = task.result()
            print(index, len(companies),company["h_code"],company["a_name"],count,
                  "OK" if complete else "INCOMPLETE",flush=True)


if __name__ == "__main__":
    main()
