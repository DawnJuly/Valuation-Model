"""Regenerate directory documentation for the local report archive.

The manifest supplies reported coverage. The filesystem supplies file presence.
Run from any directory with Python 3.10+.
"""
import csv
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / '财报归档'
MANIFEST = ROOT / '采集/数据/采集清单.csv'
PERIODS = ('一季报', '中报', '三季报', '年报')


def write(folder, lines):
    text = '\n'.join(lines).rstrip() + '\n'
    path = folder / 'README.md'
    if not path.exists() or path.read_text(encoding='utf-8') != text:
        path.write_text(text, encoding='utf-8', newline='\n')


def counts(rows, field):
    return '、'.join(f'{status} {count} 期' for status, count in Counter(
        row[field] for row in rows).items()) or '清单暂无记录'


def local_pdf(year, kind, row):
    path = year / f'{kind}.pdf'
    if path.is_file():
        local = f'[{path.name}]({path.name})'
        return local + (f' · [公告原文]({row["来源"]})' if row and row.get('来源') else '')
    if row and row['来源']:
        return f'[公告原文]({row["来源"]})'
    return '未归档'


def year_doc(year, company, rows):
    by_type = {row['报告类型']: row for row in rows}
    lines = [
        f'# {company["公司"]}（{company["证券代码"]}）{year.name} 年财报',
        '',
        f'查找{company["公司"]}在 {year.name} 年各季的公告原件和年内环比时，从下表选择报告期。披露日期用于判断在估值日能否使用该份报告。',
        '',
        f'本地有 {sum((year / (kind + ".pdf")).is_file() for kind in PERIODS)} 份主报告。下载状态与三表采集状态分别列示，便于定位缺少的是公告还是财务数据。',
        '',
        '| 报告 | 披露日期 | PDF 采集状态 | 三表采集状态 | 原文 |',
        '| --- | --- | --- | --- | --- |',
    ]
    for kind in PERIODS:
        row = by_type.get(kind, {})
        lines.append(f'| {kind} | {row.get("披露日期") or "—"} | '
                     f'{row.get("PDF状态", "清单暂无记录")} | '
                     f'{row.get("同花顺状态", "清单暂无记录")} | {local_pdf(year, kind, row)} |')
    lines += ['', '状态来自[财报采集清单](../../../../采集/数据/采集清单.csv)。'
              'PDF 文件名链接打开本地归档，“公告原文”链接打开采集清单记录的披露地址。缺表或未检索到公告的报告期保留缺失状态。', '',
              '## 如何核对季度变化', '']
    if (year / '年内财务环比.xlsx').is_file():
        lines.append('- [年内财务环比.xlsx](年内财务环比.xlsx) 含年内环比、报告原值、资产负债表、利润表、现金流量表和数据核验。核对第三季度单季收入时，用前三季度累计收入减去中报收入，再与第二季度单季收入比较。核对资产或负债时，直接比较相邻季末余额。')
    else:
        lines.append('- 年内财务环比.xlsx 当前未发现，需通过采集程序重建。')
    if (year / '历史披露版本').is_dir():
        lines.append('- [历史披露版本](历史披露版本/README.md) 保存同一报告期的其他披露稿，用于追溯公告更正和核对差异。')
    lines += ['- [公司归档](../README.md) 提供跨年同比与其他年度。',
              '- 采集和工作簿生成流程见[采集说明](../../../../采集/README.md)。'
              '仅补查本年度时，使用单年度参数及独立输出目录，核验后合并，避免覆盖跨年同比工作簿。']
    write(year, lines)


