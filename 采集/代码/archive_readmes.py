"""Regenerate directory documentation for the local report archive.

Layout: ``财报/{行业}/{6位证券代码+公司名}/{年份}/``.  Each year folder holds
A-share reports (``一季报.pdf`` / ``中报.pdf`` / ``三季报.pdf`` / ``年报.pdf``),
Hong Kong regular reports (``港交所一季报.pdf`` / ``港交所中报.pdf`` /
``港交所三季报.pdf`` / ``港交所年报.pdf``), supplementary HK operating data /
comparison clues / prospectus, ``年内财务环比.xlsx`` and an optional
``历史披露版本/`` folder.  ``逐年财务同比.xlsx`` lives in the company folder and
``行业财务对比.xlsx`` in the industry folder.

The manifest supplies reported coverage and names.  The filesystem supplies
actual directory and file presence.  The optional HK manifest supplies Hong
Kong disclosure dates and document types; when it is absent, existing HK
regular-report files are scanned and listed with ``—`` fallbacks.

Run from any directory with Python 3.10+.
"""
import argparse
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / '财报'
MANIFEST = ROOT / '采集/数据/采集清单.csv'
HK_MANIFEST = ROOT / '采集/数据/港股采集清单.csv'
HK_MATRIX = ROOT / '采集/数据/港股报告可得性矩阵.csv'
PERIODS = ('一季报', '中报', '三季报', '年报')
HISTORY_DIR = '历史披露版本'
VERIFICATION_DIR = '数据核验'
HK_PREFIX = '港交所'
HK_REGULAR_NAMES = tuple(f'{HK_PREFIX}{kind}.pdf' for kind in PERIODS)
HK_RESULT_SUFFIXES = ('业绩公告', '业绩报告')
HK_RESULT_NAMES = tuple(
    f'{HK_PREFIX}{kind}{suffix}.pdf'
    for kind in PERIODS
    for suffix in HK_RESULT_SUFFIXES
)
SUPPLEMENT_GLOBS = ('港交所*.pdf', '首次公开发行股票招股说明书.pdf')


def write(folder, lines):
    """Write ``folder/README.md`` as UTF-8 only when its content changes."""
    text = '\n'.join(lines).rstrip() + '\n'
    path = folder / 'README.md'
    if path.is_file() and path.read_text(encoding='utf-8') == text:
        return False
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8', newline='\n')
    return True


def local_pdf(year, kind, row):
    """Describe the local A-share PDF for one report period.

    A retained local PDF whose manifest status says the corrected notice failed
    to download is an old draft, not the current report.  Its link text and
    the pending-notice link must say so; the pending notice is the source.
    """
    path = year / f'{kind}.pdf'
    if path.is_file():
        if (row or {}).get('PDF状态', '').startswith('下载失败'):
            # A correction was detected but its download/validation failed.  The
            # manifest's source points at that pending notice, not at the old PDF.
            pending = f' · [待下载公告]({row["来源"]})' if row.get('来源') else ''
            return f'[旧稿 {path.name}]({path.name})（更正稿未落盘）{pending}'
        local = f'[{path.name}]({path.name})'
        return local + (f' · [公告原文]({row["来源"]})' if row and row.get('来源') else '')
    if row and row.get('来源'):
        return f'[公告原文]({row["来源"]})'
    return '未归档'


def hk_report_kind(filename):
    """Return the report kind for an HK periodic report or results announcement."""
    for kind in PERIODS:
        if filename in (
            f'{HK_PREFIX}{kind}.pdf',
            f'{HK_PREFIX}{kind}业绩公告.pdf',
            f'{HK_PREFIX}{kind}业绩报告.pdf',
        ):
            return kind
    return None


def supplement_pdfs(folder):
    """Return only supplementary files (HK reports and results are excluded)."""
    found = []
    for pattern in SUPPLEMENT_GLOBS:
        for path in sorted(folder.glob(pattern)):
            if (
                path.is_file()
                and hk_report_kind(path.name) is None
                and path not in found
            ):
                found.append(path)
    return found


