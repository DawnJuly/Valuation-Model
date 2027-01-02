"""仅保险 NBV 分层进入主估值，反向 DCF、银行 DDM 与分红对照只用于诊断。"""

import json
import math
from pathlib import Path
from statistics import quantiles

from controls import finite

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / "数据"
INSURANCE_FILE = DATA / "保险NBV分层.json"
BANK_FILE = DATA / "银行DDM输入与分红口径.json"
CACHE = DATA.parents[1] / "采集/数据/采集缓存/finance/ths"
DDM_CENTRAL = {"rate": 0.105, "roe_adj": 0.0}
DDM_STRESS = {"rate": 0.125, "g": 0.015, "roe_adj": -0.01}
DDM_RECOVERY = {"rate": 0.085, "g": 0.035, "roe_adj": 0.003}


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).exists() else {}


def load_inputs():
    """Load point-in-time inputs compiled from interim and annual reports."""
    return {"insurance": _read(INSURANCE_FILE), "banks": _read(BANK_FILE)}


def attach_inputs(data, inputs=None):
    """Attach explicit model inputs before valuation; no YAML or implicit flag changes ROE regimes."""
    inputs = inputs or load_inputs()
    layers = {c["code"]: c for c in inputs["insurance"].get("companies", [])}
    for s in data["stocks"]:
        code = s["code"]
        if s["sector"] == "保险" and code in layers and layers[code].get("ev_date")==s.get("ev_period") and s.get("ev_amount") and s.get("ev_per_share"):
            s["nbv_layer"] = dict(layers[code], ev_per_share=s["ev_per_share"], ev_amount=s["ev_amount"])
        else:
            s.pop("nbv_layer", None)
        s.pop("payout_fy2025", None)
        if s["sector"] == "银行":
            s["payout_fy"] = s.get("annual_payout")


MIN_TERMINAL_SPREAD = 0.02


def dcf_detail(revenue, shares, start, end, h, r, g):
    """Eight-year revenue x linear FCF-margin model; yi for flows, yuan/share for value.

    The perpetual growth is capped at ``r - 2%`` exactly as in the main revenue
    engine so the reverse diagnosis reconciles with the published valuation.
    """
    if (not all(map(finite, (revenue, shares, start, end, h, r, g)))
            or not (shares > 0 and r > g > -1 and h > -1)):
        raise ValueError("DCF requires finite inputs, positive shares, h > -1 and r > g > -1")
    g = min(g, r - MIN_TERMINAL_SPREAD)
    flows, pv = [], 0.0
    for t in range(1, 9):
        sales = revenue * (1 + h) ** min(t, 4) * (1 + (h + g) / 2) ** max(0, t - 4)
        margin = start + (end - start) * t / 8
        cash = sales * margin
        discount = 1 / (1 + r) ** t
        pv += cash * discount
        flows.append({"t": t, "sales": sales, "margin": margin, "cash": cash, "pv": cash * discount})
    terminal = flows[-1]["cash"] * (1 + g) / (r - g) / (1 + r) ** 8
    if not all(map(math.isfinite, (pv, terminal, pv+terminal, (pv+terminal)/shares))):
        raise ValueError("DCF 现金流或折现值越界")
    total = max(0.0, pv + terminal)
    return {"value": total / shares, "pv_explicit": pv, "pv_terminal": terminal, "value_yi": total,
            "terminal_share": terminal / (pv + terminal) if pv + terminal > 0 else None, "flows": flows}


