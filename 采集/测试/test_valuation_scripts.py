"""估值分位采集脚本的离线测试：临时目录 + 假响应，不联网、不读写真实缓存。"""
import gzip
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "代码"))
import ths_valuation_percentiles as ths
import validate_valuation_percentiles_em as em

ASOF = "2025-04-30"
SYMBOL = "600000.SH"
OLD_OUTPUT = b'{"old": "snapshot"}\n'
_SAME = object()


def _bytes(payload):
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _names(directory):
    return sorted(path.name for path in Path(directory).iterdir())


# ---------- 同花顺 payload / 临时工作区 ----------


def ths_payload(
    *,
    value=12.5,
    quantile=37.5,
    thirty=10.0,
    seventy=20.0,
    end_date="20250430",
    previous_date="20250429",
    latest_value=_SAME,
    include_latest=True,
    include_trend=True,
    industry=8.0,
):
    """构造最小有效同花顺响应；默认最新日为 ASOF、最新值 12.5。"""
    data = {}
    if include_latest:
        data["latest"] = {
            "value": value if latest_value is _SAME else latest_value,
            "quantile": quantile,
            "thirty": thirty,
            "seventy": seventy,
        }
    if include_trend:
        data["trend_list"] = [
            {"date": previous_date, "value": value - 0.5, "industry": industry},
            {"date": end_date, "value": value, "industry": industry},
        ]
    return {"status_code": 0, "data": data}


def old_ths_payloads():
    return {
        "pe": ths_payload(value=11.0, quantile=20.0, end_date="20250429", previous_date="20250428"),
        "pb": ths_payload(value=1.05, quantile=30.0, thirty=0.9, seventy=1.5,
                          end_date="20250429", previous_date="20250428"),
    }


def new_ths_payloads():
    return {
        "pe": ths_payload(value=12.5, quantile=37.5),
        "pb": ths_payload(value=1.2, quantile=60.0, thirty=0.9, seventy=1.5),
    }


def prepare_ths_workspace(root):
    root = Path(root)
    model = root / "model.json"
    cache = root / "cache"
    out_dir = root / "out"
    output = out_dir / "snapshot.json"
    cache.mkdir(parents=True)
    out_dir.mkdir(parents=True)
    model.write_text(json.dumps({
        "asof": ASOF,
        "stocks": [{"code": SYMBOL, "name": "测试股份", "sector": "测试", "pe": 12.5, "pb": 1.2}],
    }, ensure_ascii=False), encoding="utf-8")
    old_cache = {}
    for metric, payload in old_ths_payloads().items():
        data = gzip.compress(_bytes(payload), compresslevel=9, mtime=0)
        (cache / f"{SYMBOL}-{metric}.json.gz").write_bytes(data)
        old_cache[metric] = data
    output.write_bytes(OLD_OUTPUT)
    return {"model": model, "cache": cache, "output": output, "out_dir": out_dir, "old_cache": old_cache}


def make_ths_fake(payloads):
    calls = []
    raws = {}

    def fake(session, symbol, metric, *args, **kwargs):
        calls.append((symbol, metric))
        payload = payloads[metric]
        raw = _bytes(payload)
        raws[metric] = raw
        return raw, payload

    fake.calls = calls
    fake.raws = raws
    return fake


def run_ths(ws, *, output=None, offline=False):
    argv = [
        "ths_valuation_percentiles.py",
        "--model", str(ws["model"]),
        "--output", str(output or ws["output"]),
        "--cache-dir", str(ws["cache"]),
        "--delay", "0",
    ]
    if offline:
        argv.append("--offline")
    with patch.object(sys, "argv", argv):
        return ths.main()


# ---------- 东方财富 payload / 临时工作区 ----------


def em_row(date, pe, pb):
    return {"SECUCODE": SYMBOL, "TRADE_DATE": f"{date} 00:00:00",
            "PE_TTM": pe, "PB_MRQ": pb, "CLOSE_PRICE": 10.0}


def em_payload(rows):
    return {"version": "test", "result": {"pages": 1, "count": len(rows), "data": rows},
            "success": True, "message": "ok", "code": 0}