def supplement_note(filename):
    """Explain why a supplementary file is not part of the three statements."""
    if '比较数据线索' in filename:
        return '（仅比较数据线索，不构成三表）'
    if '经营数据' in filename:
        return '（仅经营数据，不构成三表）'
    if '招股说明书' in filename:
        return '（仅补查资料，不构成三表）'
    return '（补充资料，不构成三表）'


def _symbol6(company):
    return str(company.get('证券代码') or '').strip()[:6]


def company_dir_name(company):
    """Directory name for a company: six-digit code followed by its name."""
    return f"{_symbol6(company)}{str(company.get('公司') or '').strip()}"


def display_name(company):
    name = str(company.get('公司') or '').strip()
    code = str(company.get('证券代码') or '').strip()
    return f'{name}（{code}）' if code else name


def read_manifest():
    with MANIFEST.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def read_hk_manifest():
    """Read the optional HK manifest; a missing file simply means no metadata."""
    if not HK_MANIFEST.is_file():
        return []
    with HK_MANIFEST.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def archive_catalog(rows):
    """Return ``[(industry, [company_entry, ...]), ...]`` for actual year dirs.

    Only companies and years that occur in the manifest *and* have an existing
    ``财报/{行业}/{6位代码+公司名}/{年份}`` directory are included.  Stray
    directories (``数据核验``, old layouts, unlisted companies/years) are
    ignored rather than treated as industries, companies or years.
    """
    industries = {}
    for row in rows:
        industry = str(row.get('行业') or '').strip() or '其他'
        name = str(row.get('公司') or '').strip()
        if not name:
            continue
        dirname = f"{_symbol6(row)}{name}"
        companies = industries.setdefault(industry, {})
        if dirname not in companies:
            companies[dirname] = {
                'company': row,
                'name': name,
                'dirname': dirname,
                'rows': [],
                'years': set(),
            }
        entry = companies[dirname]
        entry['rows'].append(row)
        year = str(row.get('报告期') or '')[:4]
        if len(year) == 4 and year.isdigit() and (ARCHIVE / industry / dirname / year).is_dir():
            entry['years'].add(year)

    catalog = []
    for industry, companies in industries.items():
        active = []
        for entry in companies.values():
            if entry['years']:
                entry['years'] = sorted(entry['years'])
                active.append(entry)
        if active:
            catalog.append((industry, active))
    return catalog


def _hk_index(company, year, hk_rows):
    """Map filenames to HK manifest rows for one company and report year."""
    code = _symbol6(company)
    name = str(company.get('公司') or '').strip()
    index = {}
    for row in hk_rows or []:
        if str(row.get('报告期') or '')[:4] != year:
            continue
        row_code = str(row.get('证券代码') or '').strip()[:6]
        row_name = str(row.get('公司') or '').strip()
        if row_code:
            if row_code != code:
                continue
        elif row_name != name:
            continue
        filename = str(row.get('文件名') or '').strip()
        if not filename:
            kind = str(row.get('报告类型') or '').strip()
            if kind in PERIODS:
                filename = f'{HK_PREFIX}{kind}.pdf'
        if filename:
            index.setdefault(Path(filename).name, row)
    return index


def hk_report_rows(folder, company, year, hk_rows=None):
    """Rows for the HK report table, restricted to existing files.

    Both periodic reports (``港交所一季报.pdf`` …) and results announcements
    (``港交所一季报业绩公告.pdf`` …) are listed.  The HK manifest is preferred
    for disclosure dates and document types.  If it is absent (or lacks a row)
    the files are still listed, with the document type inferred from the name
    and ``—`` for the missing disclosure date.
    """
    indexed = _hk_index(company, year, hk_rows or [])
    found = []
    for path in sorted(folder.glob(f'{HK_PREFIX}*.pdf')):
        kind = hk_report_kind(path.name)
        if kind is None:
            continue
        filename = path.name
        row = indexed.get(filename, {})
        fallback_type = '定期报告' if filename in HK_REGULAR_NAMES else '业绩公告'
        found.append({
            '_order': (PERIODS.index(kind), filename not in HK_REGULAR_NAMES, filename),
            '_kind': kind,
            '报告': kind,
            '披露日期': str(row.get('披露日期') or '').strip() or '—',
            '文档类型': str(row.get('文档类型') or '').strip() or fallback_type,
            '文件名': filename,
        })
    found.sort(key=lambda item: item['_order'])
    return [
        {key: value for key, value in item.items() if not key.startswith('_')}
        for item in found
    ]


