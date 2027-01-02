#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""估值偏差归因.py — 11 家重点公司与全样本 45 家的估值偏差定量归因。

只读模型/数据与采集缓存，不改模型核心代码。运行：
    python 模型/研究/估值偏差归因.py
    python 模型/研究/估值偏差归因.py --no-json

输出：
    模型/研究/对照实验/资本成本参数.json      （研究用的 β/Ke/WACC/净现金桥，全 45 家）
    模型/研究/对照实验/估值偏差归因_结果.json （反推结果、横截面、修改项影响）

方法要点
- 用 run_cases 复算基准价并校验；用自建的 scenario_dcf 复算同一现金流，以便
  改变折现率/永续增长/显式增长/正常化利润率/现金转化率，并拆分终值现值。
- CAPM：rf=1.8%，ERP=6.0%，β_adj=0.67×β_raw+0.33；β 用 57 个收益月
  （2022-04..2026-12；月收盘含 2022-03），市场代理为 45 只等权月收益。
- 基准为模型/研究/对照实验/样本快照.json，独立于正式估值和评分。
- Ke=rf+β_adj×ERP；Kd=3.0%、税率 25%；WACC 用 2026-12-31 市值与 2026-09-30 有息债务。
- 超额现金 = max(0, 现金+交易性金融资产−4%×营业收入−有息债务)×归母比例。
- 反推均为“单一变量、其余保持模型中性假设”，不代表预测；用于识别市场定价中
  已隐含的折现率/增长/利润率/现金率。市价隐含终值占比 = 1−（显式期现值+其他资产）
  /市价，仅对模型假设下的剩余部分做会计拆分。