def em_dates(rows):
    return [str(row["TRADE_DATE"])[:10] for row in rows]


def em_normal_rows():
    return [
        em_row("2025-04-28", 12.0, 0.70),
        em_row("2025-04-29", 12.5, 0.65),
        em_row("2025-04-30", 13.0, 0.68),
    ]


def em_old_rows():
    return [
        em_row("2025-04-28", 11.0, 0.60),
        em_row("2025-04-29", 11.5, 0.62),
    ]


def em_rows_with_latest(key, bad_value):
    rows = em_normal_rows()
    rows[-1][key] = bad_value
    return rows


def em_official(*, pe_value=13.0, pb_value=0.68, pe_points=40.0, pb_points=60.0):
    return {
        "asof": ASOF,
        "stocks": {
            SYMBOL: {
                "name": "测试股份",
                "pe": {"value": pe_value, "quantile_points": pe_points},
                "pb": {"value": pb_value, "quantile_points": pb_points},
            },
        },
    }


def prepare_em_workspace(root, *, official=None):
    root = Path(root)
    official_path = root / "official.json"
    cache = root / "cache"
    out_dir = root / "out"
    output = out_dir / "snapshot.json"
    cache.mkdir(parents=True)
    out_dir.mkdir(parents=True)
    official_path.write_text(json.dumps(official or em_official(), ensure_ascii=False), encoding="utf-8")
    old_cache = gzip.compress(_bytes(em_payload(em_old_rows())), compresslevel=9, mtime=0)
    (cache / f"{SYMBOL}.json.gz").write_bytes(old_cache)
    output.write_bytes(OLD_OUTPUT)
    return {"official": official_path, "cache": cache, "output": output,
            "out_dir": out_dir, "old_cache": old_cache}


def make_em_fake(rows):
    calls = []
    raw = _bytes(em_payload(rows))

    def fake(session, symbol, *args, **kwargs):
        calls.append(symbol)
        return raw, rows

    fake.calls = calls
    fake.raw = raw
    return fake


def run_em(ws, *, output=None, offline=False):
    argv = [
        "validate_valuation_percentiles_em.py",
        "--official", str(ws["official"]),
        "--output", str(output or ws["output"]),
        "--cache-dir", str(ws["cache"]),
        "--delay", "0",
    ]
    if offline:
        argv.append("--offline")
    with patch.object(sys, "argv", argv):
        return em.main()


# ---------- 同花顺：quantile 解析 ----------