def year_lines(folder, company, year, rows, hk_rows=None):
    """Build the README for one existing ``{行业}/{代码+公司}/{年份}`` folder."""
    name = str(company.get('公司') or '').strip()
    code = str(company.get('证券代码') or '').strip()
    title = f'{display_name(company)}{year} 年财报' if code else f'{display_name(company)} {year} 年财报'
    by_type = {row.get('报告类型'): row for row in rows}
    lines = [
        f'# {title}',
        '',
        f'查找{name}在 {year} 年各季的 A 股公告原件、港股定期报告与补充资料、年内环比时，'
        '从下表选择报告期。披露日期用于判断在估值日能否使用该份报告。',
        '',
        '下表按报告期列示 A 股下载状态与三表采集状态，便于定位缺少的是公告还是财务数据。',
        '',
        '| 报告 | 披露日期 | PDF 采集状态 | 三表采集状态 | 原文 |',
        '| --- | --- | --- | --- | --- |',
    ]
    for kind in PERIODS:
        row = by_type.get(kind, {})
        lines.append(f'| {kind} | {row.get("披露日期") or "—"} | '
                     f'{row.get("PDF状态", "清单暂无记录")} | '
                     f'{row.get("同花顺状态", "清单暂无记录")} | {local_pdf(folder, kind, row)} |')
    lines += ['', '状态来自[财报采集清单](../../../../采集/数据/采集清单.csv)。'
              'PDF 文件名链接打开本地归档，“公告原文”链接打开采集清单记录的披露地址。'
              '缺表或未检索到公告的报告期保留缺失状态。', '']

    hk_rows_for_year = hk_report_rows(folder, company, year, hk_rows)
    lines += ['## 港股定期报告与业绩公告', '',
              '港股定期报告与业绩公告和 A 股同目录，文件名以 `港交所` 开头；文档类型按港股采集清单区分'
              '“定期报告”与“业绩公告”，原件链接指向本年度目录内的文件。', '']
    if hk_rows_for_year:
        lines += ['| 报告 | 披露日期 | 文档类型 | 原件 |',
                  '| --- | --- | --- | --- |']
        for item in hk_rows_for_year:
            lines.append(f'| {item["报告"]} | {item["披露日期"]} | {item["文档类型"]} | '
                         f'[{item["文件名"]}]({item["文件名"]}) |')
        hk_links = []
        if HK_MANIFEST.is_file():
            hk_links.append('逐份披露信息见[港股采集清单](../../../../采集/数据/港股采集清单.csv)')
        if HK_MATRIX.is_file():
            hk_links.append('未归档期间的原因可对照'
                            '[港股报告可得性矩阵](../../../../采集/数据/港股报告可得性矩阵.csv)')
        if hk_links:
            lines += ['', '；'.join(hk_links) + '。']
    else:
        lines.append('- 本年度暂无港股定期报告或业绩公告；港股经营数据、比较数据线索或招股说明书等'
                     '补充资料见下方“补充资料”。')
        if HK_MATRIX.is_file():
            lines += ['', '可否取得港股定期报告或业绩公告见'
                      '[港股报告可得性矩阵](../../../../采集/数据/港股报告可得性矩阵.csv)。']

    supplements = supplement_pdfs(folder)
    lines += ['', '## 补充资料', '',
              '港股定期报告与业绩公告和 A 股同目录；季度经营数据、比较数据线索与招股说明书仅供补查，'
              '不视为三表齐全；补充原件不改变同花顺三表状态。', '']
    if supplements:
        for path in supplements:
            lines.append(f'- [{path.name}]({path.name}){supplement_note(path.name)}')
    else:
        lines.append('- 本年度暂未归档港股经营数据、比较数据线索或招股说明书等补充资料。')
    lines += ['',
              '检索背景与口径见[上市前报告补查说明](../../../../采集/数据/上市前报告补查说明.md)，'
              '逐期记录见[上市前报告补查表](../../../../采集/数据/上市前报告补查.csv)。'
              '缺资产负债表或完全无三表的逐期检索另见'
              '[缺资产负债表历史报告期补查说明](../../../../采集/数据/缺资产负债表历史报告期补查说明.md)。',
              '']

    lines += ['## 如何核对季度变化', '']
    if (folder / '年内财务环比.xlsx').is_file():
        lines.append('- [年内财务环比.xlsx](年内财务环比.xlsx) 含年内环比、报告原值、资产负债表、'
                     '利润表、现金流量表和数据核验。核对第三季度单季收入时，用前三季度累计收入减去'
                     '中报收入，再与第二季度单季收入比较。核对资产或负债时，直接比较相邻季末余额。')
    else:
        lines.append('- 年内财务环比.xlsx 当前未发现，需通过采集程序重建。')
    if (folder.parent / '逐年财务同比.xlsx').is_file():
        lines.append('- [逐年财务同比.xlsx](../逐年财务同比.xlsx) 含全年同比、前三季度同比和报告原值；'
                     '公司各年度入口见[公司目录](../README.md)。')
    else:
        lines.append('- 逐年财务同比.xlsx 当前未发现，需通过采集程序重建；'
                     '公司各年度入口见[公司目录](../README.md)。')
    if (folder.parent.parent / '行业财务对比.xlsx').is_file():
        lines.append('- [行业财务对比.xlsx](../../行业财务对比.xlsx) 含年度对比、前三季度对比、报告原值'
                     '与数据覆盖工作表，用于同一报告期内同行业公司的横向比较。')
    else:
        lines.append('- 行业财务对比.xlsx 当前未发现，需通过采集程序重建。')
    if (folder / HISTORY_DIR).is_dir():
        lines.append('- [历史披露版本](历史披露版本/README.md) 保存同一报告期的其他披露稿，'
                     '用于追溯公告更正和核对差异。')
    lines += ['- [公司目录](../README.md) 按年度列出本公司财报与逐年财务同比工作簿。',
              '- [所属行业](../../README.md) 按公司列出本行业年度入口。',
              '- [财报总目录](../../../README.md) 按行业列出全部财报入口。',
              '- [数据核验说明](../../../数据核验/README.md) 按年度查看同花顺与东方财富的核验结果。',
              '- 采集和工作簿生成流程见[采集说明](../../../../采集/README.md)。'
              '仅补查本年度时，使用单年度参数及独立输出目录，核验后合并，避免覆盖跨年同比工作簿。',
              '- 公司、报告期、披露日期与采集状态见[财报采集清单](../../../../采集/数据/采集清单.csv)。']
    return lines


