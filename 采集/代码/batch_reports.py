"""Download issuer PDFs from CNINFO and keep their disclosure metadata."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import re
import time
import unicodedata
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
from pdf_validation import (
    COMPANY_MATCH,
    STATUS_INVALID,
    STATUS_MISMATCH,
    STATUS_UNVERIFIED,
    STATUS_VERIFIED,
    validate_pdf,
)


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
    r"摘要|英文|英译|翻译|H股|海外|取消|披露|编制|问询|审核|补充(?!后)|差异|说明|审计报告|社会责任|"
    r"可持续|投资者关系|董事会|监事会|股东大会|内控|内部控制|更正公告|修订公告|提示性公告"
)
REPORT_SUFFIX = re.compile(
    r"^(?:报告)?(?:[（(]?(?:全文|正文|修订(?:稿|版|后)?|更正(?:稿|版|后)?|更新(?:后|版)?|"
    r"补充后|修正(?:版|后|稿)?|修订及更新|挂网版|挂网稿|上网版|A股)[）)]?)*$"
)
LOG = logging.getLogger(__name__)

# 上交所 DK 公告接口 BULLETIN_TYPE 的真实取值（2026-12 实测 600690/600030）：
# 第一季度季报 / 半年报 / 第三季度季报 / 年报；另含“半年报摘要”“年报摘要”等，
# 摘要类不在映射内，会被过滤。季报的“报告”写法是历史兼容。
SSE_KIND_BY_TYPE = {
    "第一季度季报": "一季报",
    "第一季度报告": "一季报",
    "半年报": "中报",
    "半年度报告": "中报",
    "第三季度季报": "三季报",
    "第三季度报告": "三季报",
    "年报": "年报",
    "年度报告": "年报",
}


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

    def year_folder(self, root, year):
        """Return the company-year folder shared by A-share and HK reports."""
        return Path(root) / self.sector / self.directory / str(year)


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
        if row.get("downloaded") is False:
            continue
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


def _file_signature(path):
    """用于检测下载期间旧文件是否被外部改动（不比较易变的 atime）。"""
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


def assess_pdf(path, *, company, year, kind, code=""):
    """采集流程使用的 PDF 判定，返回 ``(status, reason, company_status)``。

    * 头/尾/大小不合法 → ``invalid``（旧文件必须重新下载，新下载必须拒绝）；
    * 头/尾正常但解析器完全打不开（极简/非标准旧式 PDF）→ 降级为 ``unverified``，
      由 ``download`` 决定是保留旧稿并告警，还是拒绝替换已确认的旧稿；
    * 其余沿用 ``pdf_validation.validate_pdf`` 的 ``verified/unverified/mismatch``。
    """
    if not is_pdf(path):
        return STATUS_INVALID, "PDF 文件头/尾/大小校验失败", "unknown"
    result = validate_pdf(path, company=company, year=year, kind=kind, code=code)
    if result.status == STATUS_INVALID:
        return STATUS_UNVERIFIED, f"PDF 解析器无法打开，无法核对内容：{result.reason}", "unknown"
    return result.status, result.reason, result.company_status


def archive_previous(target, previous=None):
    """把当前 ``target`` 归档到同目录 ``历史披露版本/``，返回归档路径。

    沿用既有命名 ``{报告类型}_{披露日期}_{公告ID}.pdf``（真实归档 9 处均为此格式）；
    同内容已归档则直接复用，同名但内容不同则追加 ``-2``、``-3``…，绝不覆盖既有版本。
    """
    target = Path(target)
    archive = target.parent / "历史披露版本"
    archive.mkdir(parents=True, exist_ok=True)
    stamp = re.sub(r"[^0-9-]", "", str((previous or {}).get("published", ""))) or "未知日期"
    identifier = re.sub(r"[^a-zA-Z0-9_-]", "_", str((previous or {}).get("id", ""))) or "unknown"
    base = f"{target.stem}_{stamp}_{identifier}"
    current = target.read_bytes()
    serial = 1
    while True:
        backup = archive / (f"{base}.pdf" if serial == 1 else f"{base}-{serial}.pdf")
        if not backup.exists():
            break
        if backup.is_file() and backup.read_bytes() == current:
            return backup
        serial += 1
        if serial > 999:
            raise ValueError(f"历史披露版本重名过多：{archive / base}.pdf")
    with atomic_path(backup) as archived:
        copyfile(target, archived)
    return backup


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
        if not missing:
            return {}
        begin = getattr(self, 'since', None) or date(min(year for year, _ in missing), 1, 1)
        end = today
        chosen = {}
        seen = set()
        page = 1
        page_size = 25
        while True:
            time.sleep(max(0, self.last_query + self.delay - time.monotonic()))
            self.last_query = time.monotonic()
            response = self.session().get(
                "https://query.sse.com.cn/security/stock/queryCompanyBulletin.do",
                params={
                    "isPagination": "true", "productId": company.digits, "securityType": "0101",
                    "reportType2": "DQBG", "reportType": "ALL", "beginDate": begin.isoformat(), "endDate": end.isoformat(),
                    "pageHelp.pageSize": page_size, "pageHelp.pageNo": page,
                    "pageHelp.beginPage": page, "pageHelp.endPage": page,
                },
                headers={"Referer": "https://www.sse.com.cn/", "Origin": "https://www.sse.com.cn"},
                timeout=(10, 35),
            )
            response.raise_for_status()
            listing = response.json()["pageHelp"]
            data = listing.get("data") or []
            progress = False
            for row in data:
                # 服务端忽略 pageSize 时会重复返回前面的行；按公告 URL/日期/标题去重。
                marker = (row.get("URL"), row.get("SSEDATE"), row.get("TITLE"))
                if marker in seen:
                    continue
                seen.add(marker)
                progress = True
                kind = SSE_KIND_BY_TYPE.get(str(row.get("BULLETIN_TYPE") or "").strip())
                raw_title = (row.get("TITLE") or "").strip()
                title = re.sub(r"\s+|<[^>]+>", "", unicodedata.normalize("NFKC", raw_title))
                securities = str(row.get("SECURITY_CODE") or "").strip()
                if not kind or not title or securities != company.digits or EXCLUDED.search(title):
                    continue
                try:
                    published = date.fromisoformat(str(row["SSEDATE"]))
                except (KeyError, TypeError, ValueError):
                    continue
                explicit = re.search(r"(20\d{2})年", title)
                year = int(explicit.group(1)) if explicit else published.year - int(kind == "年报" and published.month <= 6)
                if (year, kind) not in missing or published > today:
                    continue
                relative = str(row.get("URL") or "")
                if not relative.startswith("/disclosure/") or not relative.lower().endswith(".pdf"):
                    continue
                url = SSE_PDF + relative
                key = (year, kind)
                candidate = {
                    "symbol": company.symbol, "code": company.digits, "year": year, "period": kind,
                    "title": title, "published": published.isoformat(), "url": url,
                    "id": Path(relative).stem,
                }
                existing = chosen.get(key)
                if existing is None or report_rank(candidate) > report_rank(existing):
                    chosen[key] = candidate
            total = int(listing.get("total", 0) or 0)
            # 以“已见到的唯一公告条数”判断是否翻完，而不是 page*pageSize：
            # 服务端可能真的按较小页返回（此时 page*pageSize 会过早停），也可能忽略
            # pageSize 一次返回全部（len(seen) 立刻达到 total，只请求一页）。
            if not data or len(seen) >= total:
                return chosen
            if not progress:
                # 服务端忽略了 pageNo 且持续返回同一页时，避免无限翻页。
                return chosen
            page += 1
            if page > 40:  # 防御异常 total 或异常分页，避免无限请求
                return chosen

    def download(self, record, target, reuse, previous=None, company_name=None):
        """下载/复用一份报告 PDF。

        每次运行都要判断旧文件是否还能复用：
          * 文件头/尾/大小无效（``invalid``）或内容错公司/错报告期（``mismatch``）→ 重新下载；
          * 内容 ``verified``（或仅有身份/报告期无法确认的 ``unverified``）且没有比旧记录
            更新的更正文告 → 保留旧稿，不发起下载；
          * 有更新披露 → 下载到临时文件，结构 + 内容校验通过后先把旧稿归档到
            ``历史披露版本/``，再原子替换目标；任何失败都不动旧稿与旧索引。
        """
        target = Path(target)
        name = company_name or record.get("company") or ""
        if not name:
            # 直接调用 download 时没有公司简称：从 "长江电力-2025" 还原。
            match = re.match(r"^(.+)-20\d{2}$", target.parent.name)
            name = match.group(1) if match else ""
        code = str(record.get("code") or "".join(ch for ch in str(record.get("symbol", "")) if ch.isdigit())[:6])
        signature = _file_signature(target) if target.exists() else None
        if target.exists() and not target.is_file():
            raise ValueError(f"目标路径不是普通文件：{target}")
        same_as_previous = previous is not None and same_announcement(previous, record)
        old_digest = (previous or {}).get("content_sha256")
        changed = False
        if target.is_file() and same_as_previous and old_digest:
            changed = pdf_digest(target) != old_digest
            if not changed and previous.get("content_status") == STATUS_VERIFIED:
                record.update(content_status=STATUS_VERIFIED, content_sha256=old_digest)
                return
        if "content_sha256" in record:
            record.pop("content_sha256")
        old_status, old_reason = None, ""
        if target.exists():
            old_status, old_reason, _ = assess_pdf(
                target, company=name, year=record["year"], kind=record["period"], code=code,
            )
        newer = changed or (previous is None and revised(record)) or (previous is not None and not same_as_previous)
        if old_status in (STATUS_VERIFIED, STATUS_UNVERIFIED) and not newer:
            record["content_status"] = old_status
            if old_status == STATUS_VERIFIED:
                record.pop("content_warning", None)
            else:
                record["content_warning"] = old_reason
                LOG.warning("%s %s年%s 已有 PDF 内容无法完全确认，保留原稿并跳过下载：%s",
                            record.get("symbol", ""), record["year"], record["period"], old_reason)
            return
        if not target.exists() and reuse and is_pdf(reuse):
            reuse_status, reuse_reason, _ = assess_pdf(
                reuse, company=name, year=record["year"], kind=record["period"], code=code,
            )
            if reuse_status != STATUS_MISMATCH:
                with atomic_path(target) as temporary:
                    copyfile(reuse, temporary)
                record["content_status"] = reuse_status
                if reuse_status == STATUS_VERIFIED:
                    record.pop("content_warning", None)
                else:
                    record["content_warning"] = reuse_reason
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
                    status, reason, company_status = assess_pdf(
                        temporary, company=name, year=record["year"], kind=record["period"], code=code,
                    )
                    if status == STATUS_MISMATCH:
                        raise ValueError(f"下载内容与公告所示公司/报告期不符，拒绝替换：{reason}")
                    if status == STATUS_UNVERIFIED and name and company_status != COMPANY_MATCH:
                        # 新稿身份未知（无文字层/乱码）：旧稿已确认、无旧稿或旧稿结构损坏时拒绝，
                        # 只有旧稿本身同样无法确认（旧式/非标准 PDF）才允许同级别替换。
                        if old_status != STATUS_UNVERIFIED:
                            raise ValueError(f"下载内容无法确认公司身份，保留旧稿：{reason}")
                    if signature is None:
                        if target.exists():
                            raise ValueError(f"目标文件在下载期间出现：{target}")
                    else:
                        if not target.exists() or _file_signature(target) != signature:
                            raise ValueError(f"下载期间文件发生变化：{target}")
                        if old_status in (STATUS_VERIFIED, STATUS_UNVERIFIED):
                            archived = archive_previous(target, previous)
                            LOG.info("%s 旧稿已归档到 %s", target, archived)
                        else:
                            # 结构损坏或内容错公司/错期的旧稿本身不是有效披露，不进入正式历史。
                            LOG.warning("%s 旧稿判定为 %s，不作为历史版本归档，直接替换。", target, old_status)
                    record["content_status"] = status
                    if status == STATUS_VERIFIED:
                        record.pop("content_warning", None)
                    else:
                        record["content_warning"] = reason
                        LOG.warning("%s %s年%s 新稿内容未能完全确认，已保留并告警：%s",
                                    record.get("symbol", ""), record["year"], record["period"], reason)
                return
            except requests.RequestException:
                if attempt:
                    raise
                time.sleep(2)


def pdf_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def revised(row):
    return bool(re.search(r"更正|修订|修正|更新|补充后", row["title"]))


def same_announcement(old, new):
    """两份记录是否指向同一公告发布：URL、披露日期、是否更正三者都一致。

    只比 URL 不够：同一 URL 若披露日期更晚或标题新增了“更正/修订”，说明公告被
    重新发布过，必须按“有更新披露”处理并重新下载；标题空格/HTML 差异不影响判定。
    """
    return bool(
        old.get("url") == new.get("url")
        and old.get("published") == new.get("published")
        and revised(old) == revised(new)
    )


def report_rank(row):
    return ("正文" not in row["title"], row["published"], revised(row), str(row["id"]))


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
            if published > today.isoformat():
                continue
            if existing is None or report_rank(candidate) > report_rank(existing):
                matches[(year, kind)] = candidate
    return matches


def supplement_sse(client, company, matches, start, end, today, failures):
    """用上交所公告接口补齐巨潮未覆盖的 (年份, 报告类型)。

    补查范围是 [start, end] 内所有“报告期已结束但 matches 里缺失”的组合——即使巨潮
    一条都没命中（matches 为空），或只命中了较晚年份，早年缺失也会补查；不再从首个
    命中日期起算。无论补查成功、失败还是超时，都不破坏已有 matches；失败只记 failures。
    """
    if not company.symbol.endswith(".SH"):
        return
    through = today.isoformat()
    missing = {
        (year, kind)
        for year in range(start, end + 1)
        for kind, (_, suffix, _) in PERIODS.items()
        if f"{year}-{suffix}" <= through and (year, kind) not in matches
    }
    if not missing:
        return
    try:
        candidates = client.sse_reports(company, missing, today)
    except Exception as exc:  # noqa: BLE001 - 补查失败只能降级，不能拖垮已有匹配
        LOG.warning("%s 上交所补查失败（不影响巨潮已有结果）：%s", company.symbol, exc)
        failures.append({"证券代码": company.symbol, "阶段": "上交所补查", "错误": str(exc)})
        return
    for key, candidate in (candidates or {}).items():
        if key not in missing:
            continue
        current = matches.get(key)
        if current is None or report_rank(candidate) > report_rank(current):
            matches[key] = candidate


def merge_prior(matches, prior):
    """把旧索引/清单里的已下载记录合并回 matches，全部基于 report_rank 判断。

    规则（保持原有语义）：
      * 本次没有找到公告 → 沿用旧记录；
      * 与旧记录为同一公告发布（同 URL、同披露日期、同为更正/非更正）→ 沿用旧记录；
      * 同 URL 但披露日期更晚或标题新增“更正/修订” → 视为更新披露，采用新记录；
      * 新公告 rank 不高于旧记录 → 沿用旧记录（同标题但更旧的公告不能替代新稿）；
      * 同日披露且新公告标题没有“更正/修订”等标记 → 沿用旧记录，避免同标题旧稿反客为主。
    """
    for old in prior:
        key = old["year"], old["period"]
        new = matches.get(key)
        if new is None or same_announcement(old, new) or report_rank(new) <= report_rank(old) or (
            new["published"] == old["published"] and not revised(new)
        ):
            matches[key] = old
    return matches


def current_pdf_url(record):
    for origin in ("https://www.sse.com.cn", "https://static.sse.com.cn"):
        if record["url"].startswith(origin + "/disclosure/"):
            return {**record, "url": SSE_PDF + record["url"][len(origin):]}
    return record


def collect_reports(companies, root, cache, start, end, today, direct, delay, workers, reuse_root, reuse_index, refresh,
                    since=None):
    client = Cninfo(direct, delay)
    code_map = {}
    cache = Path(cache)
    if reuse_index is None and (cache.parent / "announcements.json").is_file():
        reuse_index = cache.parent / "announcements.json"
    if reuse_index:
        for item in json.loads(reuse_index.read_text(encoding="utf-8")):
            code_map[(item["code"], item["year"], item["period"])] = current_pdf_url(item)
    # 早期归档仅保留统一清单，使用已下载文件对应的原公告作为比较基准。
    project = Path(__file__).resolve().parents[2]
    manifest = root / "采集清单.csv"
    if not manifest.exists() and root.resolve() == project / "财报":
        manifest = project / "采集/数据/采集清单.csv"
    if manifest.exists():
        with manifest.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if row["PDF状态"] != "已下载" or not row["来源"]:
                    continue
                symbol = row["证券代码"]
                year, kind = int(row["报告期"][:4]), row["报告类型"]
                key = (symbol[:6], year, kind)
                code_map.setdefault(key, current_pdf_url(dict(
                    symbol=symbol, code=symbol[:6], year=year, period=kind,
                    title=row["公告标题"], published=row["披露日期"],
                    url=row["来源"], id=Path(row["来源"]).stem)))
    records, failures = [], []
    through = today.isoformat()
    try:
        organizations = client.organizations()
    except (requests.RequestException, ValueError, KeyError) as exc:
        LOG.warning("巨潮资讯证券清单请求失败，将使用证券代码匹配：%s", exc)
        organizations = {}

    expected = sum(f"{year}-{suffix}" <= through for year in range(start, end+1)
                   for _,suffix,_ in PERIODS.values())
    local_client = local()

    def lookup(company):
        prior = [row for (code,year,_),row in code_map.items()
                 if code == company.digits and start <= year <= end]
        if not hasattr(local_client, "source"):
            local_client.source = Cninfo(direct, delay) if since else client
        source = local_client.source
        source.since = since if prior else None
        begin = source.since.isoformat() if source.since else f"{start}-01-01"
        fallback = {"SH":"gssh0", "SZ":"gssz0", "BJ":"gssz0"}[company.symbol[-2:]] + company.digits
        org = organizations.get(company.digits, fallback)
        matches, errors = {}, []
        try:
            announcements = source.search(company, org, ";".join(CATEGORIES.values()), begin, through)
            matches.update(select_reports(company, announcements, start, end, today))
            # A short window can legitimately contain no disclosure at all.
            retry = [] if source.since else [k for k in PERIODS if not any(t == k for _,t in matches)]
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            LOG.warning("%s 合并公告查询失败，逐报告类别重试：%s", company.symbol, exc)
            retry = list(PERIODS)
        for kind in retry:
            try:
                announcements = source.search(company, org, CATEGORIES[kind], begin, through)
                matches.update(select_reports(company, announcements, start, end, today, (kind,)))
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                errors.append({"证券代码":company.symbol, "报告类型":kind, "阶段":"公告检索", "错误":str(exc)})
                LOG.warning("%s %s 公告检索失败：%s", company.symbol, kind, exc)
                time.sleep(4)
        supplement_sse(source, company, matches, start, end, today, errors)
        merge_prior(matches, prior)
        batch = list(matches.values())
        if not errors:
            save_json(cache / f"{company.symbol}-{start}-{end}.json", batch)
        return company, batch, errors

    # The full historical search retains its serial request pacing.
    with ThreadPoolExecutor(max_workers=4 if since else 1) as pool:
        pending = [pool.submit(lookup, company) for company in companies]
        for i, task in enumerate(as_completed(pending),1):
            company, batch, errors = task.result()
            records.extend(batch)
            failures.extend(errors)
            LOG.info("A 股公告 %d/%d · %s %s，匹配 %d 份，已结束 %d 期", i,len(companies),
                     company.symbol,company.name,len(batch),expected)
    records.sort(key=lambda r:(r["symbol"],r["year"],r["period"]))

    mapping = {company.symbol: company for company in companies}
    def verify(record, target, reuse, previous, name):
        client.download(record, target, reuse, previous, name)
        if target.is_file() and "content_sha256" not in record:
            record["content_sha256"] = pdf_digest(target)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {}
        for record in records:
            company = mapping[record["symbol"]]
            filename = record["period"] + ".pdf"
            target = company.year_folder(root, record["year"]) / filename
            previous = code_map.get((company.digits, record["year"], record["period"]))
            reuse = None
            if reuse_root and previous and previous["url"] == record["url"]:
                current = company.year_folder(reuse_root, record["year"]) / filename
                legacy = reuse_root / company.directory / str(record["year"]) / filename
                reuse = next((path for path in (current, legacy) if path.is_file()), None)
            futures[pool.submit(verify, record, target, reuse, previous, company.name)] = record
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
                LOG.info("A 股原件 %d/%d · 校验与补齐", index, len(futures))
    return records, failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("companies", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--start-year", type=int, default=2016)
    parser.add_argument("--end-year", type=int, default=datetime.now(timezone(timedelta(hours=8))).year)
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