class ThsQuantileTests(unittest.TestCase):
    def parse(self, quantile, **overrides):
        payload = ths_payload(quantile=quantile, **overrides)
        return ths.parse_metric(payload, SYMBOL, "pe", ASOF, 12.5)

    def test_zero_quantile_is_accepted_as_zero(self):
        for raw in (0, 0.0, "0", "0.00000000"):
            with self.subTest(quantile=raw):
                result = self.parse(raw)
                self.assertEqual(result["quantile_points"], 0.0)
                self.assertEqual(result["quantile_fraction"], 0.0)
                self.assertEqual(result["quantile_points_raw"], str(raw).strip())

    def test_upper_boundary_one_hundred_is_accepted(self):
        for raw in (100, "100.00000000"):
            with self.subTest(quantile=raw):
                result = self.parse(raw)
                self.assertEqual(result["quantile_points"], 100.0)
                self.assertEqual(result["quantile_fraction"], 1.0)

    def test_invalid_quantiles_are_rejected(self):
        cases = {
            "none": None,
            "empty": "",
            "blank": "   ",
            "non_numeric": "abc",
            "negative": -0.01,
            "above_max": 100.01,
            "nan": float("nan"),
            "inf": float("inf"),
        }
        for label, raw in cases.items():
            with self.subTest(case=label):
                with self.assertRaisesRegex(ValueError, "quantile"):
                    self.parse(raw)

    def test_missing_quantile_key_is_rejected(self):
        payload = ths_payload()
        del payload["data"]["latest"]["quantile"]
        with self.assertRaisesRegex(ValueError, "quantile"):
            ths.parse_metric(payload, SYMBOL, "pe", ASOF, 12.5)

    def test_normal_positive_quantile_regression(self):
        pe = self.parse(37.5)
        self.assertEqual(pe["field"], "stock_pe")
        self.assertEqual(pe["value"], 12.5)
        self.assertAlmostEqual(pe["model_value_relative_gap"], 0.0)
        self.assertEqual(pe["quantile_points"], 37.5)
        self.assertEqual(pe["quantile_fraction"], 0.375)
        self.assertEqual(pe["quantile_points_raw"], "37.5")
        self.assertEqual(pe["thirty"], 10.0)
        self.assertEqual(pe["seventy"], 20.0)
        self.assertEqual(pe["observations"], 2)
        self.assertEqual(pe["sample_start"], "2025-04-29")
        self.assertEqual(pe["sample_end"], ASOF)
        self.assertEqual(pe["history_min"], 12.0)
        self.assertEqual(pe["history_max"], 12.5)
        self.assertEqual(pe["industry_last"], 8.0)

    def test_pb_metric_still_parses(self):
        payload = ths_payload(value=1.2, quantile=60.0, thirty=0.9, seventy=1.5)
        result = ths.parse_metric(payload, SYMBOL, "pb", ASOF, 1.2)
        self.assertEqual(result["field"], "stock_pb")
        self.assertEqual(result["value"], 1.2)
        self.assertEqual(result["quantile_points"], 60.0)
        self.assertAlmostEqual(result["quantile_fraction"], 0.6)
        self.assertEqual(result["quantile_points_raw"], "60.0")
        self.assertEqual(result["thirty"], 0.9)
        self.assertEqual(result["seventy"], 1.5)


# ---------- 同花顺：主流程与原子写 ----------


