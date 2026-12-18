import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '代码'))
from three_year_prices import (DEFAULT_Q10, DEFAULT_Q90, band, evaluate, month, earnings_yield,
                               quantile, track_multiple)


def quarter_ends(start_year, end_year):
    days = []
    for year in range(start_year, end_year + 1):
        for month_day in ('03-31', '06-30', '09-30', '12-31'):
            days.append(f'{year}-{month_day}')
    return days


def case(logret, target_m, track='样本'):
    return {'track': track, 'logret': logret, 'target_m': target_m, 'ret': math.exp(logret) - 1}


class ThreeYearTest(unittest.TestCase):
    def test_hfq_loss_weights_high_price_origins(self):
        rows = [
            {'code':'A','target':'2021-12-31','adjusted':10,'actual_hfq':30},
            {'code':'B','target':'2022-12-30','adjusted':10,'actual_hfq':20},
            {'code':'A','target':'2023-12-29','adjusted':40,'actual_hfq':32},
        ]
        self.assertEqual(track_multiple(rows[:2]), 1)
        self.assertAlmostEqual(track_multiple(rows), .8)

    def test_quantile_linear_interpolation(self):
        self.assertAlmostEqual(quantile([0, 10], .1), 1.0)
        self.assertAlmostEqual(quantile([1, 2, 3, 4], .5), 2.5)
        self.assertAlmostEqual(quantile([5], .9), 5)

    def test_band_only_uses_outcomes_matured_before_origin(self):
        matured = [case(-0.5 + i * 0.03, 100 + i, '白酒' if i % 2 else '银行') for i in range(30)]
        future = [case(5.0, 200, '白酒')] * 5
        sample = matured + future
        low, high, probability, source = band(sample, 200)
        self.assertEqual(source, '全样本')
        self.assertAlmostEqual(low, quantile([c['logret'] for c in matured], .10))
        self.assertAlmostEqual(high, quantile([c['logret'] for c in matured], .90))
        self.assertAlmostEqual(probability, sum(c['logret'] > 0 for c in matured) / 30)
        # 移走未来样本不影响区间；tracks 被合并而不是分开估计
        self.assertEqual(band(matured, 200), (low, high, probability, '全样本'))

    def test_band_falls_back_when_sample_small(self):
        sample = [case(0.1, 90 + i) for i in range(29)]
        self.assertEqual(band(sample, 130), (DEFAULT_Q10, DEFAULT_Q90, None, '默认'))
        sample.append(case(0.1, 129))  # 成熟样本达到 30 笔，切换为全样本
        self.assertEqual(band(sample, 130)[3], '全样本')

    def test_expanding_window_adds_only_past_targets(self):
        sample = [case(-0.2, 90 + i) for i in range(30)]
        self.assertEqual(band(sample, 120)[3], '全样本')
        self.assertEqual(band(sample, 100)[3], '默认')
        sample += [case(1.0, 125) for _ in range(30)]
        later = band(sample, 130)
        self.assertEqual(later[3], '全样本')
        self.assertLess(later[0], 0.5)  # 新加入的高收益样本尚不能进入更早窗口

    def test_evaluate_zero_drift_bands_and_return_units(self):
        code, asof = 'TEST', '2024-03-31'
        ends = quarter_ends(2012, 2024)
        origin_ends = [d for d in ends if '2012-12-31' <= d <= '2020-12-31']
        quotes = {code: {day: 10 * 1.05 ** i for i, day in enumerate(ends)}}
        history = []
        for day in origin_ends:
            history.append([code, '测试', day, quotes[code][day], None, 10, 1, None, '2000-01-01', '2000-01-01'])
        history.append([code, '测试', asof, quotes[code][asof], None, 10, 1, None, '2000-01-01', '2000-01-01'])
        data = {'asof': asof, 'stocks': [{'code': code, 'name': '测试', 'track': '样本'}], 'history': history}
        raw, cases, predictions = evaluate(data, quotes)
        self.assertEqual(len(raw), 33)
        self.assertEqual(len(cases), 33)
        for row in cases:
            self.assertEqual(row[7], row[4])             # 零漂移预测=起点价
            self.assertEqual(row[6], row[9])             # 折合起点元实际值
            self.assertEqual(row[14], '是')              # 默认区间覆盖了 1.05**12 的涨幅
            # 33 个季度起点、3 年持有期，任一 origin 最多只有 21 笔已到期样本，故回测行全部用默认区间
            self.assertEqual(row[15], '默认')
        expected_log = 12 * math.log(1.05)
        self.assertAlmostEqual(cases[0][13], math.exp(expected_log) - 1, places=6)
        # 回测行均为默认区间（-55%~+65% 对数收益），不是全样本分位
        self.assertAlmostEqual(cases[-1][11], cases[-1][4] * math.exp(DEFAULT_Q10), places=2)
        self.assertAlmostEqual(cases[-1][12], cases[-1][4] * math.exp(DEFAULT_Q90), places=2)
        live = predictions[0]
        self.assertEqual(len(live), 16)
        self.assertEqual(live[0], code)
        self.assertEqual(live[3], asof)
        self.assertEqual(live[6], live[4])               # 目标价=起点收盘
        self.assertEqual(live[7], live[5])               # 后复权目标=起点后复权
        self.assertAlmostEqual(live[8], live[4] * 1.05 ** 12, places=2)
        self.assertAlmostEqual(live[9], live[4] * 1.05 ** 12, places=2)
        self.assertEqual(live[10], 0.0)
        self.assertAlmostEqual(live[12], 1.05 ** 12 - 1, places=6)  # 区间收益为简单收益
        self.assertEqual(live[14:], ['零漂移+历史区间', '全样本'])

    def test_candidate_uses_only_disclosed_months_and_correct_price_units(self):
        def row(day, pe, notice):
            return ['TEST', '样本', day, 10, None, pe, None, None, None, notice]
        history = [row(f'2019-{m:02}-28', 20, '2018-10-30') for m in range(1, 13)]
        history += [row('2020-01-30', 2, '2020-04-30'), row('2020-06-30', 1, '2019-12-30')]
        self.assertEqual(earnings_yield(history, '2020-03-31'), (.05, 12))
        self.assertEqual(earnings_yield(history[1:], '2020-03-31'), (None, 11))
        quotes = {'TEST': {'2019-12-28': 100, '2022-12-30': 130}}
        data = {'history':history,'asof':'2023-01-31','stocks':[{'code':'TEST','track':'样本'}]}
        _, cases, _ = evaluate(data, quotes)
        self.assertAlmostEqual(cases[0][18], 115)
        self.assertAlmostEqual(cases[0][19], 15)


if __name__ == '__main__':
    unittest.main()
