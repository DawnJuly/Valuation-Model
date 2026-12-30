"""红利质量年度底稿采集的离线测试：归集、支付率、连续分红和边界。"""
from contextlib import redirect_stdout
from io import StringIO
import gzip
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / '采集/代码'))

import collect_dividend_history as history


def _row(code, report_date, ex_date, bonus_per_ten, total_shares, progress='实施分配'):
    return {
        'SECURITY_CODE': code,
        'REPORT_DATE': report_date,
        'EX_DIVIDEND_DATE': ex_date,
        'PRETAX_BONUS_RMB': bonus_per_ten,
        'TOTAL_SHARES': total_shares,
        'ASSIGN_PROGRESS': progress,
    }


def _profits(*pairs):
    return {f'{year}-12-31': value for year, value in pairs}


def _annual_rows(code, years, bonus_per_ten=10.0, total_shares=1e8):
    """每年实施一次现金分红；默认每10股派10元、1亿股，即每年1亿元。"""
    return [_row(code, f'{year}-12-31', f'{year}-07-01', bonus_per_ten, total_shares)
            for year in years]


class DividendHistoryTests(unittest.TestCase):
    def test_five_year_payout_cash_and_continuous_streak(self):
        rows = _annual_rows('600887', range(2015, 2026))
        result = history.compute_company(
            rows, _profits(*((year, 5.0) for year in range(2021, 2026))),
            '2026-12-24', [2021, 2022, 2023, 2024, 2025])
        self.assertEqual(result['cash_dividend'],
                         {str(year): 1.0 for year in range(2021, 2026)})
        self.assertEqual(result['parent_profit'],
                         {str(year): 5.0 for year in range(2021, 2026)})
        self.assertAlmostEqual(result['payout_avg'], 0.2)
        self.assertAlmostEqual(result['payout_cum'], 0.2)
        self.assertAlmostEqual(result['dividend_5y'], 5.0)
        self.assertEqual(result['streak'], 11)
        self.assertEqual(result['dividend_years'], [str(y) for y in range(2015, 2026)])
        self.assertEqual(result['invalid_reasons'], [])

    def test_only_implemented_cash_events_through_asof_are_counted(self):
        rows = _annual_rows('600887', range(2015, 2026))
        rows += [
            _row('600887', '2025-12-31', '2026-06-01', 10, 1e8, '预案'),          # 未实施
            _row('600887', '2025-12-31', '2026-06-01', 10, 1e8, '实施分配'),      # 同一年重复实施，合并→2.0
            _row('600887', '2024-12-31', '2025-07-01', 10, 1e8, '实施分配'),      # 同一年重复实施，合并→2.0
            _row('600887', '2024-12-31', '2025-07-01', 0, 1e8),                  # 无现金
            _row('600887', '2024-12-31', '2025-07-01', -5, 1e8),                 # 负值异常
            _row('600887', '2024-12-31', '2025-07-01', 10, 0),                   # 股本缺失
            _row('600887', '2025-12-31', '2026-12-25', 10, 1e8),                 # 未来除息
            _row('600887', '2023-06-30', '2023-09-01', 5, 1e8),                  # 中期分配合并
        ]
        result = history.compute_company(
            rows, _profits(*((year, 10.0) for year in range(2021, 2026))),
            '2026-12-24', [2021, 2022, 2023, 2024, 2025])
        self.assertEqual(result['cash_dividend']['2021'], 1.0)
        self.assertEqual(result['cash_dividend']['2022'], 1.0)
        self.assertEqual(result['cash_dividend']['2023'], 1.5)
        self.assertEqual(result['cash_dividend']['2024'], 2.0)
        self.assertEqual(result['cash_dividend']['2025'], 2.0)
        self.assertEqual(result['payout']['2023'], 0.15)
        self.assertEqual(result['payout']['2024'], 0.2)
        self.assertEqual(result['payout']['2025'], 0.2)
        self.assertEqual(result['streak'], 11)
        self.assertEqual(result['dividend_years'], [str(y) for y in range(2015, 2026)])

    def test_missing_or_zero_profit_marks_pending_but_loss_keeps_raw_payout(self):
        rows = _annual_rows('600000', range(2015, 2026))
        result = history.compute_company(
            rows, _profits((2021, 0.0), (2022, -2.0), (2023, 5.0), (2024, 5.0)),
            '2026-12-24', [2021, 2022, 2023, 2024, 2025])
        self.assertEqual(result['payout'],
                         {'2021': None, '2022': -0.5, '2023': 0.2, '2024': 0.2, '2025': None})
        self.assertIsNone(result['payout_avg'])
        self.assertIsNone(result['payout_cum'])
        self.assertIn('2021年归母净利润为零', result['invalid_reasons'])
        self.assertIn('2025年归母净利润缺失', result['invalid_reasons'])
        # 亏损年按实际派现除以亏损计算负支付率，不标记为待核；零利润才待核。
        self.assertNotIn('2022年归母净利润非正', result['invalid_reasons'])
        # 连续分红只由实际现金分红决定，不因利润缺失或亏损而中断。
        self.assertEqual(result['streak'], 11)

    def test_loss_year_without_dividend_has_zero_payout_not_negative(self):
        rows = _annual_rows('600000', [year for year in range(2015, 2026) if year != 2022])
        result = history.compute_company(
            rows, _profits((2021, 5.0), (2022, -2.0), (2023, 5.0), (2024, 5.0), (2025, 5.0)),
            '2026-12-24', [2021, 2022, 2023, 2024, 2025])
        self.assertEqual(result['payout']['2022'], 0.0)
        self.assertAlmostEqual(result['payout_avg'], 0.16)
        self.assertAlmostEqual(result['payout_cum'], 4.0 / 18.0)
        self.assertEqual(result['streak'], 3)
        self.assertNotIn('2022', result['dividend_years'])
        self.assertEqual(result['invalid_reasons'], [])

    def test_payout_above_one_is_retained_for_penalty(self):
        rows = _annual_rows('600066', range(2015, 2026), total_shares=2e8)  # 每年2亿元
        result = history.compute_company(
            rows, _profits(*((year, 3.0) for year in range(2021, 2026))),
            '2026-12-24', [2021, 2022, 2023, 2024, 2025])
        self.assertAlmostEqual(result['payout_avg'], 2 / 3)
        self.assertAlmostEqual(result['payout_cum'], 2 / 3)
        self.assertAlmostEqual(result['dividend_5y'], 10.0)
        # 五年中一年高派现、其余四年低派现：均值、累计和年度值全部保留，
        # 任一年超过 1 或为负由下游 dividend_quality.assess 判定未达标并扣分。
        rows = [
            _row('600066', '2021-12-31', '2022-06-01', 20, 1e8),  # 2亿元
            _row('600066', '2022-12-31', '2023-06-01', 5, 1e8),   # 0.5亿元
            _row('600066', '2023-12-31', '2024-06-01', 5, 1e8),   # 0.5亿元
            _row('600066', '2024-12-31', '2025-06-01', 5, 1e8),   # 0.5亿元
            _row('600066', '2025-12-31', '2026-06-01', 5, 1e8),   # 0.5亿元
        ]
        result = history.compute_company(
            rows, _profits((2021, 0.5), (2022, 5.0), (2023, 5.0), (2024, 5.0), (2025, 5.0)),
            '2026-12-24', [2021, 2022, 2023, 2024, 2025])
        self.assertAlmostEqual(result['payout_avg'], (4.0 + 0.1 + 0.1 + 0.1 + 0.1) / 5)
        self.assertAlmostEqual(result['payout_cum'], 4.0 / 20.5)
        self.assertEqual(result['payout']['2021'], 4.0)

    def test_collect_uses_previous_five_complete_years(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cache = root / 'finance'
            cache.mkdir()
            raw = root / 'em_sharebonus.json.gz'
            rows = []
            for code in ('600887', '000001'):
                rows += _annual_rows(code, range(2015, 2026))
            payload = {'schema': 'eastmoney-sharebonus-raw/1', 'asof': '2026-12-24', 'rows': rows}
            with gzip.open(raw, 'wt', encoding='utf-8') as handle:
                json.dump(payload, handle)
            for code in ('600887.SH', '000001.SZ'):
                benefits = [{'REPORT_DATE': f'{year}-12-31',
                             'THS_parent_holder_net_profit': 5e8}
                            for year in range(2015, 2026)]
                with gzip.open(cache / f'{code}-benefit.json.gz', 'wt', encoding='utf-8') as handle:
                    json.dump(benefits, handle)
            model = {'stocks': [{'code': '600887.SH'}, {'code': '000001.SZ'}]}
            manifest = root/'采集/数据/采集清单.csv'
            manifest.parent.mkdir(parents=True)
            manifest.write_text('证券代码,报告期,披露日期\n' + ''.join(
                f"{stock['code']},{y}-12-31,{y+1}-03-30\n" for stock in model['stocks']
                for y in range(2021,2026)), encoding='utf8')
            with patch.object(history, 'ROOT', root):
                result = history.collect(model, {'asof': '2026-12-24'}, cache, raw, None, dry_run=True)
                manifest.write_text('证券代码,报告期,披露日期\n600887.SH,2025-12-31,2026-03-30\n', encoding='utf8')
                partial = history.collect(model, {'asof': '2026-12-24'}, cache, raw, None, dry_run=True)
                for code, row in partial['companies'].items():
                    fallback = row.pop('disclosure_fallback')
                    self.assertEqual(row, result['companies'][code])
                    self.assertEqual(len(fallback), 4 if code == '600887.SH' else 5)
                    self.assertEqual(fallback['2024-12-31'], '2025-04-30')
        self.assertEqual(result['window'], [2021, 2022, 2023, 2024, 2025])
        self.assertEqual(result['schema'], 'dividend-quality-history/2')
        self.assertEqual(set(result['companies']), {'600887.SH', '000001.SZ'})
        self.assertAlmostEqual(result['companies']['600887.SH']['payout_avg'], 0.2)
        self.assertEqual(result['companies']['600887.SH']['dividend_5y'], 5.0)
        self.assertEqual(result['companies']['600887.SH']['streak'], 11)

    def test_cli_handles_empty_and_mixed_windows(self):
        missing = dict(window=[], invalid_reasons=['无可用年度'])
        for window in ([], list(range(2021, 2026))):
            companies = {'A': missing}
            if window:
                companies['B'] = dict(window=window, payout_avg=.5, payout_cum=.5)
            output = StringIO()
            with (patch.object(sys, 'argv', ['collect', '--dry-run']),
                  patch.object(history, '_json', return_value={}),
                  patch.object(history, 'collect', return_value=dict(companies=companies, window=window)),
                  redirect_stdout(output)):
                history.main()
            self.assertIn('五年支付率完整 ' + ('1' if window else '0') + ' 家', output.getvalue())
            self.assertIn('2021–2025' if window else '无可用年度', output.getvalue())

    def test_missing_snapshot_and_missing_raw_have_different_outcomes(self):
        # 采集能从两份独立底稿修补快照。底稿互相矛盾时不能发布。
        code = '600001.SH'
        day = '2026-12-20'
        event = dict(date=day, period='2026中报', cash_per_ten=1.2, shares_per_ten=0)
        model = dict(stocks=[dict(code=code)])
        source = dict(asof=day, dividends={code: []})
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            raw, target = root/'raw.gz', root/'snapshot.json'
            target.write_bytes(b'prior')
            row = _row(code[:6], '2026-06-30', day, 1.2, 1e8)
            with (patch.object(history, 'ROOT', root),
                  patch.object(history, '_benefit_profit', return_value={}),
                  patch.object(history.dividend_events, 'fetch', return_value=[event]),
                  patch.object(history, 'fetch_rows', return_value=[row]) as em):
                def collect(**kwargs):
                    return history.collect(model, source, root, raw, day, output=target, **kwargs)
                collect(refresh=True, refresh_ths=True)
                self.assertEqual(history._json(target)['dividends'][code], [event])
                self.assertEqual(source['dividends'][code], [])
                with self.assertRaisesRegex(ValueError, code):
                    collect(verify_snapshot=True, dry_run=True)
                files = {p: p.read_bytes() for p in root.iterdir()}
                em.return_value = []
                with self.assertRaisesRegex(ValueError, day):
                    collect(refresh=True, refresh_ths=True)
                self.assertEqual({p: p.read_bytes() for p in root.iterdir()}, files)
                em.return_value = [row]
                with patch.object(history.dividend_events, 'fetch', return_value=[
                        dict(event, reported_amount=13000000)]):
                    with self.assertRaisesRegex(ValueError, '分红总额'):
                        collect(refresh=True, refresh_ths=True)
                self.assertEqual({p: p.read_bytes() for p in root.iterdir()}, files)

    def test_rolling_reference_excludes_anniversary_and_future(self):
        rows = [['000001', d, '2023-06-30'] for d in
                ['2023-02-28', '2023-03-01', '2024-02-29', '2024-03-01']]
        self.assertEqual(history.dividend_events.trailing_reference(rows, '2024-02-29'), rows[1:3])

    def test_actual_special_and_differential_distributions(self):
        notices = history._json(ROOT/'模型/数据/分派实施公告.json')
        for code, year, amount in [('600900.SH', 2015, 7853110000),
                                   ('600900.SH', 2016, 15687500000),
                                   ('600900.SH', 2022, 20092277840.10),
                                   ('600938.SH', 2021, 47637455984 * 1.00699),
                                   ('600600.SH', 2022, 1364232790 * 1.8),
                                   ('601898.SH', 2023, 13258663400 * .555)]:
            rows = history.verified_events([], notices, code, '2026-12-28')
            metrics = history.compute_company(rows, {}, '2026-12-28', [year])
            self.assertAlmostEqual(metrics['cash_dividend'][str(year)], amount/1e8, places=6)

    def test_ths_table_preserves_cash_and_stock(self):
        table = ('<title>海天味业(603288)</title><table><tr><th>A股除权除息日</th></tr>'
                 '<tr><td>2020年报</td><td>--</td><td>--</td><td>2021-05-11</td>'
                 '<td>10送1股转2股派10.30元(含税)</td><td>--</td><td>2021-05-17</td>'
                 '<td>--</td><td>实施方案</td></tr></table>')
        parse = history.dividend_events.parse
        event, = parse(table, '603288.SH', '2021-05-17')
        self.assertEqual((event['cash_per_ten'], event['shares_per_ten']), (10.3, 3))
        total, = parse(table.replace('<td>--</td><td>实施方案', '<td>33.38亿</td><td>实施方案'),
                       '603288.SH', '2021-05-17')
        self.assertEqual(total['reported_amount'], 3338000000)
        self.assertEqual(parse(table, '603288.SH', '2021-05-16'), [])
        self.assertEqual(parse(table.replace('实施方案', '董事会预案'), '603288.SH', '2021-05-17'), [])
        with self.assertRaises(ValueError):
            parse(table, '600600.SH', '2021-05-17')

    def test_collect_rejects_asof_mismatch_and_bad_date(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ValueError, '基准日须与行情快照日期一致'):
                history.collect({'stocks': []}, {'asof': '2026-12-23'}, temp, temp, '2026-12-24')
            with self.assertRaisesRegex(ValueError, 'YYYY-MM-DD'):
                history.collect({'stocks': []}, {'asof': '2026/12/24'}, temp, temp, '2026/12/24')


if __name__ == '__main__':
    unittest.main()
