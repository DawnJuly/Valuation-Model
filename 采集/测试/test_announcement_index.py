import json
import sys
import unittest
from datetime import date
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "代码"))
import batch_finance
from batch_reports import Cninfo, Company, collect_reports, update_announcement_index


class AnnouncementIndexTests(unittest.TestCase):
    def test_sector_refresh_preserves_other_reports_and_is_repeatable(self):
        first = {"code": "600309", "year": 2025, "period": "年报", "id": "one"}
        other = dict(first, code="600900")
        updated = dict(first, id="two")
        with TemporaryDirectory() as temp:
            path = Path(temp) / "announcements.json"
            update_announcement_index(path, [first, other])
            update_announcement_index(path, [updated])
            update_announcement_index(path, [updated])
            self.assertEqual(json.loads(path.read_text("utf-8")), [updated, other])

class ReportUpdateTests(unittest.TestCase):
    def test_recheck_complete_index_and_skip_unchanged(self):
        company = Company("600900.SH", "长江电力", "电力")
        with TemporaryDirectory() as temp:
            root = Path(temp)
            index = root / "announcements.json"
            old = dict(code=company.digits, symbol=company.symbol, year=2025, period="一季报",
                       title="2025年第一季度报告", published="2025-04-15", id="1",
                       url="https://static.cninfo.com.cn/1.pdf", downloaded=True)
            update_announcement_index(index, [old])
            target = company.year_folder(root, 2025) / "一季报.pdf"
            target.parent.mkdir(parents=True)
            original = b"%PDF-" + b"A"*1200 + b"%%EOF"
            target.write_bytes(original)
            revised = dict(announcementTitle="2025年第一季度报告（更正后）", announcementId="2",
                           announcementTime=1746000000000, adjunctUrl="2.pdf")

            def collect():
                return collect_reports([company], root, root / "cninfo", 2025, 2025,
                                       date(2025, 5, 15), True, 0, 1, None, index, False)

            # 每次运行都要真实查询公告：旧索引完整、巨潮检索为空时，上交所补查仍会
            # 针对缺失的报告期发起（这里 mock 成无新增结果），随后才按旧记录复用已下载 PDF。
            with patch.object(Cninfo, "organizations", return_value={}), patch.object(
                Cninfo, "search", return_value=[]
            ) as search, patch.object(Cninfo, "sse_reports", return_value={}) as sse, patch.object(
                Cninfo, "session"
            ) as session:
                records, errors = collect()
                self.assertFalse(errors)
                self.assertTrue(search.called)
                self.assertTrue(sse.called)
                session.assert_not_called()
                search.return_value = [revised]
                response = session.return_value.get.return_value.__enter__.return_value
                response.iter_content.return_value = [b"broken"]
                records, errors = collect()
                self.assertTrue(errors)
                update_announcement_index(index, records)
                self.assertEqual(json.loads(index.read_text("utf8")), [old])
                self.assertEqual(target.read_bytes(), original)
                latest = original.replace(b"A", b"B")
                response.iter_content.return_value = [latest]
                records, errors = collect()
                self.assertFalse(errors)
                self.assertEqual(target.read_bytes(), latest)
                backup, = (target.parent / "历史披露版本").glob("*.pdf")
                self.assertEqual(backup.read_bytes(), original)
                update_announcement_index(index, records)
                session.reset_mock()
                collect()
                session.assert_not_called()

    def test_failed_finance_stops_publication(self):
        with TemporaryDirectory() as temp, patch.object(batch_finance, "node_runtime", return_value=(None, None)), patch.object(
            batch_finance, "collect_reports", return_value=([], [])
        ), patch.object(batch_finance.finance, "run") as run, patch.object(
            batch_finance, "create_inputs"
        ) as build:
            for status in (1, 2):
                run.return_value = status
                self.assertEqual(batch_finance.main(["--output", temp, "--cache-dir", temp]), status)
                build.assert_not_called()
