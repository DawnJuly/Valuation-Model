"""Download issuer PDFs from CNINFO and keep their disclosure metadata."""

from __future__ import annotations

import argparse
import csv
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from shutil import copyfile
from threading import local
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from ashare_finance import atomic_path, security_code


CLOCK = timezone(timedelta(hours=8))
CNINFO = "https://www.cninfo.com.cn"
CDN = "https://static.cninfo.com.cn/"
SSE_PDF = "https://big5.sse.com.cn/site/cht/www.sse.com.cn"
PERIODS = {
    "一季报": ("yjdbg", "03-31", r"(?:第?[一1]季度(?:报告)?|一季报)"),
    "中报": ("bndbg", "06-30", r"(?:半年度报告|半年度中期报告|中期报告|半年报|中报)"),
    "三季报": ("sjdbg", "09-30", r"(?:第?[三3]季度(?:报告)?|三季报)"),
    "年报": ("ndbg", "12-31", r"(?:年度报告|年报)"),
}
CATEGORIES = {kind: f"category_{category}_szsh" for kind, (category, _, _) in PERIODS.items()}
REPORT_TITLE = {
    kind: re.compile(r"(20\d{2})(?:年(?:度)?)?[_-]*" + pattern)
    for kind, (_, _, pattern) in PERIODS.items()
}
EXCLUDED = re.compile(
    r"摘要|英文|英译|翻译|H股|海外|取消|披露|编制|问询|审核|补充|差异|说明|审计报告|社会责任|"
    r"可持续|投资者关系|董事会|监事会|股东大会|内控|内部控制|更正公告|修订公告|提示性公告"
)
REPORT_SUFFIX = re.compile(
    r"^(?:报告)?(?:[（(]?(?:全文|正文|修订(?:稿|版|后)?|更正(?:稿|版|后)?|更新(?:后|版)?|"
    r"修正版|修订及更新|挂网版|挂网稿|上网版|A股)[）)]?)*$"
)
LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Company:
    symbol: str
    name: str
    sector: str

    @property
    def digits(self):
        return self.symbol[:6]

    @property
    def directory(self):
        return self.digits + self.name

    def folder(self, root):
        return root / self.sector / self.directory


def read_companies(path: Path) -> list[Company]:
    selected = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if not {"代码", "公司", "行业"}.issubset(rows.fieldnames or []):
            raise ValueError("公司清单须包含「代码、公司、行业」三列。")
        for number, row in enumerate(rows, 2):
            if not any(row.values()):
                continue
            symbol = security_code((row["代码"] or "").strip())
            name, sector = ((row[field] or "").strip() for field in ("公司", "行业"))
            for value in (name, sector):
                if (
                    not value or value in (".", "..") or value.endswith(".")
                    or re.search(r'[<>:"/\\|?*\x00-\x1f]', value)
                    or re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", value, re.I)
                ):
                    raise ValueError(f"公司清单第 {number} 行包含无效的公司或行业目录名。")
            company = Company(symbol, name, sector)
            if symbol in selected and company != selected[symbol]:
                raise ValueError(f"公司清单中 {symbol} 的公司名或行业不一致。")
            selected[symbol] = company
    if not selected:
        raise ValueError("公司清单没有可用记录。")
    return list(selected.values())


def save_json(path, data):
    with atomic_path(path) as temporary:
        temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def update_announcement_index(path, records):
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    by_period = {(row["code"], row["year"], row["period"]): row for row in previous}
    for row in records:
        by_period[row["code"], row["year"], row["period"]] = row
    save_json(path, list(by_period.values()))


def is_pdf(path):
    if not path.is_file() or path.stat().st_size < 1000:
        return False
    with path.open("rb") as source:
        if source.read(5) != b"%PDF-":
            return False
        source.seek(max(0, path.stat().st_size - 8192))
        return b"%%EOF" in source.read()