def year_doc(folder, company, year, rows, hk_rows=None):
    """Write the README for one existing ``{行业}/{代码+公司}/{年份}`` folder."""
    write(folder, year_lines(folder, company, year, rows, hk_rows))


def history_doc(folder, name, year):
    """Write ``历史披露版本/README.md`` for an existing history folder."""
    pdfs = sorted(path for path in folder.glob('*.pdf') if path.is_file())
    lines = [
        f'# {name} {year} 年历史披露版本',
        '',
        '同一报告期出现多份披露稿时，在这里按公告日期和编号查找对应原件。'
        '核查历史估值先选择估值日已经公开的稿件，核查更正则同时打开前后两份公告，'
        '对照受影响的科目及附注。',
        '',
        '## 本地公告',
        '',
    ]
    if pdfs:
        lines += [f'- [{pdf.name}]({pdf.name})' for pdf in pdfs]
    else:
        lines.append('- 暂未发现历史披露 PDF。')
    lines += ['',
              '如涉及报表更正，应同时核对[该年度的主归档](../README.md)、公告正文与'
              '[采集清单](../../../../../采集/数据/采集清单.csv)，'
              '按研究时点可取得的披露数据选择财务口径。历史稿用于追溯更正，同一报告期仅计一次。']
    write(folder, lines)