def _bisect(fn, lo, hi, target, iterations=100):
    """连续单变量函数的保号二分。残差按目标量级复核，避免跨越断点误报解。"""
    if not all(map(finite, (lo, hi, target))) or lo > hi:
        raise ValueError("invalid bounds or target")

    def residual(x):
        value = fn(x)
        if not finite(value) or not math.isfinite(value-target):
            raise ValueError("non-finite residual")
        return value-target

    flo, fhi = residual(lo), residual(hi)
    if flo == 0:
        return lo
    if fhi == 0:
        return hi
    if (flo > 0) == (fhi > 0):
        raise ValueError("root is not bracketed")
    for _ in range(iterations):
        mid = (lo + hi) / 2
        if mid == lo or mid == hi:
            break
        fmid = residual(mid)
        if fmid == 0 or (flo > 0) != (fmid > 0):
            hi = mid
        else:
            lo, flo = mid, fmid
    root = (lo + hi) / 2
    if abs(residual(root)) > max(1e-9*abs(target), 8*math.ulp(target)):
        raise ValueError("root residual exceeds tolerance")
    return root


def reverse_dcf(stock, profile, parameters, histmax):
    """Solve required single-lever values strictly inside this stock's existing revenue DCF."""
    f = stock["forecast_inputs"]
    from cost_of_capital import scenario_parameters
    parameters = scenario_parameters(stock, parameters)
    rev, shares, price = float(f["revenue"]), float(stock["shares"]), float(stock["price"])
    start, anchor, extra = float(f["begin"]), float(f["anchor"]), float(f["extra"])
    rlo, rhi, glo, ghi = map(float, parameters[1:5])
    r0, g0 = (rhi + rlo) / 2, (glo + ghi) / 2
    growth, up = float(profile["growth"]), float(profile["up"])
    h0 = growth + extra
    down = float(profile["down"])
    excess = (float(stock.get("excess_cash_ps") or 0.0)
              + float(stock.get("post_period_capital_ps") or 0.0))
    def revenue_value(s=start, e=anchor, h=h0, r=r0, g=g0):
        return dcf_detail(rev, shares, s, e, h, r, g)["value"] + excess
    base = revenue_value()
    stress = revenue_value(e=anchor * (1 - down), h=h0 * .5, r=rhi, g=glo)
    recovery = revenue_value(e=anchor * (1 + up), h=h0 * 1.5, r=rlo, g=ghi)
    def v(start=start, end=anchor, h=h0, r=r0, g=g0):
        return revenue_value(start, end, h, r, g)
    if base <= excess or price <= excess:
        raise ValueError('经营价值或扣除单列现金后的市价非正')
    k = (price - excess) / (base - excess)
    delta = _bisect(lambda x: v(start=start + x, end=anchor + x), -0.5, 1.0, price)
    start_root = _bisect(lambda x: v(start=x), -0.4, 10.0, price)
    end_root = _bisect(lambda x: v(end=x), 0.0, 2.0, price)
    h_root = _bisect(lambda x: v(h=x), -0.3, 0.28, price)
    g_root = _bisect(lambda x: v(g=x), -0.5, r0 - MIN_TERMINAL_SPREAD, price)
    r_root = _bisect(lambda x: v(r=x), g0 + MIN_TERMINAL_SPREAD, 0.5, price)
    rlo_hist = v(r=rlo, end=histmax)
    central_hist = v(end=histmax)
    return {
        "price": price, "shares": shares, "stress": stress, "central": base, "recovery": recovery,
        "gap_per_share": price - base, "gap_market_value": (price - base) * shares,
        "price_to_central": price / base, "price_to_recovery": price / recovery,
        "inputs": {"revenue": rev, "start": start, "anchor": anchor, "h": h0, "r": r0, "g": g0,
                   "extra": extra, "growth": growth, "up": up, "down": down, "rlo": rlo, "rhi": rhi, "glo": glo, "ghi": ghi,
                   "histmax_attributable_proxy": histmax},
        "margin_scale_both": {"required_k": k, "required_start": start * k, "required_end": anchor * k,
                              "above_histmax": anchor * k > histmax},
        "margin_add_both": {"shift": delta, "required_start": start + delta, "required_end": anchor + delta,
                            "above_histmax": anchor + delta > histmax},
        "start_only": {"required": start_root, "value_at_cap": v(start=0.4), "cap": 0.4},
        "end_only": {"required": end_root, "terminal_share": dcf_detail(rev, shares, start, end_root, h0, r0, g0)["terminal_share"],
                     "above_histmax": end_root > histmax},
        "h_only": {"required": h_root, "extra_required": h_root - growth, "extra_allowed_upper": 0.07},
        "g_only": {"required": g_root, "model_ghi": ghi},
        "r_only": {"required": r_root, "required_drop_bp": (r0 - r_root) * 10000, "model_rlo": rlo,
                   "terminal_share": dcf_detail(rev, shares, start, anchor, h0, r_root, g0)["terminal_share"],
                   "r_minus_g": r_root - g0},
        "history_max": histmax, "history_max_year": None,
        "value_rlo_with_history_max_margin": rlo_hist, "value_central_with_history_max_margin": central_hist,
        "requires_above_history_margin": end_root > histmax,
        "requires_beyond_recovery_margin": end_root > anchor * (1 + up),
        "history_margin_reaches_price_at_rlo": rlo_hist >= price,
    }


