"""Collect THS A-share statements and verify key fields against Eastmoney."""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import logging
import math
import os
import re
import sys
import threading
import time
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import mkstemp

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


API = "https://datacenter-web.eastmoney.com/api/data/v1/get"
THS_API = "https://basic.10jqka.com.cn/basicapi/finance/index/v1/app_data/"
THS_MARKETS = {"SH": 17, "SZ": 33, "BJ": 151}
MIN_YEAR = 2016
CACHE_DAYS = 7
DISCLOSURE_GRACE_DAYS = 7
CLOCK = timezone(timedelta(hours=8))
PRIMARY_SOURCE = "同花顺"
VERIFICATION_SOURCE = "东方财富"
DEFAULT_MISSING_WHITELIST = Path(__file__).resolve().parents[1] / "数据" / "报表缺失白名单.csv"
MISSING_WHITELIST_FIELDS = ("证券代码", "公司", "报告期", "缺少报表", "原因", "依据")
TABLES = {
    "资产负债表": ("GBALANCE", "BBALANCE", "SBALANCE", "IBALANCE"),
    "利润表": ("GINCOME",),
    "现金流量表": ("GCASHFLOW", "BCASHFLOW", "SCASHFLOW", "ICASHFLOW"),
}
PERIODS = {(3, 31): "一季报", (6, 30): "半年报", (9, 30): "三季报", (12, 31): "年报"}
MARKETS = {"SH": r"6\d{5}", "SZ": r"(?:00|30)\d{4}", "BJ": r"(?:92|83|87|88|43)\d{4}"}
RAW_FIELDS = (
    "SECUCODE", "SECURITY_NAME_ABBR", "REPORT_DATE", "NOTICE_DATE", "UPDATE_DATE",
    "CURRENCY", "ORG_TYPE", "REPORT_TYPE", "SOURCE", "SOURCE_REPORT", "METADATA_SOURCE",
)
BASE_FIELDS = (
    "证券代码", "证券简称", "报告期", "报告类型", "报表状态", "缺少报表",
    "资产负债表披露日期", "利润表披露日期", "现金流量表披露日期",
    "公司类型", "币种", "金额来源", "披露日期来源",
)
AMOUNTS = {
    "资产总额": ("资产负债表", "TOTAL_ASSETS"),
    "负债总额": ("资产负债表", "TOTAL_LIABILITIES"),
    "归母股东权益": ("资产负债表", "TOTAL_PARENT_EQUITY"),
    "流动资产": ("资产负债表", "TOTAL_CURRENT_ASSETS"),
    "流动负债": ("资产负债表", "TOTAL_CURRENT_LIAB"),
    "营业总收入": ("利润表", "TOTAL_OPERATE_INCOME"),
    "营业收入": ("利润表", "OPERATE_INCOME"),
    "营业成本": ("利润表", "OPERATE_COST"),
    "净利润": ("利润表", "NETPROFIT"),
    "归母净利润": ("利润表", "PARENT_NETPROFIT"),
    "经营现金净流量": ("现金流量表", "NETCASH_OPERATE"),
    "投资现金净流量": ("现金流量表", "NETCASH_INVEST"),
    "筹资现金净流量": ("现金流量表", "NETCASH_FINANCE"),
    "购建长期资产支出": ("现金流量表", "CONSTRUCT_LONG_ASSET"),
}
METRICS = (
    "营收同比(%)", "归母净利润同比(%)", "经营现金流同比(%)", "毛利率(%)",
    "净利率(%)", "ROE(%)", "资产负债率(%)", "流动比率(倍)",
    "经营现金流/净利润(倍)", "自由现金流估算",
)
ANALYSIS_FIELDS = (*BASE_FIELDS, *AMOUNTS, *METRICS)
SUMMARY_FIELDS = (
    "报告期", "报告类型", "采集状态", "证券数", *TABLES, "三表齐全数", "缺表证券数", "未查到证券数",
    "同花顺请求失败表数", "东方财富核验查询失败数", "核验一致项数", "核验差异项数",
)
THS_TABLES = {"资产负债表": "debt", "利润表": "benefit", "现金流量表": "cash"}
THS_FIELDS = {
    "TOTAL_ASSETS": "assets_total",
    "TOTAL_LIABILITIES": "total_debt",
    "TOTAL_PARENT_EQUITY": "parent_holder_equity_total",
    "TOTAL_CURRENT_ASSETS": "total_current_assets",
    "TOTAL_CURRENT_LIAB": "current_total_debt",
    "TOTAL_OPERATE_INCOME": "operating_income_total",
    "OPERATE_INCOME": "operating_income",
    "OPERATE_COST": "operating_costs",
    "NETPROFIT": "net_profit",
    "PARENT_NETPROFIT": "parent_holder_net_profit",
    "NETCASH_OPERATE": "act_cash_flow_net",
    "NETCASH_INVEST": "invest_cash_flow_net",
    "NETCASH_FINANCE": "financing_cash_flow_net",
    "CONSTRUCT_LONG_ASSET": "pay_fixed_assets_etc_cash",
}
CHECK_FIELDS = (
    "证券代码", "报告期", "报表", "科目", "同花顺金额", "同花顺币种",
    "东方财富金额", "东方财富币种", "差额(同花顺减东方财富)", "核验状态",
)
CHECK_TOLERANCE = Decimal("1")
LOG = logging.getLogger(__name__)


class SourceError(Exception):
    """A data provider returned an error or incomplete result."""


class ThsPaginationError(SourceError):
    """The THS page did not match its pagination metadata."""


