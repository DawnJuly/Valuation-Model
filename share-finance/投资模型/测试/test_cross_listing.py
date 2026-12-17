import json
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE / '代码'))
from cross_listing import (DEFAULT_AH_POLICY, PAIRS, bonus, snapshot, tier)

MODEL = PACKAGE / '数据/model.json'


def clip(value):
    return max(0.0, min(100.0, value))


class CrossListingPolicyTest(unittest.TestCase):
    def test_tier_boundaries(self):
        self.assertEqual(tier(-0.0500), '深度折价')
        self.assertEqual(tier(-0.0499), '折价')
        self.assertEqual(tier(-0.0300), '折价')
        self.assertEqual(tier(-0.0299), '平价区间')
        self.assertEqual(tier(0.0300), '平价区间')
        self.assertEqual(tier(0.0301), 'A股溢价')

    def test_bonus_requires_discount_and_below_central(self):
        self.assertEqual(bonus(-0.060, True), 2.0)
        self.assertEqual(bonus(-0.050, True), 2.0)
        self.assertEqual(bonus(-0.049, True), 1.0)
        self.assertEqual(bonus(-0.030, True), 1.0)
        self.assertEqual(bonus(-0.029, True), 0.0)
        self.assertEqual(bonus(-0.060, False), 0.0)   # 折价但已达中性价（如药明）
        self.assertEqual(bonus(0.100, True), 0.0)     # A 股溢价
        self.assertEqual(bonus(None, True), 0.0)

    def test_policy_can_be_disabled_or_customised(self):
        self.assertEqual(bonus(-0.060, True, {**DEFAULT_AH_POLICY, 'enabled': False}), 0.0)
        relaxed = {**DEFAULT_AH_POLICY, 'require_below_central': False}
        self.assertEqual(bonus(-0.060, False, relaxed), 2.0)
        custom = {**DEFAULT_AH_POLICY, 'discount': -0.02, 'deep': -0.04,
                  'discount_bonus': 0.5, 'deep_bonus': 1.5}
        self.assertEqual(bonus(-0.025, True, custom), 0.5)
        self.assertEqual(bonus(-0.045, True, custom), 1.5)
        self.assertEqual(bonus(-0.060, True), 2.0)    # 不改默认策略


class CurrentSnapshotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = json.loads(MODEL.read_text(encoding='utf-8'))
        cls.rows = snapshot(cls.model)
        cls.stocks = {s['code']: s for s in cls.model['stocks']}
        cls.policy = cls.model.get('ah_policy') or DEFAULT_AH_POLICY

    def test_snapshot_covers_all_pairs(self):
        self.assertEqual(len(self.rows), len(PAIRS))
        self.assertEqual(len(self.rows), 40)
        self.assertEqual(len({r[0] for r in self.rows}), 40)
        for row in self.rows:
            self.assertEqual(len(row), 16)
            self.assertIsInstance(row[13], str)  # 评审提示（flag）
            self.assertEqual(row[14], tier(row[9]))
            self.assertEqual(row[15], bonus(row[9], row[10] is not None and row[5] < row[10], self.policy))

    def test_bonus_only_when_below_central(self):
        discounted = [r for r in self.rows if r[9] <= -0.03]
        self.assertEqual(len(discounted), 3)
        expected = {'300750.SZ': 2.0, '600036.SH': 1.0, '603259.SH': 0.0}
        self.assertEqual({r[0]: r[15] for r in discounted}, expected)
        for row in self.rows:
            if row[15] > 0:
                self.assertLess(row[5], row[10], row[0])  # A 收盘必须低于含溢价中性价

    def test_bonus_enters_score_but_not_eligibility(self):
        for stock in self.model['stocks']:
            ah = stock.get('ah_bonus') or 0.0
            expected = clip(stock['score_base'] + stock['bonus'] - stock['penalty'] + ah)
            self.assertAlmostEqual(stock['score'], expected, places=9, msg=stock['code'])
            self.assertAlmostEqual(stock['eligibility_score'],
                                   clip(stock['score_base'] - stock['penalty']), places=9,
                                   msg=stock['code'])
            self.assertEqual(stock.get('ah_bonus'), bonus(stock.get('ah_spread'),
                                                          stock.get('ah_below_central', False), self.policy))

    def test_current_bonus_values_and_selection(self):
        self.assertEqual(self.stocks['300750.SZ']['ah_bonus'], 2.0)
        self.assertEqual(self.stocks['600036.SH']['ah_bonus'], 1.0)
        self.assertEqual(self.stocks['603259.SH']['ah_bonus'], 0.0)
        self.assertEqual(sum(s['selected'] for s in self.model['stocks']), 39)


if __name__ == '__main__':
    unittest.main()
