"""Valuation diagnostics: reverse DCF, bank DDM, NBV-layered insurance P/EV and road-level finite-life FCFF. The NBV layer sizes the target P/EV for four listed insurance groups; the other three exercises are cross-checks only and never feed solved parameters back into the primary valuation or score."""

import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / "数据"
INSURANCE_FILE = DATA / "保险NBV分层.json"
BANK_FILE = DATA / "银行DDM输入与分红口径.json"
DIAGNOSTICS_EVIDENCE = DATA / "交叉诊断依据.json"
DDM_CENTRAL = {"rate": 0.105, "g": 0.025, "roe_adj": 0.0}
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
    banks = {c["code"]: c for c in inputs["banks"].get("banks", [])}
    for s in data["stocks"]:
        code = s["code"]
        if s["sector"] == "保险" and code in layers and s.get("ev_amount") and s.get("ev_per_share"):
            s["nbv_layer"] = dict(layers[code], ev_per_share=s["ev_per_share"], ev_amount=s["ev_amount"])
        else:
            s.pop("nbv_layer", None)
        if s["sector"] == "银行" and code in banks:
            s["payout_fy2025"] = banks[code]["payout_fy2025"]
        else:
            s.pop("payout_fy2025", None)


def dcf_detail(revenue, shares, start, end, h, r, g):
    """Eight-year revenue x linear FCF-margin model; yi for flows, yuan/share for value."""
    if not (shares > 0 and r > g):
        raise ValueError("DCF requires positive shares and r > g")
    flows, pv = [], 0.0
    for t in range(1, 9):
        sales = revenue * (1 + h) ** min(t, 4) * (1 + (h + g) / 2) ** max(0, t - 4)
        margin = start + (end - start) * t / 8
        cash = sales * margin
        discount = 1 / (1 + r) ** t
        pv += cash * discount
        flows.append({"t": t, "sales": sales, "margin": margin, "cash": cash, "pv": cash * discount})
    terminal = flows[-1]["cash"] * (1 + g) / (r - g) / (1 + r) ** 8
    total = max(0.0, pv + terminal)
    return {"value": total / shares, "pv_explicit": pv, "pv_terminal": terminal, "value_yi": total,
            "terminal_share": terminal / (pv + terminal) if pv + terminal > 0 else None, "flows": flows}


def _bisect(fn, lo, hi, target, iterations=100):
    flo, fhi = fn(lo) - target, fn(hi) - target
    if not (math.isfinite(flo) and math.isfinite(fhi)) or flo * fhi > 0:
        raise ValueError("root is not bracketed")
    if abs(flo) < 1e-15:
        return lo
    for _ in range(iterations):
        mid = (lo + hi) / 2
        fmid = fn(mid) - target
        if flo * fmid <= 0:
            hi = mid
        else:
            lo, flo = mid, fmid
    return (lo + hi) / 2


