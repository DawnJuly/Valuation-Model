"""Tests for the three-level report archive README generator.

Fixture layout: ``财报/{行业}/{6位代码+公司名}/{年份}/`` with A-share and HK
regular reports in the same year folder.  All archive data lives in a temporary
directory; the real ``财报`` is never read or modified by these tests.
"""
import csv
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from 采集.代码 import archive_readmes

LINK_RE = re.compile(r'(?<!!)\[[^\]]*\]\(([^)]+)\)')
PERIODS = ('一季报', '中报', '三季报', '年报')

MANIFEST_FIELDS = [
    '行业', '证券代码', '公司', '报告期', '报告类型', 'PDF状态',
    '同花顺状态', '披露日期', '公告标题', '来源', '文件',
]
HK_FIELDS = [
    '证券代码', '公司', '港股代码', '报告期', '报告类型', '文件名',
    '披露日期', '公告标题', '来源', '文档类型',
]

GENERATED_README_PATHS = (
    'README.md',
    '数据核验/README.md',
    '银行/README.md',
    '银行/000001平安银行/README.md',
    '银行/000001平安银行/2016/README.md',
    '银行/600036招商银行/README.md',
    '银行/600036招商银行/2024/README.md',
    '银行/600036招商银行/2025/README.md',
    '银行/600036招商银行/2025/历史披露版本/README.md',
    '银行/601658邮储银行/README.md',
    '银行/601658邮储银行/2017/README.md',
    '银行/601658邮储银行/2017/历史披露版本/README.md',
    '保险/README.md',
    '保险/601318中国平安/README.md',
    '保险/601318中国平安/2016/README.md',
)


def manifest_row(industry, code, company, period, kind, pdf='已下载',
                 ths='三表齐全', date='', source=None):
    if source is None:
        source = (f'https://example.com/{code}/{period}/{kind}'
                  if pdf == '已下载' else '')
    return {
        '行业': industry,
        '证券代码': code,
        '公司': company,
        '报告期': period,
        '报告类型': kind,
        'PDF状态': pdf,
        '同花顺状态': ths,
        '披露日期': date,
        '公告标题': f'{company} {period} {kind}',
        '来源': source,
        '文件': f'财报/{industry}/{code[:6]}{company}/{period[:4]}/{kind}.pdf',
    }


def hk_row(code, company, hk_code, period, kind, filename, date,
           doc_type, source=None):
    return {
        '证券代码': code,
        '公司': company,
        '港股代码': hk_code,
        '报告期': period,
        '报告类型': kind,
        '文件名': filename,
        '披露日期': date,
        '公告标题': f'{company} {kind}',
        '来源': source or f'https://example.com/hk/{code}/{period}',
        '文档类型': doc_type,
    }


def table_rows(text):
    """Extract non-header rows from markdown tables in *text*."""
    rows = []
    for line in text.splitlines():
        if not line.startswith('|'):
            continue
        cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
        if not cells or cells[0] == '报告':
            continue
        if all(set(cell) <= {'-', ':'} for cell in cells):
            continue
        rows.append(cells)
    return rows


def section(text, heading, next_heading=None):
    part = text.split(heading, 1)[1]
    if next_heading:
        part = part.split(next_heading, 1)[0]
    return part