def company_doc(folder, company, years):
    """Write the README for one existing company folder."""
    name = str(company.get('公司') or '').strip()
    code = str(company.get('证券代码') or '').strip()
    industry = str(company.get('行业') or '').strip()
    label = display_name(company)
    scope = f'在{industry}行业的' if industry else ''
    lines = [
        f'# {label}财报',
        '',
        f'本目录保存{label}{scope}年度目录与逐年财务同比工作簿。'
        '各年度 A 股与港股定期报告、业绩公告放在同一年度目录内，年度说明和跨年比较工作簿见下。',
        '',
        '## 年度目录',
        '',
    ]
    if years:
        lines += [f'- [{year}]({year}/README.md)' for year in years]
    else:
        lines.append('- 暂无已归档年度目录。')
    lines += ['', '## 逐年财务同比', '']
    if (folder / '逐年财务同比.xlsx').is_file():
        lines.append('- [逐年财务同比.xlsx](逐年财务同比.xlsx) 含全年同比、前三季度同比和报告原值，'
                     '用于同一公司跨年度的同口径比较。')
    else:
        lines.append('- 逐年财务同比.xlsx 当前未发现，需通过采集程序重建。')
    lines += ['', '## 历史披露版本', '']
    history_years = [year for year in years if (folder / year / HISTORY_DIR).is_dir()]
    if history_years:
        lines += [f'- [{year} 年历史披露版本]({year}/历史披露版本/README.md)'
                  for year in history_years]
    else:
        lines.append('- 各年度暂未归档历史披露版本。')
    lines += ['', '## 相关入口', '',
              '- [所属行业](../README.md) 按公司列出本行业年度入口与行业财务对比工作簿。',
              '- [财报总目录](../../README.md) 按行业列出全部财报入口。',
              '- [数据核验说明](../../数据核验/README.md) 按年度查看同花顺与东方财富的核验结果。',
              '- [采集清单](../../../采集/数据/采集清单.csv) 公司、报告期、披露日期与采集状态。',
              '- [采集说明](../../../采集/README.md) 采集和工作簿生成流程。']
    write(folder, lines)


def industry_doc(folder, industry, entries):
    """Write the README for one existing industry folder."""
    lines = [
        f'# {industry}行业财报',
        '',
        f'本目录汇总{industry}行业各公司的年度目录、逐年财务同比工作簿与行业财务对比工作簿。',
        '',
        '## 行业财务对比',
        '',
    ]
    if (folder / '行业财务对比.xlsx').is_file():
        lines.append('- [行业财务对比.xlsx](行业财务对比.xlsx) 含年度对比、前三季度对比、报告原值'
                     '与数据覆盖工作表，用于同一报告期内同行业公司的横向比较。')
    else:
        lines.append('- 行业财务对比.xlsx 当前未发现，需通过采集程序重建。')
    lines += ['', '## 公司目录', '']
    for entry in entries:
        years = '、'.join(f'[{year}]({entry["dirname"]}/{year}/README.md)'
                         for year in entry['years'])
        lines.append(f'- [{display_name(entry["company"])}]({entry["dirname"]}/README.md)：{years}')
    if not entries:
        lines.append('- 暂无已归档公司目录。')
    lines += ['', '## 相关入口', '',
              '- [财报总目录](../README.md) 按行业列出全部财报入口。',
              '- [数据核验说明](../数据核验/README.md) 按年度查看同花顺与东方财富的核验结果。',
              '- [采集清单](../../采集/数据/采集清单.csv) 公司、报告期、披露日期与采集状态。',
              '- [采集说明](../../采集/README.md) 采集和工作簿生成流程。']
    write(folder, lines)