def security_code(value: str) -> str:
    value = value.strip().upper()
    match = re.fullmatch(r"(?:(SH|SZ|BJ)\.?([0-9]{6})|([0-9]{6})(?:\.?(SH|SZ|BJ))?)", value)
    if match:
        prefix, prefixed, plain, suffix = match.groups()
        digits = prefixed or plain
        for market, pattern in MARKETS.items():
            if (prefix or suffix) in (None, market) and re.fullmatch(pattern, digits):
                return f"{digits}.{market}"
    raise ValueError(f"无效的 A 股代码：{value}")


def report_dates(year: int, annual: bool) -> list[date]:
    pairs = [(12, 31)] if annual else PERIODS
    return [date(year, month, day) for month, day in pairs]


def resolve_year_range(start: int, end: int | None, today: date) -> list[int]:
    """Return the selected inclusive year range, defaulting to the current year."""
    if end is None:
        end = today.year
    if not MIN_YEAR <= start <= end <= today.year:
        raise ValueError(f"年份须满足 {MIN_YEAR} ≤ 起始年 ≤ 结束年 ≤ {today.year}。")
    return list(range(start, end + 1))


def disclosure_deadline(period: date) -> date:
    """Statutory deadline for the regular report covering ``period``."""
    if (period.month, period.day) == (12, 31):
        return date(period.year + 1, 4, 30)
    deadlines = {(3, 31): (4, 30), (6, 30): (8, 31), (9, 30): (10, 31)}
    try:
        month, day = deadlines[(period.month, period.day)]
    except KeyError as exc:
        raise ValueError(f"未知报告期：{period.isoformat()}") from exc
    return date(period.year, month, day)


def period_needs_refresh(period: date, today: date) -> bool:
    """Whether a new or late report could still appear after a cached response."""
    return period <= today <= disclosure_deadline(period) + timedelta(days=DISCLOSURE_GRACE_DAYS)


def refresh_required(periods: list[date], today: date) -> bool:
    """Bypass the fixed cache TTL while any selected period is still being disclosed."""
    return any(period_needs_refresh(period, today) for period in periods)


def load_missing_whitelist(path: Path | None) -> dict[tuple[str, str], dict]:
    """Load explicit exemptions for missing statements; malformed entries fail closed."""
    if path is None:
        return {}
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"报表缺失白名单不存在：{path}")
    entries: dict[tuple[str, str], dict] = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing_columns = [name for name in MISSING_WHITELIST_FIELDS if name not in (reader.fieldnames or ())]
        if missing_columns:
            raise ValueError(f"报表缺失白名单缺少必要列：{'、'.join(missing_columns)}")
        for line, row in enumerate(reader, start=2):
            try:
                symbol = security_code(row["证券代码"] or "")
                period_text = (row["报告期"] or "").strip()
                period = date.fromisoformat(period_text)
            except ValueError as exc:
                raise ValueError(f"报表缺失白名单第 {line} 行证券代码或报告期无效。") from exc
            if (period.month, period.day) not in PERIODS:
                raise ValueError(f"报表缺失白名单第 {line} 行报告期须为季末日期。")
            tables = []
            for name in re.split(r"[、,，]", row["缺少报表"] or ""):
                name = name.strip()
                if not name:
                    continue
                if name not in TABLES:
                    raise ValueError(f"报表缺失白名单第 {line} 行含未知报表：{name}")
                if name in tables:
                    raise ValueError(f"报表缺失白名单第 {line} 行报表重复：{name}")
                tables.append(name)
            if not tables:
                raise ValueError(f"报表缺失白名单第 {line} 行未填写缺少报表。")
            for name in ("公司", "原因", "依据"):
                if not (row[name] or "").strip():
                    raise ValueError(f"报表缺失白名单第 {line} 行未填写{name}。")
            key = (symbol, period.isoformat())
            if key in entries:
                raise ValueError(f"报表缺失白名单第 {line} 行与已有条目重复：{symbol} {period.isoformat()}")
            entries[key] = {
                "证券代码": symbol, "公司": row["公司"].strip(), "报告期": period.isoformat(),
                "缺少报表": tuple(tables), "原因": row["原因"].strip(), "依据": row["依据"].strip(),
            }
    return entries


def missing_report_rows(tables, periods, symbols, today):
    """List missing statements only for due periods whose grace window has closed."""
    gaps = []
    for period in sorted(periods):
        if period > today or period_needs_refresh(period, today):
            continue
        for symbol in sorted(symbols):
            missing = tuple(
                table for table in TABLES
                if not tables[table].get((symbol, period.isoformat()))
            )
            if missing:
                gaps.append({
                    "证券代码": symbol, "报告期": period.isoformat(), "缺少报表": missing,
                })
    return gaps


def scoped_exemptions(whitelist, symbols, periods, today):
    """只核查本次请求中已到期、已过披露宽限期的代码和报告期。"""
    scope = set(symbols)
    due = {p.isoformat() for p in periods if p <= today and not period_needs_refresh(p, today)}
    return {key: row for key, row in whitelist.items() if key[0] in scope and key[1] in due}


def audit_missing_reports(gaps, whitelist):
    """Split gaps into allowed and blocked; an exemption must cover every missing table."""
    allowed, blocked, stale = [], [], []
    gap_keys = set()
    for gap in gaps:
        key = (gap["证券代码"], gap["报告期"])
        gap_keys.add(key)
        entry = whitelist.get(key)
        if entry is not None and set(gap["缺少报表"]) <= set(entry["缺少报表"]):
            allowed.append(gap)
        else:
            blocked.append(gap)
    for key, entry in whitelist.items():
        if key not in gap_keys:
            stale.append(entry)
    return allowed, blocked, stale