def generate():
    with MANIFEST.open(encoding='utf-8-sig', newline='') as handle:
        rows = list(csv.DictReader(handle))
    by_company = defaultdict(list)
    for row in rows:
        by_company[(row['行业'], row['证券代码'][:6])].append(row)

    for industry in sorted(p for p in ARCHIVE.iterdir() if p.is_dir()):
        members = []
        industry_rows = []
        for company_dir in sorted(p for p in industry.iterdir() if p.is_dir()):
            records = by_company[(industry.name, company_dir.name[:6])]
            if not records:
                raise ValueError(f'采集清单缺少公司 {company_dir}')
            company = records[0]
            industry_rows.extend(records)
            members.append((company_dir, company))
            years = sorted(p for p in company_dir.iterdir() if p.is_dir() and p.name.isdigit())
            for year in years:
                year_doc(year, company, [row for row in records if row['报告期'][:4] == year.name])
                history = year / '历史披露版本'
                if history.is_dir():
                    lines = [f'# {company["公司"]} {year.name} 年历史披露版本', '',
                             '同一报告期出现多份披露稿时，在这里按公告日期和编号查找对应原件。核查历史估值先选择估值日已经公开的稿件，核查更正则同时打开前后两份公告，对照受影响的科目及附注。',
                             '', '## 本地公告', '']
                    for pdf in sorted(history.glob('*.pdf')):
                        lines.append(f'- [{pdf.name}]({pdf.name})')
                    lines += ['', '如涉及报表更正，应同时核对[该年度的主归档](../README.md)、'
                              '公告正文与[采集清单](../../../../../采集/数据/采集清单.csv)，'
                              '按研究时点可取得的披露数据选择财务口径。历史稿用于审计追溯，同一报告期仅计一次。']
                    write(history, lines)

            lines = [f'# {company["公司"]}（{company["证券代码"]}）财报归档', '',
                     f'这里汇集{industry.name}行业的{company["公司"]}从 {years[0].name} 至 {years[-1].name} 年的财报目录。'
                     '查看某项增长是否持续，可先在逐年同比表找到波动年份，再进入下表对应年度核对季度变化及合并报表附注。', '',
                     '## 内容与覆盖', '',
                     f'- 报告期记录 {len(records)} 条，{counts(records, "PDF状态")}。',
                     f'- 财务数据覆盖情况为{counts(records, "同花顺状态")}。',
                     '- ' + ('[逐年财务同比.xlsx](逐年财务同比.xlsx) 含全年同比、前三季度同比和报告原值。用于横向比较同口径年度及前三季度指标。'
                             if (company_dir/'逐年财务同比.xlsx').is_file() else '逐年财务同比.xlsx 当前未发现，需重新生成。'), '',
                     '| 会计年度 | 报告采集状态 | 财务数据状态 |',
                     '| --- | --- | --- |']
            for year in years:
                annual = [row for row in records if row['报告期'][:4] == year.name]
                lines.append(f'| [{year.name}]({year.name}/README.md) | {counts(annual, "PDF状态")} | {counts(annual, "同花顺状态")} |')
            lines += ['', '## 使用方法', '',
                      '跨年比较请选择相同期间，例如本年前三季度与上年前三季度。季度间变化见各年度的环比工作簿。缺少报告或报表字段时，应依据[采集清单](../../../采集/数据/采集清单.csv)查明状态。'
                      '从[采集程序说明](../../../采集/README.md)可重建本地工作簿。',
                      '', f'所属行业见[{industry.name}](../README.md)，估值分析见[行业报告](../../../行业报告/README.md)。']
            write(company_dir, lines)

        lines = [f'# {industry.name}行业财报归档', '',
                 f'研究池中有 {len(members)} 家上市公司归入{industry.name}。从下列公司入口可以查到单家公司各年度的原始披露。'
                 '做同业比较时，先按行业内可取得的数据选择相同报告期，再从公司目录追查收入、利润或现金流差距最大的项目。', '',
                 '## 文件与公司', '',
                 f'- 清单记录 {len(industry_rows)} 个报告期，{counts(industry_rows, "PDF状态")}。',
                 '- ' + ('[行业财务对比.xlsx](行业财务对比.xlsx) 含年度对比、前三季度对比、报告原值与数据覆盖工作表。'
                         if (industry/'行业财务对比.xlsx').is_file() else '当前没有单独的行业财务对比工作簿，可通过下列公司目录中的同比工作簿作比较。'),
                 '']
        for company_dir, company in members:
            lines.append(f'- [{company["公司"]}（{company["证券代码"]}）]({company_dir.name}/README.md)')
        lines += ['', '## 使用方法', '',
                  '按统一财报截止日读取年度或前三季度数据，再进入公司年度目录核对报告原值和公告。跨公司比较前核实会计口径、重述、上市时间和缺表状态。',
                  '公司清单与具体报告状态见[采集数据](../../采集/数据/README.md)，'
                  '重建命令见[采集说明](../../采集/README.md)，估值逻辑见[行业报告](../../行业报告/README.md)。']
        write(industry, lines)


if __name__ == '__main__':
    generate()
    print('财报归档各级目录说明已生成。')
