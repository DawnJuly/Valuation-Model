import csv
import gzip
import io
import json
import os
import re
import sys
import threading
import time
import unittest
from collections import Counter
from contextlib import redirect_stderr
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "代码"))
import ashare_finance as finance
import batch_finance
from batch_reports import Company


WHITELIST_FIELDS = ("证券代码", "公司", "报告期", "缺少报表", "原因", "依据")


def write_whitelist(path, rows):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=WHITELIST_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def whitelist_row(symbol, period, tables="资产负债表、利润表、现金流量表"):
    return {
        "证券代码": symbol,
        "公司": "测试公司",
        "报告期": period,
        "缺少报表": tables,
        "原因": "上市前报告期，来源没有完整三表。",
        "依据": "采集/数据/上市前报告补查.csv",
    }


class YearAndCacheWindowTests(unittest.TestCase):
    def test_default_end_year_is_resolved_at_runtime(self):
        today = date(2031, 1, 2)
        args, _, years = batch_finance.parse_args([], today=today)
        self.assertEqual(args.end_year, 2031)
        self.assertEqual(years, list(range(2016, 2032)))
        args, codes, _ = finance.parse_args(["--all"], today=today)
        self.assertEqual(args.end_year, 2031)
        self.assertIsNone(codes)

    def test_explicit_year_range_is_validated_against_today(self):
        self.assertEqual(finance.resolve_year_range(2016, 2026, date(2026, 12, 23))[-1], 2026)
        self.assertEqual(finance.resolve_year_range(2016, None, date(2027, 1, 2)), list(range(2016, 2028)))
        for start, end in ((2015, 2026), (2017, 2016), (2016, 2027)):
            with self.assertRaises(ValueError):
                finance.resolve_year_range(start, end, date(2026, 12, 23))
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            batch_finance.parse_args(["--end-year", "2027"], today=date(2026, 12, 23))
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            finance.parse_args(["--all", "--end-year", "2027"], today=date(2026, 12, 23))

    def test_disclosure_deadlines_and_grace_window(self):
        self.assertEqual(finance.disclosure_deadline(date(2026, 3, 31)), date(2026, 4, 30))
        self.assertEqual(finance.disclosure_deadline(date(2026, 6, 30)), date(2026, 8, 31))
        self.assertEqual(finance.disclosure_deadline(date(2026, 9, 30)), date(2026, 10, 31))
        self.assertEqual(finance.disclosure_deadline(date(2026, 12, 31)), date(2027, 4, 30))
        self.assertTrue(finance.period_needs_refresh(date(2026, 9, 30), date(2026, 10, 15)))
        self.assertTrue(finance.period_needs_refresh(date(2026, 9, 30), date(2026, 11, 7)))
        self.assertFalse(finance.period_needs_refresh(date(2026, 9, 30), date(2026, 11, 8)))
        self.assertFalse(finance.period_needs_refresh(date(2026, 12, 31), date(2026, 12, 23)))
        self.assertTrue(finance.period_needs_refresh(date(2026, 12, 31), date(2027, 1, 15)))
        self.assertTrue(finance.refresh_required(
            [date(2027, 3, 31), date(2026, 12, 31)], date(2027, 1, 15),
        ))
        self.assertFalse(finance.refresh_required(
            [date(2026, 9, 30), date(2025, 12, 31)], date(2026, 12, 23),
        ))

    def test_collect_ths_forces_active_and_prior_open_periods(self):
        class FakeThs:
            def __init__(self):
                self.calls = []

            def fetch(self, symbol, table, force=False):
                self.calls.append(force)
                return []

        active = FakeThs()
        finance.collect_ths(active, ["600000.SH"], [date(2026, 9, 30)], [date(2025, 9, 30)], date(2026, 10, 15))
        self.assertTrue(active.calls and all(active.calls))
        prior_open = FakeThs()
        finance.collect_ths(prior_open, ["600000.SH"], [date(2027, 3, 31)], [date(2026, 12, 31)], date(2027, 4, 15))
        self.assertTrue(prior_open.calls and all(prior_open.calls))
        sealed = FakeThs()
        finance.collect_ths(sealed, ["600000.SH"], [date(2026, 9, 30)], [date(2025, 9, 30)], date(2026, 12, 23))
        self.assertTrue(sealed.calls and not any(sealed.calls))

    def test_fetch_verification_passes_refresh_window_to_client(self):
        class FakeEastmoney:
            def __init__(self):
                self.forces = []

            def fetch(self, report, filter_text, columns, force=False):
                self.forces.append(force)
                return []

        active = FakeEastmoney()
        finance.fetch_verification(active, [date(2026, 9, 30)], ["600000.SH"], date(2026, 10, 15))
        self.assertTrue(active.forces and all(active.forces))
        sealed = FakeEastmoney()
        finance.fetch_verification(sealed, [date(2026, 9, 30)], ["600000.SH"], date(2026, 12, 1))
        self.assertTrue(sealed.forces and not any(sealed.forces))

    def test_ths_force_bypasses_fresh_cache_then_reuses_just_refreshed_cache(self):
        with TemporaryDirectory() as temp:
            cache_dir = Path(temp)
            cache = cache_dir / "ths" / "600000.SH-debt.json.gz"
            finance.cache_records(cache, [{"REPORT_DATE": "2026-09-30", "OLD": 1}])
            client = finance.Ths(None, cache_dir, refresh=False, delay=0)
            client.download = Mock(return_value=[{"REPORT_DATE": "2026-09-30", "NEW": 1}])
            rows = client.fetch("600000.SH", "资产负债表", force=True)
            self.assertEqual(rows[0]["NEW"], 1)
            self.assertEqual(client.download.call_count, 1)
            with gzip.open(cache, "rt", encoding="utf-8") as stream:
                self.assertEqual(json.load(stream)[0]["NEW"], 1)
            rows = client.fetch("600000.SH", "资产负债表", force=False)
            self.assertEqual(rows[0]["NEW"], 1)
            self.assertEqual(client.download.call_count, 1)

    def test_ths_reuses_fresh_sealed_cache_without_download(self):
        with TemporaryDirectory() as temp:
            cache_dir = Path(temp)
            cache = cache_dir / "ths" / "600000.SH-debt.json.gz"
            finance.cache_records(cache, [{"REPORT_DATE": "2025-12-31", "OLD": 1}])
            client = finance.Ths(None, cache_dir, refresh=False, delay=0)
            client.download = Mock(side_effect=AssertionError("fresh sealed cache should be reused"))
            rows = client.fetch("600000.SH", "资产负债表", force=False)
            self.assertEqual(rows[0]["OLD"], 1)
            client.download.assert_not_called()

    def test_eastmoney_force_bypasses_fresh_cache(self):
        with TemporaryDirectory() as temp:
            client = finance.Eastmoney(None, Path(temp), refresh=False, delay=0)
            payload = {
                "success": True,
                "result": {
                    "count": 1, "pages": 1,
                    "data": [{"SECUCODE": "600000.SH", "REPORT_DATE": "2025-12-31"}],
                },
            }
            client.page = Mock(return_value=payload)
            rows = client.fetch("RPT_TEST", "(REPORT_DATE='2025-12-31')", "ALL", force=True)
            self.assertEqual(rows[0]["SECUCODE"], "600000.SH")
            self.assertEqual(client.page.call_count, 1)
            cached = client.fetch("RPT_TEST", "(REPORT_DATE='2025-12-31')", "ALL", force=False)
            self.assertEqual(cached, rows)
            self.assertEqual(client.page.call_count, 1)
            fresh = finance.Eastmoney(None, Path(temp), refresh=False, delay=0)
            fresh.page = Mock(side_effect=AssertionError("fresh cache should be reused"))
            self.assertEqual(fresh.fetch("RPT_TEST", "(REPORT_DATE='2025-12-31')", "ALL"), rows)
            fresh.page.assert_not_called()


