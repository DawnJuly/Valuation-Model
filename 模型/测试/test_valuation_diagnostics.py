"""只在内存中重算估值，验证无解隔离、零增长恒等式及分红对照独立性。"""
from copy import deepcopy
import json
import math
from pathlib import Path
import sys
import unittest

PACKAGE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PACKAGE / "代码/shared"), str(PACKAGE / "代码")]
import diagnostics
import cost_of_capital
import generate_reports
import industry_valuation
from industry_valuation import run_cases
from valuation_engines import cases_for


MODEL = json.loads((PACKAGE / "数据/model.json").read_bytes())
BANK = next(s for s in MODEL["stocks"] if s["sector"] == "银行" and s.get("val_central_final"))


class BankDiagnosticTest(unittest.TestCase):
    def test_local_failure_keeps_valid_values_and_report(self):
        for payout, missing in ((.05, "payout_minus_5pp"), (.95, "payout_plus_5pp")):
            stock = dict(BANK, payout_fy=payout, val_normal=.06, price=1e6)
            row = diagnostics.bank_ddm(stock, {})
            self.assertIsNone(row["sensitivity"][missing])
            # 其余敏感性仍有效：只让被扰动的参数局部无解。
            self.assertIsNotNone(row["sensitivity"]["roe_minus_1pp"])
            self.assertIsNotNone(row["sensitivity"]["fade_5"])
            # 有限期衰减后，修复情景仍能给出有限值，不再依赖终值增长奇点。
            self.assertGreater(row["ddm_high"], 0)
            self.assertGreater(row["ddm_central"], 0)
            self.assertIsNone(row["ddm_implied_coe"])
            self.assertEqual(row["price_zone"], "高于修复值")
            # 折现率越高价值越低；中性价与 r=9.5% 排序取决于 CAPM 要求回报落在 9.5% 哪一侧。
            self.assertGreater(row["sensitivity"]["r9_5"], row["sensitivity"]["r11_5"])
            if stock["cost_of_capital"]["cost_of_equity"] < .095:
                self.assertGreater(row["ddm_central"], row["sensitivity"]["r9_5"])
            else:
                self.assertLess(row["ddm_central"], row["sensitivity"]["r9_5"])
            if stock["cost_of_capital"]["cost_of_equity"] < .115:
                self.assertGreater(row["ddm_central"], row["sensitivity"]["r11_5"])
            else:
                self.assertLess(row["ddm_central"], row["sensitivity"]["r11_5"])
            diag = {"bank_ddm": [row]}
            text = "".join(generate_reports.diagnostic_report_lines({"diagnostics": diag}))
            self.assertIn("高于修复值1家", text)
            self.assertIn("无可用解", diagnostics.company_notes(diag)[stock["code"]])
            json.dumps(row, allow_nan=False)
        with self.assertRaises(ValueError):
            diagnostics.bank_ddm(dict(BANK, val_normal=math.nan), {})

    def test_invalid_input_is_local_to_one_bank(self):
        data = deepcopy(MODEL)
        stock = next(s for s in data["stocks"] if s["code"] == BANK["code"])
        good = diagnostics.build(data, data["industry_valuation"])["bank_ddm"]
        for key, value in (("payout_fy", None), ("bps", 0), ("roe", math.nan),
                           ("val_normal", 2.0), ("val_normal", None), ("shares", None)):
            with self.subTest(key=key):
                stock[key] = value
                diag = diagnostics.build(data, data["industry_valuation"])
                self.assertEqual(diag["bank_ddm"], [r for r in good if r["code"] != stock["code"]])
                self.assertIn(stock["code"], {x["code"] for x in diag["issues"]})
                json.dumps(diag, allow_nan=False)
                stock[key] = BANK[key]