def root_lines(catalog):
    """Build the root README from actual industries/companies/years."""
    lines = [
        '# 财报',
        '',
        '本目录按“行业—公司—年份”三级结构保存 A 股与港股定期报告、业绩公告、补充资料，'
        '以及采集程序生成的年度说明、工作簿和数据核验结果。',
        '',
        '## 目录规则',
        '',
        '- 目录层级为 `财报/{行业}/{6位证券代码+公司名}/{年份}/`，行业、公司名与证券代码取自'
        '[采集清单](../采集/数据/采集清单.csv)。',
        '- 同一家公司、同一年度的 A 股与港股定期报告、业绩公告放在同一个年度目录中。'
        'A 股定期报告文件名为 `一季报.pdf`、`中报.pdf`、`三季报.pdf`、`年报.pdf`。',
        '- 港股定期报告与 A 股同目录，文件名在报告类型前加 `港交所` 前缀，例如 '
        '`港交所一季报.pdf`、`港交所中报.pdf`、`港交所三季报.pdf`、`港交所年报.pdf`；'
        '港股业绩公告命名为 `港交所{报告类型}业绩公告.pdf`（个别 A 股转版为 '
        '`港交所{报告类型}业绩报告.pdf`）；文档类型区分定期报告与业绩公告，见各年度说明。',
        '- `年内财务环比.xlsx`：位于各年度目录内，含年内环比、报告原值、资产负债表、利润表、'
        '现金流量表和数据核验；核对第三季度单季收入时，用前三季度累计收入减去中报收入，'
        '再与第二季度单季收入比较。',
        '- `逐年财务同比.xlsx`：位于各公司目录（`财报/{行业}/{6位证券代码+公司名}/逐年财务同比.xlsx`），'
        '含全年同比、前三季度同比和报告原值，用于同一公司跨年度比较。',
        '- `行业财务对比.xlsx`：位于各行业文件夹（`财报/{行业}/行业财务对比.xlsx`），'
        '含年度对比、前三季度对比、报告原值与数据覆盖工作表，用于同行业公司横向比较。',
        '- `历史披露版本/`：同一报告期存在多份披露稿时，历史稿保存在对应年度目录的 '
        '`历史披露版本/` 下，用于追溯更正；同一报告期仅计一次。',
        '- `数据核验/`：按年度保存同花顺与东方财富的关键科目核验结果（`{年份}.csv`），'
        '见[数据核验说明](数据核验/README.md)。',
        '- `采集清单.csv`：[采集清单归档副本](采集清单.csv)，记录各报告期的披露日期、'
        '采集状态与公告原文地址。',
        '',
        '## 相关入口',
        '',
        '- [采集说明](../采集/README.md)：采集程序、运行方式与工作簿生成流程。',
        '- [采集数据说明](../采集/数据/README.md)：采集清单、港股采集清单、上市前报告补查、'
        '缺表白名单等数据文件说明。',
        '- [采集清单](../采集/数据/采集清单.csv)：报告期、披露日期、PDF 与三表采集状态、公告原文地址。',
        '- [上市前报告补查说明](../采集/数据/上市前报告补查说明.md)：港股定期报告、季度经营数据、'
        '比较数据线索与招股说明书的检索记录。',
        '- [上市前报告补查表](../采集/数据/上市前报告补查.csv)：逐期补查记录。',
        '- [缺资产负债表历史报告期补查说明](../采集/数据/缺资产负债表历史报告期补查说明.md)：'
        '缺资产负债表或完全无三表的逐期检索记录。',
        '',
        '## 行业入口',
        '',
    ]
    if HK_MANIFEST.is_file():
        lines.append('- [港股采集清单](../采集/数据/港股采集清单.csv)：港股定期报告与业绩公告的'
                     '逐份披露日期、文档类型、原始链接与本地文件。')
    if HK_MATRIX.is_file():
        lines.append('- [港股报告可得性矩阵](../采集/数据/港股报告可得性矩阵.csv)：各报告期港股'
                     '定期报告与业绩公告的检索结论及未归档原因。')
    if catalog:
        lines += [f'- [{industry}]({industry}/README.md)' for industry, _ in catalog]
    else:
        lines.append('- 清单中的公司年度目录尚未归档。')
    lines += ['', '## 公司年度入口', '']
    if catalog:
        for industry, entries in catalog:
            lines += [f'### {industry}', '']
            for entry in entries:
                year_links = '、'.join(
                    f'[{year}]({industry}/{entry["dirname"]}/{year}/README.md)'
                    for year in entry['years'])
                lines.append(f'- [{display_name(entry["company"])}]'
                             f'({industry}/{entry["dirname"]}/README.md)：{year_links}')
            lines.append('')
    else:
        lines += ['- 暂无已归档的公司年度目录。', '']
    return lines