@contextmanager
def atomic_path(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        yield temporary
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class _RateLimiter:
    """线程安全的全局请求启动间隔控制（``--delay`` 的语义）。

    并发 worker 共享同一个限速器时，相邻请求的启动时刻仍至少间隔 ``delay``
    秒；并发只用来隐藏网络等待，不放大对数据源的请求频率。
    """

    def __init__(self, delay: float, *, clock=time.monotonic, sleep=time.sleep):
        self.delay = max(0.0, float(delay))
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        if self.delay <= 0:
            return
        with self._lock:
            now = self._clock()
            slot = max(now, self._next)
            self._next = slot + self.delay
        if slot > now:
            self._sleep(slot - now)


class _ThreadSessions:
    """为每个工作线程提供一个独立的 requests.Session（独立连接池）。"""

    def __init__(self, factory):
        self._factory = factory
        self._local = threading.local()
        self._created: list = []
        self._lock = threading.Lock()

    def get(self):
        session = getattr(self._local, "session", None)
        if session is None:
            session = self._factory()
            self._local.session = session
            with self._lock:
                self._created.append(session)
        return session

    def close(self) -> None:
        with self._lock:
            created, self._created = self._created, []
        for session in created:
            try:
                session.close()
            except Exception:
                pass


class Eastmoney:
    def __init__(self, session: requests.Session, cache_dir: Path, refresh: bool, delay: float,
                 limiter: _RateLimiter | None = None, session_factory=None):
        self.session = session
        self._session_factory = session_factory
        self._sessions = _ThreadSessions(session_factory) if session_factory else None
        self.cache_dir = cache_dir
        self.refresh = refresh
        self.delay = delay
        self.limiter = limiter or _RateLimiter(delay)
        self.last_request = 0.0

    def _session(self):
        return self._sessions.get() if self._sessions is not None else self.session

    def close(self) -> None:
        if self._sessions is not None:
            self._sessions.close()

    def page(self, report: str, filter_text: str, columns: str, page_number: int) -> dict:
        self.limiter.wait()
        self.last_request = time.monotonic()
        try:
            response = self._session().get(
                API,
                params={
                    "reportName": report, "columns": columns, "filter": filter_text,
                    "pageNumber": page_number, "pageSize": 500,
                    "sortColumns": "SECUCODE,REPORT_DATE,UPDATE_DATE",
                    "sortTypes": "1,1,-1", "source": "WEB", "client": "WEB",
                },
                timeout=(10, 30),
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.ProxyError as exc:
            raise SourceError(f"{report} 第 {page_number} 页代理连接失败，可在网络允许直连时加 --direct。") from exc
        except (requests.RequestException, ValueError) as exc:
            raise SourceError(f"{report} 第 {page_number} 页请求失败：{type(exc).__name__}") from exc

    def fetch(self, report: str, filter_text: str, columns: str = "ALL", force: bool = False) -> list[dict]:
        key = hashlib.sha256(f"{report}|{filter_text}|{columns}".encode()).hexdigest()
        cache = self.cache_dir / f"{key}.json.gz"
        records = cached_records(cache, self.refresh or force)
        if records is not None:
            return records

        records = []
        page_number = 1
        count = pages = 0
        while True:
            payload = self.page(report, filter_text, columns, page_number)
            if not isinstance(payload, dict):
                raise SourceError(f"{report} 返回了未知的响应格式。")
            if page_number == 1 and payload.get("code") == 9201 and payload.get("result") is None:
                break
            if payload.get("success") is not True or not isinstance(payload.get("result"), dict):
                raise SourceError(f"{report} 接口错误：{payload.get('code')} {payload.get('message')}")
            result = payload["result"]
            rows = result.get("data")
            if page_number == 1:
                count, pages = result.get("count"), result.get("pages")
                if not isinstance(count, int) or not isinstance(pages, int) or count < 0 or pages < 0:
                    raise SourceError(f"{report} 返回了无效的分页信息。")
            if (
                not isinstance(rows, list)
                or any(not isinstance(row, dict) or not row.get("SECUCODE") or not row.get("REPORT_DATE")
                       for row in rows)
                or (not rows and count > 0)
                or result.get("count") != count
                or result.get("pages") != pages
            ):
                raise SourceError(f"{report} 分页数据不完整，重新运行可重试。")
            records.extend(rows)
            if page_number >= pages:
                break
            page_number += 1

        if len(records) != count:
            raise SourceError(f"{report} 应有 {count} 条，实际收到 {len(records)} 条。")
        cache_records(cache, records)
        return records


def cached_records(path: Path, refresh: bool) -> list[dict] | None:
    try:
        if not refresh and time.time() - path.stat().st_mtime < CACHE_DAYS * 86400:
            with gzip.open(path, "rt", encoding="utf-8") as stream:
                records = json.load(stream)
            if isinstance(records, list):
                return records
    except FileNotFoundError:
        pass
    except (OSError, ValueError, EOFError):
        LOG.warning("缓存无法读取，重新请求 %s。", path.name)
    return None


def cache_records(path: Path, records: list[dict]):
    with atomic_path(path) as temporary:
        with gzip.open(temporary, "wt", encoding="utf-8", compresslevel=4) as stream:
            json.dump(records, stream, ensure_ascii=False, separators=(",", ":"))


def checkpoint(path, symbol, now):
    """只在中断重跑时复用十分钟内且证券、报告期均一致的批次。"""
    try:
        age = now - path.stat().st_mtime
        rows = cached_records(path,False) if 0 <= age < 600 else None
        if not rows or not all(isinstance(r,dict) and r.get("SECUCODE")==symbol for r in rows):
            return None
        periods = {date.fromisoformat(r["REPORT_DATE"]) for r in rows}
        return rows if len(periods)==len(rows) else None
    except (OSError,TypeError,KeyError,ValueError):
        return None


class Ths:
    def __init__(self, session, cache_dir, refresh, delay, limiter: _RateLimiter | None = None,
                 session_factory=None):
        self.session = session
        self._sessions = _ThreadSessions(session_factory) if session_factory else None
        self.cache_dir = cache_dir / "ths"
        self.refresh = refresh
        self.delay = delay
        self.limiter = limiter or _RateLimiter(delay)
        self.last_request = 0.0
        self.refreshed = set()
        self.refresh_symbols = set()
        self.errors = set()
        self.restart = os.environ.get("VALUATION_RESUME")
        # 同一采集进程内复用整张报表，强刷与普通读取共享同一个键。
        self._tables = OrderedDict()
        # 并发采集时多个工作线程共享本实例，状态读写统一加锁；网络下载不持锁。
        self._lock = threading.RLock()

    def _session(self):
        return self._sessions.get() if self._sessions is not None else self.session

    def close(self) -> None:
        if self._sessions is not None:
            self._sessions.close()

    def fetch(self, symbol: str, table: str, force: bool = False) -> list[dict]:
        key = (symbol, table)
        with self._lock:
            if key in self.errors:
                return []
            refresh = (self.refresh or force or symbol in self.refresh_symbols) and key not in self.refreshed
            if not refresh and key in self._tables:
                self._tables.move_to_end(key)
                return self._tables[key]
        query = THS_TABLES[table]
        cache = self.cache_dir / f"{symbol}-{query}.json.gz"
        records = cached_records(cache, refresh)
        if records is None:
            try:
                resume = Path(self.restart)/cache.name if self.restart else None
                if resume and not self.refresh and symbol not in self.refresh_symbols:
                    records = checkpoint(resume,symbol,time.time())
                if not records:
                    records = self.download(symbol, f"client_stock_{query}")
                    if resume and records:
                        cache_records(resume,records)
            except SourceError as exc:
                LOG.warning("%s %s 同花顺采集失败：%s", symbol, table, exc)
                with self._lock:
                    self.errors.add(key)
                return []
            cache_records(cache, records)
            with self._lock:
                self.refreshed.add(key)
        with self._lock:
            self._tables[key] = records
            self._tables.move_to_end(key)
            if len(self._tables) > 192:
                self._tables.popitem(last=False)
        return records

    def download(self, symbol: str, report: str) -> list[dict]:
        try:
            return self.download_pages(symbol, report, 50, strict=True)
        except ThsPaginationError:
            LOG.info("%s %s 同花顺分页数量有差异，改用 30 条分页核对历史记录。", symbol, report)
            return self.download_pages(symbol, report, 30, strict=False)

    def download_pages(self, symbol: str, report: str, size: int, strict: bool) -> list[dict]:
        code, market = symbol.split(".")
        records = []
        seen = set()
        page = 1
        oldest = None
        expected_total = None
        while True:
            self.limiter.wait()
            self.last_request = time.monotonic()
            try:
                response = self._session().get(
                    THS_API,
                    params={
                        "code": code, "market": THS_MARKETS[market], "id": report,
                        "type": "stock", "page": page, "size": size, "period": 0,
                    },
                    headers={
                        "User-Agent": "Mozilla/5.0",
                        "Referer": "https://basic.10jqka.com.cn/astockpc/astockmain/index.html",
                    },
                    timeout=(10, 30),
                )
                response.raise_for_status()
                payload = response.json()
            except requests.exceptions.ProxyError as exc:
                raise SourceError("代理连接失败，可在网络允许直连时加 --direct。") from exc
            except requests.exceptions.HTTPError as exc:
                raise SourceError(f"第 {page} 页 HTTP {response.status_code}。") from exc
            except (requests.RequestException, ValueError) as exc:
                raise SourceError(f"第 {page} 页请求失败：{type(exc).__name__}") from exc
            if not isinstance(payload, dict):
                raise SourceError("响应格式无法识别。")
            status = payload.get("status_code")
            message = str(payload.get("status_msg", ""))
            if page == 1 and status == -1 and "not exist" in message.lower():
                return []
            result = payload.get("data")
            if status != 0 or not isinstance(result, dict):
                raise SourceError(f"接口返回 {status} {message}。")
            rows = result.get("data")
            total = result.get("total")
            if page == 1:
                expected_total = total
            if (
                not isinstance(total, int) or total < 0 or total != expected_total
                or not isinstance(rows, list)
                or (strict and len(rows) != min(size, max(0, total - (page - 1) * size)))
                or (not strict and (
                    len(rows) > size or (not rows and total > 0)
                    or str(result.get("page")) != str(page) or str(result.get("size")) != str(size)
                ))
            ):
                raise ThsPaginationError(f"第 {page} 页分页数据不完整。")
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get("index_list"), dict):
                    raise SourceError(f"第 {page} 页报表格式无法识别。")
                try:
                    period = date.fromisoformat(row["date"])
                except (KeyError, TypeError, ValueError) as exc:
                    raise SourceError(f"第 {page} 页报告期无法识别。") from exc
                if not strict and period in seen:
                    continue
                if period in seen or (oldest is not None and period >= oldest):
                    raise SourceError(f"第 {page} 页报告期重复或顺序异常。")
                seen.add(period)
                oldest = period
                if period.year >= 2015:
                    amounts = {
                        f"THS_{field}": entry["value"]
                        for field, entry in row["index_list"].items()
                        if isinstance(entry, dict) and number(entry.get("value")) is not None
                    }
                    if amounts:
                        records.append({
                            **amounts,
                            "SECUCODE": symbol, "REPORT_DATE": period.isoformat(),
                            "REPORT_TYPE": row.get("report_name"), "CURRENCY": "CNY",
                            "SOURCE": "同花顺", "SOURCE_REPORT": report,
                        })
            if page * size >= total or (oldest is not None and oldest <= date(2015, 3, 31)):
                return records
            page += 1


def _worker_count(workers) -> int:
    try:
        return max(1, min(8, int(workers)))
    except (TypeError, ValueError):
        return 1


def fetch_verification(
    client: Eastmoney, periods: list[date], codes: list[str] | None, today: date,
    force: bool | None = None, *, workers: int = 1,
) -> tuple[dict, dict]:
    selected = [period.isoformat() for period in periods if period <= today]
    tables: dict[str, dict[tuple[str, str], dict]] = {table: {} for table in TABLES}
    errors = {}
    if not selected:
        return tables, errors
    refresh = refresh_required(periods, today) if force is None else force

    # Market-wide requests use one date per query to keep pagination bounded.
    date_filters = [selected] if codes is not None else [[period] for period in selected]
    batches = [codes[offset:offset + 20] for offset in range(0, len(codes), 20)] if codes else [None]
    query_keys = ["SECUCODE", "SECURITY_NAME_ABBR", "REPORT_DATE", "NOTICE_DATE", "UPDATE_DATE", "CURRENCY", "ORG_TYPE"]
    tasks = []
    for table, variants in TABLES.items():
        fields = [field for name, field in AMOUNTS.values() if name == table]
        for dates in date_filters:
            in_dates = ",".join(f"'{period}'" for period in dates)
            date_filter = f"(REPORT_DATE in ({in_dates}))(SECURITY_TYPE_CODE=\"058001001\")"
            for batch in batches:
                in_codes = ",".join(f'"{code}"' for code in batch or [])
                filter_text = f"{date_filter}(SECUCODE in ({in_codes}))" if batch else date_filter
                for variant in variants:
                    report = f"RPT_F10_FINANCE_{variant}"
                    columns = ",".join(
                        query_keys + (fields[:3] if variant in {"BBALANCE", "SBALANCE", "IBALANCE"} else fields)
                    )
                    tasks.append((table, dates, batch, report, filter_text, columns))

    def query(task):
        table, dates, batch, report, filter_text, columns = task
        try:
            return table, dates, batch, report, None, client.fetch(report, filter_text, columns, force=refresh)
        except SourceError as exc:
            LOG.warning("东方财富核验查询失败：%s", exc)
            return table, dates, batch, report, exc, []

    def merge(result):
        table, dates, batch, report, failure, rows = result
        if failure is not None:
            for period in dates:
                errors[(table, period)] = errors.get((table, period), 0) + 1
            return
        for row in rows:
            try:
                symbol = security_code(row["SECUCODE"])
            except ValueError:
                continue
            period = date_text(row["REPORT_DATE"])
            notice = date_text(row.get("NOTICE_DATE"))
            if period not in dates or (batch and symbol not in batch) or notice > today.isoformat():
                continue
            key = (symbol, period)
            previous = tables[table].get(key)
            if previous is None or row_version(row) > row_version(previous):
                tables[table][key] = {**row, "SECUCODE": symbol, "SOURCE_REPORT": report}

    workers = _worker_count(workers)
    if workers <= 1:
        for task in tasks:
            merge(query(task))
    else:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="em-verify") as pool:
            for result in pool.map(query, tasks):
                merge(result)
    return tables, errors