def _ddm(stock, rate, roe_adj, payout, fade_years=10):
    """Clean-surplus DDM with a finite ROE fade, matching the primary RI path.

    The first five years move ROE linearly from the current level to the
    normalized level; the next ``fade_years`` move it linearly to the cost of
    equity.  After the fade, residual income is zero and the terminal value is
    book value.  Parameters outside the domain make only that scenario
    unavailable.  ``g`` is deliberately absent: a perpetual excess-ROE growth
    rate is the assumption this fade replaces.
    """
    if not all(map(finite, (rate, roe_adj, payout, stock.get("val_normal"),
                            stock.get("roe"), stock.get("bps")))):
        return None
    r = rate
    term_roe = stock["val_normal"] + roe_adj
    if not (stock["bps"] > 0 and r > 0 and abs(stock["roe"]) < 1
            and abs(term_roe) < 2 and fade_years >= 0 and 0 < payout < 1):
        return None
    book, pv, flows = float(stock["bps"]), 0.0, []

    def add_year(t, roe):
        nonlocal book, pv
        eps = book * roe
        dividend = eps * payout
        pv += dividend / (1 + r) ** t
        book += eps - dividend
        flows.append({"t": t, "roe": roe, "payout": payout, "eps": eps, "dividend": dividend})

    for t in range(1, 6):
        add_year(t, stock["roe"] + (term_roe - stock["roe"]) * t / 5)
    for step in range(1, fade_years + 1):
        add_year(5 + step, term_roe + (r - term_roe) * step / fade_years)
    horizon = 5 + fade_years
    terminal = book
    terminal_pv = terminal / (1 + r) ** horizon
    value = pv + terminal_pv
    if not all(map(finite, (pv, terminal, value))) or value <= 0:
        return None
    return {"value": value, "pv_explicit": pv, "pv_terminal": terminal_pv,
            "terminal_value": terminal, "terminal_share": terminal_pv / value, "flows": flows}