class PublicationSafetyTests(unittest.TestCase):
    def setUp(self):
        self.reference = [Company("600000.SH", "浦发银行", "银行"), Company("600887.SH", "伊利股份", "食品饮料")]
        self.today = date(2026, 12, 23)

    def test_only_full_scope_may_write_existing_output(self):
        self.assertTrue(batch_finance.is_full_scope(
            self.reference, list(range(2016, 2027)), self.today, reference=self.reference,
        ))
        with TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertFalse(batch_finance.is_full_scope(
                self.reference[:1], list(range(2016, 2027)), self.today, reference=self.reference,
            ))
            self.assertFalse(batch_finance.is_full_scope(
                self.reference, list(range(2026, 2027)), self.today, reference=self.reference,
            ))
            batch_finance.ensure_safe_output(root, full_scope=False)
            (root / "existing.txt").write_text("keep", encoding="utf-8")
            with self.assertRaises(ValueError):
                batch_finance.ensure_safe_output(root, full_scope=False)
            batch_finance.ensure_safe_output(root, full_scope=False, allow_partial_overwrite=True)
            batch_finance.ensure_safe_output(root, full_scope=True)

    def test_manifest_is_synced_atomically_only_for_archive_root(self):
        with TemporaryDirectory() as temp:
            temp = Path(temp)
            archive = temp / "archive"
            archive.mkdir()
            source = archive / "采集清单.csv"
            source.write_bytes("\ufeff证券代码,公司\n600000.SH,浦发银行\n".encode("utf-8"))
            canonical = temp / "canonical.csv"
            canonical.write_text("old", encoding="utf-8")
            self.assertTrue(batch_finance.sync_manifest(archive, manifest=canonical, archive=archive))
            self.assertEqual(canonical.read_bytes(), source.read_bytes())
            self.assertFalse(batch_finance.sync_manifest(temp / "other", manifest=canonical, archive=archive))
            self.assertEqual(canonical.read_bytes(), source.read_bytes())
            source.write_bytes("\ufeff证券代码,公司\n600000.SH,更新\n".encode("utf-8"))
            self.assertTrue(batch_finance.sync_manifest(archive, manifest=canonical, archive=archive))
            self.assertEqual(canonical.read_bytes(), source.read_bytes())
            self.assertFalse(list(temp.glob("*.tmp")))
            with self.assertRaises(ValueError):
                batch_finance.sync_manifest(temp / "other", manifest=canonical, archive=temp / "other")

    def test_verification_csvs_are_persisted_outside_temp_stage(self):
        with TemporaryDirectory() as temp:
            temp = Path(temp)
            data_dir = temp / "stage" / "csv"
            for year, text in ((2025, "a"), (2026, "b")):
                folder = data_dir / str(year)
                folder.mkdir(parents=True)
                (folder / "数据核验.csv").write_text(text, encoding="utf-8")
            root = temp / "archive"
            written = batch_finance.persist_verification(data_dir, [2025, 2026], root)
            self.assertEqual([path.name for path in written], ["2025.csv", "2026.csv"])
            self.assertEqual((root / "数据核验" / "2025.csv").read_text(encoding="utf-8"), "a")
            self.assertEqual((root / "数据核验" / "2026.csv").read_text(encoding="utf-8"), "b")
            (root / "数据核验" / "2025.csv").write_text("old", encoding="utf-8")
            batch_finance.persist_verification(data_dir, [2025], root)
            self.assertEqual((root / "数据核验" / "2025.csv").read_text(encoding="utf-8"), "a")
            (data_dir / "2027").mkdir()
            with self.assertRaises(ValueError):
                batch_finance.persist_verification(data_dir, [2025, 2027], root)
            self.assertEqual((root / "数据核验" / "2026.csv").read_text(encoding="utf-8"), "b")

    def test_archive_manifest_uses_repository_relative_pdf_paths(self):
        with TemporaryDirectory() as temp:
            temp = Path(temp)
            archive = temp / "财报"
            company = Company("600000.SH", "浦发银行", "银行")
            pdf = company.year_folder(archive, 2025) / "一季报.pdf"
            pdf.parent.mkdir(parents=True)
            pdf.write_bytes(b"%PDF-1.4\n" + b"x" * 1100 + b"\n%%EOF")
            periods = {
                f"2025-{suffix}": {"status": "三表齐全"}
                for _, suffix, _ in batch_finance.PERIODS.values()
            }
            with patch.object(batch_finance, "ARCHIVE", archive):
                batch_finance.report_summary(
                    [company], [2025], archive,
                    [{
                        "symbol": company.symbol, "year": 2025, "period": "一季报",
                        "title": "2025年第一季度报告", "published": "2025-04-29",
                        "url": "https://example.test/report.pdf", "downloaded": True,
                    }],
                    [], {"companies": [{"symbol": company.symbol, "periods": periods}]}, date(2026, 12, 23),
                )
            with (archive / "采集清单.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            first = next(row for row in rows if row["报告期"] == "2025-03-31")
            self.assertEqual(
                first["文件"],
                str(Path("财报") / "银行" / "600000浦发银行" / "2025" / "一季报.pdf"),
            )

    def test_failed_finance_does_not_persist_or_publish(self):
        with TemporaryDirectory() as temp, patch.object(
            batch_finance, "node_runtime", return_value=(None, None),
        ), patch.object(batch_finance, "collect_reports", return_value=([], [])), patch.object(
            batch_finance.finance, "run", return_value=2,
        ) as run, patch.object(batch_finance, "persist_verification") as persist, patch.object(
            batch_finance, "create_inputs",
        ) as build:
            root = Path(temp)
            self.assertEqual(batch_finance.main(["--output", str(root), "--cache-dir", str(root / "cache")]), 2)
            persist.assert_not_called()
            build.assert_not_called()
            self.assertFalse((root / "数据核验").exists())
            self.assertFalse((root / "采集清单.csv").exists())

    def test_builder_failure_leaves_manifest_and_verification_untouched(self):
        with TemporaryDirectory() as temp, patch.object(
            batch_finance, "node_runtime", return_value=(None, None),
        ), patch.object(batch_finance, "read_companies", return_value=self.reference), patch.object(
            batch_finance, "is_full_scope", return_value=True,
        ), patch.object(batch_finance, "collect_reports", return_value=([], [])), patch.object(
            batch_finance.finance, "run", return_value=0,
        ), patch.object(batch_finance, "create_inputs", return_value={"companies": []}), patch.object(
            batch_finance, "run_builder", side_effect=ValueError("node failed"),
        ), patch.object(batch_finance, "persist_verification") as persist, patch.object(
            batch_finance, "report_summary",
        ) as summary, patch.object(batch_finance, "sync_manifest") as sync, patch.object(
            batch_finance, "publish_workbook",
        ) as publish:
            root = Path(temp)
            (root / "采集清单.csv").write_text("old manifest", encoding="utf-8")
            (root / "数据核验").mkdir()
            (root / "数据核验" / "2025.csv").write_text("old verification", encoding="utf-8")
            self.assertEqual(batch_finance.main(["--output", str(root), "--cache-dir", str(root / "cache")]), 1)
            for mock in (persist, summary, sync, publish):
                mock.assert_not_called()
            self.assertEqual((root / "采集清单.csv").read_text(encoding="utf-8"), "old manifest")
            self.assertEqual(
                (root / "数据核验" / "2025.csv").read_text(encoding="utf-8"), "old verification",
            )

    def test_partial_run_refuses_existing_output_before_network(self):
        with TemporaryDirectory() as temp, patch.object(batch_finance, "collect_reports") as reports, patch.object(
            batch_finance.finance, "run",
        ) as run:
            root = Path(temp)
            (root / "existing.txt").write_text("keep", encoding="utf-8")
            status = batch_finance.main([
                "--output", str(root), "--cache-dir", str(root / "cache"),
                "--start-year", "2025", "--end-year", "2026",
            ])
            self.assertEqual(status, 1)
            reports.assert_not_called()
            run.assert_not_called()
            self.assertEqual((root / "existing.txt").read_text(encoding="utf-8"), "keep")


class MissingReportPolicyTests(unittest.TestCase):
    @staticmethod
    def gap_tables():
        tables = {table: {} for table in finance.TABLES}
        for table in ("利润表", "现金流量表"):
            tables[table][("600000.SH", "2026-06-30")] = {
                "SECURITY_NAME_ABBR": "浦发银行", "CURRENCY": "CNY", "NOTICE_DATE": "2026-08-29",
            }
        return tables

    def test_cli_exposes_explicit_whitelist_default_and_override(self):
        default_args, _, _ = finance.parse_args(["--all"])
        self.assertEqual(default_args.missing_whitelist, finance.DEFAULT_MISSING_WHITELIST)
        self.assertEqual(finance.DEFAULT_MISSING_WHITELIST.name, "报表缺失白名单.csv")
        with TemporaryDirectory() as temp:
            custom = Path(temp) / "custom.csv"
            args, codes, _ = finance.parse_args(["--all", "--missing-whitelist", str(custom)])
            self.assertEqual(args.missing_whitelist, custom)
            self.assertIsNone(codes)
            batch_args, _, _ = batch_finance.parse_args(["--missing-whitelist", str(custom)])
            self.assertEqual(batch_args.missing_whitelist, custom)

    def test_whitelist_loader_validates_rows_and_returns_exact_keys(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "whitelist.csv"
            write_whitelist(path, [whitelist_row("600000.SH", "2026-06-30", "资产负债表")])
            entries = finance.load_missing_whitelist(path)
            self.assertEqual(set(entries), {("600000.SH", "2026-06-30")})
            self.assertEqual(
                set(entries[("600000.SH", "2026-06-30")]["缺少报表"]), {"资产负债表"},
            )

            for field in WHITELIST_FIELDS:
                with self.subTest(missing_column=field):
                    fields = [item for item in WHITELIST_FIELDS if item != field]
                    with path.open("w", encoding="utf-8-sig", newline="") as stream:
                        writer = csv.DictWriter(stream, fieldnames=fields)
                        writer.writeheader()
                        writer.writerow({key: value for key, value in whitelist_row(
                            "600000.SH", "2026-06-30", "资产负债表",
                        ).items() if key != field})
                    with self.assertRaises(ValueError):
                        finance.load_missing_whitelist(path)

            for bad in (
                whitelist_row("600000.SH", "2026-06-30", "其他报表"),
                whitelist_row("600000.SH", "2026-01-01", "资产负债表"),
                whitelist_row("bad-code", "2026-06-30", "资产负债表"),
            ):
                with self.subTest(bad=bad["缺少报表"]):
                    write_whitelist(path, [bad])
                    with self.assertRaises(ValueError):
                        finance.load_missing_whitelist(path)

            write_whitelist(path, [
                whitelist_row("600000.SH", "2026-06-30", "资产负债表"),
                whitelist_row("600000.SH", "2026-06-30", "利润表"),
            ])
            with self.assertRaises(ValueError):
                finance.load_missing_whitelist(path)
            with self.assertRaises((OSError, ValueError)):
                finance.load_missing_whitelist(Path(temp) / "missing.csv")

    def test_gap_detection_only_reports_due_periods_after_grace(self):
        periods = [date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30), date(2026, 12, 31)]
        gaps = finance.missing_report_rows(
            self.gap_tables(), periods, ["600000.SH"], date(2026, 10, 15),
        )
        by_period = {gap["报告期"]: gap for gap in gaps}
        self.assertEqual(set(by_period), {"2026-03-31", "2026-06-30"})
        self.assertEqual(by_period["2026-03-31"]["证券代码"], "600000.SH")
        self.assertEqual(set(by_period["2026-03-31"]["缺少报表"]), set(finance.TABLES))
        self.assertEqual(by_period["2026-06-30"]["缺少报表"], ("资产负债表",))
        self.assertEqual(
            finance.missing_report_rows(self.gap_tables(), periods, ["600000.SH"], date(2026, 11, 8)),
            [
                {"证券代码": "600000.SH", "报告期": "2026-03-31",
                 "缺少报表": tuple(finance.TABLES)},
                {"证券代码": "600000.SH", "报告期": "2026-06-30",
                 "缺少报表": ("资产负债表",)},
                {"证券代码": "600000.SH", "报告期": "2026-09-30",
                 "缺少报表": tuple(finance.TABLES)},
            ],
        )

    def test_unlisted_or_understated_gap_blocks_but_explicit_cover_allows(self):
        gaps = [
            {"证券代码": "600000.SH", "报告期": "2026-03-31",
             "缺少报表": ("资产负债表", "利润表", "现金流量表")},
            {"证券代码": "600000.SH", "报告期": "2026-06-30", "缺少报表": ("资产负债表",)},
        ]
        allowed, blocked, stale = finance.audit_missing_reports(gaps, {})
        self.assertEqual(allowed, [])
        self.assertEqual(blocked, gaps)
        self.assertEqual(stale, [])

        whitelist = {
            ("600000.SH", "2026-03-31"): {
                "公司": "测试公司", "报告期": "2026-03-31",
                "缺少报表": ("资产负债表", "利润表", "现金流量表"),
            },
            ("600000.SH", "2026-06-30"): {
                "公司": "测试公司", "报告期": "2026-06-30",
                "缺少报表": ("资产负债表", "利润表", "现金流量表"),
            },
        }
        allowed, blocked, stale = finance.audit_missing_reports(gaps, whitelist)
        self.assertEqual(allowed, gaps)
        self.assertEqual(blocked, [])
        self.assertEqual(stale, [])

        partial = {
            ("600000.SH", "2026-03-31"): {
                "公司": "测试公司", "报告期": "2026-03-31",
                "缺少报表": ("资产负债表", "利润表"),
            },
        }
        allowed, blocked, stale = finance.audit_missing_reports(gaps, partial)
        self.assertEqual(allowed, [])
        self.assertEqual(blocked, gaps)

        stale_whitelist = {("600000.SH", "2025-12-31"): {
            "公司": "测试公司", "报告期": "2025-12-31", "缺少报表": ("资产负债表",),
        }}
        allowed, blocked, stale = finance.audit_missing_reports(gaps, stale_whitelist)
        self.assertEqual(len(blocked), 2)
        self.assertEqual(stale, [stale_whitelist[("600000.SH", "2025-12-31")]])

    def test_finance_run_blocks_unlisted_missing_and_honours_whitelist(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / "output"
            whitelist = root / "whitelist.csv"
            write_whitelist(whitelist, [])
            args, codes, today = finance.parse_args([
                "--codes", "600000", "--start-year", "2026", "--end-year", "2026",
                "--output", str(output), "--cache-dir", str(root / "cache"),
                "--missing-whitelist", str(whitelist),
            ], today=date(2027, 6, 30))
            with patch.object(finance, "Ths"), patch.object(finance, "Eastmoney"), patch.object(
                finance, "collect_ths", return_value=(self.gap_tables(), {}),
            ), patch.object(finance, "fetch_verification", return_value=(
                {table: {} for table in finance.TABLES}, {},
            )), patch.object(finance, "add_verification_metadata"):
                status = finance.run(args, codes, today)
                self.assertEqual(status, 3)
                rows = [whitelist_row("600000.SH", period) for period in (
                    "2026-03-31", "2026-06-30", "2026-09-30", "2026-12-31",
                )]
                write_whitelist(whitelist, rows[:2])
                self.assertEqual(finance.run(args, codes, today), 3)
                write_whitelist(whitelist, rows)
                self.assertEqual(finance.run(args, codes, today), 0)

    def test_missing_policy_status_stops_publication_and_forwards_whitelist(self):
        reference = [Company("600000.SH", "浦发银行", "银行")]
        with TemporaryDirectory() as temp:
            root = Path(temp)
            whitelist = root / "whitelist.csv"
            write_whitelist(whitelist, [])
            with patch.object(batch_finance, "read_companies", return_value=reference), patch.object(
                batch_finance, "is_full_scope", return_value=True,
            ), patch.object(batch_finance, "node_runtime", return_value=(None, None)), patch.object(
                batch_finance, "collect_reports", return_value=([], []),
            ), patch.object(batch_finance.finance, "run", return_value=3) as run, patch.object(
                batch_finance, "create_inputs",
            ) as build, patch.object(batch_finance, "persist_verification") as persist:
                status = batch_finance.main([
                    "--output", str(root / "output"), "--cache-dir", str(root / "cache"),
                    "--missing-whitelist", str(whitelist),
                ])
            self.assertEqual(status, 3)
            self.assertEqual(run.call_args.args[0].missing_whitelist, whitelist)
            build.assert_not_called()
            persist.assert_not_called()
            self.assertFalse((root / "output" / "采集清单.csv").exists())


class SourcePolicyTests(unittest.TestCase):
    @staticmethod
    def statements():
        return {
            "资产负债表": {
                "SECURITY_NAME_ABBR": "浦发银行", "CURRENCY": "CNY",
                "NOTICE_DATE": "2026-04-29", "TOTAL_ASSETS": "1000", "TOTAL_LIABILITIES": "800",
                "TOTAL_PARENT_EQUITY": "200",
            },
            "利润表": {
                "SECURITY_NAME_ABBR": "浦发银行", "CURRENCY": "CNY",
                "NOTICE_DATE": "2026-04-29", "TOTAL_OPERATE_INCOME": "100",
            },
            "现金流量表": {
                "SECURITY_NAME_ABBR": "浦发银行", "CURRENCY": "CNY",
                "NOTICE_DATE": "2026-04-29", "NETCASH_OPERATE": "10",
            },
        }

    def test_ths_is_amount_source_and_difference_is_only_recorded(self):
        self.assertEqual(finance.PRIMARY_SOURCE, "同花顺")
        self.assertEqual(finance.VERIFICATION_SOURCE, "东方财富")
        tables = {table: {("600000.SH", "2025-12-31"): row}
                  for table, row in self.statements().items()}
        verification = {"资产负债表": {("600000.SH", "2025-12-31"): {
            "SECURITY_NAME_ABBR": "浦发银行", "CURRENCY": "CNY", "NOTICE_DATE": "2026-04-30",
            "TOTAL_ASSETS": "998", "TOTAL_LIABILITIES": "800", "TOTAL_PARENT_EQUITY": "200",
        }}, "利润表": {}, "现金流量表": {}}
        checks = list(finance.verification_rows(tables, verification, Counter()))
        asset = next(row for row in checks if row["报表"] == "资产负债表" and row["科目"] == "资产总额")
        self.assertEqual(asset["核验状态"], "差异")
        self.assertEqual(asset["同花顺金额"], Decimal("1000"))
        self.assertEqual(asset["东方财富金额"], Decimal("998"))
        self.assertEqual(asset["差额(同花顺减东方财富)"], Decimal("2"))
        row = next(finance.analyzed_rows(
            tables, [date(2025, 12, 31)], ["600000.SH"], {}, date(2026, 12, 23),
        ))
        self.assertEqual(row["金额来源"], "同花顺")
        self.assertEqual(row["资产总额"], Decimal("1000"))
        self.assertEqual(row["报表状态"], "三表齐全")

    def test_eastmoney_only_value_never_fills_a_missing_ths_statement(self):
        tables = {
            "资产负债表": {},
            "利润表": {("600000.SH", "2025-12-31"): {
                "SECURITY_NAME_ABBR": "浦发银行", "CURRENCY": "CNY",
                "TOTAL_OPERATE_INCOME": "100",
            }},
            "现金流量表": {("600000.SH", "2025-12-31"): {
                "SECURITY_NAME_ABBR": "浦发银行", "CURRENCY": "CNY", "NETCASH_OPERATE": "10",
            }},
        }
        verification = {
            "资产负债表": {("600000.SH", "2025-12-31"): {
                "CURRENCY": "CNY", "TOTAL_ASSETS": "1000", "TOTAL_LIABILITIES": "800",
                "TOTAL_PARENT_EQUITY": "200",
            }},
            "利润表": {},
            "现金流量表": {},
        }
        row = next(finance.analyzed_rows(
            tables, [date(2025, 12, 31)], ["600000.SH"], {}, date(2026, 12, 23),
        ))
        self.assertEqual(row["报表状态"], "缺少报表")
        self.assertEqual(row["缺少报表"], "资产负债表")
        self.assertIsNone(row["资产总额"])
        self.assertEqual(row["营收同比(%)"], None)
        checks = list(finance.verification_rows(tables, verification, Counter()))
        asset = next(item for item in checks if item["报表"] == "资产负债表" and item["科目"] == "资产总额")
        self.assertEqual(asset["核验状态"], "仅东方财富有值")
        self.assertEqual(asset["同花顺金额"], None)


class ConcurrencyTests(unittest.TestCase):
    def test_rate_limiter_spaces_request_starts_by_delay(self):
        clock = [100.0]
        sleeps = []

        def sleep(seconds):
            sleeps.append(round(seconds, 6))
            clock[0] += seconds

        limiter = finance._RateLimiter(0.2, clock=lambda: clock[0], sleep=sleep)
        limiter.wait()
        limiter.wait()
        limiter.wait()
        self.assertEqual([0.2, 0.2], sleeps)

        free = finance._RateLimiter(0, clock=lambda: clock[0], sleep=lambda s: sleeps.append(s))
        free.wait()
        free.wait()
        self.assertEqual([0.2, 0.2], sleeps)
        self.assertEqual(1, finance._worker_count(0))
        self.assertEqual(8, finance._worker_count(99))
        self.assertEqual(1, finance._worker_count("bad"))

    def test_collect_ths_parallel_matches_serial_and_overlaps_requests(self):
        class FakeThs:
            def __init__(self):
                self.lock = threading.Lock()
                self.active = 0
                self.peak = 0
                self.calls = []

            def fetch(self, symbol, table, force=False):
                with self.lock:
                    self.active += 1
                    self.peak = max(self.peak, self.active)
                    self.calls.append((symbol, table, force))
                try:
                    time.sleep(0.03 if table == "利润表" else 0.01)
                    rows = []
                    for period in ("2025-12-31", "2024-12-31"):
                        row = {"REPORT_DATE": period, "CURRENCY": "CNY"}
                        row.update({
                            f"THS_{field}": f"{symbol}|{table}|{period}|{field}"
                            for field in finance.THS_FIELDS.values()
                        })
                        rows.append(row)
                    return rows
                finally:
                    with self.lock:
                        self.active -= 1

        symbols = [f"60000{index}.SH" for index in range(8)]
        periods = [date(2025, 12, 31)]
        prior = [date(2024, 12, 31)]
        today = date(2026, 12, 23)

        serial_client = FakeThs()
        serial = finance.collect_ths(serial_client, symbols, periods, prior, today, workers=1)
        self.assertEqual(1, serial_client.peak)

        parallel_client = FakeThs()
        parallel = finance.collect_ths(parallel_client, symbols, periods, prior, today, workers=4)
        self.assertEqual(serial, parallel)
        self.assertGreaterEqual(parallel_client.peak, 2)
        self.assertLessEqual(parallel_client.peak, 4)
        self.assertEqual(sorted(serial_client.calls), sorted(parallel_client.calls))

    def test_fetch_verification_parallel_matches_serial_and_aggregates_failures(self):
        class FakeEastmoney:
            def __init__(self, fail_report=None):
                self.fail_report = fail_report
                self.lock = threading.Lock()
                self.active = 0
                self.peak = 0
                self.calls = []

            def fetch(self, report, filter_text, columns, force=False):
                with self.lock:
                    self.active += 1
                    self.peak = max(self.peak, self.active)
                    self.calls.append(report)
                try:
                    time.sleep(0.03)
                    if report == self.fail_report:
                        raise finance.SourceError("模拟核验失败")
                    symbol = re.search(r'SECUCODE in \("([^"]+)"', filter_text).group(1)
                    period = re.search(r"'(\d{4}-\d{2}-\d{2})'", filter_text).group(1)
                    return [{
                        "SECUCODE": symbol, "SECURITY_NAME_ABBR": "测试股份",
                        "REPORT_DATE": period, "NOTICE_DATE": "2026-03-01",
                        "UPDATE_DATE": "2026-04-01", "CURRENCY": "CNY", "ORG_TYPE": "一般企业",
                        "TOTAL_ASSETS": "1000", "TOTAL_LIABILITIES": "800",
                        "TOTAL_PARENT_EQUITY": "200", "TOTAL_CURRENT_ASSETS": "500",
                        "TOTAL_CURRENT_LIAB": "300", "TOTAL_OPERATE_INCOME": "100",
                        "OPERATE_INCOME": "90", "OPERATE_COST": "60", "NETPROFIT": "20",
                        "PARENT_NETPROFIT": "18", "NETCASH_OPERATE": "25",
                        "NETCASH_INVEST": "-5", "NETCASH_FINANCE": "3",
                        "CONSTRUCT_LONG_ASSET": "10",
                    }]
                finally:
                    with self.lock:
                        self.active -= 1

        periods = [date(2025, 12, 31)]
        codes = ["600000.SH", "600001.SH"]
        today = date(2026, 12, 23)
        failed = "RPT_F10_FINANCE_IBALANCE"

        serial_client = FakeEastmoney(failed)
        serial = finance.fetch_verification(
            serial_client, periods, codes, today, force=True, workers=1,
        )
        self.assertEqual(1, serial_client.peak)

        parallel_client = FakeEastmoney(failed)
        parallel = finance.fetch_verification(
            parallel_client, periods, codes, today, force=True, workers=4,
        )
        self.assertEqual(serial, parallel)
        self.assertEqual({("资产负债表", "2025-12-31"): 1}, serial[1])
        self.assertGreaterEqual(parallel_client.peak, 2)
        self.assertLessEqual(parallel_client.peak, 4)
        self.assertEqual(sorted(serial_client.calls), sorted(parallel_client.calls))


if __name__ == "__main__":
    unittest.main()
