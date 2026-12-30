"""收盘价日更脚本的离线测试：公式、延伸、补缺与人民银行中间价解析。"""
import sys
import unittest
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / '采集/代码'))
sys.path.insert(0, str(ROOT / '模型/代码/shared'))

import update_daily_market as daily
from cross_listing import pboc_announcement_url, pboc_hkd_rate
from screen_latest import verify_quotes


def _payload(rows):
    return {'data': {'trend_list': [
        {'date': day.replace('-', ''), 'value': value} for day, value in rows
    ]}}


class QuantileTests(unittest.TestCase):
    def test_official_formula_counts_ties_on_high_side(self):
        history = [10.0, 12.0, 12.0, 12.0, 13.0]
        self.assertEqual(float(daily.server_quantile(history, 12.0)), 75.0)
        self.assertEqual(float(daily.continuation_quantile(history, 12.0)), 80.0)
        # 小于新值的历史样本 + 等于新值的历史样本，都进入“小于或等于”计数；
        # 新值自身不重复计入，分母保持官方历史样本数。
        self.assertEqual(float(daily.continuation_quantile([10.0, 11.0, 12.0], 11.5)), 200 / 3)

    def test_extend_ratio_and_continuation(self):
        history = [('2026-12-18', 10.0), ('2026-12-21', 11.0), ('2026-12-22', 12.0)]
        record = {
            'field': '市盈率TTM', 'value': 12.0, 'sample_end': '2026-12-22',
            'quantile_points': 100.0, 'quantile_fraction': 1.0,
            'quantile_points_raw': '100.00000000', 'observations': 3,
            'history_min': 10.0, 'history_max': 12.0,
        }
        prices = {'20261218': 18.0, '20261221': 19.0, '20261222': 20.0,
                  '20261223': 21.0, '20261224': 19.0}
        result = daily.extend_official_record(record, _payload(history), prices, '2026-12-24')
        self.assertAlmostEqual(result['value'], 12.0 * 19.0 / 20.0)
        self.assertEqual(result['sample_end'], '2026-12-24')
        self.assertEqual(result['observations'], 5)
        self.assertEqual(result['extension']['added_dates'], ['2026-12-23', '2026-12-24'])
        self.assertTrue(result['extension']['extended'])
        self.assertEqual(result['extension']['official_last_date'], '2026-12-22')
        self.assertEqual(result['extension']['official_last_value'], 12.0)
        # 新增值依次为 12.6、11.4；最后一日 11.4 在扩后的 4 个样本中低于 10 与 11。
        self.assertEqual(result['quantile_points'], 50.0)
        self.assertEqual(result['quantile_fraction'], result['quantile_points'] / 100.0)
        self.assertAlmostEqual(result['history_min'], 10.0)
        self.assertAlmostEqual(result['history_max'], 12.6)

    def test_lower_new_value_uses_continuation_formula(self):
        history = [('2026-12-18', 10.0), ('2026-12-21', 11.0), ('2026-12-22', 12.0)]
        record = {
            'field': '市净率', 'value': 12.0, 'sample_end': '2026-12-22',
            'quantile_points': 100.0, 'quantile_fraction': 1.0,
            'quantile_points_raw': '100.00000000', 'observations': 3,
            'history_min': 10.0, 'history_max': 12.0,
        }
        prices = {'20261222': 20.0, '20261223': 17.5}
        result = daily.extend_official_record(record, _payload(history), prices, '2026-12-23')
        self.assertAlmostEqual(result['value'], 10.5)
        self.assertAlmostEqual(result['quantile_points'], 100 / 3, places=6)
        self.assertEqual(result['observations'], 4)

    def test_official_current_day_is_not_extended(self):
        history = [('2026-12-21', 11.0), ('2026-12-22', 12.0), ('2026-12-24', 12.5)]
        record = {
            'field': '市盈率TTM', 'value': 12.5, 'sample_end': '2026-12-24',
            'quantile_points': 100.0, 'quantile_fraction': 1.0,
            'quantile_points_raw': '100.00000000', 'observations': 3,
            'history_min': 11.0, 'history_max': 12.5,
        }
        result = daily.extend_official_record(record, _payload(history), {'20261224': 99.0}, '2026-12-24')
        self.assertEqual(result['value'], 12.5)
        self.assertEqual(result['extension'], {'extended': False, 'official_last_date': '2026-12-24'})

    def test_bad_server_formula_is_rejected(self):
        history = [('2026-12-21', 11.0), ('2026-12-22', 12.0)]
        record = {
            'field': '市盈率TTM', 'value': 12.0, 'sample_end': '2026-12-22',
            'quantile_points': 20.0, 'quantile_fraction': 0.2,
            'quantile_points_raw': '20.00000000', 'observations': 2,
            'history_min': 11.0, 'history_max': 12.0,
        }
        with self.assertRaises(ValueError):
            daily.extend_official_record(record, _payload(history), {'20261222': 20.0}, '2026-12-22')

    def test_missing_classification_only_accepts_genuine_absent_day(self):
        asof = '2026-12-28'
        rows = [{'date': '20261225', 'value': 10.0}]
        genuine = ValueError(f'同花顺走势无 {asof} 交易日')
        cases = [
            ({}, [], None, IndexError('empty trend'), True),
            ({}, rows, None, genuine, True),
            ({}, rows, None, ValueError('缺少完整的价格序列'), False),
            ({'error': 'timeout'}, [], None, TimeoutError('timeout'), False),
            ({}, rows, rows[0], genuine, True),
            ({}, [{'value': 10.0}], None, genuine, False),
            ({}, 'bad', None, genuine, False),
            ({'error': ''}, rows[:], None, genuine, True),
        ]
        for payload, current, target, exc, expected in cases:
            with self.subTest(payload=payload, target=target, exc=str(exc)):
                self.assertEqual(daily.is_missing_response(payload, current, target, asof, exc), expected)