def bank_ddm(stock, evidence=None):
    """Clean-surplus DDM using annual cash DPS / same-year parent earnings for payout.

    The discount rate reuses the stock's CAPM cost of equity and the same
    +-150bp / +-100bp scenario geometry as the primary residual-income model,
    and the same five-year convergence plus ten-year ROE fade, so the two
    valuations are directly comparable and their terminal assumptions agree.
    """
    for key in ("payout_fy", "price", "annual_parent", "shares", "bps"):
        if not finite(stock.get(key)) or stock[key] <= 0:
            raise ValueError(f"{key} 缺失或无效")
    p0, price = stock["payout_fy"], stock["price"]
    equity_cost = (stock.get("cost_of_capital") or {}).get("cost_of_equity")
    if not finite(equity_cost):
        equity_cost = DDM_CENTRAL["rate"]
    def scenario(rate, roe_adj):
        return {"rate": rate, "roe_adj": roe_adj}

    configs = {
        "central": scenario(equity_cost, 0.0),
        "stress": scenario(equity_cost + 0.015, -0.01),
        "recovery": scenario(equity_cost - 0.015, 0.003),
    }

    def value(**changes):
        result = _ddm(stock, **{**configs["central"], "payout": p0, **changes})
        return result["value"] if result is not None else None

    central = value()
    if central is None:
        raise ValueError("中性情景不满足 ROE、派息率或折现率约束")
    low, high = value(**configs["stress"]), value(**configs["recovery"])
    zone = "区间不可用"
    if low is not None and high is not None and low <= central <= high:
        zone = "低于压力值" if price < low else "高于修复值" if price > high else "区间内"

    def price_at(rate):
        result = value(rate=rate)
        if result is None:
            raise ValueError("折现率试算无解")
        return result

    try:
        implied = _bisect(price_at, 0.06, 0.30, price)
    except (ValueError, ArithmeticError):
        implied = None
    ri_final = stock.get("val_central_final")
    if not finite(ri_final):
        ri_final = None
    gap_pct = (central / ri_final - 1) * 100 if ri_final and ri_final > 0 else None
    sensitivity = {
        "r9_5": value(rate=.095), "r11_5": value(rate=.115),
        "fade_5": value(fade_years=5), "fade_15": value(fade_years=15),
        "roe_minus_1pp": value(roe_adj=-.01), "roe_plus_1pp": value(roe_adj=.01),
        "payout_plus_5pp": value(payout=p0+.05), "payout_minus_5pp": value(payout=p0-.05),
    }
    return {"code": stock["code"], "name": stock["name"], "price": price, "bps": stock["bps"],
            "roe_ttm": stock["roe"], "roe_normal": stock["val_normal"], "payout_fy": p0, "year": stock.get("dividend_fiscal_year"),
            "dps_fy": stock.get("dps"),
            "ddm_low": low, "ddm_central": central, "ddm_high": high,
            "ddm_implied_coe": implied, "ddm_upside_pct": (central / price - 1) * 100,
            "current_pb": price / stock["bps"], "ddm_implied_pb": central / stock["bps"],
            "ri_primary": ri_final, "ddm_vs_ri_pct": gap_pct, "ri_central_fy25payout": ri_final,
            "price_zone": zone, "consistent_with_ri": gap_pct is not None and abs(gap_pct) <= 10,
            "sensitivity": sensitivity}


def ddm_summary(row):
    """个股说明和汇总共享同一套空值展示，保留仍可用的情景。"""
    prices = "／".join("—" if row[key] is None else f"{row[key]:.2f}"
                      for key in ("ddm_low", "ddm_central", "ddm_high"))
    rate, gap = row["ddm_implied_coe"], row["ddm_vs_ri_pct"]
    implied = "6%至30%内无可用解" if rate is None else f"{rate:.2%}"
    comparison = "不可比" if gap is None else f"{gap:+.2f}%"
    missing = sum(v is None for v in row["sensitivity"].values())
    note = f"，{missing} 项敏感性越界留空" if missing else ""
    return f"{prices}元（隐含要求回报{implied}，较RI中性{comparison}{note}）"