class ThsMainFlowTests(unittest.TestCase):
    def test_null_pe_retains_pb_for_fallback(self):
        with TemporaryDirectory() as temp:
            ws=prepare_ths_workspace(temp)
            payloads=new_ths_payloads()
            data=payloads['pe']['data']
            data['latest']['value']=None
            data['trend_list'][-1]['value']=None
            with patch.object(ths,'request_payload',side_effect=make_ths_fake(payloads)):
                run_ths(ws)
            result=json.loads(ws['output'].read_bytes())['stocks'][SYMBOL]
            self.assertTrue(result['pe']['missing'])
            self.assertIsNone(result['pe']['value'])
            self.assertGreater(result['pb']['value'],0)

    def test_invalid_online_response_keeps_old_cache_and_output(self):
        cases = {
            "date_mismatch": ths_payload(end_date="20250429", previous_date="20250428"),
            "latest_value_mismatch": ths_payload(latest_value=99.0),
            "missing_latest": ths_payload(include_latest=False),
            "missing_trend": ths_payload(include_trend=False),
            "quantile_none": ths_payload(quantile=None),
        }
        for label, bad_pe in cases.items():
            with self.subTest(case=label), TemporaryDirectory() as temp:
                ws = prepare_ths_workspace(temp)
                fake = make_ths_fake({"pe": bad_pe, "pb": new_ths_payloads()["pb"]})
                with patch.object(ths, "request_payload", side_effect=fake):
                    with self.assertRaises(ValueError):
                        run_ths(ws)
                self.assertEqual((ws["cache"] / f"{SYMBOL}-pe.json.gz").read_bytes(), ws["old_cache"]["pe"])
                self.assertEqual((ws["cache"] / f"{SYMBOL}-pb.json.gz").read_bytes(), ws["old_cache"]["pb"])
                self.assertEqual(ws["output"].read_bytes(), OLD_OUTPUT)
                self.assertEqual(fake.calls, [(SYMBOL, "pe")])
                self.assertEqual(_names(ws["cache"]), [f"{SYMBOL}-pb.json.gz", f"{SYMBOL}-pe.json.gz"])
                self.assertEqual(_names(ws["out_dir"]), ["snapshot.json"])

    def test_failure_on_pb_keeps_both_old_caches_and_output(self):
        with TemporaryDirectory() as temp:
            ws = prepare_ths_workspace(temp)
            payloads = new_ths_payloads()
            payloads["pb"] = ths_payload(value=1.2, quantile=60.0, thirty=0.9, seventy=1.5,
                                         latest_value=9.9)
            fake = make_ths_fake(payloads)
            with patch.object(ths, "request_payload", side_effect=fake):
                with self.assertRaisesRegex(ValueError, "latest.value"):
                    run_ths(ws)
            # 同一股票的 PE/PB 两项都通过校验后才成组提交；PB 失败时 PE 的新响应也不落盘。
            self.assertEqual((ws["cache"] / f"{SYMBOL}-pe.json.gz").read_bytes(), ws["old_cache"]["pe"])
            self.assertEqual((ws["cache"] / f"{SYMBOL}-pb.json.gz").read_bytes(), ws["old_cache"]["pb"])
            self.assertEqual(ws["output"].read_bytes(), OLD_OUTPUT)
            self.assertEqual(fake.calls, [(SYMBOL, "pe"), (SYMBOL, "pb")])
            self.assertEqual(_names(ws["cache"]), [f"{SYMBOL}-pb.json.gz", f"{SYMBOL}-pe.json.gz"])
            self.assertEqual(_names(ws["out_dir"]), ["snapshot.json"])

    def test_valid_online_response_updates_cache_and_output_then_offline_reads_cache(self):
        with TemporaryDirectory() as temp:
            ws = prepare_ths_workspace(temp)
            fake = make_ths_fake(new_ths_payloads())
            with patch.object(ths, "request_payload", side_effect=fake):
                run_ths(ws)
            for metric in ("pe", "pb"):
                cache = ws["cache"] / f"{SYMBOL}-{metric}.json.gz"
                expected = gzip.compress(fake.raws[metric], compresslevel=9, mtime=0)
                self.assertEqual(cache.read_bytes(), expected)
                self.assertNotEqual(cache.read_bytes(), ws["old_cache"][metric])
            self.assertEqual(fake.calls, [(SYMBOL, "pe"), (SYMBOL, "pb")])
            self.assertEqual(_names(ws["cache"]), [f"{SYMBOL}-pb.json.gz", f"{SYMBOL}-pe.json.gz"])
            self.assertEqual(_names(ws["out_dir"]), ["snapshot.json"])

            output_bytes = ws["output"].read_bytes()
            self.assertNotEqual(output_bytes, OLD_OUTPUT)
            payload = json.loads(output_bytes.decode("utf-8"))
            self.assertEqual(payload["schema"], "ths-official-valuation-percentile/1")
            self.assertEqual(payload["asof"], ASOF)
            self.assertEqual(payload["coverage"]["instrument_count"], 1)
            self.assertEqual(payload["coverage"]["metric_count"], 2)
            self.assertEqual(payload["coverage"]["full_window_count"], 1)
            entry = payload["stocks"][SYMBOL]
            self.assertEqual((entry["code"], entry["name"], entry["sector"]), (SYMBOL, "测试股份", "测试"))
            pe, pb = entry["pe"], entry["pb"]
            self.assertEqual(pe["field"], "stock_pe")
            self.assertEqual(pe["value"], 12.5)
            self.assertEqual(pe["quantile_points"], 37.5)
            self.assertEqual(pe["quantile_fraction"], 0.375)
            self.assertEqual(pe["quantile_points_raw"], "37.5")
            self.assertEqual(pe["observations"], 2)
            self.assertEqual((pe["sample_start"], pe["sample_end"]), ("2025-04-29", ASOF))
            self.assertEqual((pe["history_min"], pe["history_max"]), (12.0, 12.5))
            self.assertEqual((pe["thirty"], pe["seventy"]), (10.0, 20.0))
            self.assertEqual(pe["model_value_relative_gap"], 0.0)
            self.assertEqual(pb["field"], "stock_pb")
            self.assertEqual(pb["value"], 1.2)
            self.assertEqual(pb["quantile_points"], 60.0)
            self.assertAlmostEqual(pb["quantile_fraction"], 0.6)
            self.assertAlmostEqual(pb["history_min"], 0.7)
            self.assertAlmostEqual(pb["history_max"], 1.2)
            self.assertEqual((pb["thirty"], pb["seventy"]), (0.9, 1.5))
            self.assertEqual(pb["sample_end"], ASOF)

            offline_output = ws["out_dir"] / "offline.json"
            with patch.object(ths, "request_payload", side_effect=AssertionError("offline 不应联网")):
                run_ths(ws, output=offline_output, offline=True)
            self.assertEqual(offline_output.read_bytes(), output_bytes)
            self.assertEqual(ws["cache"].joinpath(f"{SYMBOL}-pe.json.gz").read_bytes(),
                             gzip.compress(fake.raws["pe"], compresslevel=9, mtime=0))
            self.assertEqual(_names(ws["cache"]), [f"{SYMBOL}-pb.json.gz", f"{SYMBOL}-pe.json.gz"])
            self.assertEqual(_names(ws["out_dir"]), ["offline.json", "snapshot.json"])

    def test_online_zero_quantile_is_written_as_zero(self):
        with TemporaryDirectory() as temp:
            ws = prepare_ths_workspace(temp)
            payloads = new_ths_payloads()
            payloads["pe"] = ths_payload(value=12.5, quantile=0)
            fake = make_ths_fake(payloads)
            with patch.object(ths, "request_payload", side_effect=fake):
                run_ths(ws)
            payload = json.loads(ws["output"].read_text("utf-8"))
            pe = payload["stocks"][SYMBOL]["pe"]
            self.assertEqual(pe["quantile_points"], 0.0)
            self.assertEqual(pe["quantile_fraction"], 0.0)
            self.assertEqual(pe["quantile_points_raw"], "0")
            cache = ws["cache"] / f"{SYMBOL}-pe.json.gz"
            self.assertEqual(cache.read_bytes(), gzip.compress(fake.raws["pe"], compresslevel=9, mtime=0))
            self.assertNotEqual(cache.read_bytes(), ws["old_cache"]["pe"])
            self.assertEqual(_names(ws["out_dir"]), ["snapshot.json"])

    def test_atomic_write_failure_preserves_existing_file_and_cleans_temp(self):
        with TemporaryDirectory() as temp:
            target = Path(temp) / "value.bin"
            target.write_bytes(b"old-bytes")
            with patch.object(ths.os, "replace", side_effect=OSError("simulated replace failure")):
                with self.assertRaisesRegex(OSError, "simulated replace failure"):
                    ths._atomic_write(target, b"new-bytes")
            self.assertEqual(target.read_bytes(), b"old-bytes")
            self.assertEqual(_names(temp), ["value.bin"])

    def test_second_cache_replace_failure_rolls_back_first_and_keeps_old_caches(self):
        with TemporaryDirectory() as temp:
            ws = prepare_ths_workspace(temp)
            fake = make_ths_fake(new_ths_payloads())
            real_replace = os.replace
            replace_targets = []

            def flaky_replace(src, dst, *args, **kwargs):
                replace_targets.append(Path(dst).name)
                if len(replace_targets) == 2:
                    raise OSError("simulated second cache replace failure")
                return real_replace(src, dst, *args, **kwargs)

            with patch.object(ths, "request_payload", side_effect=fake), \
                    patch.object(ths.os, "replace", side_effect=flaky_replace):
                with self.assertRaisesRegex(OSError, "simulated second cache replace failure"):
                    run_ths(ws)
            # 第二份替换失败后，已替换的第一份用旧字节原子回滚；旧输出与目录都保持原样。
            self.assertEqual((ws["cache"] / f"{SYMBOL}-pe.json.gz").read_bytes(), ws["old_cache"]["pe"])
            self.assertEqual((ws["cache"] / f"{SYMBOL}-pb.json.gz").read_bytes(), ws["old_cache"]["pb"])
            self.assertEqual(ws["output"].read_bytes(), OLD_OUTPUT)
            self.assertEqual(replace_targets, [
                f"{SYMBOL}-pe.json.gz", f"{SYMBOL}-pb.json.gz", f"{SYMBOL}-pe.json.gz",
            ])
            self.assertEqual(_names(ws["cache"]), [f"{SYMBOL}-pb.json.gz", f"{SYMBOL}-pe.json.gz"])
            self.assertEqual(_names(ws["out_dir"]), ["snapshot.json"])

    def test_second_cache_replace_failure_without_old_caches_removes_first_new_cache(self):
        with TemporaryDirectory() as temp:
            ws = prepare_ths_workspace(temp)
            for metric in ("pe", "pb"):
                (ws["cache"] / f"{SYMBOL}-{metric}.json.gz").unlink()
            fake = make_ths_fake(new_ths_payloads())
            real_replace = os.replace
            replace_targets = []

            def flaky_replace(src, dst, *args, **kwargs):
                replace_targets.append(Path(dst).name)
                if len(replace_targets) == 2:
                    raise OSError("simulated second cache replace failure")
                return real_replace(src, dst, *args, **kwargs)

            with patch.object(ths, "request_payload", side_effect=fake), \
                    patch.object(ths.os, "replace", side_effect=flaky_replace):
                with self.assertRaisesRegex(OSError, "simulated second cache replace failure"):
                    run_ths(ws)
            # 首次采集时没有旧缓存可备份：回滚删除已落盘的第一份，不留下半套缓存。
            self.assertEqual(_names(ws["cache"]), [])
            self.assertEqual(replace_targets, [f"{SYMBOL}-pe.json.gz", f"{SYMBOL}-pb.json.gz"])
            self.assertEqual(ws["output"].read_bytes(), OLD_OUTPUT)
            self.assertEqual(_names(ws["out_dir"]), ["snapshot.json"])