class MarketInputTests(unittest.TestCase):
    def test_kline_prices_fill_gaps_and_reject_conflicts(self):
        prices = {'600000': {'20261222': 10.0}}
        rows = [
            ['2026-12-22', '9.9', '10.0', '10.1', '9.8', '100'],
            ['2026-12-23', '10.1', '10.2', '10.3', '10.0', '110'],
            ['2026-12-24', '10.2', '10.4', '10.5', '10.1', '120'],
        ]
        added = daily.merge_kline_prices(prices, '600000', rows, '2026-12-23', '2026-12-24')
        self.assertEqual(added, ['2026-12-23', '2026-12-24'])
        self.assertEqual(prices['600000']['20261224'], 10.4)
        self.assertEqual(prices['600000']['20261222'], 10.0)
        rows[1][2] = '10.9'
        with self.assertRaises(ValueError):
            daily.merge_kline_prices(prices, '600000', rows, '2026-12-23', '2026-12-24')
        with self.assertRaises(ValueError):
            daily.merge_kline_prices({}, '600000', [['2026-12-23', '1', '0']], '2026-12-23', '2026-12-24')

    def test_period_label(self):
        self.assertEqual(daily._period_label('2026-06-30 00:00:00'), '2026中报')
        self.assertEqual(daily._period_label('2025-12-31'), '2025年报')
        self.assertEqual(daily._period_label('2026-09-30'), '2026三季报')

    def test_pboc_link_and_rate(self):
        html = (
            '<a href="/zhengcehuobisi/125207/125217/125925/20261224.html" '
            'title="2026年12月24日中国外汇交易中心受权公布人民币汇率中间价公告">x</a>'
            '<a href="/zhengcehuobisi/125207/125217/125925/20261223.html" '
            'title="2026年12月23日中国外汇交易中心受权公布人民币汇率中间价公告">y</a>'
        )
        url = pboc_announcement_url(html, '2026-12-24')
        self.assertEqual(
            url,
            'https://www.pbc.gov.cn/zhengcehuobisi/125207/125217/125925/20261224.html',
        )
        self.assertEqual(pboc_hkd_rate('<p>1港元对人民币0.85545元</p>'), 0.85545)
        with self.assertRaises(ValueError):
            pboc_hkd_rate('<p>美元 1 元</p>')


class _Reply:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        return None


class _QuoteSession:
    def __init__(self, sina_close):
        fields = [''] * 33
        fields[0] = '测试'
        fields[3] = str(sina_close)
        fields[30] = '2026-12-24'
        fields[31] = '15:00:00'
        self.sina = 'var hq_str_sh600000="' + ','.join(fields) + '";'

    def get(self, url, **kwargs):
        if 'today.js' in url or 'eastmoney' in url:
            raise requests.ConnectionError('blocked')
        if 'sinajs' in url:
            return _Reply(self.sina)
        raise AssertionError(url)


class QuoteVerificationTests(unittest.TestCase):
    def _quotes(self):
        return {'600000': {'price': 10.0, 'market': 1200.0, 'timestamp': '20261224150000'}}

    def test_tencent_plus_sina_fallback_when_primary_sources_fail(self):
        values = verify_quotes(_QuoteSession(10.0), ['600000.SH'], '2026-12-24', self._quotes(), delay=0)
        row = values['600000']
        self.assertTrue(row['quote_verified'])
        self.assertEqual(row['price_source'], '腾讯行情备选（新浪交叉确认）')
        self.assertIn('同花顺', row['quote_errors'][0])

    def test_tencent_fallback_rejects_sina_mismatch(self):
        values = verify_quotes(_QuoteSession(10.1), ['600000.SH'], '2026-12-24', self._quotes(), delay=0)
        row = values['600000']
        self.assertFalse(row['quote_verified'])
        self.assertEqual(row['price_source'], '腾讯行情备选')
        self.assertIn('新浪同日收盘存在差异', row['quote_errors'])


if __name__ == '__main__':
    unittest.main()