def insurance_rows(data, evidence):
    """Report the layered P/EV for groups with consolidated EV."""
    by_code = {s["code"]: s for s in data["stocks"]}
    rows = []
    for c in evidence["companies"]:
        s = by_code.get(c["code"], {})
        if s.get("publication_hold"):
            continue
        row = {k: c.get(k) for k in ("code", "name", "short", "report_period", "report_scope", "nbv_yi", "prior_nbv_yi",
               "nbv_yoy_pct", "nbv_yoy_basis", "fyp_yi", "fyp_label", "nbvm_pct", "nbvm_prior_pct", "nbv_change_pp", "nbvm_change_pp",
               "nbvm_basis", "nbvm_disclosed", "nbvm_confidence", "confidence", "evidence_notes", "source_ids", "q3_source_ids",
               "growth_tier", "growth_score", "margin_tier", "margin_score", "score", "tier", "target_pev_low", "target_pev_mid",
               "target_pev_high", "quality_adj", "ev_per_share", "ev_date", "ev_scope_kind", "valuation_eligible_for_group_target",
               "memo_human_life_ev_per_share", "memo_human_life_target_price_low", "memo_human_life_target_price_mid", "memo_human_life_target_price_high")}
        eligible = bool(s and c.get("valuation_eligible_for_group_target") and c.get("ev_date")==s.get("ev_period") and s.get("ev_per_share"))
        row["eligible_for_group_target"] = eligible
        row["price"] = s.get("price")
        if eligible:
            evps = s["ev_per_share"]
            row.update(model_ev_per_share=evps, current_pev=s["price"] / evps, target_low=evps * c["target_pev_low"],
                       target_mid=evps * c["target_pev_mid"], target_high=evps * c["target_pev_high"],
                       val_stress=s.get("val_stress"), val_central=s.get("val_central_final"), val_recovery=s.get("val_recovery"))
        else:
            row.update(model_ev_per_share=None, current_pev=None, target_low=None, target_mid=None, target_high=None,
                       val_stress=None, val_central=None, val_recovery=None)
        rows.append(row)
    return rows


def margin_history(stock,cache):
    from history import table_cache, field
    profit=table_cache(cache,stock['code'],'benefit')
    share=stock.get('cash_parent_share')
    if not share:
        return []
    samples=[]
    net = stock.get('equity_cash', {}).get('annual')
    for index,item in enumerate(stock['annual_finance'][:5]):
        sales=field(profit,f"{item['year']}-12-31",'operating_income_total')
        amount = net[index] if net is not None else item['fcf']
        if sales and sales>0 and amount is not None:
            samples.append(dict(year=item['year'],revenue=sales/1e8,fcf=amount,
                                margin=amount*share/(sales/1e8)))
    return samples


def dividend_anchors(data, ddms, reverse):
    """用同花顺实施分红和其他公司的收益率作对照，排除自身价格及估值模型输入。"""
    eligible = [s for s in data["stocks"] if not s.get("publication_hold")]
    sample = {}
    for s in eligible:
        cash, shares, price = s.get('div_cash'), s.get('shares'), s.get('price')
        dps = cash / shares if finite(cash) and finite(shares) and shares > 0 else None
        if finite(dps) and dps > 0 and finite(price) and price > 0 and finite(dps / price):
            sample[s['code']] = (s['sector'], dps, dps / price)

    cross = {r["code"]: ("DDM", r["ddm_central"]) for r in ddms}
    cross.update({r["code"]: ("反向DCF原模型", r["central"]) for r in reverse})
    rows = []
    for s in eligible:
        code = s["code"]
        primary = s.get("val_central_final")
        row = dict(code=code, name=s["name"], value=None, primary=primary if finite(primary) else None)
        rows.append(row)
        if code not in sample:
            row["status"] = "同花顺分红或有效收盘不足"
            continue
        sector, dps, _ = sample[code]
        others = {c: v for c, v in sample.items() if c != code}
        peers = {c: v for c, v in others.items() if v[0] == sector}
        scope = "同行"
        if len(peers) < 3:
            peers, scope = others, "跨行业弱参考"
        row.update(scope=scope, peer_count=len(peers), dps=dps)
        if len(peers) < 3:
            row["status"] = "可比样本不足三家"
            continue
        q1, mid, q3 = quantiles((v[2] for v in peers.values()), n=4, method="inclusive")
        low, value, high = dps / q3, dps / mid, dps / q1
        row.update(yield_quartiles=[q1, mid, q3], low=low, value=value, high=high,
                   fallback_count=sum(c in (data.get("price_fallback") or {}) for c in peers))
        if not finite(primary):
            row["status"] = "主值不可比"
            continue
        row["status"] = "主值低于对照区间" if primary < low else "主值高于对照区间" if primary > high else "主值在对照区间内"
        if code in cross:
            method, second = cross[code]
            row.update(cross_method=method, cross_value=second)
            if max(primary, second) < low or min(primary, second) > high:
                row["status"] = f"主值和{method}均" + ("低于" if primary < low else "高于") + "对照区间"
        row["opposite_direction"] = (primary - s["price"]) * (value - s["price"]) < 0
    return rows