def _collect_symbol(client, symbol, selected, prior, refresh, prior_fields, standard_fields):
    """采集单只证券的三张报表；只返回本证券的结果，由调用线程合并。"""
    symbol_tables = {table: {} for table in TABLES}
    symbol_baseline = {table: {} for table in TABLES}
    for table in TABLES:
        fields = standard_fields[table]
        for raw in client.fetch(symbol, table, force=refresh):
            period = raw["REPORT_DATE"]
            key = (symbol, period)
            if period in selected:
                symbol_tables[table][key] = {
                    **raw, **{field: raw.get(f"THS_{THS_FIELDS[field]}") for field in fields},
                }
            elif period in prior:
                symbol_baseline[table][key] = {
                    "CURRENCY": raw["CURRENCY"],
                    **{field: raw.get(f"THS_{THS_FIELDS[field]}") for field in prior_fields[table]},
                }
    return symbol_tables, symbol_baseline


def collect_ths(client: Ths, symbols, periods, prior_periods, today, *, workers: int = 1):
    tables = {table: {} for table in TABLES}
    baseline = {table: {} for table in TABLES}
    selected = {period.isoformat() for period in periods if period <= today}
    prior = {period.isoformat() for period in prior_periods}
    if not selected:
        return tables, baseline
    refresh = refresh_required(periods + prior_periods, today)
    prior_fields = {
        "资产负债表": ("TOTAL_PARENT_EQUITY",),
        "利润表": ("TOTAL_OPERATE_INCOME", "PARENT_NETPROFIT"),
        "现金流量表": ("NETCASH_OPERATE",),
    }
    standard_fields = {table: [field for name, field in AMOUNTS.values() if name == table] for table in TABLES}
    symbols = list(symbols)
    workers = _worker_count(workers)

    def merge(index, part):
        part_tables, part_baseline = part
        for table in TABLES:
            tables[table].update(part_tables[table])
            baseline[table].update(part_baseline[table])
        if index % 250 == 0:
            LOG.info("同花顺已处理 %d/%d 个证券代码。", index - 1, len(symbols))

    def collect(symbol):
        return _collect_symbol(client, symbol, selected, prior, refresh, prior_fields, standard_fields)

    if workers <= 1:
        for index, symbol in enumerate(symbols, start=1):
            merge(index, collect(symbol))
    else:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ths") as pool:
            for index, part in enumerate(pool.map(collect, symbols), start=1):
                merge(index, part)
    return tables, baseline


