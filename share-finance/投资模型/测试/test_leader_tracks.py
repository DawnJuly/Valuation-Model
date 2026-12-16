import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "代码"))
from audit_policy import refresh_leaders
from leader_tracks import build_tracks


class LeaderTracksTests(unittest.TestCase):
    def test_disagreement_does_not_replace_primary_and_ttm_checks_all_peers(self):
        codes = ["600001.SH", "600002.SH", "600003.SH"]
        config = {"mapping": {code: "赛道" for code in codes},
                  "tracks": {"赛道": {"peers": dict(zip(codes, codes)), "scope": "已选样本",
                                     "source": "https://example.com", "ths_class": "样本"}}}
        data = {"stocks": [{"code": code, "track": "原赛道"} for code in codes],
                "leaders": {}, "periods": {"leader_annual": "2025-12-31", "leader_ttm": "2026-09-30"}}
        primary = {code: dict(zip(("2025-12-31", "2025-09-30", "2026-09-30"), values))
                   for code, values in zip(codes, [(300e8, 0, 0), (100e8, 0, 0), (50e8, 0, 350e8)])}
        secondary = {"600002": {"DEDUCT_PARENT_NETPROFIT": 999e8}}
        build_tracks(data, config, primary, secondary)
        refresh_leaders(data)
        lead = data["leaders"]["赛道"]
        self.assertEqual(lead["second"][2:5], [100, "同花顺", 999])
        self.assertEqual(lead["ttm_rival"], 400)
        self.assertEqual(lead["premium"], 0)
        self.assertEqual(data["stocks"][0]["valuation_track"], "原赛道")

    def test_missing_primary_is_not_backfilled_with_secondary(self):
        data = {"stocks": [{"code": "600001.SH", "track": "赛道"}], "leaders": {},
                "periods": {"leader_annual": "2025-12-31", "leader_ttm": "2026-09-30"}}
        config = {"mapping": {"600001.SH": "赛道"},
                  "tracks": {"赛道": {"peers": {"600001.SH": "公司"}, "scope": "已选样本",
                                     "source": "https://example.com", "ths_class": "样本"}}}
        build_tracks(data, config, {}, {"600001": {"DEDUCT_PARENT_NETPROFIT": 1e8}})
        refresh_leaders(data)
        self.assertEqual(data["leaders"]["赛道"]["sample"], 0)
        self.assertEqual(data["leaders"]["赛道"]["premium"], 0)