def build(data, profiles, inputs=None, *, cache=CACHE):
    """Build diagnostic-only output after primary valuations and scores are final."""
    inputs = inputs or load_inputs()
    reverse, issues = [], []
    for s in data["stocks"]:
        if not s.get("publication_hold") and s.get("forecast_inputs", {}).get("method") == "revenue":
            try:
                annual = margin_history(s,cache)
                if not annual:
                    raise ValueError('没有同口径归母现金率样本')
                best = max(annual,key=lambda x:x['margin'])
                r = reverse_dcf(s, profiles[s["sector"]], data["sectors"][s["sector"]], best['margin'])
            except (ValueError, ArithmeticError) as exc:
                issues.append(dict(code=s['code'], name=s['name'], reason=f'反向DCF在设定区间内无可用解（{exc}）'))
                continue
            r.update(code=s["code"], name=s["name"], history_max_year=best['year'],history=annual,
                     history_note=f"近五个完整年度共 {len(annual)} 个有效样本，扣除融资利息后的现金流按归母占比分摊。",
                     central_model=s.get("val_central_final"))
            reverse.append(r)
    ddms = []
    for s in data['stocks']:
        if s['sector'] != '银行' or s.get('publication_hold') or s.get('val_central_final') is None:
            continue
        try:
            ddms.append(bank_ddm(s))
        except (ValueError,ArithmeticError) as exc:
            issues.append(dict(code=s['code'],name=s['name'],reason=f'银行DDM无法计算（{exc}）'))
    ins = insurance_rows(data, inputs["insurance"])
    return {"policy": "保险NBV分层用于有集团内含价值的险企的主估值；反向DCF、银行DDM和同花顺分红对照仅用于复核与披露，不回写模型参数或分值。主排名保持各行业主法。",
            "dividend_anchor": dividend_anchors(data, ddms, reverse),
            "issues": issues, "reverse_dcf": reverse, "bank_ddm": ddms, "insurance_nbv": ins}
NOTE_PREFIXES = ('反向DCF复核（仅诊断，不计分）：', '银行DDM交叉（仅诊断，不计分）：')


def replace_company_note(note, text):
    """Replace a previously appended diagnostic paragraph instead of stacking copies."""
    base = str(note or '')
    for prefix in NOTE_PREFIXES:
        index = base.find(prefix)
        if index >= 0:
            base = base[:index]
            break
    base = base.rstrip('。')
    return (base + '。' if base else '') + text