def add_verification_metadata(tables, verification):
    for table, records in tables.items():
        for key, row in records.items():
            match = verification[table].get(key, {})
            metadata = {field: match[field] for field in ("SECURITY_NAME_ABBR", "ORG_TYPE", "NOTICE_DATE") if match.get(field)}
            if metadata:
                row.update(metadata, METADATA_SOURCE="东方财富")


def verification_rows(tables, verification, counts):
    for table, records in tables.items():
        auxiliary = verification[table]
        fields = [(label, field) for label, (name, field) in AMOUNTS.items() if name == table]
        for symbol, period in sorted(records.keys() | auxiliary.keys(), key=lambda key: (key[1], key[0])):
            primary = records.get((symbol, period), {})
            secondary = auxiliary.get((symbol, period), {})
            ths_currency = primary.get("CURRENCY")
            em_currency = secondary.get("CURRENCY")
            for label, field in fields:
                ths_amount, em_amount = number(primary.get(field)), number(secondary.get(field))
                if ths_amount is None and em_amount is None:
                    continue
                difference = None
                if ths_amount is None:
                    status = "仅东方财富有值"
                elif em_amount is None:
                    status = "仅同花顺有值"
                elif not em_currency or ths_currency != em_currency:
                    status = "币种待核对"
                else:
                    difference = ths_amount - em_amount
                    status = "一致" if abs(difference) <= CHECK_TOLERANCE else "差异"
                counts[(period, status)] += 1
                yield {
                    "证券代码": symbol, "报告期": period, "报表": table, "科目": label,
                    "同花顺金额": ths_amount, "同花顺币种": ths_currency,
                    "东方财富金额": em_amount, "东方财富币种": em_currency,
                    "差额(同花顺减东方财富)": difference, "核验状态": status,
                }