class Cninfo:
    def __init__(self, direct, delay):
        self.direct = direct
        self.delay = delay
        self.last_query = 0.0
        self.local = local()

    def session(self):
        if not hasattr(self.local, "session"):
            session = requests.Session()
            session.trust_env = not self.direct
            session.headers.update({"User-Agent": "Mozilla/5.0", "Referer": CNINFO + "/", "Origin": CNINFO})
            session.mount("https://", HTTPAdapter(max_retries=Retry(
                total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504),
                allowed_methods={"POST", "GET"},
            )))
            self.local.session = session
        return self.local.session

    def organizations(self):
        response = self.session().get(CNINFO + "/new/data/szse_stock.json", timeout=(10, 30))
        response.raise_for_status()
        return {row["code"]: row["orgId"] for row in response.json()["stockList"] if row.get("orgId")}

    def search(self, company, org_id, category, from_date, through_date):
        market = {"SH": "sse", "SZ": "szse", "BJ": "bj"}[company.symbol[-2:]]
        rows = []
        page = 1
        while True:
            time.sleep(max(0, self.last_query + self.delay - time.monotonic()))
            self.last_query = time.monotonic()
            response = self.session().post(CNINFO + "/new/hisAnnouncement/query", data={
                "stock": f"{company.digits},{org_id}", "column": market, "tabName": "fulltext",
                "category": category, "plate": "", "seDate": f"{from_date}~{through_date}",
                "pageNum": page, "pageSize": 30, "isHLtitle": "false",
            }, timeout=(10, 35))
            response.raise_for_status()
            raw = response.json()
            if not isinstance(raw, dict) or "totalAnnouncement" not in raw:
                raise ValueError("巨潮资讯公告响应格式异常。")
            batch = raw.get("announcements") or []
            if not batch and raw.get("hasMore"):
                raise ValueError("巨潮资讯返回了不完整的公告分页。")
            rows.extend(row for row in batch if row.get("secCode") == company.digits)
            if not raw.get("hasMore"):
                return rows
            page += 1

    def sse_reports(self, company, missing, today):
        kind_by_type = {
            "第一季度季报": "一季报", "第一季度报告": "一季报", "半年报": "中报",
            "第三季度季报": "三季报", "第三季度报告": "三季报", "年报": "年报",
        }
        begin = date(min(year for year, _ in missing), 1, 1)
        end = min(today, date(max(year + (kind == "年报") for year, kind in missing), 12, 31))
        chosen = {}
        page = 1
        while True:
            time.sleep(max(0, self.last_query + self.delay - time.monotonic()))
            self.last_query = time.monotonic()
            response = self.session().get(
                "https://query.sse.com.cn/security/stock/queryCompanyBulletin.do",
                params={
                    "isPagination": "true", "productId": company.digits, "securityType": "0101",
                    "reportType2": "DQBG", "reportType": "ALL", "beginDate": begin.isoformat(), "endDate": end.isoformat(),
                    "pageHelp.pageSize": 25, "pageHelp.pageNo": page, "pageHelp.beginPage": page, "pageHelp.endPage": page,
                },
                headers={"Referer": "https://www.sse.com.cn/", "Origin": "https://www.sse.com.cn"},
                timeout=(10, 35),
            )
            response.raise_for_status()
            listing = response.json()["pageHelp"]
            for row in listing.get("data") or []:
                kind = kind_by_type.get(row.get("BULLETIN_TYPE"))
                title = row.get("TITLE") or ""
                if not kind or row.get("SECURITY_CODE") != company.digits or EXCLUDED.search(title):
                    continue
                published = date.fromisoformat(row["SSEDATE"])
                explicit = re.search(r"(20\d{2})\s*年", title)
                year = int(explicit.group(1)) if explicit else published.year - int(kind == "年报" and published.month <= 6)
                if (year, kind) not in missing or published > today:
                    continue
                relative = row.get("URL") or ""
                if not relative.startswith("/disclosure/") or not relative.lower().endswith(".pdf"):
                    continue
                url = SSE_PDF + relative
                key = (year, kind)
                if key not in chosen or published.isoformat() > chosen[key]["published"]:
                    chosen[key] = {
                        "symbol": company.symbol, "code": company.digits, "year": year, "period": kind,
                        "title": title, "published": published.isoformat(), "url": url, "id": url.rsplit("/", 1)[-1],
                    }
            if page * 25 >= int(listing.get("total", 0)) or not listing.get("data"):
                return chosen
            page += 1

    def download(self, record, target, reuse):
        if is_pdf(target):
            return
        if target.exists():
            raise ValueError(f"目标目录中的文件无法确认为 PDF：{target}")
        if reuse and is_pdf(reuse):
            with atomic_path(target) as temporary:
                copyfile(reuse, temporary)
            return
        for attempt in range(2):
            try:
                with atomic_path(target) as temporary:
                    with self.session().get(record["url"], stream=True, timeout=(12, 90)) as response:
                        response.raise_for_status()
                        with temporary.open("wb") as output:
                            for chunk in response.iter_content(262144):
                                output.write(chunk)
                    if not is_pdf(temporary):
                        raise ValueError(f"下载内容未通过 PDF 完整性校验：{record['url']}")
                    if target.exists():
                        raise ValueError(f"目标文件在下载期间出现：{target}")
                return
            except requests.RequestException:
                if attempt:
                    raise
                time.sleep(2)


