#!/usr/bin/env python3
"""采集同花顺官方 F10 估值走势的十年市盈率、市净率历史分位。

来源是公开页面“估值走势”调用的 basicapi/finance/valuation/v1/trend/，
不是本地行情回算。接口原始 quantile 以 0–100 的百分位点表示；本脚本保留
原始点到缓存，并把 quantile/100 写入项目的 pe_pos、pb_pos（0–1 比例）。
"""
from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import time

import requests

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = ROOT / "模型/数据/model.json"
DEFAULT_OUTPUT = ROOT / "模型/数据/同花顺估值分位.json"
DEFAULT_CACHE = ROOT / "采集/数据/采集缓存/valuation"
API = "https://basic.10jqka.com.cn/basicapi/finance/valuation/v1/trend/"
PAGE = "https://basic.10jqka.com.cn/astockph/briefinfo/index.html"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36",
    "Referer": PAGE,
}
METRICS = {"pe": "stock_pe", "pb": "stock_pb"}


def _finite(value, label):
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 不是数值: {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} 不是有限数值: {value!r}")
    return number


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


def _commit_cache_group(pending):
    """成组提交同一股票的 PE/PB 原始缓存，保持两份全有或全无。

    任一替换失败时，按旧字节原子恢复已经替换的项；原本不存在的项删除。
    """
    backups = []
    for path, _ in pending:
        path = Path(path)
        try:
            old_data = path.read_bytes()
        except FileNotFoundError:
            old_data = None
        backups.append((path, old_data))

    replaced = []
    try:
        for path, data in pending:
            _atomic_write(path, data)
            replaced.append(path)
    except BaseException as exc:
        rollback_failures = []
        for path, old_data in reversed(backups):
            if path not in replaced:
                continue
            try:
                if old_data is None:
                    path.unlink(missing_ok=True)
                else:
                    _atomic_write(path, old_data)
            except BaseException as rollback_exc:
                rollback_failures.append(f"{path.name}: {rollback_exc!r}")
        if rollback_failures:
            raise RuntimeError(
                f"缓存提交失败（{exc}），且回滚未完全成功: " + "; ".join(rollback_failures)
            ) from exc
        raise


