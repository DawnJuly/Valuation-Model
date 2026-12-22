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
        return f'[{path.name}]({path.name})'
    if row and row['来源']:
        return f'[公告原文]({row["来源"]})'
    return '未归档'


def year_doc(year, company, rows):
    by_type = {row['报告类型']: row for row in rows}
    lines = [
        f'# {company["公司"]}（{company["证券代码"]}）{year.name} 年财报',
        '',
        f'本目录归档{company["公司"]} {year.name} 会计年度的定期报告和年内财务环比结果。'
        '用于从公告追溯模型原始数据，并比较同一公司在不同季度的收入、利润、现金流和资产负债变化。',
        '',
        '## 报告期与数据覆盖',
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
              '表内文件链接指向本地公告，远程仓库仅同步目录说明。缺表或未检索到公告的报告期保留缺失状态。', '',
              '## 文件与使用方法', '']
    if (year / '年内财务环比.xlsx').is_file():
        lines.append('- [年内财务环比.xlsx](年内财务环比.xlsx) 含年内环比、报告原值、资产负债表、利润表、现金流量表和数据核验。累计利润、收入和现金流指标须按工作簿口径拆为单季，资产负债项目按期末余额比较。')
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
                             '保存同一报告期的其他公告稿。采集程序按报告期归属并选择主归档，其他披露稿保留公告日期和公告编号，便于回溯当时可见信息、更正内容及披露顺序。',
                             '', '## 本地公告', '']
                    for pdf in sorted(history.glob('*.pdf')):
                        lines.append(f'- [{pdf.name}]({pdf.name})')
                    lines += ['', '如涉及报表更正，应同时核对[该年度的主归档](../README.md)、'
                              '公告正文与[采集清单](../../../../../采集/数据/采集清单.csv)，'
                              '按研究时点可取得的披露数据选择财务口径。历史稿用于审计追溯，同一报告期仅计一次。']
                    write(history, lines)

            lines = [f'# {company["公司"]}（{company["证券代码"]}）财报归档', '',
                     f'本目录归档{industry.name}行业上市公司{company["公司"]}的定期报告原件及财务比较工作簿。'
                     '为企业估值提供公告依据，也便于核对中长期盈利、资产负债和现金流的变化。', '',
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
                      '先用逐年同比观察盈利和现金流趋势，再进入相关年度核对环比及公告原文。缺少报告或报表字段时，应依据[采集清单](../../../采集/数据/采集清单.csv)查明状态。'
                      '从[采集程序说明](../../../采集/README.md)可重建本地工作簿。',
                      '', f'所属行业见[{industry.name}](../README.md)，估值分析见[行业报告](../../../行业报告/README.md)。']
            write(company_dir, lines)

        lines = [f'# {industry.name}行业财报归档', '',
                 f'本目录保存{industry.name}行业 {len(members)} 家上市公司的定期报告和财务对比资料。'
                 '按行业组织财报，便于使用相同报告期、币种及指标口径分析企业间的盈利、资本投入和现金流差异。', '',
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