def select_reports(company, announcements, start, end, today, kinds=PERIODS):
    matches = {}
    for row in announcements:
        title = re.sub(r"\s+|<[^>]+>", "", row.get("announcementTitle") or "")
        purpose = re.split("[：:]", title, maxsplit=1)[-1]
        if EXCLUDED.search(purpose):
            continue
        for kind in kinds:
            match = REPORT_TITLE[kind].search(purpose)
            if not match or not REPORT_SUFFIX.fullmatch(purpose[match.end():]):
                continue
            year = int(match.group(1))
            if not start <= year <= end or date.fromisoformat(f"{year}-{PERIODS[kind][1]}") > today:
                continue
            url = urljoin(CDN, row.get("adjunctUrl") or "")
            if not url.startswith(CDN) or not url.lower().endswith(".pdf"):
                continue
            published = datetime.fromtimestamp(row["announcementTime"] / 1000, CLOCK).date().isoformat()
            candidate = {
                "symbol": company.symbol, "code": company.digits, "year": year, "period": kind,
                "title": title, "published": published, "url": url, "id": str(row.get("announcementId")),
            }
            existing = matches.get((year, kind))
            rank = ("正文" not in title, published, candidate["id"])
            if existing is None or rank > ("正文" not in existing["title"], existing["published"], existing["id"]):
                matches[(year, kind)] = candidate
    return matches


def supplement_sse(client, company, matches, start, end, today, failures):
    if not matches or not company.symbol.endswith(".SH"):
        return
    first = min(f"{year}-{PERIODS[kind][1]}" for year, kind in matches)
    missing = {
        (year, kind)
        for year in range(start, end + 1)
        for kind, (_, suffix, _) in PERIODS.items()
        if first <= f"{year}-{suffix}" <= today.isoformat() and (year, kind) not in matches
    }
    if missing:
        try:
            matches.update(client.sse_reports(company, missing, today))
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            LOG.warning("%s 上交所补查失败：%s", company.symbol, exc)
            failures.append({"证券代码": company.symbol, "阶段": "上交所补查", "错误": str(exc)})


def current_pdf_url(record):
    for origin in ("https://www.sse.com.cn", "https://static.sse.com.cn"):
        if record["url"].startswith(origin + "/disclosure/"):
            return {**record, "url": SSE_PDF + record["url"][len(origin):]}
    return record