def date_text(value) -> str:
    return str(value or "")[:10]


def row_version(row: dict) -> tuple[str, str]:
    return date_text(row.get("UPDATE_DATE")), date_text(row.get("NOTICE_DATE"))


def number(value) -> Decimal | None:
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def subtract(left, right) -> Decimal | None:
    return None if left is None or right is None else left - right


def ratio(numerator, denominator, multiplier=1) -> Decimal | None:
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return round(numerator / denominator * multiplier, 6)


def growth(current, previous) -> Decimal | None:
    return ratio(subtract(current, previous), abs(previous) if previous is not None else None, 100)


def analysis_row(
    symbol: str, period: str, statements: dict[str, dict], previous_year: dict,
    opening: dict, today: date,
) -> dict:
    balance, income, cash = (statements[table] for table in TABLES)
    raw = (income, balance, cash)
    missing = [table for table, row in statements.items() if not row]
    period_date = date.fromisoformat(period)
    if period_date >= today:
        status = "报告期未结束"
    else:
        status = ("三表齐全", "缺少报表", "缺少报表", "未查到报表")[len(missing)]
    currencies = {row["CURRENCY"] for row in raw if row.get("CURRENCY")}
    row = {
        "证券代码": symbol,
        "证券简称": next((item["SECURITY_NAME_ABBR"] for item in raw if item.get("SECURITY_NAME_ABBR")), None),
        "报告期": period,
        "报告类型": PERIODS[(period_date.month, period_date.day)],
        "报表状态": status,
        "缺少报表": "、".join(missing) if period_date <= today else None,
        "资产负债表披露日期": date_text(balance.get("NOTICE_DATE")),
        "利润表披露日期": date_text(income.get("NOTICE_DATE")),
        "现金流量表披露日期": date_text(cash.get("NOTICE_DATE")),
        "公司类型": next((item["ORG_TYPE"] for item in raw if item.get("ORG_TYPE")), None),
        "币种": " / ".join(sorted(currencies)),
        "金额来源": PRIMARY_SOURCE if any(raw) else None,
        "披露日期来源": VERIFICATION_SOURCE if any(item.get("NOTICE_DATE") for item in raw) else None,
    }
    for label, (table, field) in AMOUNTS.items():
        row[label] = number(statements[table].get(field))

    revenue, net, parent, cfo = (row[name] for name in ("营业总收入", "净利润", "归母净利润", "经营现金净流量"))
    sales, cost = row["营业收入"], row["营业成本"]
    equity = row["归母股东权益"]
    balance_currency = balance.get("CURRENCY")
    income_currency = income.get("CURRENCY")
    cash_currency = cash.get("CURRENCY")
    opening_equity = opening.get("equity")
    average_equity = None
    if (
        equity is not None and opening_equity is not None and equity > 0 and opening_equity > 0
        and balance_currency and balance_currency == income_currency == opening.get("balance_currency")
    ):
        average_equity = (equity + opening_equity) / 2
    same_cash_income_currency = bool(cash_currency and cash_currency == income_currency)
    previous_income_comparable = bool(income_currency and income_currency == previous_year.get("income_currency"))
    previous_cash_comparable = bool(cash_currency and cash_currency == previous_year.get("cash_currency"))
    row.update({
        "营收同比(%)": growth(revenue, previous_year.get("revenue")) if previous_income_comparable else None,
        "归母净利润同比(%)": growth(parent, previous_year.get("parent")) if previous_income_comparable else None,
        "经营现金流同比(%)": growth(cfo, previous_year.get("cfo")) if previous_cash_comparable else None,
        "毛利率(%)": ratio(subtract(sales, cost), sales, 100),
        "净利率(%)": ratio(net, revenue, 100),
        "ROE(%)": ratio(parent, average_equity, 100),
        "资产负债率(%)": ratio(row["负债总额"], row["资产总额"], 100),
        "流动比率(倍)": ratio(row["流动资产"], row["流动负债"]),
        "经营现金流/净利润(倍)": ratio(cfo, net) if same_cash_income_currency else None,
        "自由现金流估算": subtract(cfo, row["购建长期资产支出"]),
    })
    return row


