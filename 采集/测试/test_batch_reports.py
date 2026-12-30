"""batch_reports 修复的离线测试：复用判定、更正归档、失败保护、上交所补查。

默认全部离线可跑：状态机里"内容已确认"的旧 PDF 用 PyMuPDF 现场生成的临时中文 PDF；
无 PyMuPDF 的环境只跳过这些生成真实 PDF 的用例，其余（伪 PDF、纯逻辑、SSE 映射）照常运行。
"""

from __future__ import annotations

import json
import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import requests

CODE = Path(__file__).resolve().parents[1] / "代码"
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))

import batch_reports as br  # noqa: E402
import pdf_validation as pv  # noqa: E402
from batch_reports import (  # noqa: E402
    Cninfo,
    Company,
    archive_previous,
    assess_pdf,
    collect_reports,
    merge_prior,
    supplement_sse,
    update_announcement_index,
)

try:
    import pymupdf  # type: ignore
except Exception:  # pragma: no cover - 取决于环境
    pymupdf = None

requires_pymupdf = unittest.skipUnless(pymupdf is not None, "需要 PyMuPDF 生成真实中文 PDF（可选测试）")

CNINFO_CDN = "https://static.cninfo.com.cn/"
SSE_PDF = br.SSE_PDF
SSE_ENDPOINT = "https://query.sse.com.cn/security/stock/queryCompanyBulletin.do"