def collect_reports(companies, root, cache, start, end, today, direct, delay, workers, reuse_root, reuse_index, refresh):
    client = Cninfo(direct, delay)
    code_map = {}
    if reuse_index:
        for item in json.loads(reuse_index.read_text(encoding="utf-8")):
            code_map[(item["code"], item["year"], item["period"])] = current_pdf_url(item)
    organizations = None
    records, failures = [], []
    through = min(today, date(end + 1, 6, 30)).isoformat()
    for company in companies:
        prior = [
            row for (code, year, _), row in code_map.items() if code == company.digits and start <= year <= end
        ]
        expected = sum(
            date.fromisoformat(f"{year}-{suffix}") <= today
            for year in range(start, end + 1) for _, suffix, _ in PERIODS.values()
        )
        if len(prior) == expected and not refresh:
            records.extend({**row, "symbol": company.symbol} for row in prior)
            continue
        cache_path = cache / f"{company.symbol}-{start}-{end}.json"
        if not refresh and cache_path.exists() and time.time() - cache_path.stat().st_mtime < 86400 * 7:
            existing = json.loads(cache_path.read_text(encoding="utf-8"))
            matches = {(row["year"], row["period"]): current_pdf_url(row) for row in existing}
            supplement_sse(client, company, matches, start, end, today, failures)
            batch = list(matches.values())
            if batch != existing:
                save_json(cache_path, batch)
            if len(batch) > len(existing):
                LOG.info("%s 上交所补齐 %d 份 PDF。", company.symbol, len(batch) - len(existing))
            records.extend(batch)
            continue
        if organizations is None:
            try:
                organizations = client.organizations()
            except (requests.RequestException, ValueError, KeyError) as exc:
                LOG.warning("巨潮资讯证券清单请求失败，将使用证券代码匹配：%s", exc)
                organizations = {}
        fallback = {"SH": "gssh0", "SZ": "gssz0", "BJ": "gssz0"}[company.symbol[-2:]] + company.digits
        org = organizations.get(company.digits, fallback)
        matches = {(row["year"], row["period"]): {**row, "symbol": company.symbol} for row in prior}
        request_failed = False
        try:
            announcements = client.search(company, org, ";".join(CATEGORIES.values()), f"{start}-01-01", through)
            matches.update(select_reports(company, announcements, start, end, today))
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            LOG.warning("%s 合并公告查询失败，逐报告类别重试：%s", company.symbol, exc)
        missing_kinds = [kind for kind in PERIODS if not any(k == kind for _, k in matches)]
        for kind in missing_kinds:
            try:
                announcements = client.search(company, org, CATEGORIES[kind], f"{start}-01-01", through)
                matches.update(select_reports(company, announcements, start, end, today, (kind,)))
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                request_failed = True
                failures.append({"证券代码": company.symbol, "报告类型": kind, "阶段": "公告检索", "错误": str(exc)})
                LOG.warning("%s %s 公告检索失败：%s", company.symbol, kind, exc)
                time.sleep(4)
        supplement_sse(client, company, matches, start, end, today, failures)
        batch = list(matches.values())
        records.extend(batch)
        if not request_failed:
            save_json(cache_path, batch)
        LOG.info("公告 %s %s，找到 %d/%d 份已结束报告期的 PDF。", company.symbol, company.name, len(batch), expected)

    mapping = {company.symbol: company for company in companies}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {}
        for record in records:
            company = mapping[record["symbol"]]
            filename = record["period"] + ".pdf"
            target = company.folder(root) / str(record["year"]) / filename
            previous = code_map.get((company.digits, record["year"], record["period"]))
            reuse = None
            if reuse_root and previous and previous["url"] == record["url"]:
                legacy = reuse_root / company.directory / str(record["year"]) / filename
                by_sector = company.folder(reuse_root) / str(record["year"]) / filename
                reuse = by_sector if by_sector.is_file() else legacy
            futures[pool.submit(client.download, record, target, reuse)] = record
        for index, task in enumerate(as_completed(futures), 1):
            record = futures[task]
            try:
                task.result()
                record["downloaded"] = True
            except (requests.RequestException, OSError, ValueError) as exc:
                record["downloaded"] = False
                failures.append({"证券代码": record["symbol"], "报告期": record["year"], "报告类型": record["period"],
                                 "阶段": "PDF下载", "错误": str(exc)})
            if index % 50 == 0 or index == len(futures):
                LOG.info("PDF 已处理 %d/%d 份。", index, len(futures))
    return records, failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("companies", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--start-year", type=int, default=2016)
    parser.add_argument("--end-year", type=int, default=2026)
    parser.add_argument("--direct", action="store_true")
    parser.add_argument("--reuse-root", type=Path)
    parser.add_argument("--reuse-index", type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    result, errors = collect_reports(
        read_companies(args.companies), args.output, args.cache / "cninfo", args.start_year, args.end_year,
        datetime.now(CLOCK).date(), args.direct, 1.55, 5, args.reuse_root, args.reuse_index, False,
    )
    update_announcement_index(args.cache / "announcements.json", result)
    save_json(args.cache / "pdf_errors.json", errors)
    raise SystemExit(bool(errors))