def company_notes(diag):
    """Plain-language company annotations derived only from the completed diagnostics."""
    notes = {x['code']: NOTE_PREFIXES[int('DDM' in x['reason'])]+x['reason'] for x in diag.get('issues', [])}
    for row in diag.get('reverse_dcf', []):
        unit = row['r_only']
        h_only, end_only = row['h_only'], row['end_only']
        joint = ('r取下沿且期末现金率达到五年历史最高时，每股估值 '
                 f"{row['value_rlo_with_history_max_margin']:.2f}元，"
                 + ('可达到或高于现价，但仍依赖联合参数边界' if row['history_margin_reaches_price_at_rlo'] else '仍低于现价'))
        notes[row['code']] = (
            '反向DCF复核（仅诊断，不计分）：维持其余中心假设，单靠折现率需'
            f"调整至{unit['required'] * 100:.2f}%（相差{-unit['required_drop_bp']:+.1f}个基点），单靠永续增长需"
            f"{row['g_only']['required'] * 100:.2f}%，单靠前四年收入增速h需{h_only['required'] * 100:.2f}%，单靠期末归母现金率需"
            f"{end_only['required'] * 100:.2f}%；近五年最高归母现金率代理为{row['history_max'] * 100:.2f}%。" + joint + '。')
    for row in diag.get('bank_ddm', []):
        notes[row['code']] = (
            '银行DDM交叉（仅诊断，不计分）：以完整年度现金分红／年度归母为派息率，'
            f"{row['payout_fy'] * 100:.2f}%，五年收敛加十年衰减的清洁盈余路径压力／中性／修复价为"
            f"{ddm_summary(row)}。与RI共用净资产、ROE和派息假设，两者相近不能独立验证输入。")
    for row in diag.get("dividend_anchor", []):
        if row["code"] in notes and row["value"] is not None:
            notes[row["code"]] += (f"同花顺分红对照（{row['scope']}）{row['value']:.2f}元，"
                                   f"{row['status']}。")
    return notes

def implied_driver(stock, profile, parameters):
    """固定折现率、规模和增长，只反解一个线性中性输入。不得回写估值或评分。"""
    from copy import deepcopy
    from industry_valuation import YEARS
    from valuation_engines import cases_for
    s = deepcopy(stock)
    f = s.get('forecast_inputs') or {}
    price, base = s['price'], s.get('val_central_final')
    if (s.get('publication_hold') or s.get('val_partial') or s.get('premium')
            or not finite(base) or base <= 0 or not finite(price) or price <= 0):
        return None
    if f.get('associate'):
        a = f['associate']
        label, current, unit = f"{a.get('asset_name') or '联营企业'}吨铜净利", a['net_profit_per_ton'][1], '万元/吨'
        def value(x):
            a['net_profit_per_ton'][1] = x
            return cases_for(s,profile,parameters)[1]
    elif f.get('method') in ('owner_cycle','revenue') and not f.get('service_sales'):
        label = ('归母所有者收益率' if f.get('owner_earnings') else '中周期扣非净利率') if f['method']=='owner_cycle' else '末期归母现金率'
        current, unit = f['anchor'], '%'
        def value(x):
            f['anchor'] = x
            return cases_for(s,profile,parameters)[1]
    elif (not f and profile['family'] != 'roy' and s['sector'] != '高速公路'
          and s.get('val_normal') and s.get('val_start') == s.get('val_normal')):
        from cost_of_capital import scenario_parameters
        label = '正常化现金利润' if s['sector'] == '有色金属' else '归母所有者收益中枢'
        current, unit = s['val_normal'], '亿元'
        effective = scenario_parameters(s, parameters)
        r = sum(effective[1:3])/2
        g = min(sum(effective[3:5])/2, r - MIN_TERMINAL_SPREAD)
        growth = profile['growth']
        excess = ((s.get('excess_cash_ps') or 0.0)
                  + (s.get('post_period_capital_ps') or 0.0))
        def value(x):
            target = x*(1+growth)**YEARS
            explicit = sum((x+(target-x)*t/YEARS)/(1+r)**t for t in range(1, YEARS+1))
            terminal = target*(1+g)/(r-g)/(1+r)**YEARS
            return (explicit + terminal)/s['shares'] + excess
    else:
        return None
    if not finite(current) or current<=0 or not math.isclose(value(current),base,rel_tol=1e-8):
        return None
    slope=(value(2*current)-base)/current
    if slope<=0:
        return None
    target=current+(price-base)/slope
    if target<0 or not math.isclose(value(target),price,rel_tol=1e-8):
        return None
    return label,unit,current,target