def verification_doc():
    folder = ARCHIVE / VERIFICATION_DIR
    folder.mkdir(parents=True, exist_ok=True)
    files = sorted(path for path in folder.glob('[0-9][0-9][0-9][0-9].csv') if path.is_file())
    lines = [
        '# 财务数据核验',
        '',
        '按年度保存同花顺与东方财富的关键科目核验结果，来源为 batch_finance 采集结束时从临时目录发布的 CSV。'
        '每行对应一家公司、一个报告期、一张报表和一个科目，核对金额、币种、差额和核验状态。'
        '工作簿中的“数据核验”工作表使用同一批数据；核验差异不代表已自动调账，应回查原始披露。',
        '',
        '## 年度文件',
        '',
    ]
    if files:
        lines += [f'- [{path.name}]({path.name})' for path in files]
    else:
        lines.append('- 暂无年度核验文件。')
    lines += ['',
              '重新采集或核验原始响应见[采集说明](../../采集/README.md)，'
              '报告期清单见[采集清单](../../采集/数据/采集清单.csv)，'
              '返回[财报总目录](../README.md)。']
    write(folder, lines)


def generate():
    """Regenerate every README from the manifests and actual archive folders."""
    rows = read_manifest()
    hk_rows = read_hk_manifest()
    catalog = archive_catalog(rows)

    for industry, entries in catalog:
        industry_folder = ARCHIVE / industry
        for entry in entries:
            company = entry['company']
            company_folder = industry_folder / entry['dirname']
            for year in entry['years']:
                year_folder = company_folder / year
                year_rows = [row for row in entry['rows']
                             if str(row.get('报告期') or '')[:4] == year]
                year_doc(year_folder, company, year, year_rows, hk_rows)
                history = year_folder / HISTORY_DIR
                if history.is_dir():
                    history_doc(history, entry['name'], year)
            company_doc(company_folder, company, entry['years'])
        industry_doc(industry_folder, industry, entries)

    write(ARCHIVE, root_lines(catalog))
    verification_doc()
    return True


def index_lines(rows):
    """汇总清单中的证券和年份，不遍历本地 PDF，也不假设读者已下载文件。"""
    sectors = {}
    for row in rows:
        sector = row['行业']
        company = display_name(row)
        sectors.setdefault(sector, {}).setdefault(company, set()).add(row['报告期'][:4])
    lines = [
        '# 财报索引', '',
        '打开[行业护城河与估值分析](护城河与估值分析.md)，按行业或公司简称查找经营假设、三情景估值和评分。'
        '对照[研究总榜](../投资优先级汇总.md)和[模型研究](../模型/研究/README.md)核对排名与参数。', '',
        '按证券代码筛选 [A 股采集清单](../采集/数据/采集清单.csv) 查看披露日、三表状态及公告原文。'
        '港股请查 [港股清单](../采集/数据/港股采集清单.csv) 和 [可得性矩阵](../采集/数据/港股报告可得性矩阵.csv)。',
        '', '先在行业目录查行业财务对比，再到公司目录查逐年财务同比。年份目录保存年内财务环比、公司公告 PDF 与港交所原件。'
        '单一公司行业不生成同行比较表。`数据核验/` 目录按年列示同花顺金额、东方财富对照值、差额与核验状态。', '',
        '下表按清单分组。年份只表示检索范围，缺失季度和下载失败均以逐期状态为准。', '',
        '| 行业 | 企业数 | 检索年份 | 企业与代码 |', '| --- | ---: | --- | --- |']
    for sector, companies in sorted(sectors.items()):
        years = set().union(*companies.values())
        lines.append(f"| {sector} | {len(companies)} | {min(years)}–{max(years)} | {'、'.join(sorted(companies))} |")
    lines.extend(['', '## 本机归档', '',
        '按 `行业/六位代码及公司名/年份` 查阅 A 股与港股原件和年内财务环比。'
        '逐年同比在公司目录，同行对比在行业目录。更正稿下载失败时，原有文件只供追溯，不能代替待核公告。'
        '季末资产负债直接比较，单季利润和现金流从同口径累计数相减。', '',
        'PDF、归档工作簿和逐年核验表仅在本机保存。见 [采集流程](../采集/README.md)。'
        '如需逐份原文导航，运行 `python -B 采集/代码/archive_readmes.py --detailed`。'])
    return lines


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='由财报清单生成导航')
    parser.add_argument('--detailed', action='store_true', help='生成本机逐层说明，含原件链接')
    if parser.parse_args().detailed:
        generate()
    else:
        write(ARCHIVE, index_lines(read_manifest()))
    print('财报索引已生成。')