def history_from(tables: dict) -> dict:
    history: dict = {}
    sources = {
        "资产负债表": {"equity": "TOTAL_PARENT_EQUITY"},
        "利润表": {"revenue": "TOTAL_OPERATE_INCOME", "parent": "PARENT_NETPROFIT"},
        "现金流量表": {"cfo": "NETCASH_OPERATE"},
    }
    currency_keys = {"资产负债表": "balance_currency", "利润表": "income_currency", "现金流量表": "cash_currency"}
    for table, rows in tables.items():
        for key, record in rows.items():
            entry = history.setdefault(key, {})
            for name, field in sources[table].items():
                entry[name] = number(record.get(field))
            entry[currency_keys[table]] = record.get("CURRENCY")
    return history


def analyzed_rows(tables, periods, codes, previous, today):
    observed = set().union(*(table.keys() for table in tables.values()))
    if codes is not None:
        observed = {(symbol, period.isoformat()) for symbol in codes for period in periods}
    for symbol, period in sorted(observed, key=lambda key: (key[1], key[0])):
        year = int(period[:4])
        statements = {table: rows.get((symbol, period), {}) for table, rows in tables.items()}
        yield analysis_row(
            symbol, period, statements,
            previous.get((symbol, f"{year - 1}{period[4:]}"), {}),
            previous.get((symbol, f"{year - 1}-12-31"), {}),
            today,
        )


def summary_rows(tables, periods, codes, today, ths_failures, verification_errors, check_counts):
    for period in periods:
        keys = [{symbol for symbol, day in rows if day == period.isoformat()} for rows in tables.values()]
        any_report = set.union(*keys)
        complete = set.intersection(*keys)
        total = len(codes) if codes is not None else len(any_report)
        if period >= today:
            status = "报告期未结束"
        elif not any_report:
            status = "来源无记录"
        elif len(complete) < total:
            status = "部分取得"
        else:
            status = "已取得"
        yield {
            "报告期": period.isoformat(), "报告类型": PERIODS[(period.month, period.day)],
            "采集状态": status, "证券数": total,
            **{table: len(symbols) for table, symbols in zip(tables, keys)},
            "三表齐全数": len(complete), "缺表证券数": len(any_report - complete),
            "未查到证券数": total - len(any_report) if codes is not None and period < today else None,
            "同花顺请求失败表数": ths_failures if period < today else None,
            "东方财富核验查询失败数": sum(verification_errors.get((table, period.isoformat()), 0) for table in tables),
            "核验一致项数": check_counts[(period.isoformat(), "一致")],
            "核验差异项数": check_counts[(period.isoformat(), "差异")],
        }


def write_csv(path, fields, rows):
    with atomic_path(path) as temporary:
        with temporary.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)


