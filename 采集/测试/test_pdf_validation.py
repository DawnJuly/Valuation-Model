"""pdf_validation 离线单元测试：纯文本分析为主，真实 PDF 生成使用 pymupdf。

真实归档 2018 份 PDF 的扫描不放进默认 unittest（CI 可能没有数据），
只在这里用临时目录现场生成的小 PDF 验证结构/文本提取链路。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CODE = Path(__file__).resolve().parents[1] / "代码"
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))

import pdf_validation as pv  # noqa: E402

import pymupdf  # type: ignore
import pypdf  # type: ignore  # noqa: F401


def assess(text, company="中国海油", year=2024, kind="年报", code="600938"):
    return pv.analyze_text(text, company=company, year=year, kind=kind, code=code)


class PeriodExtractionTests(unittest.TestCase):
    def test_standard_title_variants(self):
        for text in (
            "中国海油2024年年度报告",
            "中国海油 2024 年 年 度 报 告",
            "中国海油２０２４年年度报告",
            "中国海油2024年度报告",
            "中国海油2024年年度报告（更正后）",
            "中国海油2024年年度报告（修订版）",
            "中国海油2024年年度报告全文",
            "2024年年度报告",
            "年度报告2024",
            "Annual Report 2024",
        ):
            with self.subTest(text=text):
                self.assertIn((2024, "年报"), pv.extract_periods(text))

    def test_chinese_numeral_years(self):
        for text in (
            "中国海油二零二四年年度报告",
            "中国海油二〇二四年年度报告",
            "中国海油二○二四年年度报告",
            "中国海油二O二四年年度报告",
            "中国海油二0二四年年度报告",
            "中国海油二二四年年报",
        ):
            with self.subTest(text=text):
                self.assertIn((2024, "年报"), pv.extract_periods(text))

    def test_quarter_and_interim_variants(self):
        cases = {
            "中国海油2024年第一季度报告": (2024, "一季报"),
            "中国海油2024年一季度报告": (2024, "一季报"),
            "中国海油2024年一季报": (2024, "一季报"),
            "中国海油2024年第三季度报告": (2024, "三季报"),
            "中国海油2024年三季报": (2024, "三季报"),
            "中国海油2024年半年度报告": (2024, "中报"),
            "中国海油2024年中期报告": (2024, "中报"),
            "中国海油2024年半年报": (2024, "中报"),
            "中国海油2025年半度报告": (2025, "中报"),  # 真实归档里的漏字写法
            "2024年半年度报告": (2024, "中报"),
            "半年度报告2024": (2024, "中报"),
            "Interim Report 2024": (2024, "中报"),
            "First Quarter Report of 2024": (2024, "一季报"),
            "FirstQuarter2017Report": (2017, "一季报"),
            "2024 Interim Report": (2024, "中报"),
            "2024 Annual Report": (2024, "年报"),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertIn(expected, pv.extract_periods(text))

    def test_semiannual_not_misread_as_annual(self):
        self.assertNotIn((2024, "年报"), pv.extract_periods("中国海油2024年半年度报告"))
        self.assertNotIn((2024, "年报"), pv.extract_periods("中国海油2024年半年报"))
        self.assertNotIn((2024, "年报"), pv.extract_periods("2024年中期报告"))

    def test_report_period_ranges(self):
        cases = {
            "报告期指2022年1月1日至2022年12月31日": (2022, "年报"),
            "报告期指自2024年1月1日起至2024年6月30日": (2024, "中报"),
            "报告期为2023年1月1日至2023年3月31日": (2023, "一季报"),
            "报告期指2023年1月1日至2023年9月30日": (2023, "三季报"),
            "本报告期自2021年1月1日起至2021年12月31日止": (2021, "年报"),
            "报告期、本期指2019年1月1日至2019年6月30日": (2019, "中报"),
            "报告期：2024年1月1日—2024年3月31日": (2024, "一季报"),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual({expected}, pv.extract_report_ranges(text))

    def test_non_report_ranges_rejected(self):
        for text in (
            "报告期内，公司于2019年1月1日至2019年12月31日租赁房产。",
            "公司承诺2024年1月1日至2024年12月31日不减持。",
            "报告期指2024年1月1日至2024年5月15日",
            "报告期指2023年1月1日至2024年12月31日",
        ):
            with self.subTest(text=text):
                self.assertEqual(set(), pv.extract_report_ranges(text))


class CompanyIdentityTests(unittest.TestCase):
    def test_alias_examples_verified(self):
        cases = [
            ("中国海油", "中国海洋石油有限公司 2024年年度报告", 2024, "年报", "600938"),
            ("中国海油", "中國海洋石油有限公司 二零二四年年度報告", 2024, "年报", "600938"),
            ("中国海油", "CNOOC Limited Annual Report 2024", 2024, "年报", "600938"),
            ("邮储银行", "中国邮政储蓄银行股份有限公司2023年年度报告", 2023, "年报", "601658"),
            ("宁沪高速", "江苏宁沪高速公路股份有限公司2024年年度报告", 2024, "年报", "600377"),
            ("东鹏饮料", "东鹏饮料（集团）股份有限公司 2024 年年度报告", 2024, "年报", "605499"),
            ("东鹏饮料", "东鹏饮料(集团)股份有限公司2024年半年度报告", 2024, "中报", "605499"),
            ("海尔智家", "青岛海尔股份有限公司2016年年度报告", 2016, "年报", "600690"),
            ("海尔智家", "Qingdao Haier Co., Ltd. First Quarter Report of 2016", 2016, "一季报", "600690"),
            ("藏格矿业", "藏格控股股份有限公司2019年年度报告", 2019, "年报", "000408"),
            ("国泰海通", "国泰君安证券股份有限公司2023年年度报告", 2023, "年报", "601211"),
            ("电投能源", "露天煤业2023年年度报告", 2023, "年报", "002128"),
            ("新华保险", "新华人寿保险股份有限公司2024年年度报告", 2024, "年报", "601336"),
            ("浦发银行", "上海浦东发展银行股份有限公司2022年年度报告", 2022, "年报", "600000"),
        ]
        for company, text, year, kind, code in cases:
            with self.subTest(company=company, text=text):
                result = pv.analyze_text(text, company=company, year=year, kind=kind, code=code)
                self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)
                self.assertEqual(pv.COMPANY_MATCH, result.company_status)
                self.assertEqual(pv.PERIOD_MATCH, result.period_status)

    def test_spacing_fullwidth_and_punctuation_tolerated(self):
        cases = [
            "中国海油 ２０２４ 年 年 度 报 告",
            "中国海油　2024年年度报告（更正后）",
            "中国海油 2024 年年度报告 (修订版)",
            "中国海油\n2024年\n年度报告",
        ]
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(pv.STATUS_VERIFIED, assess(text).status)

    def test_sec_code_alone_is_sufficient_identity(self):
        result = assess("证券代码：600938  2024年年度报告")
        self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)
        self.assertIn("600938", result.reason)

    def test_duplicated_glyph_text_is_recovered(self):
        # pypdf 对部分 Word 导出 PDF 的重复字符文本（真实归档：22001166年年半半年年度度报报告告）
        result = assess("中国海油 22002244 年年年年度度报报告告")
        self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)

    def test_wrong_company_legal_name_is_mismatch(self):
        result = assess("长江电力股份有限公司 2024年年度报告", company="中国海油", year=2024, kind="年报", code="600938")
        self.assertEqual(pv.STATUS_MISMATCH, result.status)
        self.assertEqual(pv.COMPANY_CONFLICT, result.company_status)
        self.assertEqual(pv.PERIOD_MATCH, result.period_status)

    def test_wrong_company_short_name_label_is_mismatch(self):
        result = assess("证券简称：长江电力 2024年年度报告", company="中国海油", year=2024, kind="年报", code="600938")
        self.assertEqual(pv.STATUS_MISMATCH, result.status)
        self.assertEqual(pv.COMPANY_CONFLICT, result.company_status)

    def test_wrong_sec_code_is_mismatch(self):
        result = assess("证券代码：600900 2024年年度报告", company="中国海油", year=2024, kind="年报", code="600938")
        self.assertEqual(pv.STATUS_MISMATCH, result.status)
        self.assertEqual(pv.COMPANY_CONFLICT, result.company_status)

    def test_subsidiary_or_auditor_legal_names_do_not_conflict(self):
        text = (
            "中国海洋石油有限公司 2024年年度报告\n"
            "审计机构：安永华明会计师事务所（特殊普通合伙）\n"
            "子公司：中海石油（中国）有限公司\n"
            "保荐机构：华泰证券股份有限公司"
        )
        result = assess(text)
        self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)


class PeriodIdentityTests(unittest.TestCase):
    def test_wrong_year_is_mismatch(self):
        result = assess("中国海油2023年年度报告", year=2024, kind="年报")
        self.assertEqual(pv.STATUS_MISMATCH, result.status)
        self.assertEqual(pv.PERIOD_MISMATCH, result.period_status)
        self.assertIn("2023", result.reason)

    def test_wrong_kind_is_mismatch(self):
        result = assess("中国海油2024年半年度报告", year=2024, kind="年报")
        self.assertEqual(pv.STATUS_MISMATCH, result.status)
        self.assertEqual(pv.PERIOD_MISMATCH, result.period_status)

    def test_wrong_quarter_is_mismatch(self):
        result = assess("中国海油2024年第三季度报告", year=2024, kind="一季报")
        self.assertEqual(pv.STATUS_MISMATCH, result.status)

    def test_old_year_mention_does_not_override_current_title(self):
        text = (
            "中国海洋石油有限公司 2024年年度报告\n"
            "本公司于2021年年度报告中披露的石油产量为……\n"
            "2023年半年度报告已更正。"
        )
        result = assess(text, year=2024, kind="年报")
        self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)

    def test_range_only_fallback_for_garbled_cover(self):
        # 封面标题被拆散/图片化时，正文报告期区间仍能确定报告期。
        text = "\n".join(["目 录"] * 3) + "\n中国海油\n报告期指2024年1月1日至2024年6月30日\n"
        result = assess(text, year=2024, kind="中报")
        self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)

    def test_range_contradicts_current_year_is_mismatch(self):
        # 只有区间、且区间年份与期望不符 -> 不能因公司命中就当 verified。
        text = "中国海油\n报告期指2023年1月1日至2023年12月31日\n"
        result = assess(text, year=2024, kind="年报")
        self.assertEqual(pv.STATUS_MISMATCH, result.status)
        self.assertEqual(pv.PERIOD_MISMATCH, result.period_status)

    def test_company_match_but_no_period_is_unverified(self):
        result = assess("中国海油 公司简介 目录 管理层讨论与分析", year=2024, kind="年报")
        self.assertEqual(pv.STATUS_UNVERIFIED, result.status)
        self.assertEqual(pv.COMPANY_MATCH, result.company_status)
        self.assertEqual(pv.PERIOD_UNKNOWN, result.period_status)
        self.assertFalse(result.status == pv.STATUS_VERIFIED)

    def test_no_company_and_no_period_is_unverified(self):
        result = assess("目录 第一节 重要提示 第二节 公司简介")
        self.assertEqual(pv.STATUS_UNVERIFIED, result.status)
        self.assertEqual(pv.COMPANY_UNKNOWN, result.company_status)
        self.assertEqual(pv.PERIOD_UNKNOWN, result.period_status)

    def test_empty_text_is_unverified(self):
        result = assess("")
        self.assertEqual(pv.STATUS_UNVERIFIED, result.status)

    def test_unknown_kind_raises(self):
        with self.assertRaises(ValueError):
            pv.analyze_text("中国海油2024年年度报告", company="中国海油", year=2024, kind="季报")


class MetadataTitleFallbackTests(unittest.TestCase):
    """PDF 元数据标题只作兜底弱证据：正文 unverified 时才看，正文/标题冲突从严。

    用 pypdf 生成结构有效但无文字层的空白 PDF，再注入正文提取器模拟"文字层
    按栏错位"；不需要 PyMuPDF，也不依赖真实归档数据。
    """

    BROKER_TITLE = "Microsoft Word - 601688_20170826_2_华泰证券2017年半年度报告全文"
    BROKER_TITLE_HEX = '<' + BROKER_TITLE.encode('gb18030').hex().upper() + '>'

    def make_blank_pdf(self, root: Path, title: str | None, name: str = "meta.pdf") -> Path:
        from pypdf import PdfWriter

        writer = PdfWriter()
        for _ in range(6):
            writer.add_blank_page(width=300, height=300)
        if title is not None:
            writer.add_metadata({"/Title": title})
        path = root / name
        with path.open("wb") as fh:
            writer.write(fh)
        return path

    def test_decode_pdf_title_hex_utf16be_and_plain(self):
        self.assertEqual(self.BROKER_TITLE, pv.decode_pdf_title(self.BROKER_TITLE_HEX))
        self.assertEqual("中国海油2024年年度报告", pv.decode_pdf_title("中国海油2024年年度报告"))
        self.assertEqual("中国海油2024年年度报告", pv.decode_pdf_title("中国海油2024年年度报告".encode("utf-16")))
        self.assertEqual("", pv.decode_pdf_title(None))
        self.assertEqual("", pv.decode_pdf_title(""))

    def test_garbled_body_promoted_by_metadata_title(self):
        garble = "华泰证券\n本半年度报告\n本公司2017年\n第一节 释义"
        body = assess(garble, company="华泰证券", year=2017, kind="中报", code="601688")
        self.assertEqual(pv.STATUS_UNVERIFIED, body.status, body.reason)
        self.assertEqual(pv.COMPANY_MATCH, body.company_status)
        self.assertEqual(pv.PERIOD_UNKNOWN, body.period_status)

        with tempfile.TemporaryDirectory() as tmp:
            path = self.make_blank_pdf(Path(tmp), None)
            result = pv.validate_pdf(
                path,
                company="华泰证券", year=2017, kind="中报", code="601688",
                text_extractor=lambda p, n: [garble] * min(n, 2),
                title_extractor=lambda p: self.BROKER_TITLE,
            )
            self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)
            self.assertIn("元数据标题", result.reason)
            self.assertEqual(pv.COMPANY_MATCH, result.company_status)
            self.assertEqual(pv.PERIOD_MATCH, result.period_status)
            self.assertIn((2017, "中报"), result.matched_pairs)

    def test_real_pdf_metadata_title_read_without_injection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.make_blank_pdf(Path(tmp), "中国海油2024年年度报告")
            self.assertGreaterEqual(path.stat().st_size, pv.MIN_PDF_BYTES)
            self.assertEqual("中国海油2024年年度报告", pv.extract_pdf_title(path))
            result = pv.validate_pdf(path, company="中国海油", year=2024, kind="年报", code="600938")
            self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)
            self.assertIn("元数据标题", result.reason)
            self.assertIn(result.backend, ("fitz", "pypdf"))

    def test_body_mismatch_beats_metadata_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.make_blank_pdf(Path(tmp), "中国海油2024年年度报告")
            result = pv.validate_pdf(
                path,
                company="中国海油", year=2024, kind="年报", code="600938",
                text_extractor=lambda p, n: ["长江电力股份有限公司 2024年年度报告"],
                title_extractor=lambda p: "中国海油2024年年度报告",
            )
            self.assertEqual(pv.STATUS_MISMATCH, result.status, result.reason)
            self.assertEqual(pv.COMPANY_CONFLICT, result.company_status)
            self.assertNotIn("元数据标题", result.reason)

    def test_metadata_title_wrong_period_forces_mismatch_when_body_unverified(self):
        garble = "中国海油\n公司简介 目录 管理层讨论与分析"
        with tempfile.TemporaryDirectory() as tmp:
            path = self.make_blank_pdf(Path(tmp), None)
            result = pv.validate_pdf(
                path,
                company="中国海油", year=2024, kind="年报", code="600938",
                text_extractor=lambda p, n: [garble],
                title_extractor=lambda p: "中国海油2023年年度报告",
            )
            self.assertEqual(pv.STATUS_MISMATCH, result.status, result.reason)
            self.assertIn("元数据标题", result.reason)
            self.assertEqual(pv.PERIOD_MISMATCH, result.period_status)

    def test_metadata_title_other_company_forces_mismatch_when_body_unverified(self):
        garble = "中国海油\n公司简介 目录 管理层讨论与分析"
        with tempfile.TemporaryDirectory() as tmp:
            path = self.make_blank_pdf(Path(tmp), None)
            result = pv.validate_pdf(
                path,
                company="中国海油", year=2024, kind="年报", code="600938",
                text_extractor=lambda p, n: [garble],
                title_extractor=lambda p: "长江电力2024年年度报告",
            )
            self.assertEqual(pv.STATUS_MISMATCH, result.status, result.reason)
            self.assertEqual(pv.COMPANY_CONFLICT, result.company_status)
            self.assertIn("元数据标题", result.reason)

    def test_uninformative_metadata_title_keeps_unverified(self):
        garble = "中国海油\n公司简介 目录 管理层讨论与分析"
        with tempfile.TemporaryDirectory() as tmp:
            path = self.make_blank_pdf(Path(tmp), None)
            result = pv.validate_pdf(
                path,
                company="中国海油", year=2024, kind="年报", code="600938",
                text_extractor=lambda p, n: [garble],
                title_extractor=lambda p: "Microsoft Word - 中国海油",
            )
            self.assertEqual(pv.STATUS_UNVERIFIED, result.status, result.reason)
            self.assertNotIn("元数据标题", result.reason)
            self.assertEqual(pv.COMPANY_MATCH, result.company_status)
            self.assertEqual(pv.PERIOD_UNKNOWN, result.period_status)


class StructureTests(unittest.TestCase):
    def test_missing_small_garbage_files_are_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing.pdf"
            self.assertFalse(pv.check_structure(missing)[0])
            self.assertEqual(pv.STATUS_INVALID, pv.validate_pdf(missing, company="中国海油", year=2024, kind="年报").status)

            small = root / "small.pdf"
            small.write_bytes(b"%PDF-1.7 tiny %%EOF")
            self.assertFalse(pv.check_structure(small)[0])

            garbage = root / "garbage.pdf"
            garbage.write_bytes(b"not a pdf" * 400)
            self.assertFalse(pv.check_structure(garbage)[0])

            hollow = root / "hollow.pdf"
            hollow.write_bytes(b"%PDF-1.7\n" + b"A" * 2000 + b"\n%%EOF\n")
            ok, reason, _ = pv.check_structure(hollow)
            self.assertFalse(ok, reason)
            self.assertEqual(pv.STATUS_INVALID, pv.validate_pdf(hollow, company="中国海油", year=2024, kind="年报").status)

    def test_valid_path_but_directory_is_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok, reason, _ = pv.check_structure(Path(tmp))
            self.assertFalse(ok)
            self.assertIn("不是普通文件", reason)


class RealPdfGeneratedTests(unittest.TestCase):
    """用 pymupdf 现场生成小 PDF，验证结构 + 文本提取（生产代码不依赖 pymupdf）。"""

    def make_pdf(self, root: Path, pages: list[str], name="sample.pdf") -> Path:
        doc = pymupdf.open()
        for text in pages:
            page = doc.new_page()
            if text:
                page.insert_text((72, 72), text, fontname="china-s", fontsize=13)
        path = root / name
        doc.save(str(path))
        doc.close()
        return path

    def test_verified_and_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self.make_pdf(root, ["中国海洋石油有限公司\n2024年年度报告"])
            self.assertGreater(path.stat().st_size, pv.MIN_PDF_BYTES)
            ok, _, pages = pv.check_structure(path)
            self.assertTrue(ok)
            self.assertEqual(1, pages)

            result = pv.validate_pdf(path, company="中国海油", year=2024, kind="年报", code="600938")
            self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)
            self.assertEqual(pv.PERIOD_MATCH, result.period_status)

            wrong_company = pv.validate_pdf(path, company="长江电力", year=2024, kind="年报", code="600900")
            self.assertEqual(pv.STATUS_MISMATCH, wrong_company.status, wrong_company.reason)
            self.assertEqual(pv.COMPANY_CONFLICT, wrong_company.company_status)

            wrong_period = pv.validate_pdf(path, company="中国海油", year=2023, kind="年报", code="600938")
            self.assertEqual(pv.STATUS_MISMATCH, wrong_period.status, wrong_period.reason)

            wrong_kind = pv.validate_pdf(path, company="中国海油", year=2024, kind="中报", code="600938")
            self.assertEqual(pv.STATUS_MISMATCH, wrong_kind.status, wrong_kind.reason)

    def test_pypdf_fallback_backend_still_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self.make_pdf(root, ["中国海油\n2024年年度报告"])
            result = pv.validate_pdf(path, company="中国海油", year=2024, kind="年报", backend="pypdf")
            self.assertIn(result.backend, ("pypdf", "fitz"))
            self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)

    def test_blank_image_only_pdf_degrades_to_unverified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self.make_pdf(root, [""], name="blank.pdf")
            # 极小空白 PDF 可能不足 MIN_PDF_BYTES；不足时补足到有效大小后再测。
            if path.stat().st_size < pv.MIN_PDF_BYTES:
                path.write_bytes(path.read_bytes() + b"\n%" + b" " * (pv.MIN_PDF_BYTES - path.stat().st_size + 8))
            ok, reason, _ = pv.check_structure(path)
            if not ok:  # pragma: no cover - 依赖生成库版本行为
                self.skipTest(f"空白 PDF 未被解析器接受：{reason}")
            result = pv.validate_pdf(path, company="中国海油", year=2024, kind="年报")
            self.assertEqual(pv.STATUS_UNVERIFIED, result.status, result.reason)
            self.assertIn("未提取到文本", result.reason)
            self.assertEqual(pv.COMPANY_UNKNOWN, result.company_status)

    def test_multipage_escalation_finds_title_on_later_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self.make_pdf(root, ["目录 第一节", "释义 第二节", "中国海洋石油有限公司 2024年年度报告"])

            calls = []

            def extractor(p, n_pages):
                calls.append(n_pages)
                return ["目录 第一节", "释义 第二节", "中国海洋石油有限公司 2024年年度报告"][:n_pages]

            result = pv.validate_pdf(path, company="中国海油", year=2024, kind="年报", text_extractor=extractor)
            self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)
            # 首批 2 页没有标题，自动扩到下一档 10 页（文件实际 3 页）。
            self.assertEqual([2, 3], calls)
            self.assertEqual("injected", result.backend)
            self.assertEqual(3, result.pages_read)

    def test_injected_extractor_empty_degrades(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self.make_pdf(root, ["中国海油 2024年年度报告"], name="base.pdf")
            result = pv.validate_pdf(path, company="中国海油", year=2024, kind="年报",
                                     text_extractor=lambda p, n: [""] * n)
            self.assertEqual(pv.STATUS_UNVERIFIED, result.status)
            self.assertIn("未提取到文本", result.reason)

    def test_fitz_metadata_title_fallback_for_garbled_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc = pymupdf.open()
            page = doc.new_page()
            # 正文只有公司名 + 孤立年份（按栏错位时标题无法与年份相邻），
            # 单独用正文判不出报告期；由 /Title 兜底确认。
            page.insert_text((72, 72), "中国海油\n目录\n第一节 释义\n2024", fontname="china-s", fontsize=13)
            doc.set_metadata({"title": "中国海油2024年年度报告"})
            path = root / "meta_fitz.pdf"
            doc.save(str(path))
            doc.close()
            result = pv.validate_pdf(path, company="中国海油", year=2024, kind="年报", code="600938")
            self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)
            self.assertIn("元数据标题", result.reason)

    def test_incremental_page_cursor_does_not_reextract_full_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self.make_pdf(root, ["目录 第一节", "释义 第二节", "中国海洋石油有限公司 2024年年度报告"])
            with mock.patch.object(
                pv, "extract_pages", side_effect=AssertionError("已抽取的页面不应整份重抽")
            ):
                result = pv.validate_pdf(path, company="中国海油", year=2024, kind="年报")
            self.assertEqual(pv.STATUS_VERIFIED, result.status, result.reason)
            self.assertEqual("fitz", result.backend)
            self.assertEqual(3, result.pages_read)

    def test_structure_falls_back_to_pypdf_when_pymupdf_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self.make_pdf(root, ["中国海油\n2024年年度报告"])
            with mock.patch.dict(sys.modules, {"pymupdf": None}):
                ok, reason, pages = pv.check_structure(path)
            self.assertTrue(ok, reason)
            self.assertIn("pypdf", reason)
            self.assertEqual(1, pages)


if __name__ == "__main__":
    unittest.main()