# ---------- 东方财富：summarize ----------


class EmSummarizeTests(unittest.TestCase):
    def test_normal_regression(self):
        rows = em_normal_rows()
        dates = em_dates(rows)
        pe = em.summarize(rows, dates, "PE_TTM", 13.0, 40.0)
        self.assertEqual(pe["field"], "PE_TTM")
        self.assertEqual(pe["value"], 13.0)
        self.assertEqual(pe["observations"], 3)
        self.assertEqual((pe["sample_start"], pe["sample_end"]), ("2025-04-28", ASOF))
        self.assertEqual((pe["min"], pe["max"]), (12.0, 13.0))
        self.assertAlmostEqual(pe["percentile_fraction"], 1.0)
        self.assertAlmostEqual(pe["percentile_points"], 100.0)
        self.assertEqual(pe["ths_points"], 40.0)
        self.assertAlmostEqual(pe["gap_vs_ths_points"], 60.0)

        pb = em.summarize(rows, dates, "PB_MRQ", 0.68, 60.0)
        self.assertEqual(pb["field"], "PB_MRQ")
        self.assertEqual(pb["value"], 0.68)
        self.assertEqual(pb["observations"], 3)
        self.assertEqual((pb["sample_start"], pb["sample_end"]), ("2025-04-28", ASOF))
        self.assertAlmostEqual(pb["min"], 0.65)
        self.assertAlmostEqual(pb["max"], 0.70)
        self.assertAlmostEqual(pb["percentile_fraction"], 2 / 3)
        self.assertAlmostEqual(pb["percentile_points"], 200 / 3)
        self.assertAlmostEqual(pb["gap_vs_ths_points"], 200 / 3 - 60.0)

    def test_historical_gaps_are_ignored_when_latest_value_is_valid(self):
        rows = [
            em_row("2025-04-24", None, 0.70),
            em_row("2025-04-25", 12.0, None),
            em_row("2025-04-28", None, 0.66),
            em_row("2025-04-29", 12.5, 0.65),
            em_row("2025-04-30", 13.0, 0.68),
        ]
        dates = em_dates(rows)
        pe = em.summarize(rows, dates, "PE_TTM", 13.0, 40.0)
        self.assertEqual(pe["observations"], 3)
        self.assertEqual((pe["sample_start"], pe["sample_end"]), ("2025-04-25", ASOF))
        self.assertAlmostEqual(pe["percentile_points"], 100.0)

        pb = em.summarize(rows, dates, "PB_MRQ", 0.68, 60.0)
        self.assertEqual(pb["observations"], 4)
        self.assertEqual((pb["sample_start"], pb["sample_end"]), ("2025-04-24", ASOF))
        self.assertEqual(pb["value"], 0.68)
        self.assertAlmostEqual(pb["min"], 0.65)
        self.assertAlmostEqual(pb["max"], 0.70)
        self.assertAlmostEqual(pb["percentile_fraction"], 0.75)
        self.assertAlmostEqual(pb["percentile_points"], 75.0)

    def test_latest_day_none_zero_negative_nan_are_rejected(self):
        for key, bad_value in (
            ("pe", None), ("pe", 0), ("pe", -0.5), ("pe", float("nan")),
            ("pb", None), ("pb", 0), ("pb", -1.0), ("pb", float("nan")),
        ):
            with self.subTest(key=key, value=repr(bad_value)):
                rows = em_rows_with_latest(em.METRICS[key], bad_value)
                dates = em_dates(rows)
                # 官方值刻意等于上一交易日的有效值：若仍回退到上一日，旧实现会静默通过。
                official_value = 12.5 if key == "pe" else 0.65
                with self.assertRaisesRegex(ValueError, "最新交易日"):
                    em.summarize(rows, dates, em.METRICS[key], official_value, 50.0)

    def test_multiple_discrepancy_recorded_for_individual_hold(self):
        rows = em_normal_rows()
        for k, other in [('PE_TTM',13.5),('PB_MRQ',.69)]:
            result = em.summarize(rows,em_dates(rows),k,other,50)
            self.assertGreater(result['relative_value_gap_vs_ths'],.0005)

    def test_tiny_source_gap_is_accepted_and_recorded(self):
        rows = em_normal_rows()
        pe = em.summarize(rows, em_dates(rows), "PE_TTM", 13.0005, 40.0)
        self.assertAlmostEqual(pe["relative_value_gap_vs_ths"], 0.0005 / 13.0005)

    def test_dates_and_rows_must_align(self):
        rows = em_normal_rows()
        with self.assertRaisesRegex(ValueError, "不一致"):
            em.summarize(rows, em_dates(rows)[:-1], "PE_TTM", 13.0, 50.0)
        with self.assertRaisesRegex(ValueError, "为空或不一致"):
            em.summarize([], [], "PE_TTM", 13.0, 50.0)


