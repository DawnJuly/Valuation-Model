#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ninghu Expressway (600377.SH) finite-concession diagnostic model.
Stdlib only. As-of valuation date: 2026-06-30 (H1 2026 accounts, unaudited).

Important: this is a diagnostic/scenario model, not an investment recommendation.
All reported inputs and their pages are documented in the project research report
模型/研究/宁沪高速逐路收费期估值.md (source ledger in appendix).
Run:  python 模型/代码/shared/highway_valuation.py [--outdir DIR]
"""
from __future__ import annotations
import argparse, csv, json, math
from dataclasses import dataclass, asdict
from datetime import date
from pathlib import Path

# ----------------------------- reported H1 2026 inputs (RMB) -----------------------------
VALUATION_DATE = date(2026, 6, 30)
TODAY = "2026-12-24"
PRICE = 13.94
SHARES = 5_037_747_500
TOTAL_ASSETS = 101_874_836_580.83
TOTAL_LIABILITIES = 46_496_165_672.28
PARENT_EQUITY_BOOK = 41_541_061_770.74
NCI = 13_837_609_137.81
TOTAL_DA = 1_199_755_538.57
CONCESSION_AMORT = 1_020_226_659.65
DIRECT_MGMT_HUNING = 31_984_603.30
TOTAL_MGMT = 95_480_815.49
SELLING = 3_128_993.62
RD = 137_735.88
CONSTRUCTION_REVENUE = 3_283_454_263.35
TOTAL_REVENUE = 9_293_099_244.08
CASH = 1_634_817_041.83
TRADING_FIN_ASSETS = 4_061_264_852.62
INTEREST_DEBT = {
    "short_term_borrowings": 409_939_401.78,
    "current_portion_noncurrent_liabilities": 1_871_918_303.89,
    "interest_bearing_other_current_liabilities": 3_850_732_815.00,
    "long_term_borrowings": 22_308_608_276.35,
    "bonds_payable": 7_744_088_183.39,
    "noncurrent_lease_liability": 29_917_126.62,
}
# Administrative expense note: 63,496,212.19 is unallocated, 31,984,603.30 is charged to Huning in segment note.
UNALLOCATED_SGA_H1 = (TOTAL_MGMT - DIRECT_MGMT_HUNING) + SELLING + RD

# Nine reported toll-road groups. Values: RMB, H1 2026.
# op_pre = reported "分部营业利润" (before tax/surcharge and before management expense); equals revenue - cost.
GROUPS = [
    dict(id="G01", name="沪宁高速公路江苏段", short="沪宁", ownership=1.00,
         rev=2_700_960_892.79, cost=855_384_836.49, op_pre=1_845_576_056.30,
         tax_surcharge=9_723_459.21, amort=376_232_401.42, direct_mgmt=31_984_603.30,
         segment_assets=5_445_412_471.93, expiry="2032-06-30", term_status="fixed", group_for_assets="G01"),
    dict(id="G02", name="广靖高速+锡澄高速（合并披露）", short="广靖+锡澄", ownership=0.85,
         rev=339_931_743.92, cost=93_479_074.20, op_pre=246_452_669.72,
         tax_surcharge=1_223_754.28, amort=36_773_614.54, direct_mgmt=0.0,
         segment_assets=342_411_661.00, expiry="2029-09-30", term_status="fixed", group_for_assets="G02"),
    dict(id="G03", name="锡宜高速+无锡环太湖公路（合并披露）", short="锡宜+环太湖", ownership=0.85,
         rev=377_616_267.35, cost=188_861_393.97, op_pre=188_754_873.38,
         tax_surcharge=1_359_418.56, amort=126_583_291.60, direct_mgmt=0.0,
         segment_assets=6_434_948_612.98, expiry="SPLIT", term_status="split", group_for_assets="G03"),
    dict(id="G04", name="常宜高速", short="常宜", ownership=0.60,
         rev=89_311_059.34, cost=72_304_177.54, op_pre=17_006_881.80,
         tax_surcharge=321_519.81, amort=56_011_564.34, direct_mgmt=0.0,
         segment_assets=2_754_469_339.61, expiry="2045-12-31", term_status="fixed", group_for_assets="G04"),
    dict(id="G05", name="宜长高速", short="宜长", ownership=0.60,
         rev=58_540_602.78, cost=60_125_927.34, op_pre=-1_585_324.56,
         tax_surcharge=210_746.17, amort=28_439_892.61, direct_mgmt=0.0,
         segment_assets=3_042_382_475.21, expiry="2046-01-31", term_status="fixed", group_for_assets="G05"),
    dict(id="G06", name="宁常高速+镇溧高速（合并披露）", short="宁常+镇溧", ownership=1.00,
         rev=551_384_766.22, cost=229_251_711.79, op_pre=322_133_054.43,
         tax_surcharge=1_984_985.16, amort=143_144_566.80, direct_mgmt=0.0,
         segment_assets=3_186_955_473.78, expiry="2032-09-30", term_status="fixed", group_for_assets="G06"),
    dict(id="G07", name="镇丹高速", short="镇丹", ownership=0.70,
         rev=39_653_824.14, cost=34_582_194.95, op_pre=5_071_629.19,
         tax_surcharge=142_753.77, amort=20_282_275.62, direct_mgmt=0.0,
         segment_assets=1_422_424_299.62, expiry="2043-09-30", term_status="fixed", group_for_assets="G07"),
    dict(id="G08", name="五峰山大桥", short="五峰山", ownership=0.645,
         rev=684_218_099.66, cost=228_282_743.83, op_pre=455_935_355.83,
         tax_surcharge=2_463_185.16, amort=199_538_751.14, direct_mgmt=0.0,
         segment_assets=10_921_731_945.25, expiry="2046-06-30", term_status="fixed", group_for_assets="G08"),
    dict(id="G09", name="宁扬长江大桥及北接线（合并披露）", short="宁扬+北接线", ownership=0.638,
         rev=28_008_595.48, cost=64_707_952.88, op_pre=-36_699_357.40,
         tax_surcharge=494_161.77, amort=33_220_301.58, direct_mgmt=0.0,
         segment_assets=9_749_454_916.06, expiry="UNPRICED", term_status="unpriced", group_for_assets="G09"),
]

# Daily toll revenue (RMB thousand/day) used ONLY to split the jointly reported G03 by revenue.
# H1 p12-13: Xiyi 1,775; HuanTai 311. Sum across all routes x 181 days approximately equals reported toll revenue.
SPLIT_DAILY = {"锡宜": 1775.0, "环太湖": 311.0}

@dataclass
class Road:
    id: str
    name: str
    group: str
    ownership: float
    term_status: str       # fixed / unpriced
    expiry: str | None
    rev_h1: float
    cost_h1: float
    op_pre_h1: float
    tax_h1: float
    amort_h1: float
    direct_mgmt_h1: float
    other_da_h1: float
    ebit_h1: float
    da_h1: float
    sga_unalloc_after_tax_h1: float
    maintained_capex_h1: float
    fcf_h1: float
    annual_fcf_runrate: float
    split_method: str

def build_roads(maint_rate=0.04, tax_rate=0.25, revenue_shock=0.0):
    """Expand 9 reported groups into 10 discounted units (split G03 only).
    revenue_shock: one-off level change in toll revenue (traffic x tariff), costs held fixed except tax/surcharge and maintenance capex.
    """
    toll_rev = sum(g["rev"] for g in GROUPS)
    other_da = TOTAL_DA - CONCESSION_AMORT
    unalloc_sga_annual = UNALLOCATED_SGA_H1 * 2.0
    toll_share_excl_construction = toll_rev / (TOTAL_REVENUE - CONSTRUCTION_REVENUE)
    sga_toll_annual = unalloc_sga_annual * toll_share_excl_construction
    roads = []
    for g in GROUPS:
        if g["id"] == "G03":
            tot = sum(SPLIT_DAILY.values())
            parts = [("锡宜", "锡宜高速", "UNPRICED", "unpriced"),
                     ("环太湖", "无锡环太湖公路", "2031-10-31", "fixed")]
            for key, nm, expiry, status in parts:
                sh = SPLIT_DAILY[key] / tot
                r = {k: g[k] * sh for k in ("rev", "cost", "op_pre", "tax_surcharge", "amort", "direct_mgmt")}
                roads.append(make_road("G03a" if key == "锡宜" else "G03b", nm, g, r, expiry, status,
                                       "G03 jointly reported; revenue/cost/tax/amort split by H1 daily toll revenue 1,775:311 (estimate)"))
        else:
            r = {k: g[k] for k in ("rev", "cost", "op_pre", "tax_surcharge", "amort", "direct_mgmt")}
            roads.append(make_road(g["id"], g["name"], g, r, None if g["expiry"] == "UNPRICED" else g["expiry"],
                                   g["term_status"], "as reported" + ("; jointly disclosed" if "+" in g["name"] or "及北接线" in g["name"] else "")))
    # Fill other-D&A and allocated unallocated SG&A (estimates) after revenue shares known.
    for rd in roads:
        rd.other_da_h1 = other_da * rd.rev_h1 / toll_rev
        rd.sga_unalloc_after_tax_h1 = sga_toll_annual * (rd.rev_h1 / toll_rev) * (1 - tax_rate) / 2.0
        # EBIT after direct management expense but before unallocated group SG&A
        rd.ebit_h1 = rd.op_pre_h1 - rd.tax_h1 - rd.direct_mgmt_h1
        rd.da_h1 = rd.amort_h1 + rd.other_da_h1
        rd.maintained_capex_h1 = rd.rev_h1 * maint_rate
        rd.fcf_h1 = rd.ebit_h1 * (1 - tax_rate) + rd.da_h1 - rd.maintained_capex_h1 - rd.sga_unalloc_after_tax_h1
        rd.annual_fcf_runrate = rd.fcf_h1 * 2.0
    if revenue_shock:
        for rd in roads:
            rd.rev_h1 = rd.rev_h1 * (1 + revenue_shock)
            rd.op_pre_h1 = rd.rev_h1 - rd.cost_h1   # disclosed total segment cost held fixed
            rd.tax_h1 = rd.tax_h1 * (1 + revenue_shock)  # tax/surcharge move with revenue
            rd.ebit_h1 = rd.op_pre_h1 - rd.tax_h1 - rd.direct_mgmt_h1
            rd.maintained_capex_h1 = rd.rev_h1 * maint_rate
            rd.fcf_h1 = rd.ebit_h1 * (1 - tax_rate) + rd.da_h1 - rd.maintained_capex_h1 - rd.sga_unalloc_after_tax_h1
            rd.annual_fcf_runrate = rd.fcf_h1 * 2.0
    return roads

def make_road(rid, name, g, r, expiry, status, method):
    return Road(id=rid, name=name, group=g["id"], ownership=g["ownership"], term_status=status,
                expiry=expiry, rev_h1=r["rev"], cost_h1=r["cost"], op_pre_h1=r["op_pre"],
                tax_h1=r["tax_surcharge"], amort_h1=r["amort"], direct_mgmt_h1=r["direct_mgmt"],
                other_da_h1=0.0, ebit_h1=0.0, da_h1=0.0, sga_unalloc_after_tax_h1=0.0,
                maintained_capex_h1=0.0, fcf_h1=0.0, annual_fcf_runrate=0.0, split_method=method)

def add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # Feb 29
        return d.replace(year=d.year + years, day=28)

def expiry_date(rd: Road, unpriced_years: float | None):
    if rd.expiry is not None and rd.expiry != "UNPRICED":
        return date.fromisoformat(rd.expiry)
    if unpriced_years is None:
        return None
    whole = int(unpriced_years)
    frac = unpriced_years - whole
    d = add_years(VALUATION_DATE, whole)
    if frac > 1e-9:
        # date only: shift by fractional year through ordinal days (only used for non-integer cases)
        d = date.fromordinal(d.toordinal() + round(frac * 365))
    return d

def pv_fcf(fcf: float, expiry: date | None, r: float, g: float) -> float:
    """PV at T0 of a run-rate annual FCF growing at g from next year; mid-period discounting; expires end-day."""
    if expiry is None or fcf == 0.0:
        return 0.0
    D = (expiry - VALUATION_DATE).days / 365.25
    if D <= 0:
        return 0.0
    n = int(math.floor(D + 1e-10))
    rem = D - n
    if rem < 1e-8:
        rem = 0.0
    pv = 0.0
    for k in range(1, n + 1):
        t = k - 0.5
        c = fcf * (1 + g) ** (k - 1)
        pv += c / (1 + r) ** t
    if rem > 0:
        t = n + rem / 2.0
        c = fcf * (1 + g) ** n * rem
        pv += c / (1 + r) ** t
    return pv

def evaluate(maint_rate=0.04, tax_rate=0.25, r=0.08, g=0.015, unpriced_years=10.0, other_asset_haircut=0.0,
             core_extension_years=0, revenue_shock=0.0):
    """Return dict of results. core_extension_years extends only Huning (and no extra capex; upper-bound sensitivity)."""
    roads = build_roads(maint_rate, tax_rate, revenue_shock)
    rows = []
    for rd in roads:
        exp = expiry_date(rd, unpriced_years)
        note = ""
        if rd.id == "G01" and core_extension_years:
            # replace year, end at June 30; no extra expansion capex in this explicit sensitivity
            exp = add_years(exp, core_extension_years)
            note = f"extended {core_extension_years}y with zero extra capex (upper-bound sensitivity)"
        ev = pv_fcf(rd.annual_fcf_runrate, exp, r, g)
        d = dict(id=rd.id, name=rd.name, ownership=rd.ownership, expiry=(exp.isoformat() if exp else None),
                 term_status=rd.term_status, years_to_expiry=(round((exp - VALUATION_DATE).days/365.25, 4) if exp else 0.0),
                 revenue_h1=rd.rev_h1, ebit_h1=rd.ebit_h1, concession_amort_h1=rd.amort_h1,
                 other_da_alloc_h1=rd.other_da_h1, da_h1=rd.da_h1, after_tax_ebit_h1=rd.ebit_h1*(1-tax_rate),
                 maint_capex_h1=rd.maintained_capex_h1, alloc_unallocated_sga_aftertax_h1=rd.sga_unalloc_after_tax_h1,
                 fcf_h1=rd.fcf_h1, annual_fcf_runrate=rd.annual_fcf_runrate, ev100=ev,
                 pv_attributable_to_parent=ev*rd.ownership, ebit_margin_on_rev=(rd.ebit_h1/rd.rev_h1 if rd.rev_h1 else None),
                 split_note=rd.split_method + ("; " + note if note else ""))
        rows.append(d)
    ev_total = sum(x["ev100"] for x in rows)
    toll_assets = sum(g["segment_assets"] for g in GROUPS)
    other_assets = TOTAL_ASSETS - toll_assets
    other_assets_value = other_assets * (1 - other_asset_haircut)
    parent_equity_value = ev_total + other_assets_value - TOTAL_LIABILITIES - NCI
    value_ps = parent_equity_value / SHARES
    out = dict(maint_rate=maint_rate, tax_rate=tax_rate, r=r, g=g, unpriced_years=unpriced_years,
               other_asset_haircut=other_asset_haircut, core_extension_years=core_extension_years,
               revenue_shock=revenue_shock,
               ev_toll_100=ev_total, toll_segment_assets=toll_assets, other_assets_book=other_assets,
               other_assets_value=other_assets_value, total_liabilities=TOTAL_LIABILITIES, nci=NCI,
               parent_equity_value=parent_equity_value, value_per_share=value_ps,
               pct_of_price=value_ps/PRICE-1, rows=rows)
    return out

# ---------- reference assumptions / WACC derivation ----------
def capital_structure():
    debt = sum(INTEREST_DEBT.values())
    market_cap = PRICE * SHARES
    total = debt + market_cap
    w_eq, w_debt = market_cap/total, debt/total
    re, kd_pre, tax = 0.1075, 0.025, 0.25
    wacc_mech = w_eq*re + w_debt*kd_pre*(1-tax)
    return dict(price=PRICE, market_cap_at_price=market_cap, interest_bearing_debt=debt,
                cash=CASH, trading_financial_assets=TRADING_FIN_ASSETS,
                net_debt=debt-CASH-TRADING_FIN_ASSETS, weight_equity=w_eq, weight_debt=w_debt,
                cost_of_equity_assumed=re, pre_tax_cost_of_debt_assumed=kd_pre, tax_rate=tax,
                mechanical_wacc=wacc_mech, base_wacc_used=0.08,
                note="Mechanical WACC uses task price for weights and is circular; 8.0% is used as independent base and sensitivities span 7.0-10.75%.")

def build_result(price=None, analysis_date=None):
    """Build the road model at the current snapshot's price and base date when supplied."""
    global PRICE, TODAY
    if price is not None:
        PRICE = float(price)
    if analysis_date:
        TODAY = str(analysis_date)
    base = evaluate()
    # Sensitivities: one factor at a time around illustrative base (8% WACC, g 1.5%, maint 4%, 10y unpriced).
    sens = []
    def add_sens(group, label, value, **kw):
        e = evaluate(**kw)
        sens.append(dict(group=group, label=label, value=value, value_per_share=e["value_per_share"],
                         change_vs_base=e["value_per_share"]-base["value_per_share"], ev_toll_100=e["ev_toll_100"]))
    for r in [0.07, 0.075, 0.08, 0.09, 0.10, 0.1075]:
        add_sens("discount_rate", f"r={r:.2%}", r, r=r)
    for g in [0.0, 0.01, 0.015, 0.02, 0.03]:
        add_sens("growth", f"g={g:.1%}", g, g=g)
    for shock in [-0.10, -0.05, 0.05, 0.10]:
        add_sens("traffic_or_tariff_level", f"toll revenue {shock:+.0%} (volume x tariff; cost fixed except tax and maint. capex)", shock, revenue_shock=shock)
    for m in [0.0, 0.02, 0.04, 0.06, 0.08, 0.12]:
        add_sens("maintenance_capex_pct_revenue", f"maintenance={m:.0%} revenue", m, maint_rate=m)
    for t in [0.15, 0.20, 0.25, 0.30]:
        add_sens("tax_rate", f"tax={t:.0%}", t, tax_rate=t)
    for n in [0, 2, 5, 10, 15, 20, 25, 30]:
        add_sens("unpriced_life_years", f"unpriced roads life={n}y" if n else "excluded (known dates only)", n, unpriced_years=(None if n==0 else float(n)))
    for h in [0.0, 0.10, 0.20, 0.30, -0.10]:
        add_sens("other_assets_markdown", f"other assets write-down={h:.0%}" if h>=0 else f"other assets uplift={-h:.0%}", h, other_asset_haircut=h)
    for x in [0, 5, 10]:
        add_sens("core_extension_upper_bound", f"Huning +{x}y, zero extra capex", x, core_extension_years=x)
    # Combined stress cases (not exhaustive; illustrative dependency).
    combos = [
        ("combined_downside", dict(r=0.09, g=0.0, maint_rate=0.06, unpriced_years=5.0, other_asset_haircut=0.10)),
        ("combined_mid", dict(r=0.08, g=0.015, maint_rate=0.04, unpriced_years=10.0, other_asset_haircut=0.0)),
        ("combined_upside", dict(r=0.07, g=0.03, maint_rate=0.02, unpriced_years=20.0, other_asset_haircut=0.0)),
    ]
    combined = []
    for nm, kw in combos:
        e = evaluate(**kw)
        combined.append(dict(name=nm, assumptions={k:v for k,v in kw.items()}, **{k:e[k] for k in ["ev_toll_100","other_assets_value","parent_equity_value","value_per_share","pct_of_price"]}))
    # Fixed-date-only anchor and scenario range (5y floor and 20y ceiling for unpriced roads).
    fixed_only = evaluate(unpriced_years=None)
    low = evaluate(unpriced_years=5.0)
    high = evaluate(unpriced_years=20.0)
    # per-share EV + sensitivity on unpriced roads separately (incremental value over fixed-only)
    return dict(meta=dict(company="江苏宁沪高速公路股份有限公司", ticker="600377.SH", valuation_date=str(VALUATION_DATE),
                          analysis_date=TODAY, statements=f"H1 2026 unaudited; share price {PRICE:.2f} as of {TODAY}",
                          units="RMB unless noted", model="finite-life road-level FCFF at 100%, WACC discount, then consolidated book-value bridge",
                          status="diagnostic scenario range; not a target price or investment recommendation"),
                assumptions=dict(base_wacc=0.08, growth=0.015, tax_rate=0.25, maintenance_capex_pct_revenue=0.04,
                                 unpriced_life_years_base_illustrative=10, core_extension_years=0, other_asset_haircut=0.0,
                                 method_notes=[
                                     "Road-level FCFF run-rate = 2*H1 after-tax EBIT (after tax/surcharge and direct segment management expense) + road amortization + allocated other D&A - maintenance capex - allocated unallocated corporate SG&A after tax.",
                                     "H1 2026 figures are annualized x2; no seasonality, H2 exit-rate, ramp or Q3 update is modelled.",
                                     "Other D&A (total D&A less disclosed concession amortization) allocated by toll revenue; unallocated group SG&A allocated by toll share of revenue excluding construction (~81.0%).",
                                     "Only Huning has direct segment management expense disclosed (31.9846m H1); other direct segment management expenses are nil per segment note.",
                                     "No growth capex is charged to existing-road FCFF because unopened/expansion projects are subsumed in other assets at book. This assumes zero NPV on future expansion expenditure.",
                                     "Other assets = total assets less the nine toll segment asset totals (43.300bn) = 58.575bn at book. This includes construction-stage toll roads, new energy, real estate, associates/financial investments and other working capital; it is not separately appraised.",
                                     "Parent equity = 100% toll EV + other assets value - total liabilities - total NCI. This replaces segment assets with EV, hence is consistent with 100% EV; NCI is at book, not independently appraised.",
                                     "The historical 12bn/yr maintenance-capex number is not used as base: FY2025 cash paid for fixed/intangible/long-term assets was 7.626bn and dominated by expansion capex; FY2025 expensed maintenance was 441m. Pure maintenance capex is not separately disclosed. Base capex is a 4%-of-toll-revenue assumption, not a disclosed figure."]),
                capital_structure=capital_structure(),
                base_illustrative=base,
                anchors=dict(known_fixed_dates_only=fixed_only, unpriced_5y=low, unpriced_20y=high),
                combined_scenarios=combined,
                sensitivities=sens,
                data_gaps=["锡宜、宁扬收费期限未核定；宁扬运行五年后评估，非到期日",
                           "未披露分路纯维护性资本开支/大修 capex；模型采用收入百分比情景",
                           "未披露分路有息债务、分/子公司所得税和未分配总部费用；采用整体桥接、统一25%税率和收入分摊",
                           "非收费公路及其他资产、在建路产未独立估值，按账面替代；账面减值对每股价值影响显著",
                           "2026Q3只提供合并口径，无法更新分路；模型估值日为2026-06-30，较现价日滞后",
                           "H1含施工/扩建扰动及部分全年化不足，H1×2不代表正常化或H2实际；未计2026-07广靖北段试通车等H1后事项"])

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default=str(Path.cwd() / 'highway-diagnostic'))
    args = ap.parse_args()
    outdir = Path(args.outdir); outdir.mkdir(parents=True, exist_ok=True)
    res = build_result()
    (outdir/"result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    # Main result rows: illustrative base + anchors, one line per scenario
    summary_rows = []
    for label, key in [("known_dates_only","known_fixed_dates_only"),("unpriced_5y","unpriced_5y"),("unpriced_20y","unpriced_20y")]:
        e=res["anchors"][key]
        summary_rows.append(dict(scenario=label, unpriced_life_years=e["unpriced_years"], wacc=e["r"], growth=e["g"], maint_capex_pct_rev=e["maint_rate"],
                                 other_asset_haircut=e["other_asset_haircut"], ev_toll_100=e["ev_toll_100"], other_assets_value=e["other_assets_value"],
                                 parent_equity_value=e["parent_equity_value"], value_per_share=e["value_per_share"], pct_of_price=e["pct_of_price"]))
    e=res["base_illustrative"]
    summary_rows.insert(0,dict(scenario="illustrative_base_10y", unpriced_life_years=e["unpriced_years"], wacc=e["r"], growth=e["g"], maint_capex_pct_rev=e["maint_rate"],
                               other_asset_haircut=e["other_asset_haircut"], ev_toll_100=e["ev_toll_100"], other_assets_value=e["other_assets_value"],
                               parent_equity_value=e["parent_equity_value"], value_per_share=e["value_per_share"], pct_of_price=e["pct_of_price"]))
    for c in res["combined_scenarios"]:
        a=c["assumptions"]
        summary_rows.append(dict(scenario=c["name"], unpriced_life_years=a["unpriced_years"], wacc=a["r"], growth=a["g"], maint_capex_pct_rev=a["maint_rate"],
                                 other_asset_haircut=a["other_asset_haircut"], ev_toll_100=c["ev_toll_100"], other_assets_value=c["other_assets_value"],
                                 parent_equity_value=c["parent_equity_value"], value_per_share=c["value_per_share"], pct_of_price=c["pct_of_price"]))
    with open(outdir/"result.csv","w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=list(summary_rows[0])); w.writeheader(); w.writerows(summary_rows)
    # per-road illustrative rows
    with open(outdir/"road_model.csv","w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=list(e["rows"][0])); w.writeheader(); w.writerows(e["rows"])
    with open(outdir/"sensitivity.csv","w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=list(res["sensitivities"][0])); w.writeheader(); w.writerows(res["sensitivities"])
    print(json.dumps({"base_value":res["base_illustrative"]["value_per_share"], "fixed_only":res["anchors"]["known_fixed_dates_only"]["value_per_share"],
                      "unpriced_5y":res["anchors"]["unpriced_5y"]["value_per_share"], "unpriced_20y":res["anchors"]["unpriced_20y"]["value_per_share"],
                      "base_ev":res["base_illustrative"]["ev_toll_100"], "base_equity":res["base_illustrative"]["parent_equity_value"]}, ensure_ascii=False, indent=2))