def parse_metric(payload, symbol, metric, expected_date, expected_value=None):
    """校验一份官方 JSON，保留官方百分位点并换算成 0–1 比例。"""
    if not isinstance(payload, dict) or payload.get("status_code") not in (0, "0"):
        raise ValueError(f"{symbol} {metric}: 官方接口返回异常: {str(payload)[:160]}")
    data = payload.get("data") or {}
    latest = data.get("latest") or {}
    trend = data.get("trend_list") or []
    if not isinstance(latest, dict) or not latest or not trend:
        raise ValueError(f"{symbol} {metric}: 缺少 latest 或 trend_list")
    rows = []
    previous = ""
    for row in trend:
        raw_date = str(row.get("date") or "")
        if len(raw_date) != 8 or not raw_date.isdigit():
            raise ValueError(f"{symbol} {metric}: 趋势日期异常 {raw_date!r}")
        date = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:]}"
        if date <= previous:
            raise ValueError(f"{symbol} {metric}: 趋势日期未严格递增 {previous} → {date}")
        previous = date
        rows.append((date, _finite(row.get("value"), f"{symbol} {metric} 趋势值")))
    start, end = rows[0][0], rows[-1][0]
    if end != expected_date:
        raise ValueError(f"{symbol} {metric}: 官方最新趋势日 {end} 不等于所需截止日 {expected_date}")
    latest_value = _finite(latest.get("value"), f"{symbol} {metric} latest.value")
    if not math.isclose(latest_value, rows[-1][1], rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError(f"{symbol} {metric}: latest.value 与趋势末值不一致")
    model_gap = (abs(latest_value - float(expected_value)) / max(abs(float(expected_value)), 1e-12)
                 if expected_value is not None else None)
    quantile_raw = latest.get("quantile")
    if quantile_raw is None:
        raise ValueError(f"{symbol} {metric}: quantile 缺失")
    raw_quantile = str(quantile_raw).strip()
    if not raw_quantile:
        raise ValueError(f"{symbol} {metric}: quantile 为空")
    try:
        quantile_points = Decimal(raw_quantile)
    except InvalidOperation as exc:
        raise ValueError(f"{symbol} {metric}: quantile 非数值 {raw_quantile!r}") from exc
    if not quantile_points.is_finite() or not (Decimal(0) <= quantile_points <= Decimal(100)):
        raise ValueError(f"{symbol} {metric}: quantile 不在 0–100 百分位点范围 {raw_quantile!r}")
    thirty = _finite(latest.get("thirty"), f"{symbol} {metric} thirty")
    seventy = _finite(latest.get("seventy"), f"{symbol} {metric} seventy")
    if thirty <= 0 or seventy <= 0 or thirty > seventy:
        raise ValueError(f"{symbol} {metric}: 30%/70%分位参考倍数异常 thirty={thirty}, seventy={seventy}")
    return {
        "field": METRICS[metric],
        "value": latest_value,
        "model_value_relative_gap": model_gap,
        "quantile_points": float(quantile_points),
        "quantile_fraction": float(quantile_points / Decimal(100)),
        "quantile_points_raw": raw_quantile,
        "thirty": thirty,
        "seventy": seventy,
        "observations": len(rows),
        "sample_start": start,
        "sample_end": end,
        "history_min": min(v for _, v in rows),
        "history_max": max(v for _, v in rows),
        "industry_last": _finite(trend[-1].get("industry"), f"{symbol} {metric} 行业值"),
    }


def request_payload(session, symbol, metric, retries=3, timeout=30):
    code, market = symbol.split(".")
    params = {"code": code, "market": {"SH": 17, "SZ": 33, "BJ": 151}[market],
              "type": "stock", "id": METRICS[metric], "period": "10"}
    error = None
    for attempt in range(retries):
        try:
            response = session.get(API, params=params, timeout=timeout)
            response.raise_for_status()
            payload = response.json()
            if payload.get("status_code") not in (0, "0"):
                raise ValueError(f"status_code={payload.get('status_code')}")
            return response.content, payload
        except (requests.RequestException, ValueError) as exc:
            error = exc
            if attempt + 1 < retries:
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"{symbol} {metric}: 官方接口请求失败: {error}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--asof", default=None, help="交易日 YYYY-MM-DD；缺省读模型 asof")
    parser.add_argument("--offline", action="store_true", help="只用已保存的官方原始响应重算规范化结果")
    parser.add_argument("--delay", type=float, default=0.12)
    args = parser.parse_args()
    model = json.loads(args.model.read_text(encoding="utf-8"))
    asof = args.asof or model["asof"]
    stocks = model["stocks"]
    if not stocks:
        raise SystemExit("模型股票池为空")
    args.cache_dir.mkdir(parents=True, exist_ok=True)
    result = {}
    session = requests.Session()
    session.trust_env = False
    session.headers.update(HEADERS)
    for index, stock in enumerate(stocks):
        symbol, name = stock["code"], stock["name"]
        entry = {"code": symbol, "name": name, "sector": stock["sector"]}
        pending = []
        for metric in METRICS:
            path = args.cache_dir / f"{symbol}-{metric}.json.gz"
            expected = stock.get(metric) if asof == model["asof"] else None
            if args.offline:
                if not path.exists():
                    raise FileNotFoundError(f"缺少官方原始缓存 {path}；联网运行一次生成")
                payload = json.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))
                entry[metric] = parse_metric(payload, symbol, metric, asof, expected)
            else:
                raw, payload = request_payload(session, symbol, metric)
                # 先把该股票/metric 响应解析校验完，暂存；两项全通过后才成组原子提交。
                entry[metric] = parse_metric(payload, symbol, metric, asof, expected)
                pending.append((path, gzip.compress(raw, compresslevel=9, mtime=0)))
                if args.delay and (index or metric != "pe"):
                    time.sleep(args.delay)
        if pending:
            _commit_cache_group(pending)
        result[symbol] = entry
        gaps = [entry[m]["model_value_relative_gap"] for m in METRICS if entry[m]["model_value_relative_gap"] is not None]
        if gaps and max(gaps) > 1e-3:
            print(f"注意 {symbol} {name}: 官方估值倍数与模型同日倍数相差 {max(gaps):.3%}，以官方分位为准，差异供核对", flush=True)
        if not args.offline:
            print(f"[{index + 1}/{len(stocks)}] {symbol} {name} PE={entry['pe']['quantile_points']:.2f} PB={entry['pb']['quantile_points']:.2f}", flush=True)
    starts = sorted(s["pe"]["sample_start"] for s in result.values())
    window_start = starts[0]
    short = [{"code": s["code"], "name": s["name"], "start": s["pe"]["sample_start"],
              "observations": s["pe"]["observations"]} for s in result.values()
             if s["pe"]["sample_start"] > window_start or s["pb"]["sample_start"] > window_start]
    payload = {
        "schema": "ths-official-valuation-percentile/1",
        "asof": asof,
        "source": {
            "publisher": "同花顺",
            "page": PAGE,
            "api": API + "?code=<证券代码>&market=<市场编号>&type=stock&id=<stock_pe|stock_pb>&period=10",
            "method": "官方公开 F10 估值走势接口，period=10，使用服务端返回的 quantile；未在本地重算主分位。",
        },
        "definition": {
            "quantile_points": "接口原始 quantile，0–100 的百分位点；页面以两位小数显示，例如 0.206101 显示为 0.21。",
            "quantile_fraction": "quantile_points / 100，写入项目 pe_pos、pb_pos，范围 0–1；不改变名次与分位含义。",
            "thirty_seventy": "接口同时返回的 30%、70% 分位参考倍数。",
            "observations": "官方日度 trend_list 在 period=10 窗口内的记录数；上市不足十年者从可得日期起算。",
        },
        "coverage": {
            "instrument_count": len(result), "metric_count": len(result) * 2,
            "earliest_sample_start": starts[0], "latest_sample_start": starts[-1],
            "full_window_count": len(result) - len(short), "shorter_history": short,
        },
        "stocks": result,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(args.output, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"已写入 {args.output}：{len(result)} 家 × 2 项，原始响应缓存 {len(result) * 2} 份")
    print(f"样本起始日范围 {starts[0]} 至 {starts[-1]}；不足十年的公司 {len(short)} 家")


if __name__ == "__main__":
    main()