# ---------- 东方财富：主流程与原子写 ----------


class EmMainFlowTests(unittest.TestCase):
    def test_invalid_value_is_reported_for_the_affected_metric_only(self):
        cases = (
            ("pe", None), ("pe", 0), ("pe", -0.5), ("pe", float("nan")),
            ("pb", None), ("pb", 0), ("pb", -1.0), ("pb", float("nan")),
        )
        for key, bad_value in cases:
            with self.subTest(key=key, value=repr(bad_value)), TemporaryDirectory() as temp:
                rows = em_rows_with_latest(em.METRICS[key], bad_value)
                # 官方值取上一交易日有效值，确保失败原因只能是“最新日无效”，不是官方值不符。
                official = em_official(
                    pe_value=12.5 if key == "pe" else 13.0,
                    pb_value=0.65 if key == "pb" else 0.68,
                )
                ws = prepare_em_workspace(temp, official=official)
                fake = make_em_fake(rows)
                with patch.object(em, "request_history", side_effect=fake):
                    run_em(ws)
                actual = json.loads(ws["output"].read_bytes())["stocks"][SYMBOL]
                self.assertIn("error",actual[key])
                self.assertIsNone(actual[key]["percentile_fraction"])
                self.assertEqual(actual[key]["observations"],0)
                self.assertGreater(actual["pe" if key=="pb" else "pb"]["value"],0)
                self.assertEqual(gzip.decompress((ws["cache"] / f"{SYMBOL}.json.gz").read_bytes()), fake.raw)
                self.assertEqual(fake.calls, [SYMBOL])
                self.assertEqual(_names(ws["cache"]), [f"{SYMBOL}.json.gz"])
                self.assertEqual(_names(ws["out_dir"]), ["snapshot.json"])

    def test_valid_online_response_updates_cache_and_output_then_offline_reads_cache(self):
        with TemporaryDirectory() as temp:
            ws = prepare_em_workspace(temp)
            fake = make_em_fake(em_normal_rows())
            with patch.object(em, "request_history", side_effect=fake):
                run_em(ws)
            cache = ws["cache"] / f"{SYMBOL}.json.gz"
            self.assertEqual(gzip.decompress(cache.read_bytes()), fake.raw)
            self.assertNotEqual(cache.read_bytes(), ws["old_cache"])
            self.assertEqual(fake.calls, [SYMBOL])
            self.assertEqual(_names(ws["cache"]), [f"{SYMBOL}.json.gz"])
            self.assertEqual(_names(ws["out_dir"]), ["snapshot.json"])

            output_bytes = ws["output"].read_bytes()
            self.assertNotEqual(output_bytes, OLD_OUTPUT)
            payload = json.loads(output_bytes.decode("utf-8"))
            self.assertEqual(payload["schema"], "eastmoney-auxiliary-valuation-percentile/1")
            self.assertEqual(payload["asof"], ASOF)
            self.assertEqual(payload["coverage"]["instrument_count"], 1)
            self.assertEqual(payload["coverage"]["sample_start_min"], "2025-04-28")
            self.assertEqual(payload["coverage"]["sample_start_max"], "2025-04-28")
            self.assertEqual(payload["coverage"]["sample_end_max"], ASOF)
            self.assertAlmostEqual(payload["coverage"]["max_abs_gap_points"], 60.0)
            entry = payload["stocks"][SYMBOL]
            self.assertEqual((entry["code"], entry["name"]), (SYMBOL, "测试股份"))
            pe, pb = entry["pe"], entry["pb"]
            self.assertEqual(pe["field"], "PE_TTM")
            self.assertEqual(pe["value"], 13.0)
            self.assertEqual(pe["observations"], 3)
            self.assertEqual((pe["sample_start"], pe["sample_end"]), ("2025-04-28", ASOF))
            self.assertAlmostEqual(pe["percentile_points"], 100.0)
            self.assertEqual(pe["ths_points"], 40.0)
            self.assertEqual(pb["field"], "PB_MRQ")
            self.assertEqual(pb["value"], 0.68)
            self.assertEqual(pb["observations"], 3)
            self.assertAlmostEqual(pb["percentile_fraction"], 2 / 3)
            self.assertAlmostEqual(pb["percentile_points"], 200 / 3)
            self.assertEqual(pb["ths_points"], 60.0)

            offline_output = ws["out_dir"] / "offline.json"
            with patch.object(em, "request_history", side_effect=AssertionError("offline 不应联网")):
                run_em(ws, output=offline_output, offline=True)
            self.assertEqual(offline_output.read_bytes(), output_bytes)
            self.assertEqual(gzip.decompress(cache.read_bytes()), fake.raw)
            self.assertEqual(_names(ws["cache"]), [f"{SYMBOL}.json.gz"])
            self.assertEqual(_names(ws["out_dir"]), ["offline.json", "snapshot.json"])

    def test_atomic_write_failure_preserves_existing_file_and_cleans_temp(self):
        with TemporaryDirectory() as temp:
            target = Path(temp) / "value.bin"
            target.write_bytes(b"old-bytes")
            with patch.object(em.os, "replace", side_effect=OSError("simulated replace failure")):
                with self.assertRaisesRegex(OSError, "simulated replace failure"):
                    em._atomic_write(target, b"new-bytes")
            self.assertEqual(target.read_bytes(), b"old-bytes")
            self.assertEqual(_names(temp), ["value.bin"])


if __name__ == "__main__":
    unittest.main()
