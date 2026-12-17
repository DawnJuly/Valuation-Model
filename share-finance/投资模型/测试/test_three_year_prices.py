import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '代码'))
from three_year_prices import evaluate, month, signals


class ThreeYearTest(unittest.TestCase):
    def test_exact_month_pair_and_origin_price_units(self):
        code = 'TEST'
        origin, target, asof = '2019-03-29', '2022-03-31', '2023-01-31'
        row = [code, '样本', origin, 20, None, 10, 1, None, '2018-09-30', '2018-10-31']
        data = {'asof': asof, 'stocks': [{'code': code, 'track': '样本'}], 'history': [row]}
        quotes = {code: {origin: 100, target: 150}}
        profiles = {'样本': {'历史估值锚': '盈利'}}
        cases, _ = evaluate(data, profiles, quotes)
        self.assertEqual(cases[0][5:9], (20, 30, 10, 10))
        self.assertEqual(cases[0][10:14], (100, 150, 50, 50))
        quotes[code][target] = 300
        changed, _ = evaluate(data, profiles, quotes)
        self.assertEqual(cases[0][5], changed[0][5])
        del quotes[code][target]
        quotes[code]['2022-04-01'] = 150
        self.assertEqual(evaluate(data, profiles, quotes)[0], [])

    def test_multiples_exclude_future_and_nonpositive_observations(self):
        now = month('2020-03-31')
        def record(pe):
            return [None] * 5 + [pe, None]
        rows = {m: record(12) for m in range(now-12, now)}
        rows[now], rows[now+1] = record(20), record(200)
        self.assertAlmostEqual(signals(rows, now, '盈利'), .6)
        rows[now-1] = record(-5)
        self.assertEqual(signals(rows, now, '盈利'), 1)