class ArchiveFixture(unittest.TestCase):
    """Temporary three-level archive covering normal and edge-case folders."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='archive-readmes-')
        self.addCleanup(self._tmp.cleanup)
        self.temp = Path(self._tmp.name)
        self.archive = self.temp / '财报'
        self.data = self.temp / '采集' / '数据'
        self.manifest = self.data / '采集清单.csv'
        self.hk_manifest = self.data / '港股采集清单.csv'

        for name, value in (
            ('ROOT', self.temp),
            ('ARCHIVE', self.archive),
            ('MANIFEST', self.manifest),
            ('HK_MANIFEST', self.hk_manifest),
            ('HK_MATRIX', self.data / '港股报告可得性矩阵.csv'),
        ):
            patcher = patch.object(archive_readmes, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.manifest_rows = self._build_manifest_rows()
        self.hk_rows = self._build_hk_rows()
        self._make_inputs()
        self._write_manifest(self.manifest_rows)
        self._write_hk_manifest(self.hk_rows)

    # ---------------------------------------------------------------- helpers
    def _text(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8', newline='\n')

    def _pdf(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'%PDF-1.4 test fixture\n')

    def _xlsx(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'PK\x03\x04test-xlsx\n')

    def _write_rows(self, path, fields, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    def _write_manifest(self, rows):
        self._write_rows(self.manifest, MANIFEST_FIELDS, rows)

    def _write_hk_manifest(self, rows):
        self._write_rows(self.hk_manifest, HK_FIELDS, rows)

    def _read(self, rel):
        return (self.archive / rel).read_text(encoding='utf-8')

    def _assert_links_resolve(self, readme_path):
        text = Path(readme_path).read_text(encoding='utf-8')
        links = LINK_RE.findall(text)
        self.assertTrue(links, f'{readme_path} contains no markdown links')
        for target in links:
            if target.startswith(('http://', 'https://', 'mailto:', '#')):
                continue
            local_target = target.split('#', 1)[0]
            resolved = (Path(readme_path).parent / local_target).resolve()
            self.assertTrue(resolved.exists(),
                            f'{readme_path} has broken local link {target} -> {resolved}')

    def _generated_readmes(self):
        return [self.archive / rel for rel in GENERATED_README_PATHS]

    def _years_rows(self, period_dates, **kwargs):
        return [manifest_row('银行', '000001.SZ', '平安银行', f'2016-{month}',
                             kind, date=period_dates[kind], **kwargs)
                for kind, month in zip(PERIODS, ('03-31', '06-30', '09-30', '12-31'))]

    # ------------------------------------------------------------ fixture data
    def _build_manifest_rows(self):
        m = manifest_row
        rows = [
            # 平安银行 2016: full A-share set, company/industry/year workbooks,
            # no HK files and no history folder.
            m('银行', '000001.SZ', '平安银行', '2016-03-31', '一季报', date='2016-04-21'),
            m('银行', '000001.SZ', '平安银行', '2016-06-30', '中报', date='2016-08-12'),
            m('银行', '000001.SZ', '平安银行', '2016-09-30', '三季报', date='2016-10-21'),
            m('银行', '000001.SZ', '平安银行', '2016-12-31', '年报', date='2017-03-17'),

            # 招商银行 2025: full A share files, but the 三季报 manifest row is
            # missing; annual is a retained old draft after a failed correction.
            m('银行', '600036.SH', '招商银行', '2025-03-31', '一季报',
              date='2025-04-28', source='https://example.com/cmb/2025q1'),
            m('银行', '600036.SH', '招商银行', '2025-06-30', '中报',
              date='2025-08-28', source='https://example.com/cmb/2025h1'),
            m('银行', '600036.SH', '招商银行', '2025-12-31', '年报',
              pdf='下载失败（更正稿待下载）', ths='未采集', date='2026-03-20',
              source='https://example.com/cmb/2025annual-pending'),

            # 招商银行 2024: only an annual report is fetched; no year workbook
            # or history folder.  A HK manifest row points at a missing HK file.
            m('银行', '600036.SH', '招商银行', '2024-12-31', '年报', date='2025-03-26'),

            # Manifest-only year: no folder, so it must not be listed or created.
            m('银行', '600036.SH', '招商银行', '2027-03-31', '一季报', date='2027-04-25'),

            # 邮储银行 2017: A-share reports were not archived; HK regular files
            # exist without HK manifest rows (fallback scan), history folder empty.
            m('银行', '601658.SH', '邮储银行', '2017-03-31', '一季报',
              pdf='未检索到A股公告', ths='未查到报表', date='', source=''),
            m('银行', '601658.SH', '邮储银行', '2017-06-30', '中报',
              pdf='未检索到A股公告', ths='未查到报表', date='', source=''),
            m('银行', '601658.SH', '邮储银行', '2017-09-30', '三季报',
              pdf='未检索到A股公告', ths='未查到报表', date='', source=''),
            m('银行', '601658.SH', '邮储银行', '2017-12-31', '年报',
              pdf='未检索到A股公告', ths='未查到报表', date='', source=''),

            # 中国平安 2016: A-share reports only, no HK regular reports; the
            # supplement list has both comparison-clue names and a prospectus.
            # No year/company/industry workbook, no history, no industry xlsx.
            m('保险', '601318.SH', '中国平安', '2016-03-31', '一季报', date='2016-04-26'),
            m('保险', '601318.SH', '中国平安', '2016-06-30', '中报', date='2016-08-24'),
            m('保险', '601318.SH', '中国平安', '2016-09-30', '三季报', date='2016-10-28'),
            m('保险', '601318.SH', '中国平安', '2016-12-31', '年报', date='2017-03-23'),

            # Manifest-only industry/company: no directories at all.
            m('食品饮料', '605499.SH', '东鹏饮料', '2021-12-31', '年报', date='2022-04-15'),
            # Manifest-only company inside an active industry: no directories.
            m('银行', '601398.SH', '工商银行', '2025-12-31', '年报', date='2026-03-28'),
        ]
        return rows

    def _build_hk_rows(self):
        h = hk_row
        return [
            h('600036.SH', '招商银行', '03968.HK', '2025-03-31', '一季报',
              '港交所一季报.pdf', '2025-04-30', '业绩公告'),
            h('600036.SH', '招商银行', '03968.HK', '2025-06-30', '中报',
              '港交所中报.pdf', '2025-08-29', '定期报告'),
            h('600036.SH', '招商银行', '03968.HK', '2025-09-30', '三季报',
              '港交所三季报.pdf', '2025-10-30', '业绩公告'),
            h('600036.SH', '招商银行', '03968.HK', '2025-12-31', '年报',
              '港交所年报.pdf', '2026-03-27', '定期报告'),
            # Listed in the HK manifest but the file is absent: must not be linked.
            h('600036.SH', '招商银行', '03968.HK', '2024-03-31', '一季报',
              '港交所一季报.pdf', '2024-04-29', '业绩公告'),
            # Decoy from another company in the same year: must not leak to 招商银行.
            h('601398.SH', '工商银行', '01398.HK', '2025-03-31', '一季报',
              '港交所一季报.pdf', '2025-04-29', '定期报告'),
        ]

    def _make_inputs(self):
        # External docs linked from the generated READMEs.
        self._text(self.temp / '采集/README.md', '# 采集\n\n采集说明。\n')
        self._text(self.data / 'README.md', '# 采集数据\n\n数据说明。\n')
        self._text(self.data / '上市前报告补查说明.md', '# 上市前报告补查说明\n')
        self._text(self.data / '上市前报告补查.csv', '证券代码,报告期\n')
        self._text(self.data / '缺资产负债表历史报告期补查说明.md', '# 缺表说明\n')
        self._text(self.data / '缺资产负债表历史报告期补查.csv', '证券代码,报告期\n')

        # Archive-level hand-written files and verification samples.
        self._text(self.archive / '采集清单.csv', '归档副本（测试哨兵）\n')
        self._text(self.archive / '手工文件.md', '手写说明，不应被改写。\n')
        self._text(self.archive / 'README.txt', '非 README 手写文件。\n')
        self._text(self.archive / '数据核验/2025.csv', '公司,报告期,科目,差额\n')
        self._text(self.archive / '数据核验/2024.csv', '公司,报告期,科目,差额\n')
        self._text(self.archive / '数据核验/notes.txt', '手工笔记\n')
        self._text(self.archive / '数据核验/手工笔记.md', '保留手工核验说明。\n')

        # Stale non-generated folders (old workbook layout / old flat layout /
        # unlisted industry, company and year): must stay untouched and unlisted.
        self._text(self.archive / '汇总工作簿/README.md', '# 旧汇总工作簿手写哨兵\n')
        self._text(self.archive / '汇总工作簿/遗留.xlsx', 'legacy')
        self._text(self.archive / '未知行业/999999幽灵公司/2025/README.md',
                   '# 未列入清单的行业手写哨兵\n')
        self._text(self.archive / '旧公司-2025/README.md', '# 旧布局手写哨兵\n')
        self._text(self.archive / '银行/999999幽灵公司/2025/README.md',
                   '# 未列入清单的公司手写哨兵\n')
        self._text(self.archive / '银行/600036招商银行/2026/留档.txt',
                   '未列入清单的年度，不属于生成范围。\n')

        # ---- 银行 / 000001平安银行 / 2016 ----
        base = self.archive / '银行/000001平安银行/2016'
        for kind in PERIODS:
            self._pdf(base / f'{kind}.pdf')
        self._xlsx(base / '年内财务环比.xlsx')
        self._xlsx(base.parent / '逐年财务同比.xlsx')
        self._text(self.archive / '银行/手工说明.md', '行业手写说明。\n')
        self._xlsx(self.archive / '银行/行业财务对比.xlsx')

        # ---- 银行 / 600036招商银行 / 2024, 2025, stray 2026 ----
        base24 = self.archive / '银行/600036招商银行/2024'
        self._pdf(base24 / '年报.pdf')
        base25 = self.archive / '银行/600036招商银行/2025'
        for kind in PERIODS:
            self._pdf(base25 / f'{kind}.pdf')
        self._xlsx(base25 / '年内财务环比.xlsx')
        self._xlsx(base25.parent / '逐年财务同比.xlsx')
        for name in archive_readmes.HK_REGULAR_NAMES:
            self._pdf(base25 / name)
        for name in (
            '港交所一季报经营数据.pdf',
            '港交所三季报经营数据.pdf',
            '港交所一季报比较数据线索.pdf',
            '首次公开发行股票招股说明书.pdf',
        ):
            self._pdf(base25 / name)
        hist = base25 / '历史披露版本'
        self._pdf(hist / '招商银行_2025年报_2026-03-20_旧稿.pdf')
        self._pdf(hist / '招商银行_2025年报_2026-03-27_更正稿.pdf')
        self._text(hist / '历史说明.txt', '说明：旧稿与更正稿。\n')
        self._text(self.archive / '银行/600036招商银行/手工说明.md', '公司手写说明。\n')
        self._text(self.archive / '银行/600036招商银行/2025/手工说明.md', '年度手写说明。\n')

        # ---- 银行 / 601658邮储银行 / 2017: HK regular files only, empty history ----
        base = self.archive / '银行/601658邮储银行/2017'
        for name in ('港交所一季报.pdf', '港交所中报.pdf', '港交所三季报.pdf'):
            self._pdf(base / name)
        self._xlsx(base / '年内财务环比.xlsx')
        (base / '历史披露版本').mkdir(parents=True, exist_ok=True)

        # ---- 保险 / 601318中国平安 / 2016: supplements, no workbooks ----
        base = self.archive / '保险/601318中国平安/2016'
        for kind in PERIODS:
            self._pdf(base / f'{kind}.pdf')
        for name in (
            '港交所一季报比较数据线索.pdf',
            '港交所2018一季报比较数据线索.pdf',
            '首次公开发行股票招股说明书.pdf',
        ):
            self._pdf(base / name)


# ===========================================================================
# Default paths / constants
# ===========================================================================
class DefaultPathTests(unittest.TestCase):
    def test_default_paths_point_to_project_three_level_archive(self):
        project_root = Path(archive_readmes.__file__).resolve().parents[2]
        self.assertEqual(archive_readmes.ROOT, project_root)
        self.assertEqual(archive_readmes.ARCHIVE, project_root / '财报')
        self.assertEqual(archive_readmes.MANIFEST, project_root / '采集/数据/采集清单.csv')
        self.assertEqual(archive_readmes.HK_MANIFEST, project_root / '采集/数据/港股采集清单.csv')
        self.assertNotIn('汇总工作簿', archive_readmes.__file__)

    def test_period_and_hk_file_constants(self):
        self.assertEqual(archive_readmes.PERIODS, PERIODS)
        self.assertEqual(
            archive_readmes.HK_REGULAR_NAMES,
            ('港交所一季报.pdf', '港交所中报.pdf', '港交所三季报.pdf', '港交所年报.pdf'),
        )
        self.assertEqual(
            archive_readmes.HK_RESULT_NAMES,
            (
                '港交所一季报业绩公告.pdf', '港交所一季报业绩报告.pdf',
                '港交所中报业绩公告.pdf', '港交所中报业绩报告.pdf',
                '港交所三季报业绩公告.pdf', '港交所三季报业绩报告.pdf',
                '港交所年报业绩公告.pdf', '港交所年报业绩报告.pdf',
            ),
        )
        self.assertEqual(
            archive_readmes.SUPPLEMENT_GLOBS,
            ('港交所*.pdf', '首次公开发行股票招股说明书.pdf'),
        )

    def test_company_dir_name_is_six_digit_code_plus_company(self):
        self.assertEqual(
            archive_readmes.company_dir_name({'证券代码': '600036.SH', '公司': '招商银行'}),
            '600036招商银行',
        )
        self.assertEqual(
            archive_readmes.company_dir_name({'证券代码': '000001', '公司': '平安银行'}),
            '000001平安银行',
        )


# ===========================================================================
# Root README
# ===========================================================================
class RootReadmeTests(ArchiveFixture):
    def test_root_readme_describes_layout_and_links_all_sections(self):
        self.assertTrue(archive_readmes.generate())
        text = self._read('README.md')
        self.assertTrue(text.startswith('# 财报\n'))
        for phrase in (
            '财报/{行业}/{6位证券代码+公司名}/{年份}/',
            '同一家公司、同一年度的 A 股与港股定期报告、业绩公告放在同一个年度目录中',
            '港交所一季报.pdf', '港交所中报.pdf', '港交所三季报.pdf', '港交所年报.pdf',
            '港交所{报告类型}业绩公告.pdf',
            '年内财务环比.xlsx',
            '逐年财务同比.xlsx',
            '行业财务对比.xlsx',
            '历史披露版本/',
            '数据核验/',
            '{年份}.csv',
        ):
            self.assertIn(phrase, text)
        for link in (
            '- [银行](银行/README.md)', '- [保险](保险/README.md)',
            '[平安银行（000001.SZ）](银行/000001平安银行/README.md)',
            '[2016](银行/000001平安银行/2016/README.md)',
            '[招商银行（600036.SH）](银行/600036招商银行/README.md)',
            '[2024](银行/600036招商银行/2024/README.md)',
            '[2025](银行/600036招商银行/2025/README.md)',
            '[邮储银行（601658.SH）](银行/601658邮储银行/README.md)',
            '[2017](银行/601658邮储银行/2017/README.md)',
            '[中国平安（601318.SH）](保险/601318中国平安/README.md)',
            '[2016](保险/601318中国平安/2016/README.md)',
            '[采集说明](../采集/README.md)',
            '[采集数据说明](../采集/数据/README.md)',
            '[采集清单](../采集/数据/采集清单.csv)',
            '[上市前报告补查说明](../采集/数据/上市前报告补查说明.md)',
            '[缺资产负债表历史报告期补查说明](../采集/数据/缺资产负债表历史报告期补查说明.md)',
            '[数据核验说明](数据核验/README.md)',
            '[采集清单归档副本](采集清单.csv)',
        ):
            self.assertIn(link, text)

        industry_section = section(text, '## 行业入口', '## 公司年度入口')
        self.assertIn('- [银行](银行/README.md)', industry_section)
        self.assertIn('- [保险](保险/README.md)', industry_section)
        self.assertNotIn('数据核验', industry_section)
        self.assertNotIn('汇总工作簿', industry_section)
        self.assertNotIn('幽灵', industry_section)

        for absent in ('东鹏饮料', '食品饮料', '工商银行', '幽灵', '旧公司-2025',
                       '2026', '2027', '汇总工作簿'):
            self.assertNotIn(absent, text)
        for banned in ('最新', '版本号', '行业目录', '财报归档'):
            self.assertNotIn(banned, text)
        self.assertIsNone(re.search(r'\d+\s*(?:家|个行业|家公司|份|只)', text))
        self._assert_links_resolve(self.archive / 'README.md')

    def test_all_generated_readmes_exist_and_resolve_local_links(self):
        archive_readmes.generate()
        for path in self._generated_readmes():
            self.assertTrue(path.is_file(), f'missing generated README: {path}')
            self._assert_links_resolve(path)

    def test_generated_readmes_are_utf8_lf_without_bom(self):
        archive_readmes.generate()
        for path in self._generated_readmes():
            data = path.read_bytes()
            self.assertTrue(data.startswith(b'# '), path)
            self.assertNotIn(b'\r\n', data, path)
            self.assertTrue(data.endswith(b'\n'), path)
            self.assertTrue(data.decode('utf-8').startswith('# '), path)

    def test_root_overwrites_stale_readme_but_preserves_manual_files(self):
        self._text(self.archive / 'README.md', '# 旧手写根说明，不应保留。\n')
        archive_readmes.generate()
        text = self._read('README.md')
        self.assertTrue(text.startswith('# 财报\n'))
        self.assertNotIn('旧手写根说明', text)
        for rel, expected in (
            ('手工文件.md', '手写说明，不应被改写。\n'),
            ('README.txt', '非 README 手写文件。\n'),
            ('采集清单.csv', '归档副本（测试哨兵）\n'),
            ('银行/手工说明.md', '行业手写说明。\n'),
            ('银行/600036招商银行/手工说明.md', '公司手写说明。\n'),
            ('银行/600036招商银行/2025/手工说明.md', '年度手写说明。\n'),
        ):
            self.assertEqual((self.archive / rel).read_text(encoding='utf-8'), expected)


# ===========================================================================
# Industry README
# ===========================================================================
class IndustryReadmeTests(ArchiveFixture):
    def test_bank_industry_readme_lists_companies_years_and_workbook(self):
        archive_readmes.generate()
        text = self._read('银行/README.md')
        self.assertTrue(text.startswith('# 银行行业财报\n'))
        self.assertIn('[行业财务对比.xlsx](行业财务对比.xlsx)', text)
        self.assertIn(
            '[平安银行（000001.SZ）](000001平安银行/README.md)：[2016](000001平安银行/2016/README.md)',
            text,
        )
        self.assertIn(
            '[招商银行（600036.SH）](600036招商银行/README.md)：'
            '[2024](600036招商银行/2024/README.md)、[2025](600036招商银行/2025/README.md)',
            text,
        )
        self.assertIn(
            '[邮储银行（601658.SH）](601658邮储银行/README.md)：[2017](601658邮储银行/2017/README.md)',
            text,
        )
        for link in ('[财报总目录](../README.md)', '[采集清单](../../采集/数据/采集清单.csv)',
                     '[采集说明](../../采集/README.md)'):
            self.assertIn(link, text)
        for absent in ('东鹏饮料', '工商银行', '幽灵', '2026', '2027', '公司数'):
            self.assertNotIn(absent, text)
        self.assertIsNone(re.search(r'\d+\s*(?:家|个公司|家公司|份)', text))
        self._assert_links_resolve(self.archive / '银行/README.md')

    def test_industry_without_workbook_uses_placeholder_and_still_links(self):
        archive_readmes.generate()
        text = self._read('保险/README.md')
        self.assertTrue(text.startswith('# 保险行业财报\n'))
        self.assertIn('行业财务对比.xlsx 当前未发现，需通过采集程序重建。', text)
        self.assertNotIn('[行业财务对比.xlsx]', text)
        self.assertIn(
            '[中国平安（601318.SH）](601318中国平安/README.md)：'
            '[2016](601318中国平安/2016/README.md)',
            text,
        )
        self._assert_links_resolve(self.archive / '保险/README.md')

    def test_manifest_only_industry_and_company_get_no_directories_or_readmes(self):
        archive_readmes.generate()
        self.assertFalse((self.archive / '食品饮料').exists())
        self.assertFalse((self.archive / '银行/601398工商银行').exists())
        self.assertNotIn('东鹏饮料', self._read('README.md'))
        self.assertNotIn('工商银行', self._read('银行/README.md'))


# ===========================================================================
# Company README
# ===========================================================================
class CompanyReadmeTests(ArchiveFixture):
    def test_company_readme_lists_years_workbook_and_history_hint(self):
        archive_readmes.generate()
        text = self._read('银行/600036招商银行/README.md')
        self.assertTrue(text.startswith('# 招商银行（600036.SH）财报\n'))
        self.assertIn('- [2024](2024/README.md)', text)
        self.assertIn('- [2025](2025/README.md)', text)
        self.assertNotIn('[2026]', text)
        self.assertNotIn('[2027]', text)
        self.assertIn('[逐年财务同比.xlsx](逐年财务同比.xlsx)', text)
        self.assertIn('[2025 年历史披露版本](2025/历史披露版本/README.md)', text)
        self.assertNotIn('2024 年历史披露版本', text)
        for link in (
            '[所属行业](../README.md)', '[财报总目录](../../README.md)',
            '[数据核验说明](../../数据核验/README.md)',
            '[采集清单](../../../采集/数据/采集清单.csv)',
            '[采集说明](../../../采集/README.md)',
        ):
            self.assertIn(link, text)
        self._assert_links_resolve(self.archive / '银行/600036招商银行/README.md')

    def test_company_without_workbook_or_history_uses_placeholders(self):
        archive_readmes.generate()
        text = self._read('保险/601318中国平安/README.md')
        self.assertTrue(text.startswith('# 中国平安（601318.SH）财报\n'))
        self.assertIn('- [2016](2016/README.md)', text)
        self.assertIn('逐年财务同比.xlsx 当前未发现，需通过采集程序重建。', text)
        self.assertNotIn('[逐年财务同比.xlsx]', text)
        self.assertIn('各年度暂未归档历史披露版本。', text)
        self.assertNotIn('[2016 年历史披露版本]', text)
        self._assert_links_resolve(self.archive / '保险/601318中国平安/README.md')

    def test_company_with_workbook_but_no_history_still_lists_workbook(self):
        archive_readmes.generate()
        text = self._read('银行/000001平安银行/README.md')
        self.assertTrue(text.startswith('# 平安银行（000001.SZ）财报\n'))
        self.assertIn('[逐年财务同比.xlsx](逐年财务同比.xlsx)', text)
        self.assertIn('各年度暂未归档历史披露版本。', text)
        self._assert_links_resolve(self.archive / '银行/000001平安银行/README.md')


# ===========================================================================
# Year README: A-share table, HK table, supplements, relative links
# ===========================================================================
class YearReadmeTests(ArchiveFixture):
    def test_a_share_table_keeps_five_columns_and_old_draft_semantics(self):
        archive_readmes.generate()
        text = self._read('银行/600036招商银行/2025/README.md')
        self.assertTrue(text.startswith('# 招商银行（600036.SH）2025 年财报\n'))
        a_section = section(text, '| 报告 | 披露日期 | PDF 采集状态 | 三表采集状态 | 原文 |',
                            '## 港股定期报告与业绩公告')
        rows = table_rows(a_section)
        self.assertEqual([row[0] for row in rows], list(PERIODS))
        self.assertEqual(rows[0], [
            '一季报', '2025-04-28', '已下载', '三表齐全',
            '[一季报.pdf](一季报.pdf) · [公告原文](https://example.com/cmb/2025q1)',
        ])
        self.assertEqual(rows[2], [
            '三季报', '—', '清单暂无记录', '清单暂无记录', '[三季报.pdf](三季报.pdf)',
        ])
        self.assertEqual(rows[3], [
            '年报', '2026-03-20', '下载失败（更正稿待下载）', '未采集',
            '[旧稿 年报.pdf](年报.pdf)（更正稿未落盘） · '
            '[待下载公告](https://example.com/cmb/2025annual-pending)',
        ])
        annual_line = next(line for line in a_section.splitlines() if line.startswith('| 年报 |'))
        self.assertNotIn('公告原文', annual_line)
        q3_line = next(line for line in a_section.splitlines() if line.startswith('| 三季报 |'))
        self.assertNotIn('公告原文', q3_line)

    def test_local_pdf_api_keeps_old_draft_and_missing_semantics(self):
        year = self.archive / '银行/600036招商银行/2025'
        self.assertEqual(
            archive_readmes.local_pdf(year, '三季报', {}),
            '[三季报.pdf](三季报.pdf)',
        )
        old = archive_readmes.local_pdf(year, '年报', {
            'PDF状态': '下载失败（更正稿待下载）',
            '来源': 'https://example.com/pending',
        })
        self.assertIn('旧稿 年报.pdf', old)
        self.assertIn('更正稿未落盘', old)
        self.assertIn('待下载公告', old)
        self.assertNotIn('公告原文', old)
        self.assertEqual(
            archive_readmes.local_pdf(self.archive / 'missing', '一季报', {}),
            '未归档',
        )

    def test_year_readme_uses_correct_relative_links(self):
        archive_readmes.generate()
        text = self._read('银行/600036招商银行/2025/README.md')
        for link in (
            '[年内财务环比.xlsx](年内财务环比.xlsx)',
            '[逐年财务同比.xlsx](../逐年财务同比.xlsx)',
            '[行业财务对比.xlsx](../../行业财务对比.xlsx)',
            '[历史披露版本](历史披露版本/README.md)',
            '[公司目录](../README.md)',
            '[所属行业](../../README.md)',
            '[财报总目录](../../../README.md)',
            '[数据核验说明](../../../数据核验/README.md)',
            '[采集说明](../../../../采集/README.md)',
            '[财报采集清单](../../../../采集/数据/采集清单.csv)',
            '[上市前报告补查说明](../../../../采集/数据/上市前报告补查说明.md)',
            '[上市前报告补查表](../../../../采集/数据/上市前报告补查.csv)',
            '[缺资产负债表历史报告期补查说明](../../../../采集/数据/缺资产负债表历史报告期补查说明.md)',
        ):
            self.assertIn(link, text)
        self.assertNotIn('(../../../采集/', text)
        self.assertNotIn('(../../采集/', text)
        self.assertNotIn('汇总工作簿', text)
        self._assert_links_resolve(self.archive / '银行/600036招商银行/2025/README.md')

    def test_hk_regular_table_uses_manifest_dates_types_and_links(self):
        archive_readmes.generate()
        text = self._read('银行/600036招商银行/2025/README.md')
        hk_section = section(text, '## 港股定期报告与业绩公告', '## 补充资料')
        self.assertIn('港股定期报告与业绩公告和 A 股同目录', hk_section)
        rows = table_rows(hk_section)
        self.assertEqual(rows, [
            ['一季报', '2025-04-30', '业绩公告', '[港交所一季报.pdf](港交所一季报.pdf)'],
            ['中报', '2025-08-29', '定期报告', '[港交所中报.pdf](港交所中报.pdf)'],
            ['三季报', '2025-10-30', '业绩公告', '[港交所三季报.pdf](港交所三季报.pdf)'],
            ['年报', '2026-03-27', '定期报告', '[港交所年报.pdf](港交所年报.pdf)'],
        ])
        self.assertNotIn('港交所一季报经营数据.pdf', hk_section)

    def test_supplements_are_listed_separately_with_notes(self):
        archive_readmes.generate()
        text = self._read('银行/600036招商银行/2025/README.md')
        supp = section(text, '## 补充资料', '## 如何核对季度变化')
        self.assertIn(
            '港股定期报告与业绩公告和 A 股同目录；季度经营数据、比较数据线索与招股说明书仅供补查，'
            '不视为三表齐全；补充原件不改变同花顺三表状态。',
            supp,
        )
        for line in (
            '- [港交所一季报经营数据.pdf](港交所一季报经营数据.pdf)（仅经营数据，不构成三表）',
            '- [港交所三季报经营数据.pdf](港交所三季报经营数据.pdf)（仅经营数据，不构成三表）',
            '- [港交所一季报比较数据线索.pdf](港交所一季报比较数据线索.pdf)'
            '（仅比较数据线索，不构成三表）',
            '- [首次公开发行股票招股说明书.pdf](首次公开发行股票招股说明书.pdf)'
            '（仅补查资料，不构成三表）',
        ):
            self.assertIn(line, supp)
        for regular in archive_readmes.HK_REGULAR_NAMES:
            self.assertNotIn(f'[{regular}]({regular})', supp)
        self._assert_links_resolve(self.archive / '银行/600036招商银行/2025/README.md')

    def test_supplement_pdfs_api_excludes_regular_reports_and_keeps_prospectus(self):
        folder = self.archive / '银行/600036招商银行/2025'
        names = {path.name for path in archive_readmes.supplement_pdfs(folder)}
        self.assertEqual(names, {
            '港交所一季报经营数据.pdf',
            '港交所三季报经营数据.pdf',
            '港交所一季报比较数据线索.pdf',
            '首次公开发行股票招股说明书.pdf',
        })
        self.assertTrue(names.isdisjoint(set(archive_readmes.HK_REGULAR_NAMES)))
        self.assertIn('仅比较数据线索',
                      archive_readmes.supplement_note('港交所2018一季报比较数据线索.pdf'))
        self.assertIn('仅比较数据线索',
                      archive_readmes.supplement_note('港交所一季报比较数据线索.pdf'))
        self.assertIn('仅经营数据',
                      archive_readmes.supplement_note('港交所一季报经营数据.pdf'))
        self.assertIn('不构成三表',
                      archive_readmes.supplement_note('首次公开发行股票招股说明书.pdf'))
        self.assertIn('不构成三表', archive_readmes.supplement_note('其他补充材料.pdf'))

    def test_no_hk_files_uses_explicit_placeholders(self):
        archive_readmes.generate()
        text = self._read('银行/000001平安银行/2016/README.md')
        hk_section = section(text, '## 港股定期报告与业绩公告', '## 补充资料')
        supp = section(text, '## 补充资料', '## 如何核对季度变化')
        self.assertIn('本年度暂无港股定期报告', hk_section)
        self.assertNotIn('本年度未归档港股报告', text)
        self.assertIn(
            '本年度暂未归档港股经营数据、比较数据线索或招股说明书等补充资料。',
            supp,
        )
        self.assertIn('[年内财务环比.xlsx](年内财务环比.xlsx)', text)
        self.assertIn('[逐年财务同比.xlsx](../逐年财务同比.xlsx)', text)
        self.assertIn('[行业财务对比.xlsx](../../行业财务对比.xlsx)', text)
        self._assert_links_resolve(self.archive / '银行/000001平安银行/2016/README.md')

    def test_supplement_only_year_does_not_claim_no_hk_reports(self):
        archive_readmes.generate()
        text = self._read('保险/601318中国平安/2016/README.md')
        hk_section = section(text, '## 港股定期报告与业绩公告', '## 补充资料')
        supp = section(text, '## 补充资料', '## 如何核对季度变化')
        self.assertIn('本年度暂无港股定期报告', hk_section)
        self.assertIn('补充资料见下方', hk_section)
        self.assertNotIn('本年度未归档港股报告', text)
        # No HK regular report was archived, so no regular file links are invented.
        for regular in archive_readmes.HK_REGULAR_NAMES:
            self.assertNotIn(f'[{regular}]({regular})', text)
        self.assertIn(
            '- [港交所一季报比较数据线索.pdf](港交所一季报比较数据线索.pdf)'
            '（仅比较数据线索，不构成三表）',
            supp,
        )
        # Old special name is still recognized by its 比较数据线索 substring.
        self.assertIn(
            '- [港交所2018一季报比较数据线索.pdf](港交所2018一季报比较数据线索.pdf)'
            '（仅比较数据线索，不构成三表）',
            supp,
        )
        self.assertIn(
            '- [首次公开发行股票招股说明书.pdf](首次公开发行股票招股说明书.pdf)'
            '（仅补查资料，不构成三表）',
            supp,
        )
        # Placeholders for missing optional workbooks / history.
        self.assertIn('年内财务环比.xlsx 当前未发现', text)
        self.assertIn('逐年财务同比.xlsx 当前未发现', text)
        self.assertIn('行业财务对比.xlsx 当前未发现', text)
        self.assertNotIn('[历史披露版本](历史披露版本/README.md)', text)
        self._assert_links_resolve(self.archive / '保险/601318中国平安/2016/README.md')

    def test_year_without_year_workbook_and_missing_hk_row_does_not_link_missing_file(self):
        archive_readmes.generate()
        text = self._read('银行/600036招商银行/2024/README.md')
        a_section = section(text, '| 报告 | 披露日期 | PDF 采集状态 | 三表采集状态 | 原文 |',
                            '## 港股定期报告与业绩公告')
        rows = table_rows(a_section)
        self.assertEqual([row[0] for row in rows], list(PERIODS))
        self.assertEqual(rows[2], ['三季报', '—', '清单暂无记录', '清单暂无记录', '未归档'])
        self.assertEqual(rows[3][:4], ['年报', '2025-03-26', '已下载', '三表齐全'])
        self.assertIn('[公告原文]', rows[3][4])
        self.assertIn('年内财务环比.xlsx 当前未发现，需通过采集程序重建。', text)
        self.assertIn('[逐年财务同比.xlsx](../逐年财务同比.xlsx)', text)
        self.assertIn('[行业财务对比.xlsx](../../行业财务对比.xlsx)', text)
        self.assertNotIn('[历史披露版本](历史披露版本/README.md)', text)
        hk_section = section(text, '## 港股定期报告与业绩公告', '## 补充资料')
        self.assertIn('本年度暂无港股定期报告', hk_section)
        # The HK manifest lists 港交所一季报.pdf for 2024, but that file is absent.
        self.assertNotIn('港交所一季报.pdf', text)
        self.assertNotIn('2024-04-29', text)
        self.assertNotIn('| 业绩公告 |', text)
        self._assert_links_resolve(self.archive / '银行/600036招商银行/2024/README.md')

    def test_hk_fallback_scans_existing_regular_files_without_manifest_rows(self):
        archive_readmes.generate()
        text = self._read('银行/601658邮储银行/2017/README.md')
        hk_section = section(text, '## 港股定期报告与业绩公告', '## 补充资料')
        rows = table_rows(hk_section)
        self.assertEqual([row[0] for row in rows], ['一季报', '中报', '三季报'])
        for row, kind in zip(rows, ('一季报', '中报', '三季报')):
            filename = f'港交所{kind}.pdf'
            self.assertEqual(row, [kind, '—', '定期报告', f'[{filename}]({filename})'])
        self.assertNotIn('本年度暂无港股定期报告', hk_section)
        self.assertNotIn('港交所年报.pdf', text)
        # Missing A-share rows are not invented; their stored statuses stay visible.
        a_section = section(text, '| 报告 | 披露日期 | PDF 采集状态 | 三表采集状态 | 原文 |',
                            '## 港股定期报告与业绩公告')
        a_rows = table_rows(a_section)
        self.assertEqual(len(a_rows), 4)
        self.assertEqual(a_rows[0], ['一季报', '—', '未检索到A股公告', '未查到报表', '未归档'])
        self._assert_links_resolve(self.archive / '银行/601658邮储银行/2017/README.md')

    def test_hk_manifest_absent_falls_back_to_scanning_all_years(self):
        archive_readmes.generate()
        self.hk_manifest.unlink()
        archive_readmes.generate()
        self.assertFalse(self.hk_manifest.exists())
        self.assertEqual(archive_readmes.read_hk_manifest(), [])

        text = self._read('银行/600036招商银行/2025/README.md')
        hk_section = section(text, '## 港股定期报告与业绩公告', '## 补充资料')
        rows = table_rows(hk_section)
        self.assertEqual([row[0] for row in rows], list(PERIODS))
        for row, kind in zip(rows, PERIODS):
            filename = f'港交所{kind}.pdf'
            self.assertEqual(row, [kind, '—', '定期报告', f'[{filename}]({filename})'])
        self.assertNotIn('| 业绩公告 |', hk_section)
        self._assert_links_resolve(self.archive / '银行/600036招商银行/2025/README.md')

        # Other folder's files still exist; fallback applies there too.
        other = self._read('银行/601658邮储银行/2017/README.md')
        self.assertEqual(
            [row[0] for row in table_rows(section(other, '## 港股定期报告与业绩公告', '## 补充资料'))],
            ['一季报', '中报', '三季报'],
        )

    def test_hk_results_announcements_are_listed_with_manifest_dates_and_types(self):
        base = self.archive / '银行/600036招商银行/2025'
        self._pdf(base / '港交所一季报业绩报告.pdf')
        self._pdf(base / '港交所中报业绩公告.pdf')
        self.hk_rows = self.hk_rows + [
            hk_row('600036.SH', '招商银行', '03968.HK', '2025-03-31', '一季报',
                   '港交所一季报业绩报告.pdf', '2025-04-30', '业绩公告'),
            hk_row('600036.SH', '招商银行', '03968.HK', '2025-06-30', '中报',
                   '港交所中报业绩公告.pdf', '2025-08-29', '业绩公告'),
        ]
        self._write_hk_manifest(self.hk_rows)
        psbc = self.archive / '银行/601658邮储银行/2017'
        self._pdf(psbc / '港交所中报业绩公告.pdf')

        archive_readmes.generate()
        text = self._read('银行/600036招商银行/2025/README.md')
        hk_section = section(text, '## 港股定期报告与业绩公告', '## 补充资料')
        self.assertEqual(table_rows(hk_section), [
            ['一季报', '2025-04-30', '业绩公告', '[港交所一季报.pdf](港交所一季报.pdf)'],
            ['一季报', '2025-04-30', '业绩公告',
             '[港交所一季报业绩报告.pdf](港交所一季报业绩报告.pdf)'],
            ['中报', '2025-08-29', '定期报告', '[港交所中报.pdf](港交所中报.pdf)'],
            ['中报', '2025-08-29', '业绩公告',
             '[港交所中报业绩公告.pdf](港交所中报业绩公告.pdf)'],
            ['三季报', '2025-10-30', '业绩公告', '[港交所三季报.pdf](港交所三季报.pdf)'],
            ['年报', '2026-03-27', '定期报告', '[港交所年报.pdf](港交所年报.pdf)'],
        ])
        supp = section(text, '## 补充资料', '## 如何核对季度变化')
        self.assertNotIn('港交所一季报业绩报告.pdf', supp)
        self.assertNotIn('港交所中报业绩公告.pdf', supp)
        self._assert_links_resolve(base / 'README.md')

        psbc_text = self._read('银行/601658邮储银行/2017/README.md')
        psbc_hk = section(psbc_text, '## 港股定期报告与业绩公告', '## 补充资料')
        self.assertEqual(table_rows(psbc_hk), [
            ['一季报', '—', '定期报告', '[港交所一季报.pdf](港交所一季报.pdf)'],
            ['中报', '—', '定期报告', '[港交所中报.pdf](港交所中报.pdf)'],
            ['中报', '—', '业绩公告',
             '[港交所中报业绩公告.pdf](港交所中报业绩公告.pdf)'],
            ['三季报', '—', '定期报告', '[港交所三季报.pdf](港交所三季报.pdf)'],
        ])
        self._assert_links_resolve(psbc / 'README.md')


# ===========================================================================
# History README
# ===========================================================================
class HistoryReadmeTests(ArchiveFixture):
    def test_history_readme_lists_pdfs_and_five_level_manifest_link(self):
        archive_readmes.generate()
        path = self.archive / '银行/600036招商银行/2025/历史披露版本/README.md'
        text = path.read_text(encoding='utf-8')
        self.assertTrue(text.startswith('# 招商银行 2025 年历史披露版本\n'))
        self.assertIn(
            '- [招商银行_2025年报_2026-03-20_旧稿.pdf]'
            '(招商银行_2025年报_2026-03-20_旧稿.pdf)',
            text,
        )
        self.assertIn(
            '- [招商银行_2025年报_2026-03-27_更正稿.pdf]'
            '(招商银行_2025年报_2026-03-27_更正稿.pdf)',
            text,
        )
        self.assertNotIn('历史说明.txt', text)
        self.assertIn('[该年度的主归档](../README.md)', text)
        self.assertIn('[采集清单](../../../../../采集/数据/采集清单.csv)', text)
        self.assertNotIn('(../../../采集/', text)
        self.assertNotIn('(../../采集/', text)
        self._assert_links_resolve(path)

    def test_empty_history_folder_has_placeholder_and_resolving_links(self):
        archive_readmes.generate()
        path = self.archive / '银行/601658邮储银行/2017/历史披露版本/README.md'
        text = path.read_text(encoding='utf-8')
        self.assertTrue(text.startswith('# 邮储银行 2017 年历史披露版本\n'))
        self.assertIn('暂未发现历史披露 PDF。', text)
        self.assertIn('[该年度的主归档](../README.md)', text)
        self.assertIn('[采集清单](../../../../../采集/数据/采集清单.csv)', text)
        self._assert_links_resolve(path)

    def test_history_readme_not_generated_for_years_without_history_folder(self):
        archive_readmes.generate()
        self.assertFalse((self.archive / '银行/000001平安银行/2016/历史披露版本').exists())
        self.assertFalse((self.archive / '银行/600036招商银行/2024/历史披露版本').exists())
        self.assertFalse((self.archive / '保险/601318中国平安/2016/历史披露版本').exists())
        self.assertIn('各年度暂未归档历史披露版本。',
                      self._read('银行/000001平安银行/README.md'))


# ===========================================================================
# Verification README
# ===========================================================================
class VerificationReadmeTests(ArchiveFixture):
    def test_verification_readme_lists_year_csvs_and_links(self):
        archive_readmes.generate()
        path = self.archive / '数据核验/README.md'
        text = path.read_text(encoding='utf-8')
        self.assertTrue(text.startswith('# 财务数据核验\n'))
        self.assertIn('- [2024.csv](2024.csv)', text)
        self.assertIn('- [2025.csv](2025.csv)', text)
        self.assertLess(text.index('2024.csv'), text.index('2025.csv'))
        self.assertNotIn('notes.txt', text)
        self.assertNotIn('手工笔记', text)
        self.assertIn('同花顺与东方财富', text)
        self.assertIn('不代表已自动调账', text)
        for link in ('[采集说明](../../采集/README.md)',
                     '[采集清单](../../采集/数据/采集清单.csv)',
                     '[财报总目录](../README.md)'):
            self.assertIn(link, text)
        self._assert_links_resolve(path)
        self.assertEqual(
            (self.archive / '数据核验/手工笔记.md').read_text(encoding='utf-8'),
            '保留手工核验说明。\n',
        )

    def test_verification_readme_created_when_directory_missing(self):
        shutil.rmtree(self.archive / '数据核验')
        archive_readmes.generate()
        path = self.archive / '数据核验/README.md'
        self.assertTrue(path.is_file())
        text = path.read_text(encoding='utf-8')
        self.assertIn('暂无年度核验文件。', text)
        self._assert_links_resolve(path)
        self.assertIn('[数据核验说明](数据核验/README.md)', self._read('README.md'))


# ===========================================================================
# Generation scope, idempotency and missing optional inputs
# ===========================================================================
class EdgeCaseTests(ArchiveFixture):
    def test_generate_only_touches_catalog_dirs_and_leaves_strays_and_manual_files(self):
        manual = {
            rel: (self.archive / rel).read_bytes()
            for rel in (
                '手工文件.md', 'README.txt', '采集清单.csv', '银行/手工说明.md',
                '银行/600036招商银行/手工说明.md',
                '银行/600036招商银行/2025/手工说明.md',
                '数据核验/手工笔记.md', '数据核验/notes.txt',
                '汇总工作簿/README.md', '汇总工作簿/遗留.xlsx',
                '未知行业/999999幽灵公司/2025/README.md',
                '旧公司-2025/README.md',
                '银行/999999幽灵公司/2025/README.md',
                '银行/600036招商银行/2026/留档.txt',
            )
        }
        archive_readmes.generate()
        for rel, data in manual.items():
            self.assertEqual((self.archive / rel).read_bytes(), data, rel)

        # Manifest-only industry/company/year directories are never created.
        self.assertFalse((self.archive / '食品饮料').exists())
        self.assertFalse((self.archive / '银行/601398工商银行').exists())
        self.assertFalse((self.archive / '银行/600036招商银行/2027').exists())
        # Existing stray year/industry/company dirs get no README and are unlisted.
        self.assertFalse((self.archive / '银行/600036招商银行/2026/README.md').exists())
        self.assertFalse((self.archive / '未知行业/README.md').exists())
        self.assertEqual(
            (self.archive / '银行/999999幽灵公司/2025/README.md').read_text(encoding='utf-8'),
            '# 未列入清单的公司手写哨兵\n',
        )

        for rel in ('README.md', '银行/README.md', '银行/600036招商银行/README.md',
                    '保险/README.md', '保险/601318中国平安/README.md'):
            text = self._read(rel)
            self.assertNotIn('2026', text, rel)
            self.assertNotIn('2027', text, rel)
        for path in self._generated_readmes():
            text = path.read_text(encoding='utf-8')
            for absent in ('东鹏饮料', '工商银行', '幽灵', '旧公司-2025', '汇总工作簿'):
                self.assertNotIn(absent, text, path)

        # 数据核验 has its own README but is not treated as an industry.
        self.assertTrue((self.archive / '数据核验/README.md').is_file())
        industry_section = section(self._read('README.md'), '## 行业入口', '## 公司年度入口')
        self.assertNotIn('数据核验', industry_section)

    def test_generate_does_not_create_summary_workbook_or_old_flat_layout(self):
        shutil.rmtree(self.archive / '汇总工作簿')
        archive_readmes.generate()
        self.assertFalse((self.archive / '汇总工作簿').exists())
        self.assertFalse((self.archive / '招商银行-2025').exists())
        self.assertNotIn('汇总工作簿', self._read('README.md'))

    def test_generate_is_idempotent_and_updates_only_changed_readme(self):
        archive_readmes.generate()
        paths = self._generated_readmes()
        old = 1_000_000_000
        for path in paths:
            os.utime(path, (old, old))
        old_mtimes = {path: path.stat().st_mtime_ns for path in paths}
        before = {path: path.read_bytes() for path in paths}

        archive_readmes.generate()
        for path in paths:
            self.assertEqual(path.read_bytes(), before[path], path)
            self.assertEqual(path.stat().st_mtime_ns, old_mtimes[path], path)

        changed = [dict(row) for row in self.manifest_rows]
        index = next(i for i, row in enumerate(changed)
                     if row['公司'] == '平安银行' and row['报告期'] == '2016-03-31')
        changed[index]['披露日期'] = '2016-04-22'
        self._write_manifest(changed)
        archive_readmes.generate()

        target = self.archive / '银行/000001平安银行/2016/README.md'
        target_text = target.read_text(encoding='utf-8')
        self.assertIn('| 一季报 | 2016-04-22 |', target_text)
        self.assertNotIn('| 一季报 | 2016-04-21 |', target_text)
        self.assertNotEqual(target.read_bytes(), before[target])
        self.assertNotEqual(target.stat().st_mtime_ns, old_mtimes[target])
        for path in paths:
            if path == target:
                continue
            self.assertEqual(path.read_bytes(), before[path], path)
            self.assertEqual(path.stat().st_mtime_ns, old_mtimes[path], path)

        # write() itself reports False and leaves mtime untouched when unchanged.
        probe = self.temp / 'probe'
        self.assertTrue(archive_readmes.write(probe, ['# Probe', '', 'same']))
        probe_file = probe / 'README.md'
        os.utime(probe_file, (old, old))
        stamp = probe_file.stat().st_mtime_ns
        self.assertFalse(archive_readmes.write(probe, ['# Probe', '', 'same']))
        self.assertEqual(probe_file.stat().st_mtime_ns, stamp)
        self.assertTrue(archive_readmes.write(probe, ['# Probe', '', 'changed']))
        self.assertNotEqual(probe_file.stat().st_mtime_ns, stamp)

    def test_empty_manifest_generates_placeholders_without_creating_industry_dirs(self):
        self._write_manifest([])
        archive_readmes.generate()
        root = self._read('README.md')
        self.assertTrue(root.startswith('# 财报\n'))
        self.assertIn('清单中的公司年度目录尚未归档。', root)
        self.assertIn('暂无已归档的公司年度目录。', root)
        self.assertNotIn('[银行]', root)
        self.assertNotIn('[保险]', root)
        self.assertNotIn('东鹏饮料', root)
        # No industry/company/year README is created just because fixture dirs exist.
        self.assertFalse((self.archive / '银行/README.md').exists())
        self.assertFalse((self.archive / '银行/000001平安银行/README.md').exists())
        self.assertFalse((self.archive / '银行/000001平安银行/2016/README.md').exists())
        self.assertFalse((self.archive / '保险/README.md').exists())
        self.assertFalse((self.archive / '食品饮料').exists())
        # Verification README is independent of industry coverage and links resolve.
        self.assertTrue((self.archive / '数据核验/README.md').is_file())
        self._assert_links_resolve(self.archive / 'README.md')
        self._assert_links_resolve(self.archive / '数据核验/README.md')

    def test_generate_works_when_hk_manifest_is_missing_from_the_start(self):
        self.hk_manifest.unlink()
        self.assertTrue(archive_readmes.generate())
        for path in self._generated_readmes():
            self.assertTrue(path.is_file(), path)
            self._assert_links_resolve(path)
        text = self._read('银行/600036招商银行/2025/README.md')
        hk_section = section(text, '## 港股定期报告与业绩公告', '## 补充资料')
        rows = table_rows(hk_section)
        self.assertEqual([row[0] for row in rows], list(PERIODS))
        for row in rows:
            self.assertEqual(row[1:3], ['—', '定期报告'])


if __name__ == '__main__':
    unittest.main()