"""
from __future__ import annotations

import argparse
import calendar
import gzip
import json
import math
import statistics as st
import sys
from copy import deepcopy
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "模型" / "数据"
RESEARCH_DIR = ROOT / "模型" / "研究" / "对照实验"
SNAPSHOT_FILE = RESEARCH_DIR / "样本快照.json"
CACHE_DIR = ROOT / "采集" / "数据" / "采集缓存" / "finance" / "ths"
sys.path.insert(0, str(ROOT / "模型" / "代码"))

from shared.industry_valuation import run_cases  # noqa: E402
from shared.valuation_engines import nonoperating_per_share  # noqa: E402

EVAL_ASOF = "2026-12-31"
REPORT_ASOF = "2026-09-30"
RF = 0.018
ERP = 0.060
KD = 0.030
TAX = 0.25
BETA_WEIGHT = 0.67
BETA_INTERCEPT = 0.33
RESERVE_RATIO = 0.04
RATE_SPREAD = 0.015   # 三情景折现率 ±150bp
G_SPREAD = 0.010      # 三情景永续/显式增长 ±100bp
ADD_RATE = 0.0

FOCUS = [
    "002415.SZ", "000408.SZ", "600887.SH", "600660.SH", "000333.SZ",
    "601881.SH", "600066.SH", "600886.SH", "601088.SH", "600377.SH",
    "600236.SH",
]
FOCUS_NAMES = [
    "海康威视", "藏格矿业", "伊利股份", "福耀玻璃", "美的集团", "中国银河",
    "宇通客车", "国投电力", "中国神华", "宁沪高速", "桂冠电力",
]

IB_KEYS = (
    "THS_short_term_loans", "THS_year_non_current_debt", "THS_long_term_loan",
    "THS_bonds_payable", "THS_lease_debt",
)
CASH_KEYS = {
    "ocf": "THS_act_cash_flow_net",
    "capex": "THS_pay_fixed_assets_etc_cash",
    "dep": "THS_depreciation_etc",
    "amort": "THS_amortization_intangible_assets",
}


# --------------------------------------------------------------------------
# 基础工具
# --------------------------------------------------------------------------
def bounded(value, floor, ceiling):
    return max(floor, min(ceiling, value))


def load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _num(row, key):
    raw = row.get(key)
    if raw in (None, "", "--"):
        return 0.0
    try:
        return float(raw) / 1e8
    except (TypeError, ValueError):
        return 0.0


def _cache_rows(code, kind):
    path = CACHE_DIR / f"{code}-{kind}.json.gz"
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        rows = json.load(handle)
    return sorted(rows, key=lambda row: str(row.get("REPORT_DATE", "")))


def balance_sheet(code):
    """2026-09-30 资产负债表科目（亿元）。"""
    rows = [row for row in _cache_rows(code, "debt") if str(row.get("REPORT_DATE", "")) <= REPORT_ASOF]
    if not rows:
        raise ValueError(f"{code} 无 {REPORT_ASOF} 前债务缓存")
    row = rows[-1]
    cash = _num(row, "THS_cash")
    trading = _num(row, "THS_trade_financial_assets")
    debt = sum(_num(row, key) for key in IB_KEYS)
    parent_eq = _num(row, "THS_parent_holder_equity_total")
    total_eq = _num(row, "THS_holder_equity_total")
    minority = total_eq - parent_eq
    long_term_inv = _num(row, "THS_long_term_equity_investment")
    other_equity_inv = _num(row, "THS_other_equity_tools_investment")
    receivable = _num(row, "THS_dividends_receivable")
    construction = _num(row, "THS_construction_process_total")
    return {
        "report_date": str(row.get("REPORT_DATE", ""))[:10],
        "cash": cash,
        "trading_assets": trading,
        "short_term_loans": _num(row, "THS_short_term_loans"),
        "year_non_current_debt": _num(row, "THS_year_non_current_debt"),
        "long_term_loan": _num(row, "THS_long_term_loan"),
        "bonds_payable": _num(row, "THS_bonds_payable"),
        "lease_debt": _num(row, "THS_lease_debt"),
        "interest_bearing_debt": debt,
        "parent_equity": parent_eq,
        "total_equity": total_eq,
        "minority_signed": minority,
        "long_term_investment": long_term_inv,
        "other_equity_investment": other_equity_inv,
        "dividend_receivable": receivable,
        "construction_in_progress": construction,
    }


def annual_cash_rows(code, years=5):
    rows = [row for row in _cache_rows(code, "cash") if str(row.get("REPORT_DATE", "")).endswith("12-31")]
    rows = rows[-years:]
    out = []
    for row in rows:
        out.append({"year": str(row["REPORT_DATE"])[:4], **{key: _num(row, col) for key, col in CASH_KEYS.items()}})
    return out


def history_conversion(stock):
    """5 年累计 FCF / 5 年累计扣非，截断在 [0.6, 1.0]；样本不足 3 年返回 None。"""
    annual = stock.get("annual_finance") or []
    rows = [row for row in annual if row.get("fcf") is not None and row.get("adj") is not None]
    if len(rows) < 3:
        return None
    fcf = sum(row["fcf"] for row in rows)
    adj = sum(row["adj"] for row in rows)
    if adj <= 0:
        return None
    return bounded(fcf / adj, 0.6, 1.0), fcf / adj, len(rows)


def annual_median(stock, key):
    values = [row[key] for row in (stock.get("annual_finance") or []) if row.get(key) is not None]
    return st.median(values) if values else None


# --------------------------------------------------------------------------
# β 与资本成本
# --------------------------------------------------------------------------
def compute_betas(data):
    """与 shared/cost_of_capital.estimate_betas 完全同源：K线月收盘、57个收益月、等权市场。"""
    from shared.cost_of_capital import (
        DEFAULT_KLINE, estimate_betas, monthly_closes, monthly_returns,
        BETA_FLOOR, BETA_CAP,
    )
    stocks = data["stocks"]
    asof = data.get("asof") or EVAL_ASOF
    raw, observations, sector_median, overall, window, market = estimate_betas(stocks, DEFAULT_KLINE, asof)
    codes = [stock["code"] for stock in stocks]
    per_stock = {
        code: monthly_returns(monthly_closes(DEFAULT_KLINE / f"{code}.json.gz"), window)
        for code in codes
    }
    # 36 个月稳健性窗口（37 个月末 -> 36 个收益），市场仍为等权样本。
    short_months = window[-(36 + 1):]
    short_market = {}
    for month in short_months[1:]:
        vals = [per_stock[c][month] for c in codes if month in per_stock[c]]
        short_market[month] = sum(vals) / len(vals) if vals else None

    def calc(code, months, mkt):
        pairs = [(per_stock[code][m], mkt[m]) for m in months if m in per_stock[code] and mkt.get(m) is not None]
        if len(pairs) < 2:
            return None, None, 0
        xs = [p[0] for p in pairs]
        ys = [p[1] for p in pairs]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        var = sum((y - my) ** 2 for y in ys) / (len(ys) - 1)
        cov = sum((x - mx) * (y - my) for x, y in pairs) / (len(pairs) - 1)
        sxx = sum((x - mx) ** 2 for x in xs) / (len(xs) - 1)
        r = cov / var if var > 0 else None
        r2 = cov * cov / (var * sxx) if var > 0 and sxx > 0 else None
        return r, r2, len(pairs)

    full = {}
    for code in codes:
        if code in raw:
            raw_beta, source = raw[code], "company_regression"
        elif stocks[codes.index(code)]["sector"] in sector_median:
            raw_beta, source = sector_median[stocks[codes.index(code)]["sector"]], "sector_median"
        else:
            raw_beta, source = overall, "basket_median"
        adj = max(BETA_FLOOR, min(BETA_CAP, BETA_WEIGHT * raw_beta + BETA_INTERCEPT))
        r36, _, _ = calc(code, short_months[1:], short_market)
        _, r2, n_obs = calc(code, window[1:], market)
        full[code] = {
            "raw": raw_beta, "adj": adj,
            "adj_36m": None if r36 is None else max(BETA_FLOOR, min(BETA_CAP, BETA_WEIGHT * r36 + BETA_INTERCEPT)),
            "raw_36m": r36, "r2": r2, "r2_36m": None, "n_obs": n_obs or observations.get(code, 0),
            "source": source,
        }
    meta = {
        "window": f"{window[0]}..{window[-1]}",
        "n_months": len(window),
        "return_window": f"{window[1]}..{window[-1]}",
        "n_returns": len(market),
        "market_proxy": "45只样本等权月收益（简单收益）",
        "source": "采集/数据/采集缓存/kline 月收盘（与 shared/cost_of_capital.py 同源）",
        "shrinkage": "beta_adj = clip(0.67 * beta_raw + 0.33, 0.35, 1.80)（与 shared/cost_of_capital.py 一致）",
        "beta_36m_window": f"{short_months[1]}..{short_months[-1]}",
        "n_returns_36m": 36,
        "caveat": "样本为45只大盘股、市场代理为等权样本；部分公司R²低（宁沪、国泰海通等），β估计误差大；建议以β_adj为主并做±0.2敏感性。",
    }
    return full, meta


def classify_method(stock, data):
    forecast = stock.get("forecast_inputs") or {}
    if forecast.get("method"):
        return forecast["method"]
    if stock["sector"] == "高速公路":
        return "expressway"
    profile = data["industry_valuation"][stock["sector"]]
    if profile["family"] == "roy":
        return "roy"
    return f"generic_{profile['family']}"


def rate_basis(method):
    if method == "enterprise":
        return "wacc"
    if method == "expressway":
        return "wacc"
    if method in ("owner_cycle", "revenue", "cash_bridge", "generic_growth", "generic_cash", "generic_cycle", "roy"):
        return "ke"
    return "n/a"


def cost_of_capital(data, betas):
    """全样本资本成本与净现金桥（可由模型直接消费的结构）。"""
    stocks = data["stocks"]
    out = {}
    for stock in stocks:
        code = stock["code"]
        sector = stock["sector"]
        profile = data["industry_valuation"][sector]
        params = data["sectors"][sector]
        _, rlo, rhi, glo, ghi, *_ = params
        method = classify_method(stock, data)
        basis = rate_basis(method)
        if method == "roy" and sector == "保险":
            basis = "n/a_pev"
        if method == "sotp_core_investments":
            basis = "n/a_sotp"
        balance = balance_sheet(code)
        beta = betas[code]
        ke = RF + beta["adj"] * ERP
        market_cap = stock["price"] * stock["shares"]
        debt = balance["interest_bearing_debt"]
        wd = debt / (debt + market_cap) if debt + market_cap > 0 else 0.0
        wacc = ke * (1 - wd) + KD * (1 - TAX) * wd
        parent_share = stock.get("cash_parent_share")
        if parent_share is None:
            total = balance["total_equity"]
            parent_share = balance["parent_equity"] / total if total > 0 else 1.0
        reserve = RESERVE_RATIO * stock["rev"]
        excess_before_parent = max(0.0, balance["cash"] + balance["trading_assets"] - reserve - debt)
        excess_cash = excess_before_parent * parent_share
        net_cash = balance["cash"] + balance["trading_assets"] - debt
        if method in ("owner_cycle", "revenue", "generic_growth", "generic_cash", "generic_cycle"):
            treatment = "add_excess_cash"
            applicable = True
        elif method == "enterprise":
            treatment = "already_in_enterprise_bridge"
            applicable = False
        elif method == "cash_bridge":
            treatment = "already_in_nonoperating_bridge"
            applicable = False
        elif method in ("roy", "expressway"):
            treatment = "not_applicable_book_equity"
            applicable = False
        else:
            treatment = "not_applicable"
            applicable = False
        model_mid = (rlo + rhi) / 2
        if method == "expressway":
            model_rate_mid = 0.5 * model_mid + data["industry_valuation"][sector]["debt_weight"] * data["industry_valuation"][sector]["debt_cost"] * (1 - data["industry_valuation"][sector]["tax"])
            model_rate_band = [0.5 * rlo + 0.01125, 0.5 * rhi + 0.01125]
        else:
            model_rate_mid = model_mid
            model_rate_band = [rlo, rhi]
        if basis == "wacc":
            used_rate = wacc
        elif basis == "ke":
            used_rate = ke
        else:
            used_rate = None
        out[code] = {
            "code": code,
            "name": stock["name"],
            "sector": sector,
            "track": stock["track"],
            "method": method,
            "rate_basis": basis,
            "price": stock["price"],
            "shares": stock["shares"],
            "market_cap": market_cap,
            "beta_raw": beta["raw"],
            "beta_adj": beta["adj"],
            "beta_r2": beta["r2"],
            "beta_obs": beta["n_obs"],
            "beta_36m_raw": beta["raw_36m"],
            "beta_36m_adj": beta["adj_36m"],
            "rf": RF,
            "erp": ERP,
            "ke": ke,
            "kd_pretax": KD,
            "tax": TAX,
            "interest_bearing_debt": debt,
            "equity_weight": 1 - wd,
            "debt_weight": wd,
            "wacc": wacc,
            "discount_rate_used": used_rate,
            "model_rate_band": model_rate_band,
            "model_rate_mid": model_rate_mid,
            "rate_gap_bp": None if used_rate is None else (model_rate_mid - used_rate) * 10000,
            "cash": balance["cash"],
            "trading_assets": balance["trading_assets"],
            "operating_cash_reserve": reserve,
            "net_cash": net_cash,
            "excess_cash_before_parent": excess_before_parent,
            "parent_share": parent_share,
            "excess_cash": excess_cash,
            "excess_cash_per_share": excess_cash / stock["shares"],
            "cash_bridge_treatment": treatment,
            "excess_cash_applicable": applicable,
            "long_term_investment": balance["long_term_investment"],
            "other_equity_investment": balance["other_equity_investment"],
            "construction_in_progress": balance["construction_in_progress"],
            "report_date": balance["report_date"],
            "val_stress": stock.get("val_stress"),
            "val_central": stock.get("val_central"),
            "val_recovery": stock.get("val_recovery"),
            "central_gap": stock.get("central_gap"),
        }
    return out


# --------------------------------------------------------------------------
# 现金流复算（可按变量覆盖）
# --------------------------------------------------------------------------
def present_value(cash, rate, growth, months):
    if months <= 0:
        return 0.0
    years, tail = divmod(months, 12)
    ratio = (1 + growth) / (1 + rate)
    return cash * (sum(ratio ** year for year in range(1, years + 1))
                   + (tail / 12) * ratio ** (months / 12))


def associate_value(associate, position, rate=None):
    annual_profit = associate["production"][position] * associate["net_profit_per_ton"][position]
    annual_cash = annual_profit * associate["ownership"] * associate["payout"][position]
    rate = associate["discount_rate"][position] if rate is None else rate
    annuity = (1 - (1 + rate) ** -associate["years"]) / rate if rate > 0 else associate["years"]
    return annual_cash * annuity + associate["dividend_receivable"]


def _cash_add_for(stock, cost, add_cash):
    if not add_cash:
        return 0.0
    info = cost[stock["code"]]
    return info["excess_cash"] if info["excess_cash_applicable"] else 0.0


def scenario_dcf(stock, data, method, *, r, g, shock, growth_base, h_mult, adjustment,
                 anchor=None, normal=None, conversion=None, assoc_rate=None,
                 cash_add=0.0, start=None, position=1, sec_roe=None):
    """单情景股权价值（元/股）及现值拆分，复刻 valuation_engines/industry_valuation 口径。"""
    shares = stock["shares"]
    f = stock.get("forecast_inputs") or {}
    profile = data["industry_valuation"][stock["sector"]]
    if method in ("sotp_core_investments",) or (method == "roy" and stock["sector"] == "保险"):
        return None
    if method == "roy":
        book = stock["bps"]
        start0 = stock["val_start"]
        target = stock["val_normal"] if normal is None else normal
        if sec_roe is not None:
            target = sec_roe
        target = start0 if profile.get("zero_growth") else max(0.0, target + adjustment)
        payout = stock.get("payout_fy") if stock["sector"] == "银行" else stock.get("payout_proxy")
        retention = 0.0 if payout is None else max(0.0, min(1.0, 1 - payout))
        if g < 0 or r - g <= 0.01 + 1e-12:
            return None
        book_end = book
        explicit = 0.0
        for year in range(1, 6):
            roe = start0 + (target - start0) * year / 5
            explicit += (roe - r) * book_end / (1 + r) ** year
            book_end *= 1 + roe * retention
        terminal = (target - r) * book_end / (r - g) / (1 + r) ** 5
        total = book + explicit + terminal
        return {
            "value": max(0.0, total), "explicit_pv": explicit, "terminal_pv": terminal,
            "other_pv": book, "terminal_share_equity": terminal / total if terminal > 0 and total > 0 else 0.0,
            "terminal_share_flows": None, "target": target, "retention": retention,
            "book_end": book_end, "cash_add": 0.0, "equity_total": total * shares,
        }
    if method.startswith("generic_"):
        start0 = stock["val_start"] if start is None else start
        normal0 = stock["val_normal"] if normal is None else normal
        scenario_growth = growth_base * h_mult
        target = start0 if profile.get("zero_growth") else normal0 * (1 + adjustment) * (1 + scenario_growth) ** 5
        path = stock.get("cycle_progress")
        explicit = sum(
            (start0 + (target - start0) * (path[year - 1] if path and len(path) >= 5 else year / 5)) / (1 + r) ** year
            for year in range(1, 6)
        )
        terminal = target * (1 + g) / (r - g) / (1 + r) ** 5
        total = explicit + terminal
        value = max(0.0, total / shares + cash_add / shares)
        return {
            "value": value, "explicit_pv": explicit / shares, "terminal_pv": terminal / shares,
            "other_pv": cash_add / shares,
            "terminal_share_equity": terminal / (total + cash_add) if terminal > 0 and total + cash_add > 0 else 0.0,
            "terminal_share_flows": terminal / (explicit + terminal) if explicit + terminal > 0 else None,
            "target": target, "cash_add": cash_add, "equity_total": total + cash_add,
        }
    if method == "cash_bridge":
        start0 = f["begin"]
        end = (f["anchor"] if anchor is None else anchor) * (1 + shock)
        h = growth_base * h_mult
        horizon = 5
        target = f["revenue"] * end * (1 + h) ** horizon
        opening = f["revenue"] * start0
        flows = sum((opening + (target - opening) * t / horizon) / (1 + r) ** t for t in range(1, horizon + 1))
        terminal = target * (1 + g) / (r - g) / (1 + r) ** horizon
        nonop = nonoperating_per_share(stock) * shares
        equity = flows + terminal + nonop
        return {
            "value": max(0.0, equity / shares), "explicit_pv": flows / shares, "terminal_pv": terminal / shares,
            "other_pv": nonop / shares,
            "terminal_share_equity": terminal / equity if terminal > 0 and equity > 0 else 0.0,
            "terminal_share_flows": terminal / (flows + terminal) if flows + terminal > 0 else None,
            "cash_add": 0.0, "equity_total": equity,
        }
    if method in ("enterprise", "owner_cycle"):
        start0 = f["begin"]
        end = (f["anchor"] if anchor is None else anchor) * (1 + shock)
        h = growth_base * h_mult
        horizon = 3
        if method == "enterprise":
            tax, secondary = f["tax"], f["secondary"]
            def cash(t):
                weight = f["midcycle_path"][t - 1] if f.get("midcycle_path") else t / horizon
                margin = start0 + (end - start0) * weight
                return f["revenue"] * (1 + h) ** t * margin * (1 - tax) * (1 - max(0.0, h) / secondary)
            terminal_inv = (1 - tax) * (1 - g / secondary)
            terminal = f["revenue"] * (1 + h) ** horizon * (1 + g) * end * terminal_inv / (r - g) / (1 + r) ** horizon
            flows = sum(cash(t) / (1 + r) ** t for t in range(1, horizon + 1))
            bridge = f.get("bridge", 0.0)
            equity = flows + terminal - bridge
            other = -bridge
            if f.get("associate"):
                assoc = associate_value(f["associate"], position, rate=assoc_rate)
                equity += assoc
                other += assoc
            if f.get("investment_value") is not None:
                equity += f["investment_value"][position]
                other += f["investment_value"][position]
            terminal_share = terminal / (flows + terminal) if flows + terminal > 0 else None
            terminal_share_eq = terminal / equity if terminal > 0 and equity > 0 else 0.0
            return {
                "value": max(0.0, equity / shares), "explicit_pv": flows / shares,
                "terminal_pv": terminal / shares, "other_pv": other / shares,
                "terminal_share_equity": terminal_share_eq, "terminal_share_flows": terminal_share,
                "cash_add": 0.0, "equity_total": equity,
                "terminal_reinvestment": terminal_inv,
            }
        conv = profile["conversion"] if conversion is None else conversion
        def cash_oc(t):
            if f.get("direct_cash_path"):
                return f["revenue"] * (1 + h) ** t * (start0 + (end * conv - start0) * t / horizon)
            margin = start0 + (end - start0) * t / horizon
            return f["revenue"] * (1 + h) ** t * margin * conv
        terminal = f["revenue"] * (1 + h) ** horizon * (1 + g) * end * conv / (r - g) / (1 + r) ** horizon
        flows = sum(cash_oc(t) / (1 + r) ** t for t in range(1, horizon + 1))
        equity = flows + terminal + cash_add
        return {
            "value": max(0.0, equity / shares), "explicit_pv": flows / shares,
            "terminal_pv": terminal / shares, "other_pv": cash_add / shares,
            "terminal_share_equity": terminal / equity if terminal > 0 and equity > 0 else 0.0,
            "terminal_share_flows": terminal / (flows + terminal) if flows + terminal > 0 else None,
            "cash_add": cash_add, "equity_total": equity, "conversion": conv,
        }
    if method == "revenue":
        start0 = f["begin"]
        end = (f["anchor"] if anchor is None else anchor) * (1 + shock)
        extra = f.get("extra", 0.0)
        h = bounded((growth_base + extra) * h_mult, -0.035, 0.28)
        horizon = 8
        service = f.get("service_sales", 0.0)
        service_margin = f.get("service_margin", 0.0)
        equipment = f["revenue"] - service
        start_margin = (f["revenue"] * bounded(start0, -0.4, 0.4) - service * service_margin) / equipment
        end_margin = (f["revenue"] * end - service * service_margin * (1 + shock)) / equipment
        def cash(t):
            sales = equipment * (1 + h) ** min(t, 4) * (1 + (h + g) / 2) ** max(0, t - 4)
            margin = start_margin + (end_margin - start_margin) * t / horizon
            if not service:
                return sales * margin
            sh = f["service_growth"][position]
            service_sales = service * (1 + sh) ** min(t, 4) * (1 + (sh + g) / 2) ** max(0, t - 4)
            return sales * margin + service_sales * service_margin * (1 + shock * t / horizon)
        terminal = cash(horizon) * (1 + g) / (r - g) / (1 + r) ** horizon
        flows = sum(cash(t) / (1 + r) ** t for t in range(1, horizon + 1))
        equity = flows + terminal + cash_add
        return {
            "value": max(0.0, equity / shares), "explicit_pv": flows / shares,
            "terminal_pv": terminal / shares, "other_pv": cash_add / shares,
            "terminal_share_equity": terminal / equity if terminal > 0 and equity > 0 else 0.0,
            "terminal_share_flows": terminal / (flows + terminal) if flows + terminal > 0 else None,
            "cash_add": cash_add, "equity_total": equity,
        }
    if method == "expressway":
        inputs = profile["concessions"][stock["code"]]
        rows = inputs["roads"]
        costs = sum(row["cost"] for row in rows)
        revenue = sum(row["receipts"] for row in rows)
        start_date = date.fromisoformat(EVAL_ASOF)
        tax, debt = profile["tax"], profile["debt_weight"]
        equity = stock["eq"]
        explicit = 0.0
        for row in rows:
            share, sales, cost = row["share"], row["receipts"], row["cost"]
            if not row["end"]:
                continue
            end = date.fromisoformat(row["end"])
            if end <= start_date:
                continue
            book = inputs["book"] * sales / revenue
            amort = cost * inputs["amort"] / costs
            gross = sales * (1 + shock)
            cash = 2 * (gross - cost + amort - max(0.0, gross - cost) * tax - gross * profile["reserve"])
            months = 12 * (end.year - start_date.year) + end.month - start_date.month
            tail = (end.day / calendar.monthrange(end.year, end.month)[1]
                    - start_date.day / calendar.monthrange(start_date.year, start_date.month)[1])
            span = max(0.0, months + tail)
            full = int(span // 12) * 12
            pv = present_value(cash, r, g, full)
            pv += cash * ((span - full) / 12) * ((1 + g) / (1 + r)) ** (span / 12)
            equity += share * (pv - book)
            explicit += share * pv
        value = max(0.0, equity) / shares
        return {
            "value": value, "explicit_pv": explicit / shares, "terminal_pv": 0.0,
            "other_pv": (max(0.0, equity) - explicit) / shares,
            "terminal_share_equity": 0.0, "terminal_share_flows": 0.0,
            "cash_add": 0.0, "equity_total": max(0.0, equity),
        }
    raise ValueError(f"{stock['code']} 未支持的方法 {method}")


# --------------------------------------------------------------------------
# 情景生成
# --------------------------------------------------------------------------
def _scenario_params(stock, data, method, cost, mods=()):
    sector = stock["sector"]
    profile = data["industry_valuation"][sector]
    _, rlo, rhi, glo, ghi, *_ = data["sectors"][sector]
    mid, gmid = (rlo + rhi) / 2, (glo + ghi) / 2
    rate_applies = method not in ("sotp_core_investments",) and not (method == "roy" and sector == "保险")
    base_rate = [rhi, mid, rlo]
    base_g = [glo, gmid, ghi]
    if method == "expressway":
        base_rate = [0.5 * rhi + 0.01125, 0.5 * mid + 0.01125, 0.5 * rlo + 0.01125]
        base_g = list(profile["traffic_growth"])
    if "capm" in mods and rate_applies:
        b = cost[stock["code"]]
        if b["rate_basis"] == "wacc":
            center = b["wacc"]
        elif b["rate_basis"] == "ke":
            center = b["ke"]
        else:
            center = None
        if center is not None:
            base_rate = [center + RATE_SPREAD, center, center - RATE_SPREAD]
            base_g = [max(0.0, gmid - G_SPREAD), gmid, gmid + G_SPREAD]
            if method == "expressway":
                tg = profile["traffic_growth"]
                center = b["wacc"]
                base_rate = [center + RATE_SPREAD, center, center - RATE_SPREAD]
                base_g = [tg[1] - G_SPREAD, tg[1], tg[1] + G_SPREAD]
    return base_rate, base_g, mid, gmid, rate_applies


def evaluate(stock, data, cost, mods=()):
    """返回三情景（压力/中性/修复）价值与拆分；基准与 run_cases 一致。"""
    code = stock["code"]
    method = classify_method(stock, data)
    if method == "sotp_core_investments" or (method == "roy" and stock["sector"] == "保险"):
        stock2 = deepcopy(stock)
        cases = run_cases(stock2, data["industry_valuation"][stock["sector"]], data["sectors"][stock["sector"]], EVAL_ASOF)
        return {"cases": [max(0.0, value) if value is not None else None for value in cases],
                "details": [None, None, None], "method": method}
    profile = data["industry_valuation"][stock["sector"]]
    base_rate, base_g, mid, gmid, _ = _scenario_params(stock, data, method, cost, mods)
    cash_add = _cash_add_for(stock, cost, "cash" in mods)
    conversion = None
    normal = None
    start = None
    anchor = None
    sec_roe = None
    conv_info = None
    if "conv" in mods:
        conv_info = history_conversion(stock)
        if conv_info and method == "owner_cycle":
            conversion = conv_info[0]
        elif conv_info and method.startswith("generic_"):
            conversion = conv_info[0]
            profile2 = dict(profile)
            profile2["conversion"] = conv_info[0]
            start, normal = generic_inputs(stock, profile2)
    if "maint" in mods and method == "generic_cash" and stock["sector"] == "电力":
        conv = conversion if conversion is not None else profile["conversion"]
        normal = power_maintenance_normal(stock, conv)
    if "sec_roe" in mods and method == "roy" and stock["sector"] == "证券":
        sec_roe = securities_cycle_roe(stock)
    details = []
    for position in range(3):
        r, g = base_rate[position], base_g[position]
        shock = (-profile["down"], 0.0, profile["up"])[position]
        h_mult = (0.5, 1.0, 1.5)[position]
        assoc_rate = None
        if method == "enterprise" and (stock.get("forecast_inputs") or {}).get("associate"):
            if "capm" in mods:
                assoc_rate = cost[code]["ke"] + (RATE_SPREAD, 0.0, -RATE_SPREAD)[position]
            else:
                assoc_rate = None
        details.append(scenario_dcf(
            stock, data, method, r=r, g=g, shock=shock, growth_base=profile["growth"],
            h_mult=h_mult, adjustment=shock, anchor=anchor, normal=normal, conversion=conversion,
            assoc_rate=assoc_rate, cash_add=cash_add, start=start, position=position, sec_roe=sec_roe,
        ))
    cases = [None if item is None else item["value"] for item in details]
    return {"cases": cases, "details": details, "method": method}


def baseline_scenarios(stock, data):
    stock2 = deepcopy(stock)
    # model.json 快照构建时尚未启用 market_rates（CAPM 中心），故基准复算显式关闭。
    return run_cases(stock2, data["industry_valuation"][stock["sector"]], data["sectors"][stock["sector"]],
                     EVAL_ASOF, market_rates=False)


def central(stock, data, cost, *, rate=None, g=None, growth=None, normal=None, anchor=None,
            conversion=None, assoc_rate=None, cash_add=0.0, position=1, sec_roe=None, start=None):
    """中性情景（shock=0, adjustment=0, h_mult=1）；未给定变量取模型中性假设。"""
    code = stock["code"]
    method = classify_method(stock, data)
    if method == "sotp_core_investments" or (method == "roy" and stock["sector"] == "保险"):
        return None
    profile = data["industry_valuation"][stock["sector"]]
    _, rlo, rhi, glo, ghi, *_ = data["sectors"][stock["sector"]]
    mid, gmid = (rlo + rhi) / 2, (glo + ghi) / 2
    if method == "expressway":
        default_rate = 0.5 * mid + 0.01125
        default_g = profile["traffic_growth"][1]
    else:
        default_rate, default_g = mid, gmid
    rate = default_rate if rate is None else rate
    g = default_g if g is None else g
    growth = profile["growth"] if growth is None else growth
    if assoc_rate is None and method == "enterprise" and (stock.get("forecast_inputs") or {}).get("associate"):
        assoc_rate = (stock["forecast_inputs"]["associate"]["discount_rate"][1])
    return scenario_dcf(
        stock, data, method, r=rate, g=g, shock=0.0, growth_base=growth, h_mult=1.0,
        adjustment=0.0, anchor=anchor, normal=normal, conversion=conversion, assoc_rate=assoc_rate,
        cash_add=cash_add, start=start, position=position, sec_roe=sec_roe,
    )


def generic_inputs(stock, profile):
    """generic family 的 start/normal，复刻 shared/common.inputs_for 的非金融分支。"""
    family = profile["family"]
    earnings = stock["adj"]
    recent, midcycle = stock.get("adj3annual"), annual_median(stock, "adj")
    cash_midcycle = annual_median(stock, "fcf")
    fcf = stock.get("fcf")
    attribution = stock.get("cash_parent_share")
    if attribution is not None:
        if fcf is not None:
            fcf *= attribution
        if cash_midcycle is not None:
            cash_midcycle *= attribution
    conversion = profile["conversion"]
    if family == "cycle":
        anchor = 0.7 * (midcycle or 0) + 0.3 * (recent or 0) if (midcycle is not None or recent is not None) else None
        normal = anchor * conversion if anchor else None
        start = earnings * conversion if earnings is not None else None
        if start is not None and normal:
            start = bounded(start, -2 * normal, 1.5 * normal)
        return start, normal
    if family == "cash":
        normalized = None
        if earnings is not None or recent is not None:
            vals = [(earnings, 0.45), (recent, 0.55)]
            vals = [(v, w) for v, w in vals if v is not None]
            normalized = sum(v * w for v, w in vals) / sum(w for _, w in vals)
        parts = [(cash_midcycle, 0.7), (normalized * conversion if normalized is not None else None, 0.3)]
        parts = [(v, w) for v, w in parts if v is not None]
        normal = sum(v * w for v, w in parts) / sum(w for _, w in parts) if parts else None
        return fcf, normal
    current = earnings * conversion if earnings is not None else None
    reference = recent * conversion if recent is not None else None
    vals = [(current, 0.65), (reference, 0.35)]
    vals = [(v, w) for v, w in vals if v is not None]
    normal = sum(v * w for v, w in vals) / sum(w for _, w in vals) if vals else None
    start = current
    if current is not None and current > 0 and fcf is not None:
        start = 0.6 * current + 0.4 * max(-current, min(1.25 * current, fcf))
    if earnings is not None and midcycle is not None and midcycle > 0 and earnings < 0.7 * midcycle and normal is not None:
        normal = min(normal, 1.3 * current)
    return start, normal


def power_maintenance_normal(stock, conversion):
    """电力：5 年平均（OCF − min(平均capex, 平均折旧摊销)）替代 5 年 FCF 中位。"""
    rows = annual_cash_rows(stock["code"], 5)
    if len(rows) < 3:
        return None
    avg_ocf = sum(row["ocf"] for row in rows) / len(rows)
    avg_capex = sum(row["capex"] for row in rows) / len(rows)
    avg_da = sum(row["dep"] + row["amort"] for row in rows) / len(rows)
    cash_maint = avg_ocf - min(avg_capex, avg_da)
    parent = stock.get("cash_parent_share") or 1.0
    cash_maint *= parent
    recent = stock.get("adj3annual")
    normalized = 0.45 * stock["adj"] + 0.55 * recent if recent is not None else stock["adj"]
    return 0.7 * cash_maint + 0.3 * normalized * conversion


def securities_cycle_roe(stock):
    """证券：5 年算术平均 ROE 作为周期正常化（上限 9.5%）。"""
    rows = [row for row in (stock.get("annual_finance") or []) if row.get("roe") is not None]
    if not rows:
        return None
    return bounded(sum(row["roe"] for row in rows) / len(rows), 0.0, 0.095)


# --------------------------------------------------------------------------
# 反推求解
# --------------------------------------------------------------------------
def bisect(func, target, lo, hi, inc, tol=1e-6, max_iter=70):
    """func 返回 None 的端点跳过；优先使用已判定的单调方向。"""
    flo, fhi = func(lo), func(hi)
    if flo is None or fhi is None:
        # 向区间内部寻找可用端点
        for _ in range(60):
            if flo is None:
                lo = lo + (hi - lo) * 0.1
                flo = func(lo)
            if fhi is None:
                hi = hi - (hi - lo) * 0.1
                fhi = func(hi)
            if flo is not None and fhi is not None:
                break
        if flo is None or fhi is None:
            return None, "no_bracket"
    if inc:
        if flo > target:
            return lo, "below_range"
        if fhi < target:
            return hi, "above_range"
    else:
        if flo < target:
            return lo, "below_range"
        if fhi > target:
            return hi, "above_range"
    for _ in range(max_iter):
        mid = (lo + hi) / 2
        fmid = func(mid)
        if fmid is None:
            if inc:
                hi = mid
            else:
                lo = mid
            continue
        if abs(fmid - target) < max(1e-6, target * 1e-8):
            return mid, "ok"
        if (fmid < target) == inc:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2, "ok"


def _solve_increasing(func, target, lo, hi, tol=1e-6):
    return bisect(func, target, lo, hi, True, tol)


def _solve_decreasing(func, target, lo, hi, tol=1e-6):
    return bisect(func, target, lo, hi, False, tol)


def _fmt_solution(value, status):
    if status == "ok":
        return value
    if status == "above_range":
        return ">" + f"{value:.4f}"
    if status == "below_range":
        return "<" + f"{value:.4f}"
    return None


# --------------------------------------------------------------------------
# 单公司归因
# --------------------------------------------------------------------------
def analyze_stock(stock, data, cost, betas):
    code = stock["code"]
    method = classify_method(stock, data)
    profile = data["industry_valuation"][stock["sector"]]
    _, rlo, rhi, glo, ghi, *_ = data["sectors"][stock["sector"]]
    gmid = (glo + ghi) / 2
    mid = (rlo + rhi) / 2
    base = evaluate(stock, data, cost, mods=())
    if method == "expressway":
        base_g = profile["traffic_growth"][1]
        base_rate = 0.5 * mid + 0.01125
    else:
        base_g = gmid
        base_rate = mid
    info = cost[code]
    excess = info["excess_cash"] if info["excess_cash_applicable"] else 0.0

    result = {
        "code": code, "name": stock["name"], "sector": stock["sector"], "track": stock["track"],
        "method": method, "price": stock["price"],
        "val_stress": base["cases"][0], "val_central": base["cases"][1], "val_recovery": base["cases"][2],
        "central_gap": (base["cases"][1] / stock["price"] - 1) if base["cases"][1] else None,
        "model_start": stock.get("val_start"), "model_normal": stock.get("val_normal"),
        "model_rate_mid": base_rate, "model_rate_band": info["model_rate_band"],
        "model_g": base_g, "model_g_band": [glo, ghi] if method != "expressway" else profile["traffic_growth"],
        "model_growth": profile["growth"], "model_conversion": profile.get("conversion"),
        "model_secondary": (stock.get("forecast_inputs") or {}).get("secondary") if method == "enterprise" else None,
        "model_terminal_share": stock.get("terminal_share_equity_lo"),
        "model_terminal_share_flows": stock.get("terminal_share_lo"),
        "terminal_share_equity_custom": base["details"][1]["terminal_share_equity"] if base["details"][1] else None,
        "capm_rate": info["discount_rate_used"], "ke": info["ke"], "wacc": info["wacc"],
        "rate_gap_bp": info["rate_gap_bp"], "beta_adj": info["beta_adj"], "beta_raw": info["beta_raw"],
        "beta_r2": info["beta_r2"], "excess_cash": excess, "excess_cash_per_share": excess / stock["shares"] if stock["shares"] else None,
        "net_cash": info["net_cash"], "parent_share": info["parent_share"],
        "interest_bearing_debt": info["interest_bearing_debt"],
        "long_term_investment": info["long_term_investment"],
        "other_equity_investment": info["other_equity_investment"],
        "implied": {},
    }

    # 市价隐含终值占比（基准模型假设）
    det = base["details"][1]
    if det:
        if method == "expressway":
            # 高速：分母为全部有限期路段 PV；剩余为续期/爬坡/非路产/账面权益
            result["implied_terminal_share"] = 1 - det["explicit_pv"] / stock["price"]
        else:
            explicit_plus_other = det["explicit_pv"] + det["other_pv"]
            result["implied_terminal_share"] = 1 - explicit_plus_other / stock["price"]
        result["explicit_pv_per_share"] = det["explicit_pv"]
        result["terminal_pv_per_share"] = det["terminal_pv"]
        result["other_pv_per_share"] = det["other_pv"]
        result["equity_total"] = det["equity_total"]
        if method == "expressway":
            result["implied_terminal_share_note"] = "高速无终值；1−显式PV/市价=市场为续期/爬坡/其他资产支付的剩余比例"
        else:
            result["implied_terminal_share_note"] = "1−(显式期PV+非经营资产)/市价；负值表示显式期+其他资产已高于市价"
    else:
        result["implied_terminal_share"] = None
        result["implied_terminal_share_note"] = "P/EV 或 SOTP 方法，不适用 DCF 终值拆分"

    if method in ("sotp_core_investments",) or (method == "roy" and stock["sector"] == "保险"):
        result["implied"] = {"note": "P/EV 或 SOTP，不反推折现率/增长"}
        return result

    is_ri = method == "roy"
    is_expr = method == "expressway"
    # 1) 反推折现率：统一折现率（藏格同时作用于巨龙），其余中性假设不变
    g_for_r = base_g
    lo_r = max(0.0005, g_for_r + (0.0105 if is_ri else 0.0005))
    def f_r(rate):
        assoc = rate if method == "enterprise" and (stock.get("forecast_inputs") or {}).get("associate") else None
        d = central(stock, data, cost, rate=rate, assoc_rate=assoc)
        return None if d is None else d["value"]
    rate_val, rate_status = _solve_decreasing(f_r, stock["price"], lo_r, 0.40)
    result["implied"]["r"] = _fmt_solution(rate_val, rate_status)
    result["implied"]["r_status"] = rate_status
    if rate_val is not None:
        result["implied"]["r_premium_bp"] = (base_rate - rate_val) * 10000
    # 加回超额现金后的反推折现率（仅 FCFE 适用）
    if excess > 0:
        def f_rc(rate):
            return central(stock, data, cost, rate=rate, cash_add=excess)["value"]
        r_cash, status_c = _solve_decreasing(f_rc, stock["price"], lo_r, 0.40)
        result["implied"]["r_with_excess_cash"] = _fmt_solution(r_cash, status_c)

    # 2) 反推永续增长
    if is_expr:
        def f_g(g):
            d = central(stock, data, cost, g=g)
            return None if d is None else d["value"]
        g_lo, g_hi = -0.05, 0.05
    else:
        def f_g(g):
            d = central(stock, data, cost, g=g)
            return None if d is None else d["value"]
        g_lo = 0.0 if is_ri else -0.05
        g_hi = max(g_lo + 0.005, base_rate - 0.002)
        if is_ri:
            g_hi = max(0.005, base_rate - 0.011)
    flo, fhi = f_g(g_lo), f_g(g_hi)
    if flo is not None and fhi is not None:
        g_val, g_status = bisect(f_g, stock["price"], g_lo, g_hi, inc=flo <= fhi)
    else:
        g_val, g_status = _solve_decreasing(f_g, stock["price"], g_lo, g_hi)
    result["implied"]["g"] = _fmt_solution(g_val, g_status)
    result["implied"]["g_status"] = g_status

    # 3) 反推显式增长（RI/高速除外）
    if not is_ri and not is_expr:
        def f_h(value):
            d = central(stock, data, cost, growth=value)
            return None if d is None else d["value"]
        h_hi = 0.28 if method == "revenue" else 1.0
        h_val, h_status = _solve_increasing(f_h, stock["price"], -0.10, h_hi)
        result["implied"]["h"] = _fmt_solution(h_val, h_status)
        result["implied"]["h_status"] = h_status

    # 4) 反推正常化利润率/ROE/现金中枢
    if is_ri:
        def f_n(value):
            d = central(stock, data, cost, normal=value)
            return None if d is None else d["value"]
        n_val, n_status = _solve_increasing(f_n, stock["price"], 0.0, 1.0)
        result["implied"]["normal"] = _fmt_solution(n_val, n_status)
        result["implied"]["normal_label"] = "正常化ROE"
    elif is_expr:
        result["implied"]["normal"] = None
        result["implied"]["normal_label"] = "高速按路段，不反推单一利润率"
    else:
        def f_n(value):
            if method.startswith("generic_"):
                d = central(stock, data, cost, normal=value)
            else:
                d = central(stock, data, cost, anchor=value)
            return None if d is None else d["value"]
        if method.startswith("generic_"):
            lo_n, hi_n = 0.1, 5000.0
            label = "正常化现金中枢（亿元）"
        else:
            lo_n, hi_n = 0.001, 3.0
            label = "正常化EBIT率/净利率/现金率"
        n_val, n_status = _solve_increasing(f_n, stock["price"], lo_n, hi_n)
        result["implied"]["normal"] = _fmt_solution(n_val, n_status)
        result["implied"]["normal_label"] = label
        if n_val is not None and n_status == "ok":
            result["implied"]["normal_vs_model"] = n_val / stock["val_normal"] if stock.get("val_normal") else None

    # 5) 现金转化率 / 再投资率反推
    if method == "owner_cycle":
        f = stock["forecast_inputs"]
        def f_conv(value):
            d = central(stock, data, cost, conversion=value)
            return None if d is None else d["value"]
        c_val, c_status = _solve_increasing(f_conv, stock["price"], 0.01, 5.0)
        result["implied"]["conversion"] = _fmt_solution(c_val, c_status)
        result["implied"]["conversion_label"] = "owner_cycle 可分配率"
        if f.get("direct_cash_path"):
            result["implied"]["note"] = "direct_cash_path 起点固定，conversion 主要影响末期及终值"
    elif method == "enterprise" and (stock.get("forecast_inputs") or {}).get("secondary"):
        f = stock["forecast_inputs"]
        def f_sec(value):
            # 用临时副本改 secondary，避免改动原始数据
            stock2 = deepcopy(stock)
            stock2["forecast_inputs"]["secondary"] = value
            d = central(stock2, data, cost)
            return None if d is None else d["value"]
        s_val, s_status = _solve_increasing(f_sec, stock["price"], 0.05, 0.60)
        result["implied"]["secondary"] = _fmt_solution(s_val, s_status)
        result["implied"]["secondary_label"] = "企业价值法税后资本回报/再投资率（secondary）"

    # 6) 藏格：巨龙吨铜净利与折现率反推
    f = stock.get("forecast_inputs") or {}
    if method == "enterprise" and f.get("associate"):
        def f_ton(mult):
            stock2 = deepcopy(stock)
            stock2["forecast_inputs"]["associate"]["net_profit_per_ton"] = [v * mult for v in f["associate"]["net_profit_per_ton"]]
            d = central(stock2, data, cost)
            return None if d is None else d["value"]
        t_val, t_status = _solve_increasing(f_ton, stock["price"], 0.1, 10.0)
        result["implied"]["associate_profit_multiple"] = _fmt_solution(t_val, t_status)
        if t_val is not None:
            result["implied"]["associate_net_profit_per_ton"] = f["associate"]["net_profit_per_ton"][1] * t_val
        def f_ar(rate):
            d = central(stock, data, cost, assoc_rate=rate)
            return None if d is None else d["value"]
        a_val, a_status = _solve_decreasing(f_ar, stock["price"], 0.0005, 0.40)
        result["implied"]["associate_discount_rate"] = _fmt_solution(a_val, a_status)

    return result


def cross_section(data, cost, betas):
    rows = []
    for stock in data["stocks"]:
        row = analyze_stock(stock, data, cost, betas)
        info = cost[stock["code"]]
        row.update({
            "method": row["method"], "rate_basis": info["rate_basis"],
            "market_rate_gap_bp": info["rate_gap_bp"],
            "excess_cash_to_market_cap": info["excess_cash"] / info["market_cap"] if info["market_cap"] else None,
            "net_cash_to_market_cap": info["net_cash"] / info["market_cap"] if info["market_cap"] else None,
            "beta_adj": info["beta_adj"], "ke": info["ke"], "wacc": info["wacc"],
            "capex_to_ocf": None,
        })
        rows.append(row)
    return rows


# --------------------------------------------------------------------------
# 修改项影响
# --------------------------------------------------------------------------
MODS = [
    ("M1", "cash", "超额现金桥（FCFE 口径）"),
    ("M2", "capm", "CAPM/WACC 资本成本（Ke 或 WACC，三情景 ±150bp）"),
    ("M3", "conv", "现金转化率正常化（5年FCF/扣非，clip 0.6~1.0）"),
    ("M4", "maint", "电力维护性资本开支正常化（OCF−min(capex,D&A)）"),
    ("M5", "sec_roe", "证券正常化 ROE 采用 5 年算术平均（上限 9.5%）"),
]
ALL_MODS = tuple(key for _, key, _ in MODS)


def modification_table(data, cost):
    rows = {}
    for stock in data["stocks"]:
        code = stock["code"]
        base = evaluate(stock, data, cost, mods=())
        entry = {"name": stock["name"], "sector": stock["sector"], "method": classify_method(stock, data),
                 "price": stock["price"], "baseline": base["cases"]}
        for _, key, _ in MODS:
            res = evaluate(stock, data, cost, mods=(key,))
            entry[key] = res["cases"]
        cumulative = evaluate(stock, data, cost, mods=ALL_MODS)
        entry["cumulative"] = cumulative["cases"]
        rows[code] = entry
    return rows


# --------------------------------------------------------------------------
# 统计
# --------------------------------------------------------------------------
def spearman(xs, ys):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None and isinstance(x, (int, float)) and isinstance(y, (int, float))]
    if len(pairs) < 4:
        return None
    def ranks(values):
        order = sorted(range(len(values)), key=lambda i: values[i])
        out = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            avg = (i + j) / 2 + 1
            for k in range(i, j + 1):
                out[order[k]] = avg
            i = j + 1
        return out
    xs2 = [p[0] for p in pairs]
    ys2 = [p[1] for p in pairs]
    rx, ry = ranks(xs2), ranks(ys2)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else None


def sector_summary(rows, data, cost):
    groups = {}
    for row in rows:
        groups.setdefault(row["sector"], []).append(row)
    out = []
    for sector, members in sorted(groups.items()):
        model_rates = [m["model_rate_mid"] for m in members if m["model_rate_mid"] is not None]
        ke = [m["ke"] for m in members]
        waccs = [m["wacc"] for m in members]
        used = [m["capm_rate"] for m in members if m["capm_rate"] is not None]
        out.append({
            "sector": sector,
            "n": len(members),
            "gap_median": st.median([m["central_gap"] for m in members]),
            "gap_min": min(m["central_gap"] for m in members),
            "gap_max": max(m["central_gap"] for m in members),
            "beta_adj_median": st.median([m["beta_adj"] for m in members]),
            "ke_median": st.median(ke),
            "wacc_median": st.median(waccs),
            "model_rate_mid": st.median(model_rates) if model_rates else None,
            "capm_used_median": st.median(used) if used else None,
            "rate_gap_bp_median": st.median([m["rate_gap_bp"] for m in members]) if any(m["rate_gap_bp"] is not None for m in members) else None,
            "terminal_share_median": st.median([m["model_terminal_share"] for m in members if m["model_terminal_share"] is not None]) if any(m["model_terminal_share"] is not None for m in members) else None,
            "excess_cash_to_mcap_median": st.median([m["excess_cash_to_market_cap"] for m in members if m["excess_cash_to_market_cap"] is not None]) if any(m["excess_cash_to_market_cap"] is not None for m in members) else None,
        })
    return out


# --------------------------------------------------------------------------
# 输出
# --------------------------------------------------------------------------
def build_capital_params(data, cost, betas, beta_meta):
    return {
        "schema": "valuation.capital_cost.v1",
        "asof": EVAL_ASOF,
        "report_period": REPORT_ASOF,
        "currency": "CNY",
        "units": {
            "price": "元/股", "shares": "亿股", "market_cap": "亿元",
            "debt": "亿元", "cash": "亿元", "excess_cash": "亿元",
            "rates": "小数（0.08=8%）", "beta": "倍",
        },
        "formulas": {
            "beta_adj": "0.67*beta_raw+0.33",
            "ke": "rf+beta_adj*erp",
            "wacc": "ke*E/(D+E)+kd_pretax*(1-tax)*D/(D+E)",
            "excess_cash": "max(0,cash+trading_assets-0.04*revenue-interest_bearing_debt)*parent_share",
            "rate_basis": {
                "enterprise": "wacc（FCFF 企业价值法）",
                "expressway": "wacc（FCFE 按实际资本结构折算的加权平均）",
                "owner_cycle/revenue/generic_*/roy/cash_bridge": "ke（股权现金流/剩余收益）",
                "insurance": "不适用（P/EV 主估值，Ke 仅参考）",
                "sotp_core_investments": "不适用（分部估值）",
            },
        },
        "parameters": {
            "rf": RF, "erp": ERP, "kd_pretax": KD, "tax": TAX,
            "beta_weight": BETA_WEIGHT, "beta_intercept": BETA_INTERCEPT,
            "operating_cash_reserve_ratio": RESERVE_RATIO,
            "debt_asof": REPORT_ASOF, "market_cap_asof": EVAL_ASOF,
        },
        "beta_meta": beta_meta,
        "stocks": {code: cost[code] for code in cost},
        "source": "模型/研究/对照实验/样本快照.json + 采集/数据/采集缓存/finance/ths/*-debt.json.gz",
        "warning": "β 由样本等权收益估计，部分公司 R² 低；直接用于全行业估值前建议按报告第 6 节做收缩/行业稳健性检验。",
    }


def print_table(headers, rows):
    widths = [len(str(h)) for h in headers]
    for row in rows:
        for i, value in enumerate(row):
            widths[i] = max(widths[i], len(str(value)))
    line = "  ".join(str(h).ljust(widths[i]) for i, h in enumerate(headers))
    print(line)
    print("  ".join("-" * widths[i] for i in range(len(headers))))
    for row in rows:
        print("  ".join(str(value).ljust(widths[i]) for i, value in enumerate(row)))


def fmt_pct(value, digits=1):
    if value is None:
        return "-"
    if isinstance(value, str):
        return value
    return f"{value * 100:.{digits}f}%"


def fmt_num(value, digits=2):
    if value is None:
        return "-"
    if isinstance(value, str):
        return value
    return f"{value:.{digits}f}"


def main():
    parser = argparse.ArgumentParser(description="估值偏差定量归因")
    parser.add_argument("--no-json", action="store_true", help="不写出 JSON")
    args = parser.parse_args()
    data = load_json(SNAPSHOT_FILE)
    betas, beta_meta = compute_betas(data)
    cost = cost_of_capital(data, betas)
    print(f"基线 {SNAPSHOT_FILE.name}：样本 {len(data['stocks'])} 家；β收益窗口 {beta_meta['return_window']}（{beta_meta['n_returns']}个月收益）；rf={RF:.1%} ERP={ERP:.1%} Kd={KD:.1%} tax={TAX:.0%}")
    print(f"β调整：{beta_meta['shrinkage']}；市场代理：{beta_meta['market_proxy']}")

    # 基准校验
    max_diff = 0.0
    check_rows = []
    for stock in data["stocks"]:
        base = evaluate(stock, data, cost, mods=())
        stored = [stock.get("val_stress"), stock.get("val_central"), stock.get("val_recovery")]
        diffs = [abs((base["cases"][i] or 0) - (stored[i] or 0)) for i in range(3)]
        max_diff = max(max_diff, max(diffs))
        check_rows.append((stock["code"], stock["name"], max(diffs)))
    print(f"\n[1] 自建引擎 vs 固定样本三情景最大绝对误差：{max_diff:.8f} 元/股")
    if max_diff > 1e-4:
        bad = [row for row in check_rows if row[2] > 1e-4]
        print("  不一致公司：", bad[:10])

    rows = cross_section(data, cost, betas)
    by_code = {row["code"]: row for row in rows}
    mods = modification_table(data, cost)
    sectors = sector_summary(rows, data, cost)

    # 相关性（全部45家，数值型字段；越界/缺失剔除）
    def corr(key):
        return spearman([r.get(key) for r in rows], [r.get("central_gap") for r in rows])
    correlations = {
        "rate_gap_bp_vs_gap": corr("rate_gap_bp"),
        "beta_adj_vs_gap": corr("beta_adj"),
        "terminal_share_vs_gap": corr("model_terminal_share"),
        "excess_cash_to_mcap_vs_gap": corr("excess_cash_to_market_cap"),
        "net_cash_to_mcap_vs_gap": corr("net_cash_to_market_cap"),
        "implied_r_premium_bp_vs_gap": spearman(
            [r["implied"].get("r_premium_bp") for r in rows], [r.get("central_gap") for r in rows]),
        "implied_terminal_share_vs_gap": corr("implied_terminal_share"),
    }

    # 控制台：11 家总表
    print("\n[2] 11 家重点公司：模型 vs 市价反推")
    focus_codes = [code for code in FOCUS]
    table = []
    for code in focus_codes:
        row = by_code[code]
        imp = row["implied"]
        table.append([
            row["name"], fmt_num(row["price"]), fmt_num(row["val_central"]), fmt_pct(row["central_gap"]),
            fmt_pct(row["model_rate_mid"]), fmt_pct(row["capm_rate"]), fmt_pct(imp.get("r")),
            fmt_pct(imp.get("g")), fmt_pct(imp.get("h")),
            fmt_num(imp.get("normal"), 2) if row["method"].startswith("generic_") else fmt_pct(imp.get("normal"), 1),
            fmt_pct(row["model_terminal_share"]), fmt_pct(row["implied_terminal_share"]),
            fmt_num(row["excess_cash_per_share"], 2),
        ])
    print_table(
        ["公司", "市价", "中性", "gap", "模型r", "CAPM", "反推r", "反推g", "反推h", "反推正常化", "模型终值占比", "隐含终值占比", "超额现金/股"],
        table,
    )

    print("\n[3] 11 家修改项影响（中性价，元/股；括号为相对基准变化）")
    mod_table = []
    for code in focus_codes:
        item = mods[code]
        base = item["baseline"][1]
        cells = [item["name"], fmt_num(base)]
        for _, key, _ in MODS:
            v = item[key][1]
            cells.append(f"{fmt_num(v)}({(v/base-1)*100:+.0f}%)" if base and v else "-")
        v = item["cumulative"][1]
        cells.append(f"{fmt_num(v)}({(v/base-1)*100:+.0f}%)" if base and v else "-")
        mod_table.append(cells)
    print_table(["公司", "基准"] + [f"{m[0]}" for m in MODS] + ["统一组合"], mod_table)

    print("\n[4] 行业横截面（CAPM/WACC 对照；r 为模型中性有效折现率）")
    sector_table = []
    for item in sectors:
        sector_table.append([
            item["sector"], item["n"], fmt_pct(item["gap_median"]), fmt_num(item["beta_adj_median"], 2),
            fmt_pct(item["ke_median"]), fmt_pct(item["wacc_median"]),
            fmt_pct(item["model_rate_mid"]), fmt_pct(item["capm_used_median"]),
            fmt_num(item["rate_gap_bp_median"], 0), fmt_pct(item["terminal_share_median"]),
        ])
    print_table(["行业", "N", "gap中位", "β_adj", "Ke中位", "WACC中位", "模型r", "CAPM用率", "模型−CAPM bp", "终值占比"], sector_table)

    print("\n[5] 相关性（Spearman，全45家；仅作描述，不作因果）")
    for key, value in correlations.items():
        print(f"  {key}: {fmt_num(value, 3)}")

    print("\n[6] 全样本 gap 分布")
    gaps = sorted([r["central_gap"] for r in rows])
    print(f"  最低 {gaps[0]:.1%} / 25分位 {gaps[len(gaps)//4]:.1%} / 中位 {st.median(gaps):.1%} / 75分位 {gaps[3*len(gaps)//4]:.1%} / 最高 {gaps[-1]:.1%}")
    for threshold in (-0.40, -0.30, -0.20, 0.0):
        count = sum(1 for g in gaps if g < threshold)
        print(f"  gap < {threshold:.0%}: {count} 家")

    result = {
        "meta": {
            "asof": EVAL_ASOF, "report_period": REPORT_ASOF,
            "engine_validation_max_abs_diff": max_diff,
            "rf": RF, "erp": ERP, "kd_pretax": KD, "tax": TAX,
            "beta": beta_meta,
            "scenario": "三情景：压力 r+150bp/g−100bp/冲击−down；中性 r/g/0；修复 r−150bp/g+100bp/冲击+up。修改项 M2 使用 CAPM 中心值重设 r 带。",
            "reverse_note": "反推均为单一变量、其余保持模型中性假设；终值占比为市价对‘显式期+其他资产’后的剩余比例。",
        },
        "capital_cost": cost,
        "focus": [by_code[code] for code in focus_codes],
        "cross_section": rows,
        "sector_summary": sectors,
        "modification_impacts": mods,
        "correlations": correlations,
    }

    if not args.no_json:
        capital = build_capital_params(data, cost, betas, beta_meta)
        with open(RESEARCH_DIR / "资本成本参数.json", "w", encoding="utf-8") as handle:
            json.dump(capital, handle, ensure_ascii=False, indent=1)
        with open(RESEARCH_DIR / "估值偏差归因_结果.json", "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=1)
        print(f"\n已写出：{RESEARCH_DIR / '资本成本参数.json'}")
        print(f"已写出：{RESEARCH_DIR / '估值偏差归因_结果.json'}")
    return result


if __name__ == "__main__":
    main()