class FlatCashTest(unittest.TestCase):
    def test_growth_and_margin_paths_cannot_reenter_flat_cash(self):
        for method in ("cash_bridge", "enterprise", "owner_cycle", "revenue"):
            for start in (.01, .08, .19):
                for growth in (-.02, .15, .35):
                    with self.subTest(method=method, start=start, growth=growth):
                        profile = dict(growth=growth, down=.3, up=.4, conversion=.7, zero_growth=True)
                        f = dict(method=method, revenue=100, begin=start, anchor=.24, extra=growth,
                                 growth_offset=growth, service_sales=20, service_margin=.15,
                                 service_growth=[growth]*3, direct_cash_path=True, tax=.25,
                                 secondary=.08, cash_balance=12, trading_assets=4, financial_asset_factor=.5,
                                 reserve_ratio=.1, bridge=2)
                        s = dict(code='TEST', shares=10, forecast_inputs=f,
                                 environmental_remaining_yi=0.0)
                        cases = cases_for(s, profile, ["PE", .08, .12, .015, .035])
                        opening = 100 * start * (.75 if method == "enterprise" else 1)
                        adjustment = {"enterprise": -2, "cash_bridge": 2}.get(method, 0)
                        for case, rate in zip(cases, (.12, .10, .08)):
                            self.assertAlmostEqual(case, max(0, opening / rate + adjustment) / 10)

    def test_scenario_isolation_and_flat_book(self):
        data = deepcopy(MODEL)
        original = deepcopy(data)
        generate_reports.apply_zero_growth(data)
        self.assertEqual(original, MODEL)
        for sector, profile in data["industry_valuation"].items():
            self.assertEqual(data["sectors"][sector][3:5], [0, 0])
            self.assertEqual(profile["growth"], 0)
        for s in data["stocks"]:
            if s.get("publication_hold"):
                continue
            profile = data["industry_valuation"][s["sector"]]
            params = data["sectors"][s["sector"]]
            effective = cost_of_capital.scenario_parameters(s, params)
            rate = sum(effective[1:3]) / 2
            f = s.get("forecast_inputs") or {}
            self.assertFalse(any(f.get("service_growth", [])))
            self.assertEqual(f.get("extra", 0) + f.get("growth_offset", 0), 0)
            central = run_cases(s, profile, params, data["asof"])[1]
            if f or s.get("ev_per_share") or central is None:
                continue
            if s['sector'] == '高速公路':
                self.assertEqual(s['val_term'], 0)
                delta = sum(r['share']*(r['present'][1]-r['book']) for r in s['road_values']
                            if r['end'] and r['end']>data['asof'])
                book_dividend = (s.get('post_period_book_dividend_ps') or 0) * s['shares']
                self.assertAlmostEqual(central, max(0,(s['eq']+delta-book_dividend)/s['shares']))
                continue
            if profile["family"] == "roy":
                bps, start = s.get("book_value_ps") or s["bps"], s["val_start"]
                expected = bps
                for t in range(1, industry_valuation.YEARS + 1):
                    expected += (start - rate) * bps / (1 + rate)**t
                for step in range(1, industry_valuation.RI_FADE_YEARS + 1):
                    roe = start + (rate - start) * step / industry_valuation.RI_FADE_YEARS
                    expected += (roe - rate) * bps / (1 + rate)**(industry_valuation.YEARS + step)
            else:
                expected = (1 / s["shares"]) * s["val_start"] / rate
                expected += s.get("excess_cash_ps") or 0
                expected += s.get("post_period_capital_ps") or 0
            self.assertAlmostEqual(central, max(0, expected), msg=s["name"])
        scenarios = dict(generate_reports.scenarios(MODEL))
        self.assertIn("显式期及终值零增长", scenarios)
        self.assertEqual(original, MODEL)


class DividendAnchorTest(unittest.TestCase):
    def setUp(self):
        self.data = dict(asof="2026-06-30", stocks=[])
        for code, price in enumerate([20, 20, 25, 40, 100], 1):
            s = dict(code=str(code), name=str(code), sector="银行", price=price,
                     val_central_final=80, em_div_yield=.15, div_cash=100, shares=100, dps=9)
            self.data["stocks"].append(s)

    def test_leave_one_out_anchor_rejects_shared_bias(self):
        cross = [dict(code="1", ddm_central=75)]
        row = diagnostics.dividend_anchors(self.data, cross, [])[0]
        self.assertAlmostEqual(row["value"], 1 / ((1/25 + 1/40) / 2))
        self.assertEqual(row["status"], "主值和DDM均高于对照区间")
        self.assertEqual(row["scope"], "同行")
        for price in (1, 30, 50, 500):
            self.data["stocks"][0].update(price=price, bps=999, roe=.22, val_normal=.12,
                em_div_yield=.8, dps=15, payout_fy=.97, val_central_final=15)
            probe = diagnostics.dividend_anchors(self.data, cross, [])[0]
            self.assertEqual(row["value"], probe["value"])
            self.assertEqual(probe["opposite_direction"], 15 < price < row["value"])

    def test_missing_held_and_weak_references_are_explicit(self):
        self.data["stocks"][1]["sector"] = "煤炭"
        self.data["stocks"][2]["publication_hold"] = "价格错期"
        rows = diagnostics.dividend_anchors(self.data, [], [])
        self.assertEqual(rows[0]["scope"], "跨行业弱参考")
        self.assertEqual(rows[0]["peer_count"], 3)
        self.assertNotIn("3", [r["code"] for r in rows])
        self.data["stocks"][3]["div_cash"] = None
        rows = diagnostics.dividend_anchors(self.data, [], [])
        self.assertTrue(all(x["value"] is None for x in rows))
        self.assertIn("同花顺分红", next(x["status"] for x in rows if x["code"] == "4"))


if __name__ == "__main__":
    unittest.main()
