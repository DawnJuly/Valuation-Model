#!/usr/bin/env python3
"""东方财富估值历史仅作辅助交叉核验，不产出项目主分位。

读取同花顺官方主分位快照，再以东方财富数据中心 RPT_VALUEANALYSIS_DET 的
PE_TTM、PB_MRQ 日值在可得区间内独立计算“当前值不高于历史观测的比例”。
东方财富该接口的可得区间通常短于十年；样本区间和口径差异原样保留。
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
from pathlib import Path
import tempfile
import time

import requests

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OFFICIAL = ROOT / "模型/数据/同花顺估值分位.json"
DEFAULT_OUTPUT = ROOT / "模型/数据/东方财富辅助估值分位.json"
DEFAULT_CACHE = ROOT / "采集/数据/采集缓存/valuation_em"
API = "https://datacenter-web.eastmoney.com/api/data/v1/get"
REFERER = "https://data.eastmoney.com/gzfx/"
METRICS = {"pe": "PE_TTM", "pb": "PB_MRQ"}


def _atomic_write(path, data):
    """先写同目录临时文件再 os.replace，失败时既有文件保持原样。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def request_history(session, symbol, retries=3, timeout=35):
    params = {
        "reportName": "RPT_VALUEANALYSIS_DET",
        "columns": "SECUCODE,TRADE_DATE,PE_TTM,PB_MRQ,CLOSE_PRICE",
        "filter": f'(SECURITY_CODE="{symbol[:6]}")',
        "pageNumber": 1, "pageSize": 5000,
        "sortColumns": "TRADE_DATE", "sortTypes": 1,
    }
    error = None
    for attempt in range(retries):
        try:
            response = session.get(API, params=params, timeout=timeout)
            response.raise_for_status()
            payload = response.json()
            result = payload.get("result")
            if payload.get("success") is not True or not result or not result.get("data"):
                raise ValueError(str(payload)[:200])
            if result.get("pages") != 1:
                raise ValueError(f"页数 {result.get('pages')} 超出单页容量，需分页实现")
            return response.content, result["data"]
        except (requests.RequestException, ValueError) as exc:
            error = exc
            if attempt + 1 < retries:
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"{symbol}: 东方财富辅助数据请求失败: {error}")


def percentile(values, current):
    valid = [float(v) for v in values if isinstance(v, (int, float)) and math.isfinite(v) and v > 0]
    if not valid or not math.isfinite(current) or current <= 0:
        raise ValueError("当前值或历史序列不适合计算正估值倍数分位")
    below_or_equal = sum(value <= current for value in valid)
    return below_or_equal / len(valid), len(valid)