def run(args, codes, today):
    whitelist = load_missing_whitelist(getattr(args, "missing_whitelist", None))
    workers = _worker_count(getattr(args, "workers", 4))
    with requests.Session() as session, ExitStack() as stack:
        session.trust_env = not args.direct
        retry = Retry(
            total=3, backoff_factor=0.75, status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods={"GET"},
        )

        def make_session():
            worker_session = requests.Session()
            worker_session.trust_env = not args.direct
            worker_session.mount("https://", HTTPAdapter(max_retries=retry))
            return worker_session

        session.mount("https://", HTTPAdapter(max_retries=retry))
        limiter = _RateLimiter(args.delay)
        factory = make_session if workers > 1 else None
        client = Ths(session, args.cache_dir, args.refresh, args.delay, limiter=limiter, session_factory=factory)
        if factory is not None:
            stack.callback(client.close)
        client.refresh_symbols = getattr(args, "refresh_symbols", set())
        verifier = Eastmoney(session, args.cache_dir, args.refresh, args.delay, limiter=limiter, session_factory=factory)
        if factory is not None:
            stack.callback(verifier.close)
        annual = args.period == "annual"
        total_records = 0
        source_errors = False
        gaps = []
        relevant = {}
        for year in range(args.start_year, args.end_year + 1):
            LOG.info("采集 %d 年。", year)
            dates = report_dates(year, annual)
            prior_dates = report_dates(year - 1, annual)
            symbols = codes
            if args.all:
                verification, errors = fetch_verification(verifier, dates, None, today, workers=workers)
                symbols = sorted({symbol for rows in verification.values() for symbol, _ in rows})
                if not symbols and errors:
                    raise SourceError(f"{year} 年无法获取全市场核验范围，可用 --codes-file 提供证券清单。")
            tables, baseline = collect_ths(client, symbols, dates, prior_dates, today, workers=workers)
            previous = history_from(baseline)
            del baseline
            if not args.all:
                verification, errors = fetch_verification(verifier, dates, symbols, today,
                    force=True if year in getattr(args, "refresh_years", ()) else None, workers=workers)
            add_verification_metadata(tables, verification)
            destination = args.output / str(year)
            for table, records in tables.items():
                fields = set().union(*(row.keys() for row in records.values()))
                columns = (*RAW_FIELDS, *sorted(fields.difference(RAW_FIELDS)))
                rows = (records[key] for key in sorted(records, key=lambda key: (key[1], key[0])))
                write_csv(destination / f"{table}.csv", columns, rows)
            write_csv(destination / "财务分析.csv", ANALYSIS_FIELDS, analyzed_rows(tables, dates, codes, previous, today))
            check_counts = Counter()
            write_csv(destination / "数据核验.csv", CHECK_FIELDS, verification_rows(tables, verification, check_counts))
            ths_failures = sum((symbol, table) in client.errors for symbol in symbols for table in TABLES)
            coverage = list(summary_rows(tables, dates, symbols, today, ths_failures, errors, check_counts))
            write_csv(destination / "采集概况.csv", SUMMARY_FIELDS, coverage)
            count = sum(len(rows) for rows in tables.values())
            total_records += count
            gap_symbols = set(symbols or ())
            gap_symbols.update(symbol for records in tables.values() for symbol, _ in records)
            gaps.extend(missing_report_rows(tables, dates, gap_symbols, today))
            relevant.update(scoped_exemptions(whitelist, gap_symbols, dates, today))
            source_errors |= bool(ths_failures or errors)
            del tables, verification, records
            LOG.info("三表核对 · %d 年 · %d 条记录", year, count)
        if total_records == 0:
            LOG.warning("未获取到同花顺报表，详见各年份的采集概况。")
            return 1 if source_errors else 2
        allowed, blocked, stale = audit_missing_reports(gaps, relevant)
        for entry in stale:
            LOG.warning("白名单条目对应报告期已不再缺失，可复核删除：%s %s", entry["证券代码"], entry["报告期"])
        if allowed:
            LOG.info("白名单放行 %d 个缺失报告期；其余缺失报告期仍会阻止发布。", len(allowed))
        if blocked:
            preview = "、".join(
                f"{gap['证券代码']} {gap['报告期']}（{'、'.join(gap['缺少报表'])}）"
                for gap in blocked[:5]
            )
            suffix = " 等" if len(blocked) > 5 else ""
            LOG.error(
                "存在 %d 个未列入白名单的缺失报告期，已阻止发布：%s%s。"
                "如需放行，请逐项登记 采集/数据/报表缺失白名单.csv 并核对依据。",
                len(blocked), preview, suffix,
            )
        if source_errors:
            LOG.warning("部分源请求失败，已导出成功记录和核验状态。")
            return 1
        if blocked:
            return 3
        LOG.info("共导出 %d 条报表记录。输出目录 %s", total_records, args.output.resolve())
        return 0


def parse_args(argv=None, today=None):
    today = today or datetime.now(CLOCK).date()
    parser = argparse.ArgumentParser(description="采集同花顺 A 股合并财务报表，使用东方财富核验。")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--codes", nargs="+", help="证券代码，如 600887 000001 920992.BJ")
    group.add_argument("--codes-file", type=Path, help="UTF-8 代码清单，支持换行、空格或逗号")
    group.add_argument("--all", action="store_true", help="采集来源覆盖的沪深北 A 股记录")
    parser.add_argument("--start-year", type=int, default=MIN_YEAR, help=f"起始年，默认 {MIN_YEAR}")
    parser.add_argument("--end-year", type=int, default=None, help="结束年，默认当前年份")
    parser.add_argument("--period", choices=("all", "annual"), default="all", help="全报告期或仅年报")
    parser.add_argument("--output", type=Path, default=Path("output"), help="输出目录，默认 output")
    parser.add_argument("--cache-dir", type=Path, help="缓存目录，默认输出目录下的 .cache")
    parser.add_argument("--refresh", action="store_true", help="重新请求接口并更新缓存")
    parser.add_argument("--direct", action="store_true", help="直接连接接口，忽略系统代理配置")
    parser.add_argument("--delay", type=float, default=0.2, help="请求启动间隔秒数，默认 0.2")
    parser.add_argument(
        "--workers", type=int, default=4, choices=range(1, 9),
        help="并发请求线程数，1 为串行，默认 4；--delay 仍是全局请求启动间隔",
    )
    parser.add_argument(
        "--missing-whitelist", type=Path, default=DEFAULT_MISSING_WHITELIST,
        help="缺失报表白名单 CSV；未列入的缺失报告期会阻止发布",
    )
    args = parser.parse_args(argv)
    try:
        args.end_year = resolve_year_range(args.start_year, args.end_year, today)[-1]
    except ValueError as exc:
        parser.error(str(exc))
    if not math.isfinite(args.delay) or args.delay < 0:
        parser.error("--delay 须为非负有限数字。")
    if args.cache_dir is None:
        args.cache_dir = args.output / ".cache"

    try:
        if args.codes_file:
            content = args.codes_file.read_text(encoding="utf-8-sig")
            args.codes = re.split(r"[\s,，]+", content.strip())
        codes = None if args.all else sorted({security_code(item) for item in args.codes})
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return args, codes, today


def main(argv=None):
    args, codes, today = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        return run(args, codes, today)
    except (OSError, ValueError, SourceError) as exc:
        LOG.error("%s", exc)
        return 1
    except KeyboardInterrupt:
        LOG.warning("采集已中断。再次运行可复用已保存的缓存。")
        return 130


if __name__ == "__main__":
    sys.exit(main())