OLD_FAKE = b"%PDF-" + b"A" * 1200 + b"%%EOF"
NEW_FAKE = b"%PDF-" + b"B" * 1200 + b"%%EOF"


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, payload=None, content=b"", status=200, error=None):
        self._payload = payload
        self._content = content
        self.status_code = status
        self._error = error

    def raise_for_status(self):
        if self._error is not None:
            raise self._error
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=1):
        data = self._content
        for i in range(0, len(data), chunk_size):
            yield data[i:i + chunk_size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSession:
    """按 URL 路由 GET（PDF/上交所）与 POST（巨潮）；记录全部请求。"""

    def __init__(self, get_handler=None, post_handler=None):
        self.gets = []
        self.posts = []
        self.get_handler = get_handler
        self.post_handler = post_handler

    def get(self, url, **kwargs):
        self.gets.append((url, kwargs))
        if self.get_handler is not None:
            result = self.get_handler(url, kwargs)
            if isinstance(result, Exception):
                raise result
            return result
        return FakeResponse(content=b"")

    def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        if self.post_handler is not None:
            result = self.post_handler(url, kwargs)
            if isinstance(result, Exception):
                raise result
            return result
        return FakeResponse(payload={})


def write_pdf(path: Path, lines: list[str]) -> Path:
    """用 PyMuPDF 生成带中文文字层的真实小 PDF（仅测试用）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    page = doc.new_page()
    for index, line in enumerate(lines):
        page.insert_text((72, 72 + 22 * index), line, fontname="china-s", fontsize=13)
    doc.save(str(path))
    doc.close()
    return path


def ann_order(*, title, id="1001", published="2025-04-15", adjunct=None, code="000408"):
    moment = datetime.fromisoformat(published).replace(tzinfo=br.CLOCK)
    return {
        "announcementTitle": title,
        "announcementId": id,
        "announcementTime": int(moment.timestamp() * 1000),
        "adjunctUrl": adjunct or f"{id}.pdf",
        "secCode": code,
    }


def record(company, *, year=2025, kind="一季报", id="1001", published="2025-04-15",
           title="2025年第一季度报告", url=None):
    return {
        "code": company.digits, "symbol": company.symbol, "year": year, "period": kind,
        "title": title, "published": published, "id": id,
        "url": url or f"https://static.cninfo.com.cn/{id}.pdf", "downloaded": True,
    }


def sse_row(kind, title, *, code="600900", published="2024-04-30", path=None):
    path = path or f"/disclosure/listedinfo/announcement/c/new/{published}/{code}_{published.replace('-', '')}_A.pdf"
    return {"BULLETIN_TYPE": kind, "TITLE": title, "SECURITY_CODE": code,
            "SSEDATE": published, "URL": path}


def sse_payload(rows, total=None):
    return {"pageHelp": {"data": rows, "total": len(rows) if total is None else total}}


class FakeSSEClient:
    def __init__(self, result=None, error=None):
        self.result = result or {}
        self.error = error
        self.calls = []

    def sse_reports(self, company, missing, today):
        self.calls.append((company.symbol, set(missing), today))
        if self.error is not None:
            raise self.error
        return {key: value for key, value in self.result.items() if key in missing}


# ---------------------------------------------------------------------------
# 纯逻辑：旧索引合并 / 同一公告判定
# ---------------------------------------------------------------------------


class MergePriorTests(unittest.TestCase):
    def base(self, **over):
        row = {"year": 2024, "period": "年报", "id": "1001", "published": "2024-03-21",
               "title": "2024年年度报告", "url": "https://static.cninfo.com.cn/1001.pdf"}
        row.update(over)
        return row

    def test_newer_revised_announcement_wins(self):
        old = self.base()
        new = self.base(id="1002", published="2024-04-10", title="2024年年度报告（更正后）",
                        url="https://static.cninfo.com.cn/1002.pdf")
        matches = {(2024, "年报"): new}
        merge_prior(matches, [old])
        self.assertEqual(new, matches[(2024, "年报")])

    def test_same_title_older_announcement_does_not_replace_newer_existing(self):
        old = self.base(published="2024-04-20", title="2024年年度报告（更正后）")
        new = self.base(id="0999", published="2024-03-01", title="2024年年度报告（更正后）")
        matches = {(2024, "年报"): new}
        merge_prior(matches, [old])
        self.assertEqual(old, matches[(2024, "年报")])

    def test_same_title_older_non_revised_does_not_replace_newer_old_record(self):
        old = self.base(published="2024-04-20")
        new = self.base(id="1002", published="2024-04-01", url="https://static.cninfo.com.cn/1002.pdf")
        matches = {(2024, "年报"): new}
        merge_prior(matches, [old])
        self.assertEqual(old, matches[(2024, "年报")])

    def test_same_published_date_non_revised_new_does_not_replace_old(self):
        old = self.base(id="1")
        new = self.base(id="999", url="https://static.cninfo.com.cn/999.pdf")
        matches = {(2024, "年报"): new}
        merge_prior(matches, [old])
        self.assertEqual(old, matches[(2024, "年报")])

    def test_same_published_date_revised_new_replaces_non_revised_old(self):
        old = self.base()
        new = self.base(id="1002", title="2024年年度报告（修订版）",
                        url="https://static.cninfo.com.cn/1002.pdf")
        matches = {(2024, "年报"): new}
        merge_prior(matches, [old])
        self.assertEqual(new, matches[(2024, "年报")])

    def test_missing_announcement_keeps_old(self):
        old = self.base()
        matches = {}
        merge_prior(matches, [old])
        self.assertEqual(old, matches[(2024, "年报")])

    def test_same_url_later_published_is_treated_as_newer_disclosure(self):
        old = self.base()
        new = self.base(published="2024-04-15")
        self.assertFalse(br.same_announcement(old, new))
        matches = {(2024, "年报"): new}
        merge_prior(matches, [old])
        self.assertEqual(new, matches[(2024, "年报")])

    def test_same_url_newly_marked_corrected_is_treated_as_newer_disclosure(self):
        old = self.base()
        new = self.base(title="2024年年度报告（更正后）")
        self.assertFalse(br.same_announcement(old, new))
        matches = {(2024, "年报"): new}
        merge_prior(matches, [old])
        self.assertEqual(new, matches[(2024, "年报")])

    def test_same_url_same_date_same_revision_state_is_same_announcement(self):
        old = self.base()
        new = self.base(title="2024 年年度报告")  # 仅空格差异
        self.assertTrue(br.same_announcement(old, new))
        matches = {(2024, "年报"): new}
        merge_prior(matches, [old])
        self.assertEqual(old, matches[(2024, "年报")])


# ---------------------------------------------------------------------------
# 纯逻辑：上交所补查范围 / 失败保护
# ---------------------------------------------------------------------------


class SupplementSSETests(unittest.TestCase):
    def test_zero_matches_still_supplements_all_ended_periods(self):
        company = Company("600900.SH", "长江电力", "电力")
        today = date(2024, 5, 15)
        client = FakeSSEClient(result={
            (2022, "一季报"): {"year": 2022, "period": "一季报", "title": "2022年第一季度报告",
                              "published": "2022-04-29", "id": "a", "url": SSE_PDF + "/disclosure/a.pdf"},
            (2023, "年报"): {"year": 2023, "period": "年报", "title": "2023年年度报告",
                            "published": "2024-04-27", "id": "b", "url": SSE_PDF + "/disclosure/b.pdf"},
        })
        matches, failures = {}, []
        supplement_sse(client, company, matches, 2022, 2023, today, failures)
        self.assertEqual(1, len(client.calls))
        _, missing, _ = client.calls[0]
        self.assertEqual({(y, k) for y in (2022, 2023) for k in br.PERIODS}, missing)
        self.assertEqual({(2022, "一季报"), (2023, "年报")}, set(matches))
        self.assertEqual([], failures)

    def test_early_years_added_when_only_late_year_matched(self):
        company = Company("600900.SH", "长江电力", "电力")
        today = date(2025, 5, 15)
        late = {"year": 2024, "period": "一季报", "title": "2024年第一季度报告",
                "published": "2024-04-30", "id": "x", "url": CNINFO_CDN + "x.pdf"}
        client = FakeSSEClient()
        matches, failures = {(2024, "一季报"): late}, []
        supplement_sse(client, company, matches, 2022, 2024, today, failures)
        missing = client.calls[0][1]
        # 早年 2022/2023 全部缺失；2024 已命中的一季报不重复查；中报/三季报/年报已结束也要查。
        for year in (2022, 2023):
            for kind in br.PERIODS:
                self.assertIn((year, kind), missing)
        self.assertEqual({(2024, "中报"), (2024, "三季报"), (2024, "年报")},
                         {key for key in missing if key[0] == 2024})
        self.assertIn((2024, "一季报"), matches)
        self.assertIs(late, matches[(2024, "一季报")])

    def test_future_periods_not_requested(self):
        company = Company("600900.SH", "长江电力", "电力")
        client = FakeSSEClient()
        missing = []
        supplement_sse(client, company, {}, 2025, 2025, date(2025, 5, 15), missing)
        self.assertEqual({(2025, "一季报")}, client.calls[0][1])

    def test_failure_is_recorded_and_existing_matches_survive(self):
        company = Company("600900.SH", "长江电力", "电力")
        existing = {"year": 2024, "period": "一季报", "title": "2024年第一季度报告",
                    "published": "2024-04-30", "id": "x", "url": CNINFO_CDN + "x.pdf"}
        matches = {(2024, "一季报"): existing}
        failures = []
        client = FakeSSEClient(error=requests.ConnectionError("sse timeout"))
        supplement_sse(client, company, matches, 2023, 2024, date(2025, 5, 15), failures)
        self.assertEqual({(2024, "一季报"): existing}, matches)
        self.assertEqual(1, len(failures))
        self.assertEqual("上交所补查", failures[0]["阶段"])
        self.assertIn("sse timeout", failures[0]["错误"])

    def test_non_sh_company_skipped(self):
        company = Company("000408.SZ", "藏格矿业", "化工")
        client = FakeSSEClient()
        failures = []
        supplement_sse(client, company, {}, 2024, 2024, date(2025, 5, 15), failures)
        self.assertEqual([], client.calls)
        self.assertEqual([], failures)

    def test_candidates_only_fill_missing_and_prefer_higher_rank(self):
        company = Company("600900.SH", "长江电力", "电力")
        current_old = {"year": 2024, "period": "年报", "title": "2024年年度报告",
                       "published": "2024-04-01", "id": "1", "url": "https://static.cninfo.com.cn/1.pdf"}
        better = {"year": 2024, "period": "年报", "title": "2024年年度报告",
                  "published": "2024-04-20", "id": "2", "url": SSE_PDF + "/disclosure/2.pdf"}
        worse = {"year": 2024, "period": "年报", "title": "2024年年度报告",
                 "published": "2024-01-01", "id": "0", "url": SSE_PDF + "/disclosure/0.pdf"}
        matches = {(2024, "年报"): current_old}
        client = FakeSSEClient(result={(2024, "年报"): worse, (2024, "中报"): better})
        failures = []
        supplement_sse(client, company, matches, 2024, 2024, date(2025, 5, 15), failures)
        self.assertIs(current_old, matches[(2024, "年报")])  # 更旧的不替换
        self.assertEqual([], failures)

    def test_existing_match_is_not_requeried_from_sse(self):
        # 上交所补查只针对巨潮缺失的 (年, 类型)：已命中的键不再请求，避免每家公司
        # 每轮都对全部历史报告期扫一遍 SSE；已命中键的更正由巨潮公告检索负责。
        company = Company("600900.SH", "长江电力", "电力")
        old = {"year": 2024, "period": "年报", "title": "2024年年度报告",
               "published": "2024-04-01", "id": "1", "url": SSE_PDF + "/disclosure/1.pdf"}
        newer = {"year": 2024, "period": "年报", "title": "2024年年度报告（更正后）",
                 "published": "2024-04-20", "id": "2", "url": SSE_PDF + "/disclosure/2.pdf"}
        matches = {(2024, "年报"): old}
        client = FakeSSEClient(result={(2024, "年报"): newer})
        supplement_sse(client, company, matches, 2024, 2024, date(2025, 5, 15), [])
        self.assertEqual({(2024, "一季报"), (2024, "中报"), (2024, "三季报")}, client.calls[0][1])
        self.assertIs(old, matches[(2024, "年报")])


# ---------------------------------------------------------------------------
# 真实 Cninfo.sse_reports 解析（假 session 返回真实形状的 JSON）
# ---------------------------------------------------------------------------


class SSEReportsParsingTests(unittest.TestCase):
    def make_client(self, rows):
        session = FakeSession(get_handler=lambda url, kw: FakeResponse(payload=rows))
        client = Cninfo(True, 0)
        client.session = lambda: session
        return client, session

    def test_real_bulletin_types_map_to_period_kinds(self):
        self.assertEqual("一季报", br.SSE_KIND_BY_TYPE["第一季度季报"])
        self.assertEqual("中报", br.SSE_KIND_BY_TYPE["半年报"])
        self.assertEqual("三季报", br.SSE_KIND_BY_TYPE["第三季度季报"])
        self.assertEqual("年报", br.SSE_KIND_BY_TYPE["年报"])
        self.assertNotIn("半年报摘要", br.SSE_KIND_BY_TYPE)
        self.assertNotIn("年报摘要", br.SSE_KIND_BY_TYPE)

    def test_parses_kinds_filters_abstracts_and_other_codes(self):
        company = Company("600900.SH", "长江电力", "电力")
        rows = [
            sse_row("第一季度季报", "长江电力2024年第一季度报告", published="2024-04-30",
                    path="/disclosure/listedinfo/2024/600900_20240430_Q1.pdf"),
            sse_row("半年报", "长江电力2024年半年度报告", published="2024-08-30",
                    path="/disclosure/listedinfo/2024/600900_20240830_H1.pdf"),
            sse_row("第三季度季报", "长江电力2024年第三季度报告", published="2024-10-30",
                    path="/disclosure/listedinfo/2024/600900_20241030_Q3.pdf"),
            sse_row("年报", "长江电力2023年年度报告", published="2024-04-27",
                    path="/disclosure/listedinfo/2024/600900_20240427_A.pdf"),
            sse_row("半年报摘要", "长江电力2024年半年度报告摘要", published="2024-08-30"),
            sse_row("年报摘要", "长江电力2023年年度报告摘要", published="2024-04-27"),
            sse_row("第一季度季报", "长江电力2023年第一季度报告", code="600901", published="2023-04-28"),
            sse_row("年报", "长江电力2024年年度报告", published="2025-05-16"),  # 晚于 today
            sse_row("股东大会决议", "长江电力2024年年度报告相关议案", published="2024-05-20"),
        ]
        missing = {(2023, "年报"), (2023, "一季报"), (2024, "一季报"), (2024, "中报"),
                   (2024, "三季报"), (2024, "年报")}
        client, session = self.make_client(sse_payload(rows))
        chosen = client.sse_reports(company, missing, date(2025, 5, 15))
        self.assertEqual({(2023, "年报"), (2024, "一季报"), (2024, "中报"), (2024, "三季报")}, set(chosen))
        self.assertNotIn((2023, "一季报"), chosen)  # 其他证券代码
        self.assertNotIn((2024, "年报"), chosen)  # 披露日晚于 today
        q1 = chosen[(2024, "一季报")]
        self.assertEqual("长电" and "长江电力2024年第一季度报告", q1["title"])
        self.assertEqual("2024-04-30", q1["published"])
        self.assertEqual(SSE_PDF + "/disclosure/listedinfo/2024/600900_20240430_Q1.pdf", q1["url"])
        self.assertEqual("600900_20240430_Q1", q1["id"])  # 不含 .pdf
        self.assertEqual("600900", q1["code"])
        self.assertEqual("600900.SH", q1["symbol"])
        params = session.gets[0][1]["params"]
        self.assertEqual("600900", params["productId"])
        self.assertEqual("2023-01-01", params["beginDate"])
        self.assertEqual("2025-05-15", params["endDate"])

    def test_prefers_newer_revised_candidate_for_same_key(self):
        company = Company("600900.SH", "长江电力", "电力")
        rows = [
            sse_row("年报", "长江电力2023年年度报告", published="2024-04-27",
                    path="/disclosure/2023_A.pdf"),
            sse_row("年报", "长江电力2023年年度报告（更正后）", published="2024-06-15",
                    path="/disclosure/2023_A_corrected.pdf"),
        ]
        client, _ = self.make_client(sse_payload(rows))
        chosen = client.sse_reports(company, {(2023, "年报")}, date(2025, 5, 15))
        # SSE 标题做 NFKC + 去空白归一（全角括号 → 半角），便于统一的“更正/修订”判定。
        self.assertEqual("长江电力2023年年度报告(更正后)", chosen[(2023, "年报")]["title"])
        self.assertEqual(SSE_PDF + "/disclosure/2023_A_corrected.pdf", chosen[(2023, "年报")]["url"])

    def test_title_without_year_infers_from_disclosure_date(self):
        company = Company("600900.SH", "长江电力", "电力")
        rows = [sse_row("年报", "长江电力年度报告", published="2024-04-27",
                        path="/disclosure/2023_A.pdf")]
        client, _ = self.make_client(sse_payload(rows))
        chosen = client.sse_reports(company, {(2023, "年报")}, date(2025, 5, 15))
        self.assertIn((2023, "年报"), chosen)

    def test_paginates_until_total(self):
        company = Company("600900.SH", "长江电力", "电力")
        page1 = [sse_row("第一季度季报", "长江电力2023年第一季度报告", published="2023-04-28",
                         path="/disclosure/2023_Q1.pdf")]
        page2 = [sse_row("半年报", "长江电力2023年半年度报告", published="2023-08-30",
                         path="/disclosure/2023_H1.pdf")]
        pages = {1: page1, 2: page2}

        def handler(url, kwargs):
            page = kwargs["params"]["pageHelp.pageNo"]
            return FakeResponse(payload=sse_payload(pages.get(page, []), total=2))

        session = FakeSession(get_handler=handler)
        client = Cninfo(True, 0)
        client.session = lambda: session
        chosen = client.sse_reports(company, {(2023, "一季报"), (2023, "中报")}, date(2025, 5, 15))
        self.assertEqual({(2023, "一季报"), (2023, "中报")}, set(chosen))
        self.assertEqual(2, len(session.gets))
        self.assertEqual([1, 2], [kw["params"]["pageHelp.pageNo"] for _, kw in session.gets])

    def test_stops_when_server_repeats_same_page(self):
        company = Company("600900.SH", "长江电力", "电力")
        same = sse_row("第一季度季报", "长江电力2023年第一季度报告", published="2023-04-28",
                       path="/disclosure/2023_Q1.pdf")
        session = FakeSession(get_handler=lambda url, kw: FakeResponse(payload=sse_payload([same], total=100)))
        client = Cninfo(True, 0)
        client.session = lambda: session
        chosen = client.sse_reports(company, {(2023, "一季报")}, date(2025, 5, 15))
        self.assertIn((2023, "一季报"), chosen)
        self.assertEqual(2, len(session.gets))  # 第二页重复 -> 停止，不会无限翻页
        self.assertEqual([1, 2], [kw["params"]["pageHelp.pageNo"] for _, kw in session.gets])

    def test_empty_missing_does_not_call_network(self):
        company = Company("600900.SH", "长江电力", "电力")
        session = FakeSession()
        client = Cninfo(True, 0)
        client.session = lambda: session
        self.assertEqual({}, client.sse_reports(company, set(), date(2025, 5, 15)))
        self.assertEqual([], session.gets)


# ---------------------------------------------------------------------------
# 历史版本归档
# ---------------------------------------------------------------------------


class ArchiveTests(unittest.TestCase):
    def make_target(self, root):
        target = root / "能源" / "600938中国海油" / "2024" / "年报.pdf"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"old-version-content")
        return target

    def test_uses_existing_archive_convention_and_never_overwrites(self):
        with TemporaryDirectory() as tmp:
            target = self.make_target(Path(tmp))
            previous = {"published": "2024-03-21", "id": "1200000001"}
            first = archive_previous(target, previous)
            self.assertEqual(target.parent / "历史披露版本" / "年报_2024-03-21_1200000001.pdf", first)
            self.assertEqual(b"old-version-content", first.read_bytes())

            target.write_bytes(b"second-version-content")
            second = archive_previous(target, previous)
            self.assertEqual(target.parent / "历史披露版本" / "年报_2024-03-21_1200000001-2.pdf", second)
            self.assertEqual(b"second-version-content", second.read_bytes())
            # 第一个备份未被覆盖
            self.assertEqual(b"old-version-content", first.read_bytes())
            self.assertEqual(2, len(list((target.parent / "历史披露版本").glob("*.pdf"))))

    def test_same_content_reuses_existing_backup(self):
        with TemporaryDirectory() as tmp:
            target = self.make_target(Path(tmp))
            previous = {"published": "2024-03-21", "id": "1200000001"}
            first = archive_previous(target, previous)
            again = archive_previous(target, previous)
            self.assertEqual(first, again)
            self.assertEqual(1, len(list((target.parent / "历史披露版本").glob("*.pdf"))))

    def test_preexisting_same_named_file_with_other_content_is_not_overwritten(self):
        with TemporaryDirectory() as tmp:
            target = self.make_target(Path(tmp))
            archive = target.parent / "历史披露版本"
            archive.mkdir()
            existing = archive / "年报_2024-03-21_1200000001.pdf"
            existing.write_bytes(b"some-legacy-backup")
            backup = archive_previous(target, {"published": "2024-03-21", "id": "1200000001"})
            self.assertNotEqual(existing, backup)
            self.assertEqual(b"some-legacy-backup", existing.read_bytes())
            self.assertEqual(b"old-version-content", backup.read_bytes())
            self.assertEqual("年报_2024-03-21_1200000001-2.pdf", backup.name)

    def test_missing_previous_uses_placeholders_and_sanitizes_identifier(self):
        with TemporaryDirectory() as tmp:
            target = self.make_target(Path(tmp))
            backup = archive_previous(target, None)
            self.assertEqual("年报_未知日期_unknown.pdf", backup.name)
            target.write_bytes(b"another")
            backup = archive_previous(target, {"published": "2024-03-21", "id": "abc/def"})
            self.assertEqual("年报_2024-03-21_abc_def.pdf", backup.name)
            self.assertEqual(b"another", backup.read_bytes())


# ---------------------------------------------------------------------------
# assess_pdf 与下载状态机
# ---------------------------------------------------------------------------


class AssessPdfTests(unittest.TestCase):
    def test_bad_structure_is_invalid(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            tiny = root / "tiny.pdf"
            tiny.write_bytes(b"%PDF-1.7 %%EOF")
            self.assertEqual("invalid", assess_pdf(tiny, company="中国海油", year=2024, kind="年报")[0])
            garbage = root / "garbage.pdf"
            garbage.write_bytes(b"not-a-pdf" * 300)
            self.assertEqual("invalid", assess_pdf(garbage, company="中国海油", year=2024, kind="年报")[0])
            missing = root / "missing.pdf"
            self.assertEqual("invalid", assess_pdf(missing, company="中国海油", year=2024, kind="年报")[0])

    def test_hollow_pdf_with_valid_markers_is_unverified_not_invalid(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "hollow.pdf"
            path.write_bytes(OLD_FAKE)
            status, reason, company_status = assess_pdf(path, company="中国海油", year=2024, kind="年报")
            self.assertEqual("unverified", status)
            self.assertEqual("unknown", company_status)
            self.assertIn("无法核对内容", reason)

    @requires_pymupdf
    def test_real_pdf_is_classified(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = write_pdf(root / "good.pdf", ["中国海洋石油有限公司", "2024年年度报告"])
            self.assertEqual("verified", assess_pdf(good, company="中国海油", year=2024, kind="年报", code="600938")[0])
            other = write_pdf(root / "other.pdf", ["长江电力股份有限公司", "2024年年度报告"])
            self.assertEqual("mismatch", assess_pdf(other, company="中国海油", year=2024, kind="年报", code="600938")[0])
            wrong_year = write_pdf(root / "wrong_year.pdf", ["中国海洋石油有限公司", "2023年年度报告"])
            self.assertEqual("mismatch", assess_pdf(wrong_year, company="中国海油", year=2024, kind="年报", code="600938")[0])


@requires_pymupdf
class DownloadStateMachineTests(unittest.TestCase):
    def setUp(self):
        self.company = Company("600938.SH", "中国海油", "能源")
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.target = self.company.year_folder(self.root, 2024) / "年报.pdf"
        self.previous = record(self.company, year=2024, kind="年报", id="1001", published="2024-03-21",
                               title="2024年年度报告", url="https://static.cninfo.com.cn/1001.pdf")
        self.new = record(self.company, year=2024, kind="年报", id="1002", published="2024-04-10",
                          title="2024年年度报告（更正后）", url="https://static.cninfo.com.cn/1002.pdf")

    def tearDown(self):
        self.tmp.cleanup()

    def old_pdf(self, lines=None):
        return write_pdf(self.target, lines or ["中国海洋石油有限公司", "2024年年度报告"])

    def pdf_session(self, content: bytes):
        return FakeSession(get_handler=lambda url, kw: FakeResponse(content=content))

    def make_client(self, session):
        client = Cninfo(False, 0)
        client.session = lambda: session
        return client

    def new_pdf_bytes(self, lines=None):
        path = self.root / "incoming.pdf"
        write_pdf(path, lines or ["中国海洋石油有限公司", "2024年年度报告（更正后）"])
        return path.read_bytes()

    def history_files(self):
        history = self.target.parent / "历史披露版本"
        return sorted(history.glob("*.pdf")) if history.is_dir() else []

    def test_verified_old_without_newer_disclosure_skips_download(self):
        original = self.old_pdf().read_bytes()

        def boom():
            raise AssertionError("不应访问网络")

        client = Cninfo(False, 0)
        client.session = boom
        rec = dict(self.previous)
        rec["title"] = "2024 年年度报告"  # 仅空格差异，仍属同一公告发布
        client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertEqual("verified", rec["content_status"])
        self.assertNotIn("content_warning", rec)
        self.assertEqual(original, self.target.read_bytes())
        self.assertEqual([], self.history_files())

    def test_verified_old_with_previous_and_no_correction_reuses_even_same_url(self):
        self.old_pdf()
        session = self.pdf_session(self.new_pdf_bytes())
        client = self.make_client(session)
        rec = dict(self.previous)
        client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertEqual([], session.gets)
        self.assertEqual("verified", rec["content_status"])

    def test_unverified_legacy_old_is_kept_without_network_but_flagged(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(OLD_FAKE)
        session = FakeSession(get_handler=lambda url, kw: (_ for _ in ()).throw(AssertionError("不应下载")))
        client = self.make_client(session)
        rec = dict(self.previous)
        client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertEqual(OLD_FAKE, self.target.read_bytes())
        self.assertEqual("unverified", rec["content_status"])
        self.assertIn("content_warning", rec)
        self.assertEqual([], session.gets)
        self.assertEqual([], self.history_files())

    def test_revised_announcement_archives_old_and_replaces(self):
        old_bytes = b""
        old_bytes = self.old_pdf().read_bytes()
        new_bytes = self.new_pdf_bytes()
        session = self.pdf_session(new_bytes)
        client = self.make_client(session)
        rec = dict(self.new)
        client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertEqual(new_bytes, self.target.read_bytes())
        self.assertEqual("verified", rec["content_status"])
        self.assertNotIn("content_warning", rec)
        self.assertEqual(["1002.pdf"], [url.rsplit("/", 1)[-1] for url, _ in session.gets])
        files = self.history_files()
        self.assertEqual(1, len(files))
        self.assertEqual("年报_2024-03-21_1001.pdf", files[0].name)
        self.assertEqual(old_bytes, files[0].read_bytes())

    def test_same_url_later_published_replaces_and_archives(self):
        old_bytes = self.old_pdf().read_bytes()
        new_bytes = self.new_pdf_bytes()
        session = self.pdf_session(new_bytes)
        client = self.make_client(session)
        rec = dict(self.new)
        rec.update(url=self.previous["url"], id="1001", published="2024-04-15",
                   title="2024年年度报告")
        self.assertFalse(br.same_announcement(self.previous, rec))
        client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertEqual(1, len(session.gets))
        self.assertEqual(new_bytes, self.target.read_bytes())
        self.assertEqual("verified", rec["content_status"])
        self.assertEqual([old_bytes], [p.read_bytes() for p in self.history_files()])

    def test_same_url_newly_corrected_title_replaces(self):
        self.old_pdf()
        new_bytes = self.new_pdf_bytes()
        session = self.pdf_session(new_bytes)
        client = self.make_client(session)
        rec = dict(self.new)
        rec.update(url=self.previous["url"], id="1001", published="2024-03-21")
        self.assertFalse(br.same_announcement(self.previous, rec))
        client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertEqual(1, len(session.gets))
        self.assertEqual(new_bytes, self.target.read_bytes())
        self.assertEqual(1, len(self.history_files()))

    def test_invalid_structure_old_pdf_redownloaded_even_same_url(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"%PDF-1.7 truncated")  # 旧文件已损坏：不是有效 PDF
        new_bytes = self.new_pdf_bytes(["中国海洋石油有限公司", "2024年年度报告"])
        session = self.pdf_session(new_bytes)
        client = self.make_client(session)
        rec = dict(self.previous)
        self.assertTrue(br.same_announcement(self.previous, rec))
        client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertEqual(1, len(session.gets))
        self.assertEqual(new_bytes, self.target.read_bytes())
        self.assertEqual("verified", rec["content_status"])
        self.assertEqual([], self.history_files())  # 坏旧稿不进正式历史

    def test_mismatched_old_pdf_redownloaded_and_not_archived(self):
        self.old_pdf(["长江电力股份有限公司", "2024年年度报告"])  # 错公司旧稿
        new_bytes = self.new_pdf_bytes(["中国海洋石油有限公司", "2024年年度报告"])
        session = self.pdf_session(new_bytes)
        client = self.make_client(session)
        rec = dict(self.previous)
        client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertEqual(1, len(session.gets))
        self.assertEqual(new_bytes, self.target.read_bytes())
        self.assertEqual("verified", rec["content_status"])
        self.assertEqual([], self.history_files())  # 错稿不作为历史披露版本归档

    def test_wrong_company_download_rejected_and_old_kept(self):
        old_bytes = self.old_pdf().read_bytes()
        wrong = self.new_pdf_bytes(["长江电力股份有限公司", "2024年年度报告（更正后）"])
        session = self.pdf_session(wrong)
        client = self.make_client(session)
        rec = dict(self.new)
        with self.assertRaises(ValueError) as ctx:
            client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertIn("不符", str(ctx.exception))
        self.assertEqual(old_bytes, self.target.read_bytes())
        self.assertEqual([], self.history_files())
        self.assertNotIn("content_status", rec)

    def test_wrong_period_download_rejected_and_old_kept(self):
        old_bytes = self.old_pdf().read_bytes()
        wrong = self.new_pdf_bytes(["中国海洋石油有限公司", "2023年年度报告"])
        session = self.pdf_session(wrong)
        client = self.make_client(session)
        rec = dict(self.new)
        with self.assertRaises(ValueError) as ctx:
            client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertIn("不符", str(ctx.exception))
        self.assertEqual(old_bytes, self.target.read_bytes())
        self.assertEqual([], self.history_files())

    def test_invalid_download_rejected_and_old_kept(self):
        old_bytes = self.old_pdf().read_bytes()
        session = self.pdf_session(b"broken")
        client = self.make_client(session)
        rec = dict(self.new)
        with self.assertRaises(ValueError) as ctx:
            client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertIn("完整性校验", str(ctx.exception))
        self.assertEqual(old_bytes, self.target.read_bytes())
        self.assertEqual([], self.history_files())

    def test_request_failure_keeps_old(self):
        old_bytes = self.old_pdf().read_bytes()
        calls = []

        def fail(url, kw):
            calls.append(url)
            return requests.ConnectionError("network down")

        session = FakeSession(get_handler=fail)
        client = self.make_client(session)
        rec = dict(self.new)
        with patch.object(br.time, "sleep", return_value=None):
            with self.assertRaises(requests.ConnectionError):
                client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertEqual(2, len(calls))  # 仅网络错误重试一次
        self.assertEqual(old_bytes, self.target.read_bytes())
        self.assertEqual([], self.history_files())
        self.assertNotIn("content_status", rec)

    def test_new_unverified_with_unknown_company_rejected_when_old_verified(self):
        old_bytes = self.old_pdf().read_bytes()
        no_company = self.new_pdf_bytes(["目录", "2024年年度报告"])
        session = self.pdf_session(no_company)
        client = self.make_client(session)
        rec = dict(self.new)
        with self.assertRaises(ValueError) as ctx:
            client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertIn("无法确认公司身份", str(ctx.exception))
        self.assertEqual(old_bytes, self.target.read_bytes())
        self.assertEqual([], self.history_files())

    def test_new_unverified_with_matching_company_is_accepted_with_warning(self):
        old_bytes = self.old_pdf().read_bytes()
        company_only = self.new_pdf_bytes(["中国海洋石油有限公司", "目录 管理层讨论与分析"])
        session = self.pdf_session(company_only)
        client = self.make_client(session)
        rec = dict(self.new)
        client.download(rec, self.target, None, self.previous, self.company.name)
        self.assertEqual(company_only, self.target.read_bytes())
        self.assertEqual("unverified", rec["content_status"])
        self.assertIn("content_warning", rec)
        self.assertEqual([old_bytes], [p.read_bytes() for p in self.history_files()])

    def test_reuse_legacy_verified_pdf_without_network(self):
        reuse = self.root / "legacy" / "年报.pdf"
        legacy_bytes = write_pdf(reuse, ["中国海洋石油有限公司", "2024年年度报告"]).read_bytes()

        def boom():
            raise AssertionError("不应访问网络")

        client = Cninfo(False, 0)
        client.session = boom
        rec = dict(self.previous)
        client.download(rec, self.target, reuse, self.previous, self.company.name)
        self.assertEqual(legacy_bytes, self.target.read_bytes())
        self.assertEqual("verified", rec["content_status"])

    def test_reuse_mismatched_pdf_ignored_and_downloaded(self):
        reuse = self.root / "legacy" / "年报.pdf"
        write_pdf(reuse, ["长江电力股份有限公司", "2024年年度报告"])
        new_bytes = self.new_pdf_bytes(["中国海洋石油有限公司", "2024年年度报告"])
        session = self.pdf_session(new_bytes)
        client = self.make_client(session)
        rec = dict(self.previous)
        client.download(rec, self.target, reuse, self.previous, self.company.name)
        self.assertEqual(1, len(session.gets))
        self.assertEqual(new_bytes, self.target.read_bytes())


# ---------------------------------------------------------------------------
# collect_reports 端到端（假 session / patch，离线）
# ---------------------------------------------------------------------------


@requires_pymupdf
class CollectReportsTests(unittest.TestCase):
    def test_no_correction_verified_existing_pdf_skips_network_and_keeps_index(self):
        company = Company("000408.SZ", "藏格矿业", "化工")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "announcements.json"
            old = record(company, year=2025, kind="一季报", id="1001", published="2025-04-15",
                         title="2025年第一季度报告")
            update_announcement_index(index, [old])
            target = company.year_folder(root, 2025) / "一季报.pdf"
            original = write_pdf(target, ["藏格矿业股份有限公司", "2025年第一季度报告"]).read_bytes()
            rows = [ann_order(title="2025年第一季度报告", id="1001", published="2025-04-15",
                              adjunct="1001.pdf", code=company.digits)]
            with patch.object(Cninfo, "organizations", return_value={}), patch.object(
                Cninfo, "search", return_value=rows
            ) as search, patch.object(Cninfo, "session") as session:
                records, errors = collect_reports([company], root, root / "cninfo", 2025, 2025,
                                                  date(2025, 5, 15), True, 0, 1, None, index, False)
            self.assertEqual([], errors)
            self.assertTrue(search.called)
            session.assert_not_called()  # 已下载且验证通过、无更正 -> 不发起任何网络下载
            self.assertEqual(1, len(records))
            self.assertTrue(records[0]["downloaded"])
            self.assertEqual("verified", records[0]["content_status"])
            self.assertEqual(original, target.read_bytes())
            update_announcement_index(index, records)
            stored = json.loads(index.read_text("utf-8"))
            self.assertEqual(1, len(stored))
            self.assertEqual(old["url"], stored[0]["url"])
            self.assertEqual(old["id"], stored[0]["id"])
            self.assertTrue(stored[0]["downloaded"])

    def test_search_failure_keeps_prior_record_and_does_not_overwrite_cache(self):
        company = Company("000408.SZ", "藏格矿业", "化工")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "announcements.json"
            old = record(company, year=2025, kind="一季报", id="1001", published="2025-04-15",
                         title="2025年第一季度报告")
            update_announcement_index(index, [old])
            target = company.year_folder(root, 2025) / "一季报.pdf"
            original = write_pdf(target, ["藏格矿业股份有限公司", "2025年第一季度报告"]).read_bytes()
            cache = root / "cninfo"
            cache.mkdir()
            cache_file = cache / "000408.SZ-2025-2025.json"
            cache_file.write_text("[]", encoding="utf-8")  # 旧缓存不得被失败运行覆盖
            with patch.object(Cninfo, "organizations", return_value={}), patch.object(
                Cninfo, "search", side_effect=requests.ConnectionError("cninfo down")
            ), patch.object(Cninfo, "session") as session, patch.object(br.time, "sleep", return_value=None):
                records, errors = collect_reports([company], root, cache, 2025, 2025,
                                                  date(2025, 5, 15), True, 0, 1, None, index, False)
            self.assertTrue(errors)
            self.assertTrue(all(err["阶段"] == "公告检索" for err in errors))
            session.assert_not_called()  # 旧稿验证通过、沿用 prior -> 不发下载请求
            self.assertEqual(1, len(records))
            self.assertEqual(old["url"], records[0]["url"])
            self.assertTrue(records[0]["downloaded"])
            self.assertEqual(original, target.read_bytes())
            self.assertEqual("[]", cache_file.read_text("utf-8"))
            update_announcement_index(index, records)
            stored = json.loads(index.read_text("utf-8"))
            self.assertEqual(1, len(stored))
            self.assertEqual(old["url"], stored[0]["url"])
            self.assertTrue(stored[0]["downloaded"])

    def test_revision_end_to_end_archives_old_and_replaces(self):
        company = Company("000408.SZ", "藏格矿业", "化工")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "announcements.json"
            old = record(company, year=2024, kind="年报", id="1001", published="2024-04-01",
                         title="2024年年度报告")
            update_announcement_index(index, [old])
            target = company.year_folder(root, 2024) / "年报.pdf"
            old_bytes = write_pdf(target, ["藏格矿业股份有限公司", "2024年年度报告"]).read_bytes()
            incoming = write_pdf(root / "incoming.pdf", ["藏格矿业股份有限公司", "2024年年度报告（更正后）"]).read_bytes()
            rows = [ann_order(title="2024年年度报告（更正后）", id="1002", published="2024-06-20",
                              adjunct="1002.pdf", code=company.digits)]
            fake = FakeSession(post_handler=lambda url, kw: FakeResponse(payload={"totalAnnouncement": 1, "announcements": rows, "hasMore": False}),
                               get_handler=lambda url, kw: FakeResponse(content=incoming))
            with patch.object(Cninfo, "organizations", return_value={}), patch.object(
                Cninfo, "session", lambda self: fake
            ):
                records, errors = collect_reports([company], root, root / "cninfo", 2024, 2024,
                                                  date(2025, 5, 15), True, 0, 1, None, index, False)
            self.assertEqual([], errors)
            self.assertEqual(incoming, target.read_bytes())
            history = target.parent / "历史披露版本"
            backups = sorted(history.glob("*.pdf"))
            self.assertEqual(1, len(backups))
            self.assertEqual("年报_2024-04-01_1001.pdf", backups[0].name)
            self.assertEqual(old_bytes, backups[0].read_bytes())
            old_rec = next(r for r in records if r["year"] == 2024 and r["period"] == "年报")
            self.assertTrue(old_rec["downloaded"])
            self.assertEqual("verified", old_rec["content_status"])
            self.assertEqual("1002", old_rec["id"])
            update_announcement_index(index, records)
            stored = {(r["year"], r["period"]): r for r in json.loads(index.read_text("utf-8"))}
            self.assertEqual("1002", stored[(2024, "年报")]["id"])

    def test_download_failure_keeps_old_pdf_and_old_index(self):
        company = Company("000408.SZ", "藏格矿业", "化工")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "announcements.json"
            old = record(company, year=2024, kind="年报", id="1001", published="2024-04-01",
                         title="2024年年度报告")
            update_announcement_index(index, [old])
            target = company.year_folder(root, 2024) / "年报.pdf"
            old_bytes = write_pdf(target, ["藏格矿业股份有限公司", "2024年年度报告"]).read_bytes()
            rows = [ann_order(title="2024年年度报告（更正后）", id="1002", published="2024-06-20",
                              adjunct="1002.pdf", code=company.digits)]
            fake = FakeSession(post_handler=lambda url, kw: FakeResponse(payload={"totalAnnouncement": 1, "announcements": rows, "hasMore": False}),
                               get_handler=lambda url, kw: FakeResponse(content=b"broken"))
            with patch.object(Cninfo, "organizations", return_value={}), patch.object(
                Cninfo, "session", lambda self: fake
            ):
                records, errors = collect_reports([company], root, root / "cninfo", 2024, 2024,
                                                  date(2025, 5, 15), True, 0, 1, None, index, False)
            self.assertTrue(any(err["阶段"] == "PDF下载" for err in errors))
            self.assertEqual(old_bytes, target.read_bytes())
            self.assertFalse((target.parent / "历史披露版本").exists())
            failed = next(r for r in records if r["year"] == 2024 and r["period"] == "年报")
            self.assertFalse(failed["downloaded"])
            update_announcement_index(index, records)
            stored = json.loads(index.read_text("utf-8"))
            self.assertEqual([old["url"]], [r["url"] for r in stored if r["year"] == 2024 and r["period"] == "年报"])
            self.assertTrue(next(r for r in stored if r["year"] == 2024 and r["period"] == "年报")["downloaded"])

    def test_content_mismatch_download_keeps_old_pdf_and_old_index(self):
        company = Company("000408.SZ", "藏格矿业", "化工")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "announcements.json"
            old = record(company, year=2024, kind="年报", id="1001", published="2024-04-01",
                         title="2024年年度报告")
            update_announcement_index(index, [old])
            target = company.year_folder(root, 2024) / "年报.pdf"
            old_bytes = write_pdf(target, ["藏格矿业股份有限公司", "2024年年度报告"]).read_bytes()
            wrong = write_pdf(root / "wrong.pdf", ["长江电力股份有限公司", "2024年年度报告"]).read_bytes()
            rows = [ann_order(title="2024年年度报告（更正后）", id="1002", published="2024-06-20",
                              adjunct="1002.pdf", code=company.digits)]
            fake = FakeSession(post_handler=lambda url, kw: FakeResponse(payload={"totalAnnouncement": 1, "announcements": rows, "hasMore": False}),
                               get_handler=lambda url, kw: FakeResponse(content=wrong))
            with patch.object(Cninfo, "organizations", return_value={}), patch.object(
                Cninfo, "session", lambda self: fake
            ):
                records, errors = collect_reports([company], root, root / "cninfo", 2024, 2024,
                                                  date(2025, 5, 15), True, 0, 1, None, index, False)
            self.assertTrue(any(err["阶段"] == "PDF下载" and "不符" in err["错误"] for err in errors))
            self.assertEqual(old_bytes, target.read_bytes())
            self.assertFalse((target.parent / "历史披露版本").exists())
            update_announcement_index(index, records)
            stored = json.loads(index.read_text("utf-8"))
            self.assertEqual(old["url"], next(r for r in stored if r["year"] == 2024 and r["period"] == "年报")["url"])

    def test_sse_supplements_early_missing_year_even_when_cninfo_matched_only_late_year(self):
        company = Company("600900.SH", "长江电力", "电力")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "announcements.json"
            old = record(company, year=2024, kind="一季报", id="1001", published="2024-04-30",
                         title="2024年第一季度报告", url=CNINFO_CDN + "1001.pdf")
            update_announcement_index(index, [old])
            target = company.year_folder(root, 2024) / "一季报.pdf"
            write_pdf(target, ["长江电力股份有限公司", "2024年第一季度报告"])
            rows = [ann_order(title="2024年第一季度报告", id="1001", published="2024-04-30",
                              adjunct="1001.pdf", code=company.digits)]
            early = {"symbol": "600900.SH", "code": "600900", "year": 2023, "period": "一季报",
                     "title": "长江电力2023年第一季度报告", "published": "2023-04-28",
                     "url": SSE_PDF + "/disclosure/listedinfo/2023/600900_20230428_Q1.pdf",
                     "id": "600900_20230428_Q1"}
            sse_calls = []
            early_pdf = write_pdf(root / "early.pdf", ["长江电力股份有限公司", "2023年第一季度报告"]).read_bytes()

            def fake_sse(self, company_arg, missing, today):
                sse_calls.append(set(missing))
                return {(2023, "一季报"): dict(early)} if (2023, "一季报") in missing else {}

            def get_handler(url, kw):
                self.assertEqual(early["url"], url)
                return FakeResponse(content=early_pdf)

            fake = FakeSession(post_handler=lambda url, kw: FakeResponse(payload={"totalAnnouncement": 1, "announcements": rows, "hasMore": False}),
                               get_handler=get_handler)
            with patch.object(Cninfo, "organizations", return_value={}), patch.object(
                Cninfo, "sse_reports", fake_sse
            ), patch.object(Cninfo, "session", lambda self: fake):
                records, errors = collect_reports([company], root, root / "cninfo", 2023, 2024,
                                                  date(2025, 5, 15), True, 0, 1, None, index, False)
            self.assertEqual([], errors)
            self.assertEqual(1, len(sse_calls))
            missing = sse_calls[0]
            # 早年 2023 的 4 个类型全部补查（不因巨潮只命中 2024 而漏掉）
            for kind in br.PERIODS:
                self.assertIn((2023, kind), missing)
            # 2024 已命中的一季报不再查；其余已结束类型补查
            self.assertNotIn((2024, "一季报"), missing)
            for kind in ("中报", "三季报", "年报"):
                self.assertIn((2024, kind), missing)
            keys = {(r["year"], r["period"]): r for r in records}
            self.assertIn((2023, "一季报"), keys)
            self.assertTrue(keys[(2023, "一季报")]["downloaded"])
            self.assertEqual(early_pdf, (company.year_folder(root, 2023) / "一季报.pdf").read_bytes())
            # 2024 一季报旧稿验证通过 -> 未重新下载
            self.assertEqual([early["url"]], [url for url, _ in fake.gets])
            update_announcement_index(index, records)
            stored = {(r["year"], r["period"]) for r in json.loads(index.read_text("utf-8"))}
            self.assertIn((2023, "一季报"), stored)

    def test_sse_failure_does_not_break_collect(self):
        company = Company("600900.SH", "长江电力", "电力")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "announcements.json"
            old = record(company, year=2025, kind="一季报", id="1001", published="2025-04-30",
                         title="2025年第一季度报告", url=CNINFO_CDN + "1001.pdf")
            update_announcement_index(index, [old])
            target = company.year_folder(root, 2025) / "一季报.pdf"
            original = write_pdf(target, ["长江电力股份有限公司", "2025年第一季度报告"]).read_bytes()
            rows = [ann_order(title="2025年第一季度报告", id="1001", published="2025-04-30",
                              adjunct="1001.pdf", code=company.digits)]
            with patch.object(Cninfo, "organizations", return_value={}), patch.object(
                Cninfo, "search", return_value=rows
            ), patch.object(Cninfo, "sse_reports", side_effect=requests.ConnectionError("sse down")), patch.object(
                Cninfo, "session"
            ) as session:
                records, errors = collect_reports([company], root, root / "cninfo", 2024, 2025,
                                                  date(2025, 5, 15), True, 0, 1, None, index, False)
            self.assertTrue(any(err["阶段"] == "上交所补查" for err in errors))
            session.assert_not_called()
            self.assertEqual(original, target.read_bytes())
            self.assertEqual(1, len(records))
            self.assertTrue(records[0]["downloaded"])


if __name__ == "__main__":
    unittest.main()
