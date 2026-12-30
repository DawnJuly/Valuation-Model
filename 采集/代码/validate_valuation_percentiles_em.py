#!/usr/bin/env python3
"""东方财富估值历史仅作辅助交叉核验，不产出项目主分位。

读取同花顺官方主分位快照，再以东方财富数据中心 RPT_VALUEANALYSIS_DET 的
PE_TTM、PB_MRQ 日值在可得区间内独立计算“历史观测值不高于当前值的比例”。
东方财富该接口的可得区间通常短于十年；样本区间和口径差异原样保留。
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
from datetime import date
from bisect import bisect_right
import zlib
import sys
from functools import lru_cache
from pathlib import Path
from contextlib import closing
import time

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / '模型/代码/shared'))
from market_batch import fetch_ordered
from ths_valuation_percentiles import _atomic_write, _commit_cache_group

DEFAULT_OFFICIAL = ROOT / "模型/数据/同花顺估值分位.json"
DEFAULT_OUTPUT = ROOT / "模型/数据/东方财富辅助估值分位.json"
DEFAULT_CACHE = ROOT / "采集/数据/采集缓存/valuation_em"
API = "https://datacenter-web.eastmoney.com/api/data/v1/get"
REFERER = "https://data.eastmoney.com/gzfx/"
METRICS = {"pe": "PE_TTM", "pb": "PB_MRQ"}


def response_rows(payload):
    if not isinstance(payload, dict) or payload.get("success") is not True or payload.get("error"):
        raise ValueError("东方财富响应未确认成功")
    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("data"), list) or not result["data"]:
        raise ValueError("东方财富缺少估值序列")
    if (type(result.get("pages")) is not int or result["pages"] != 1
            or type(result.get("count")) is not int or result["count"] != len(result["data"])):
        raise ValueError("东方财富页数或记录数不完整")
    return result["data"]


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
            return response.content, response_rows(json.loads(response.content))
        except (requests.RequestException, ValueError) as exc:
            error = exc
            if attempt + 1 < retries:
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"{symbol}: 东方财富辅助数据请求失败: {error}")


def empirical_fraction(valid, current):
    return sum(v <= current for v in valid) / len(valid)


def percentile(values, current):
    valid = [float(v) for v in values if type(v) in (int, float) and math.isfinite(v) and v > 0]
    if not valid or not math.isfinite(current) or current <= 0:
        raise ValueError("当前值或历史序列不适合计算正估值倍数分位")
    return empirical_fraction(valid, current), len(valid)


def summarize(metric_values, dates, key, official_value, official_points):
    if not dates or len(metric_values) != len(dates):
        raise ValueError(f"{key}: 日期与指标行数为空或不一致")
    latest_date = dates[-1]
    latest_value = metric_values[-1].get(key)
    if not (type(latest_value) in (int, float) and math.isfinite(latest_value) and latest_value > 0):
        raise ValueError(f"{key}: 最新交易日 {latest_date} 的观测缺失或非正 {latest_value!r}，不回退到上一交易日")
    # 有效末值保证样本非空。一次过滤同时保留起点，不重复构造日期值对。
    values = []
    for day, row in zip(dates, metric_values):
        value = row.get(key)
        if type(value) in (int, float) and math.isfinite(value) and value > 0:
            if not values:
                first = day
            values.append(float(value))
    current = values[-1]
    count = len(values)
    fraction = empirical_fraction(values, current)
    relative_gap = (abs(current - official_value) / official_value if
        type(official_value) in (int,float) and math.isfinite(official_value) and official_value > 0 else None)
    # 保留差异，交由 controls.reconcile 按证券判断发布资格。
    points = 100 * fraction
    return {
        "field": key, "value": current,
        "percentile_fraction": fraction, "percentile_points": points,
        "observations": count, "sample_start": first, "sample_end": latest_date,
        "min": min(values), "max": max(values),
        "ths_points": official_points, "gap_vs_ths_points": points - official_points if official_points is not None else None,
        "relative_value_gap_vs_ths": relative_gap,
    }


def validated_entry(symbol, asof, ths, rows):
    dates = [str(row["TRADE_DATE"])[:10] for row in rows]
    if (not dates or any(a >= b for a, b in zip(dates, dates[1:]))
            or any(date.fromisoformat(day).isoformat() != day for day in dates)):
        raise ValueError(f"{symbol}: 东方财富日期排序或截止日异常")
    if any(row.get("SECUCODE") != symbol for row in rows):
        raise ValueError(f"{symbol}: 东方财富返回了其他公司")
    # 行情源可能比两地共同收盘日更早换日。保留原始字节，截断后仍要求精确命中。
    end = bisect_right(dates, asof)
    if end == 0 or dates[end-1] != asof:
        raise ValueError(f"{symbol}: 东方财富缺少目标交易日 {asof}")
    if end < len(dates):
        rows, dates = rows[:end], dates[:end]
    entry = {"code": symbol, "name": ths["name"]}
    for metric, key in METRICS.items():
        ref = ths.get(metric) or {}
        try:
            entry[metric] = summarize(rows, dates, key, ref.get("value"), ref.get("quantile_points"))
        except ValueError as exc:
            value = rows[-1].get(key)
            entry[metric] = dict(field=key, value=value if type(value) in (int,float) and math.isfinite(value) else None,
                observations=0, sample_end=asof, sample_start=None, percentile_fraction=None,
                percentile_points=None, gap_vs_ths_points=None, relative_value_gap_vs_ths=None, error=str(exc))
    return entry


@lru_cache(maxsize=128)
def replay_entry(symbol, asof, official_json, compressed):
    """只复用相同原始字节和相同核验参数的离线结果。返回不可变字符串，避免调用者污染。"""
    payload = json.loads(gzip.decompress(compressed))
    if isinstance(payload,dict) and payload.get('error'):
        raise ValueError(payload['error'])
    rows = response_rows(payload)
    return json.dumps(validated_entry(symbol, asof, json.loads(official_json), rows), allow_nan=False)


def fetch_one(session, symbol):
    try:
        return request_history(session,symbol)
    except (RuntimeError,requests.RequestException,ValueError) as exc:
        return None,str(exc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", type=Path, default=DEFAULT_OFFICIAL)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 9))
    parser.add_argument("--delay", type=float, default=0.08)
    args = parser.parse_args()
    official = json.loads(args.official.read_text(encoding="utf-8"))
    asof = official["asof"]
    args.cache_dir.mkdir(parents=True, exist_ok=True)
    with requests.Session() as session:
        session.trust_env = False
        session.headers.update({"User-Agent": "Mozilla/5.0", "Referer": REFERER})
        result, pending = {}, []
        with closing(fetch_ordered(session, official["stocks"], fetch_one, args.workers, args.delay)) as replies:
            for index, (symbol, ths) in enumerate(official["stocks"].items()):
                path = args.cache_dir / f"{symbol}.json.gz"
                if args.offline:
                    if not path.exists():
                        raise FileNotFoundError(f"缺少东方财富辅助原始缓存 {path}")
                    compressed = path.read_bytes()
                else:
                    raw, rows = next(replies)
                    if raw is None:
                        raw = json.dumps(dict(error=rows,asof=asof,symbol=symbol)).encode()
                    compressed = gzip.compress(raw, compresslevel=1, mtime=0)
                    pending.append((path, compressed))
                try:
                    if args.offline:
                        entry = json.loads(replay_entry(symbol, asof, json.dumps(ths, sort_keys=True), compressed))
                    elif isinstance(rows, str):
                        raise ValueError(rows)
                    else:
                        entry = validated_entry(symbol, asof, ths, rows)
                except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, EOFError, zlib.error) as exc:
                    entry = dict(code=symbol,name=ths["name"],error=f"东方财富辅助序列不可用 {exc}")
                result[symbol] = entry
                if not args.offline:
                    print(f"[{index + 1}/{len(official['stocks'])}] {symbol} {ths['name']} {entry.get('error','')}", flush=True)
    items = [s[m] for s in result.values() for m in METRICS if m in s]
    gaps = [abs(r["gap_vs_ths_points"]) for r in items if r.get("gap_vs_ths_points") is not None]
    starts = sorted(s["pe"]["sample_start"] for s in result.values() if s.get('pe',{}).get('sample_start')) or [None]
    ends = sorted(s["pe"]["sample_end"] for s in result.values() if 'pe' in s) or [None]
    payload = {
        "schema": "eastmoney-auxiliary-valuation-percentile/1", "asof": asof,
        "purpose": "仅作独立辅助核验；不参与模型评分，不替换同花顺官方主分位。",
        "source": {"publisher": "东方财富", "page": REFERER, "api": API,
                   "report": "RPT_VALUEANALYSIS_DET", "fields": "PE_TTM, PB_MRQ, TRADE_DATE"},
        "definition": {"percentile_fraction": "在该接口截至 asof 返回的正值日度样本中，历史观测值不高于当前值的比例（含等值）。",
                       "points": "fraction × 100。仅作方向性交叉核验；可得样本较短，不等同于同花顺十年分位。"},
        "coverage": {"instrument_count": len(result), "sample_start_min": starts[0], "sample_start_max": starts[-1],
                     "sample_end_max": ends[-1], "max_abs_gap_points": max(gaps,default=None),
                     "max_relative_value_gap_vs_ths": max(
                         (r["relative_value_gap_vs_ths"] for r in items if r.get("relative_value_gap_vs_ths") is not None),default=None)},
        "stocks": result,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
    _commit_cache_group([*pending, (args.output, data)])
    print(f"已写入 {args.output}：{len(result)} 家；东方财富可得起点 {starts[0]} 至 {starts[-1]}；与同花顺分位最大绝对差 {max(gaps,default=None)} 个百分点")


if __name__ == "__main__":
    main()