def reverse_dcf(stock, profile, parameters, histmax):
    """Solve required single-lever values strictly inside this stock's existing revenue DCF."""
    f = stock["forecast_inputs"]
    rev, shares, price = float(f["revenue"]), float(stock["shares"]), float(stock["price"])
    start, anchor, extra = float(f["begin"]), float(f["anchor"]), float(f["extra"])
    rlo, rhi, glo, ghi = map(float, parameters[1:5])
    r0, g0 = (rhi + rlo) / 2, (glo + ghi) / 2
    growth, up = float(profile["growth"]), float(profile["up"])
    h0 = growth + extra
    base = dcf_detail(rev, shares, start, anchor, h0, r0, g0)["value"]
    down = float(profile["down"])
    stress = dcf_detail(rev, shares, start, anchor * (1 - down), min(0.28, max(-0.035, h0 * .5)), rhi, glo)["value"]
    recovery = dcf_detail(rev, shares, start, anchor * (1 + up), min(0.28, max(-0.035, h0 * 1.5)), rlo, ghi)["value"]
    def v(start=start, end=anchor, h=h0, r=r0, g=g0):
        return dcf_detail(rev, shares, start, end, h, r, g)["value"]
    k = price / base
    delta = _bisect(lambda x: v(start=start + x, end=anchor + x), -0.5, 1.0, price)
    start_root = _bisect(lambda x: v(start=x), -0.4, 10.0, price)
    end_root = _bisect(lambda x: v(end=x), 0.0, 2.0, price)
    h_root = _bisect(lambda x: v(h=x), -0.3, 0.28, price)
    g_root = _bisect(lambda x: v(g=x), -0.5, r0 - 1e-8, price)
    r_root = _bisect(lambda x: v(r=x), g0 + 1e-8, 0.5, price)
    rlo_hist = v(r=rlo, end=histmax)
    central_hist = v(end=histmax)
    return {
        "price": price, "shares": shares, "stress": stress, "central": base, "recovery": recovery,
        "gap_per_share": price - base, "gap_market_value": (price - base) * shares,
        "price_to_central": k, "price_to_recovery": price / recovery,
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


def _ddm(stock, rate, g, roe_adj, payout):
    adj = roe_adj
    """Five-year fade then clean-surplus terminal. Opening book is BPS; ROE_TTM is stock.roe."""
    r = rate
    term_roe = stock["val_normal"] + adj
    if not (term_roe > g and r - g > 0.01 and abs(stock["roe"]) < 1 and 0 < payout < 1):
        return None
    p_term = 1 - g / term_roe
    if not (0 < p_term < 1):
        return None
    book, pv, flows = float(stock["bps"]), 0.0, []
    for t in range(1, 6):
        roe = stock["roe"] + (term_roe - stock["roe"]) * t / 5
        pay = max(0, min(1, payout + (p_term - payout) * t / 5))
        eps = book * roe
        dividend = eps * pay
        pv += dividend / (1 + r) ** t
        book += eps - dividend
        flows.append({"t": t, "roe": roe, "payout": pay, "eps": eps, "dividend": dividend})
    terminal = book * (term_roe - g) / (r - g)
    return {"value": pv + terminal / (1 + r) ** 5, "pv_explicit": pv, "pv_terminal": terminal / (1 + r) ** 5,
            "terminal_value": terminal, "terminal_share": terminal / (1 + r) ** 5 / (pv + terminal / (1 + r) ** 5), "flows": flows}


def bank_ddm(stock, evidence):
    """Two-stage clean-surplus DDM using FY2025 cash DPS / FY2025 parent earnings for payout."""
    p0 = float(evidence["payout_fy2025"])
    c = DDM_CENTRAL
    central = _ddm(stock, **c, payout=p0)["value"]
    low = _ddm(stock, **DDM_STRESS, payout=p0)["value"]
    high = _ddm(stock, **DDM_RECOVERY, payout=p0)["value"]
    price = float(stock["price"])
    # The diagnostic solves DDM(r, central g, adj=0) = price.
    implied = _bisect(lambda r: _ddm(stock, r, c["g"], c["roe_adj"], p0)["value"], 0.06, 0.30, price)
    ri_final = stock.get("val_central_final")
    gap_pct = (central / ri_final - 1) * 100 if ri_final else None
    return {"code": stock["code"], "name": stock["name"], "price": price, "bps": stock["bps"],
            "roe_ttm": stock["roe"], "roe_normal": stock["val_normal"], "payout_fy2025": p0,
            "payout_ttm_legacy": stock.get("payout_proxy"), "dps_fy2025": evidence["dps_fy2025"],
            "dps_ttm": stock.get("dps"), "ddm_low": low, "ddm_central": central, "ddm_high": high,
            "ddm_implied_coe": implied, "ddm_upside_pct": (central / price - 1) * 100,
            "current_pb": price / stock["bps"], "ddm_implied_pb": central / stock["bps"],
            "ri_primary": ri_final, "ddm_vs_ri_pct": gap_pct, "ri_central_fy25payout": ri_final,
            "price_zone": "低于压力值" if price < low else "高于修复值" if price > high else "区间内",
            "consistent_with_ri": gap_pct is not None and abs(gap_pct) <= 10,
            "sensitivity": {"r9_5": _ddm(stock, 0.095, c["g"], c["roe_adj"], p0)["value"],
                            "r11_5": _ddm(stock, 0.115, c["g"], c["roe_adj"], p0)["value"],
                            "g2_0": _ddm(stock, c["rate"], 0.02, c["roe_adj"], p0)["value"],
                            "g3_0": _ddm(stock, c["rate"], 0.03, c["roe_adj"], p0)["value"],
                            "roe_minus_1pp": _ddm(stock, c["rate"], c["g"], -0.01, p0)["value"],
                            "roe_plus_1pp": _ddm(stock, c["rate"], c["g"], 0.01, p0)["value"],
                            "payout_plus_5pp": _ddm(stock, c["rate"], c["g"], c["roe_adj"], p0 + 0.05)["value"],
                            "payout_minus_5pp": _ddm(stock, c["rate"], c["g"], c["roe_adj"], p0 - 0.05)["value"]}}


def insurance_rows(data, evidence):
    """Report the layered P/EV for four groups with consolidated EV; PICC is a human-life memo only."""
    by_code = {s["code"]: s for s in data["stocks"]}
    rows = []
    for c in evidence["companies"]:
        s = by_code.get(c["code"], {})
        row = {k: c.get(k) for k in ("code", "name", "short", "report_period", "report_scope", "nbv_yi", "prior_nbv_yi",
               "nbv_yoy_pct", "nbv_yoy_basis", "fyp_yi", "fyp_label", "nbvm_pct", "nbvm_prior_pct", "nbv_change_pp", "nbvm_change_pp",
               "nbvm_basis", "nbvm_disclosed", "nbvm_confidence", "confidence", "evidence_notes", "source_ids", "q3_source_ids",
               "growth_tier", "growth_score", "margin_tier", "margin_score", "score", "tier", "target_pev_low", "target_pev_mid",
               "target_pev_high", "quality_adj", "ev_per_share", "ev_date", "ev_scope_kind", "valuation_eligible_for_group_target",
               "memo_human_life_ev_per_share", "memo_human_life_target_price_low", "memo_human_life_target_price_mid", "memo_human_life_target_price_high")}
        eligible = bool(s and c.get("valuation_eligible_for_group_target") and s.get("ev_per_share"))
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


def build(data, profiles, inputs=None):
    """Build diagnostic-only output after primary valuations and scores are final."""
    inputs = inputs or load_inputs()
    banks = {b["code"]: b for b in inputs["banks"].get("banks", [])}
    reverse = []
    for s in data["stocks"]:
        if s.get("forecast_inputs", {}).get("method") == "revenue":
            rep = next((x for x in _read(DIAGNOSTICS_EVIDENCE).get("reverse_dcf", []) if x["code"] == s["code"]), None)
            if not rep:
                continue
            r = reverse_dcf(s, profiles[s["sector"]], data["sectors"][s["sector"]], rep["history_max"])
            r.update(code=s["code"], name=s["name"], history_max_year=rep.get("history_max_year"),
                     history_note=rep.get("history_note"), central_model=s.get("val_central_final"))
            reverse.append(r)
    ddms = [bank_ddm(s, banks[s["code"]]) for s in data["stocks"] if s["sector"] == "银行" and s["code"] in banks]
    ins = insurance_rows(data, inputs["insurance"])
    # Recompute the road model on each run rather than copying a static result.
    # It remains a conditional cross-check: the main highway cash proxy is retained
    # because some concession dates and pure maintenance capex lack separate disclosure.
    from highway_valuation import build_result
    highway = next((s for s in data["stocks"] if s["code"] == "600377.SH"), None)
    roads = build_result(price=highway.get("price") if highway else None,
                         analysis_date=data.get("asof"))
    return {"policy": "保险NBV分层用于四家集团险企的主估值；反向DCF、银行DDM和高速逐路仅用于复核与披露，不回写模型参数或分值。主排名保持各行业主法。",
            "reverse_dcf": reverse, "bank_ddm": ddms, "insurance_nbv": ins,
            "highway_roads": roads}
NOTE_PREFIXES = ('反向DCF复核（仅诊断，不计分）：', '银行DDM交叉（仅诊断，不计分）：',
                 '逐路收费期模型（仅诊断，不计分）：')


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
    notes = {}
    for row in diag.get('reverse_dcf', []):
        unit = row['r_only']
        h_only, end_only = row['h_only'], row['end_only']
        joint = ('r取下沿且期末现金率达到五年历史最高时，每股估值 '
                 f"{row['value_rlo_with_history_max_margin']:.2f}元，"
                 + ('可达到或高于现价，但仍依赖联合参数边界' if row['history_margin_reaches_price_at_rlo'] else '仍低于现价'))
        notes[row['code']] = (
            '反向DCF复核（仅诊断，不计分）：维持其余中心假设，单靠折现率需'
            f"降至{unit['required'] * 100:.2f}%（低{unit['required_drop_bp']:.1f}个基点），单靠永续增长需"
            f"{row['g_only']['required'] * 100:.2f}%，单靠前四年收入增速h需{h_only['required'] * 100:.2f}%，单靠期末归母现金率需"
            f"{end_only['required'] * 100:.2f}%；近五年最高归母现金率代理为{row['history_max'] * 100:.2f}%。" + joint + '。')
    for row in diag.get('bank_ddm', []):
        notes[row['code']] = (
            '银行DDM交叉（仅诊断，不计分）：以2025年度现金DPS／年度归母为派息率，'
            f"{row['payout_fy2025'] * 100:.2f}%，五年过渡后清洁盈余终值的压力／中性／修复价为"
            f"{row['ddm_low']:.2f}／{row['ddm_central']:.2f}／{row['ddm_high']:.2f}元，"
            f"现价隐含要求回报{row['ddm_implied_coe'] * 100:.2f}%；RI仍是主值，本结果不回写。")
    roads = diag.get('highway_roads', {})
    if roads:
        base = roads['base_illustrative']['value_per_share']
        low = min(s['value_per_share'] for s in roads['combined_scenarios'])
        high = max(s['value_per_share'] for s in roads['combined_scenarios'])
        notes['600377.SH'] = (
            '逐路收费期模型（仅诊断，不计分）：2026H1年化、未核定期限路产按10年假设的基准示意为'
            f"{base:.2f}元，联合压力／修复情景为{low:.2f}–{high:.2f}元；显式桥接其他资产账面净额、负债及少数股东权益，"
            '并非目标价或统计置信区间，期限与维护capex假设详见专项报告。')
    return notes