def summarize(metric_values, dates, key, official_value, official_points):
    if not dates or len(metric_values) != len(dates):
        raise ValueError(f"{key}: 日期与指标行数为空或不一致")
    latest_date = dates[-1]
    latest_value = metric_values[-1].get(key)
    if not (isinstance(latest_value, (int, float)) and math.isfinite(latest_value) and latest_value > 0):
        raise ValueError(f"{key}: 最新交易日 {latest_date} 的观测缺失或非正 {latest_value!r}，不回退到上一交易日")
    observations = []
    for date, row in zip(dates, metric_values):
        value = row.get(key)
        if isinstance(value, (int, float)) and math.isfinite(value) and value > 0:
            observations.append((date, float(value)))
    if not observations:
        raise ValueError(f"{key}: 没有有效历史观测")
    fraction, count = percentile([v for _, v in observations], observations[-1][1])
    current = observations[-1][1]
    # 同花顺与东方财富的 PB 在股本/回购注销衔接日可能相差万分之几；
    # 例如海尔智家 2026-12-23 两者已相差约 0.018%。保留 0.05% 对账阈值，
    # 并把实际差异写入输出，供人工查看，不能把这类源间差异误判为日期错配。
    relative_gap = abs(current - float(official_value)) / abs(float(official_value))
    if not math.isclose(current, float(official_value), rel_tol=5e-4, abs_tol=1e-8):
        raise ValueError(f"{key}: 东方财富最新值 {current} 与同花顺官方值 {official_value} 不一致")
    points = 100 * fraction
    return {
        "field": key, "value": current,
        "percentile_fraction": fraction, "percentile_points": points,
        "observations": count, "sample_start": observations[0][0], "sample_end": observations[-1][0],
        "min": min(v for _, v in observations), "max": max(v for _, v in observations),
        "ths_points": official_points, "gap_vs_ths_points": points - official_points,
        "relative_value_gap_vs_ths": relative_gap,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", type=Path, default=DEFAULT_OFFICIAL)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--delay", type=float, default=0.08)
    args = parser.parse_args()
    official = json.loads(args.official.read_text(encoding="utf-8"))
    asof = official["asof"]
    args.cache_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.trust_env = False
    session.headers.update({"User-Agent": "Mozilla/5.0", "Referer": REFERER})
    result = {}
    for index, (symbol, ths) in enumerate(official["stocks"].items()):
        path = args.cache_dir / f"{symbol}.json.gz"
        if args.offline:
            if not path.exists():
                raise FileNotFoundError(f"缺少东方财富辅助原始缓存 {path}")
            rows = json.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))["result"]["data"]
        else:
            raw, rows = request_history(session, symbol)
        dates = [str(row["TRADE_DATE"])[:10] for row in rows]
        if dates != sorted(dates) or dates[-1] != asof:
            raise ValueError(f"{symbol}: 东方财富日期排序或截止日异常 {dates[0]}..{dates[-1]}")
        entry = {"code": symbol, "name": ths["name"]}
        for metric, key in METRICS.items():
            entry[metric] = summarize(rows, dates, key, ths[metric]["value"], ths[metric]["quantile_points"])
        if not args.offline:
            # PE、PB 两项全部解析并校验通过后，才原子替换该股票的原始缓存。
            _atomic_write(path, gzip.compress(raw, compresslevel=9, mtime=0))
            if args.delay and index:
                time.sleep(args.delay)
        result[symbol] = entry
        if not args.offline:
            print(f"[{index + 1}/{len(official['stocks'])}] {symbol} {ths['name']} EM PE={entry['pe']['percentile_points']:.2f} PB={entry['pb']['percentile_points']:.2f}", flush=True)
    gaps = [abs(s[m]["gap_vs_ths_points"]) for s in result.values() for m in METRICS]
    starts = sorted(s["pe"]["sample_start"] for s in result.values())
    ends = sorted(s["pe"]["sample_end"] for s in result.values())
    payload = {
        "schema": "eastmoney-auxiliary-valuation-percentile/1", "asof": asof,
        "purpose": "仅作独立辅助核验；不参与模型评分，不替换同花顺官方主分位。",
        "source": {"publisher": "东方财富", "page": REFERER, "api": API,
                   "report": "RPT_VALUEANALYSIS_DET", "fields": "PE_TTM, PB_MRQ, TRADE_DATE"},
        "definition": {"percentile_fraction": "在该接口截至 asof 返回的正值日度样本中，当前值不高于历史观测的比例（含等值）。",
                       "points": "fraction × 100。仅作方向性交叉核验；可得样本较短，不等同于同花顺十年分位。"},
        "coverage": {"instrument_count": len(result), "sample_start_min": starts[0], "sample_start_max": starts[-1],
                     "sample_end_max": ends[-1], "max_abs_gap_points": max(gaps),
                     "max_relative_value_gap_vs_ths": max(
                         item["relative_value_gap_vs_ths"] for s in result.values() for item in (s["pe"], s["pb"]))},
        "stocks": result,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(args.output, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"已写入 {args.output}：{len(result)} 家；东方财富可得起点 {starts[0]} 至 {starts[-1]}；与同花顺分位最大绝对差 {max(gaps):.2f} 个百分点")


if __name__ == "__main__":
    main()
