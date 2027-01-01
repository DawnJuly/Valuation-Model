# -*- coding: utf-8 -*-
"""Select HKEX periodic reports and results announcements for the A+H pool."""
import csv
import html
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORK = ROOT / "采集" / "数据" / "采集缓存" / "hk_reports"
OUT = WORK / "out"
ASOF = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
YEAR_MIN, YEAR_MAX = 2016, int(ASOF[:4])
KINDS = [("Q1", "一季报"), ("H1", "中报"), ("Q3", "三季报"), ("A", "年报")]
LABEL = dict(KINDS)
END = {"Q1": (3, 31), "H1": (6, 30), "Q3": (9, 30), "A": (12, 31)}

CN_DIGIT = {"〇": "0", "零": "0", "○": "0", "◯": "0", "O": "0", "o": "0", "0": "0",
            "一": "1", "二": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7", "八": "8", "九": "9"}
CN_YEAR_CHARS = "〇零○◯Oo0一二三四五六七八九"
CN_YEAR_TABLE = str.maketrans(CN_YEAR_CHARS, "0000000123456789")
CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

# Words in a title which mean the document is not a periodic report or a
# results announcement, even if it contains words like "年度报告"/"业绩".
EXCLUDE_WORDS = [
    "摘要", "業績快報", "業績預告", "業績預覽", "預增", "預減", "預盈", "預虧", "盈利警告", "盈利預喜", "正面盈利",
    "業績發佈", "業績發布", "業績説明會", "業績說明會", "說明會", "説明會", "推介材料", "推介會", "推介",
    "發佈會", "發布會", "記者會", "新聞發布會", "投資者", "分析師", "徵集", "董事會會議", "董事會召開", "董事局會議",
    "股東週年大會", "股東特別大會", "股東大會", "股東週年", "股東特別", "通函", "通知信函", "通知信", "代表委任",
    "委任代表", "回條", "企業年度報告", "環境、社會及管治", "環境社會及管治", "ESG", "可持續發展", "社會責任",
    "月報表", "翌日披露", "股份購回", "償付能力", "保費收入", "保費", "營運數據", "經營數據", "銷售數據", "銷量",
    "債券", "債權人", "豁免", "上市規則", "關於", "有关", "有關", "第三支柱", "資本充足率", "補充公告",
    "制度", "議事規則", "章程", "內部控制", "內部審計", "審計委員會", "獨立董事", "薪酬", "提名", "關聯交易",
    "擔保", "資金佔用", "法律意見", "持續督導", "募集資金", "工作報告", "述職", "履職", "監督", "評估報告",
    "核查報告", "專項", "審計報告", "財務報表及審計報告", "業績承諾", "承諾", "説明", "說明", "致股東", "致非登記",
    "年報資訊披露", "年度報告書", "更正公告", "澄清公告", "補充說明",
]
EXCL_RE = re.compile("|".join(re.escape(x) for x in EXCLUDE_WORDS), re.I)
CANCEL_RE = re.compile(r"^\s*[（(]?\s*取消\s*[-–—－:：]?|標題已被取代")
NOISE_RE = re.compile(
    r"內部控制|內部審計|審計委員會|委員會|獨立董事|述職|履職|監督職責|評估報告|社會責任|可持續|環境、社會|ESG|"
    r"徵集|投票|表決|股東|董事會|董事局|監事|薪酬|提名|關聯交易|財務報表及審計報告|會計師|審計報告|審計機構|"
    r"會計政策|自我評價|專項報告|核查報告|法律意見|保薦|持續督導|募集資金|控股股東|實際控制人|對外擔保|"
    r"擔保|關聯方|資金佔用|專項審計|內部控制評價|內部控制審計|獨立性|盡職調查|內幕信息|內幕消息|"
    r"公司治理|公司章|監事會|戰略|風險管理|合規|反貪|反腐|道德|行為準則|章程|議事規則|制度|信息披露|資訊披露|"
    r"業績承諾|承諾|說明|説明|投資者|分析師|推介|發佈會|發布會|記者會|新聞發布會|業績快報|業績預告|預告|預增|預減|盈利警告|業績預覽|"
    r"摘要|董事會召開|股東週年|股東特別|通函|通知信|代表委任|回條|企業年度報告|月報表|翌日披露|股份購回|償付能力|保費|營運數據|經營數據|銷售數據|銷量|債券|債權人|豁免|上市規則|第三支柱|資本充足率|補充公告"
)
REVISION_RE = re.compile(r"^\s*[（(]?\s*(修改後標題|經修訂標題|修訂版|重新刊發|修訂後標題)\s*[)）]?\s*[-–—－:：]?\s*")
A_PREFIX_RE = re.compile(r"^海外監管公[告安]?\s*[-–—－:：]?\s*")
# Some H-share issuers report quarterly results as unaudited financial datain a
# release whose title says "operating data" (China Mobile / China Telecom) or
# "unaudited financial data" (PICC).  They contain revenue and profit, so they
# are results announcements; ordinary operating statistics (monthly subscribers,
# production, port throughput, parent-only data) must still be excluded below.
FINANCIAL_RESULTS_RE = re.compile(r"主要財務及運營數據|未經審核財務數據")
FINANCIAL_OPERATING_RE = re.compile(r"未經審計.*主要運營數據|主要運營數據.*未經審計")


def norm(s):
    s = html.unescape(s or "")
    s = s.replace("\u00a0", " ").replace("\u3000", " ").replace("\r", " ").replace("\n", " ")
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def cn_int(s):
    if not s:
        return None
    if "十" in s:
        a, b = s.split("十", 1)
        return (CN_NUM.get(a, 1) if a else 1) * 10 + (CN_NUM.get(b, 0) if b else 0)
    return CN_NUM.get(s)


def convert_dates(text):
    def repl(m):
        ys = m.group(1).translate(CN_YEAR_TABLE)
        mo, da = cn_int(m.group(2)), cn_int(m.group(3))
        if ys.isdigit() and len(ys) == 4 and mo and da:
            return f"{ys}年{mo}月{da}日"
        return m.group(0)
    text = re.sub(rf"([{CN_YEAR_CHARS}]{{4}})年([一二三四五六七八九十]{{1,2}})月([一二三四五六七八九十]{{1,3}})日", repl, text)
    def year_repl(m):
        ys = m.group(1).translate(CN_YEAR_TABLE)
        return f"{ys}年" if ys.isdigit() and len(ys) == 4 else m.group(0)
    return re.sub(rf"([{CN_YEAR_CHARS}]{{4}})年", year_repl, text)


def period_from(title, category):
    t = re.sub(r"\s+", "", convert_dates(title))
    kind = None
    year = None
    m = re.search(r"(20\d{2})年(\d{1,2})月(\d{1,2})日", t)
    if m:
        year = int(m.group(1))
        md = (int(m.group(2)), int(m.group(3)))
        kind = {"12-31": "A", "6-30": "H1", "3-31": "Q1", "9-30": "Q3"}.get(f"{md[0]}-{md[1]}")
    if kind is None:
        if re.search(r"中期|半年度|上半年|六個月|6個月", t):
            kind = "H1"
        elif re.search(r"第三季度|三季度|第三季|第3季度|第3季|首3季度|前三季度|九個月|9個月", t):
            kind = "Q3"
        elif re.search(r"第一季度|一季度|第一季|第1季度|第1季|首季度|首季", t):
            kind = "Q1"
        elif re.search(r"年度|年報|全年|年結", t):
            kind = "A"
    if year is None:
        m2 = re.search(r"(20\d{2})", t)
        if m2:
            year = int(m2.group(1))
    if year is None or kind is None:
        return None
    return year, kind


def is_overseas(title, category):
    return title.startswith("海外監管") or "海外監管" in category or bool(re.search(r"A股|A 股", title))


def classify(title, category):
    """Return (nature, source, kind, year) or None.

    nature: 定期报告 / 业绩公告 ; source: H股正式报告 / A股转版 / H股业绩公告 / A股转作业绩报告
    """
    t = norm(title)
    if not t or CANCEL_RE.search(t):
        return None
    # Remove a leading "(修改后标题)" marker but keep a "（更新）" suffix to choose latest.
    b = REVISION_RE.sub("", t).strip()
    if not b:
        return None
    # Quarterly financial results announcements with "operating data" titles.
    # Accept only the explicit unaudited-financial formulations above; a bare
    # "主要運營數據" (e.g. CNOOC production, port throughput) remains operating data.
    if not is_overseas(b, category):
        # Subsidiary results (e.g. PICC P&C / PICC Health) are not the listed
        # group's own periodic reports or results announcements.
        if re.search(r"附屬公司|子公司", b):
            return None
        fin_kind = None
        if FINANCIAL_RESULTS_RE.search(b):
            fin_kind = "ok"
        elif FINANCIAL_OPERATING_RE.search(b) and not is_overseas(b, category):
            fin_kind = "ok"
        if fin_kind:
            p_fin = period_from(b, category)
            if p_fin and p_fin[1] in ("Q1", "Q3"):
                return ("业绩公告", "H股业绩公告", p_fin[1], p_fin[0])
    if EXCL_RE.search(b):
        return None
    p = period_from(b, category)
    if not p:
        return None
    year, kind = p
    if not (YEAR_MIN <= year <= YEAR_MAX):
        return None
    overseas = is_overseas(b, category)
    rest = A_PREFIX_RE.sub("", b).strip() if b.startswith("海外監管") else b
    # ---------- 定期报告 ----------
    if overseas:
        # Full A-share report cross-filed on HKEX (not a results report).
        if re.search(r"業績報告|業績快報", rest):
            return ("业绩公告", "A股转作业绩报告", kind, year)
        if re.search(r"年度報告|年報|半年度報告|中期報告|第一季度報告|一季度報告|第三季度報告|三季度報告|第1季度報告|第3季度報告|第一季報|第三季報|A股報告全文", rest):
            if "業績" in rest and "報告" not in rest.replace("業績", ""):
                return None
            return ("定期报告", "A股转版", kind, year)
        return None
    # H-share periodic reports: annual/interim categories and quarterly-report categories.
    if kind == "A" and re.search(r"年報|年度報告", b) and re.search(r"年報|年度報告|財務報表", category):
        if "中期" in b or "半年度" in b or "季度" in b:
            return None
        return ("定期报告", "H股正式报告", kind, year)
    if kind == "H1" and re.search(r"中期報告|中期業績報告|半年度報告|半年度業績報告", b) and re.search(r"中期|半年度|財務報表", category):
        return ("定期报告", "H股正式报告", kind, year)
    if kind in ("Q1", "Q3") and re.search(r"季度|季報", category) and re.search(r"報告|季報|季度報", b):
        if not re.search(r"業績公告|業績公佈", b):
            return ("定期报告", "H股正式报告", kind, year)
    # ---------- 业绩公告 (results announcements) ----------
    if re.search(r"業績", b) and re.search(r"公告|公佈|報告|初步|年度業績|中期業績|季度業績|全年業績", b):
        if not re.search(r"業績報告書", b):
            return ("业绩公告", "H股业绩公告", kind, year)
    return None


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows, cols):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})


def report_years(asof):
    return range(YEAR_MIN, date.fromisoformat(asof).year + 1)


def main(asof=ASOF):
    years = report_years(asof)
    OUT.mkdir(parents=True, exist_ok=True)
    companies = read_csv(HERE / "companies_h.csv")
    listing = {r["a_code"]: r for r in read_csv(HERE / "listing_dates.csv")}
    all_docs = []
    review = []
    stats = Counter()
    for ci, c in enumerate(companies):
        raw_path = WORK / "raw" / f"{c['stock_id']}.json"
        recs = json.loads(raw_path.read_text(encoding="utf-8")).get("records", [])
        seen_nid = set()
        for r in recs:
            nid = str(r.get("NEWS_ID") or "").strip()
            if nid in seen_nid:
                continue
            seen_nid.add(nid)
            title = norm(r.get("TITLE") or r.get("title_clean") or "")
            cat = norm(r.get("LONG_TEXT") or r.get("SHORT_TEXT") or r.get("category") or "")
            date_iso = r.get("date_time_iso") or ""
            if not date_iso or date_iso[:10] > asof:
                continue
            url = r.get("file_url") or ""
            cls = classify(title, cat)
            if not cls:
                # record report-looking residuals for manual review
                if title and re.search(r"報告|年報|業績|季度|中期", title) and not CANCEL_RE.search(title) and not NOISE_RE.search(title):
                    review.append({"公司": c["a_name"], "H股代码": c["h_code"], "title": title, "date": date_iso[:10], "category": cat, "url": url, "说明": "报告疑似但规则未归类"})
                stats["unclassified_or_ignored"] += 1
                continue
            nature, source, kind, year = cls
            all_docs.append({
                "_ci": ci, "_company": c, "证券代码": c["a_code"], "公司": c["a_name"], "行业": c["industry"], "H股代码": c["h_code"],
                "报告期": f"{year}-{END[kind][0]:02d}-{END[kind][1]:02d}", "报告年度": year, "报告期代码": f"{year}{kind}", "类型": LABEL[kind],
                "文档性质": nature, "来源偏好": source, "title": title, "category": cat, "date": date_iso, "url": url,
                "NEWS_ID": nid, "FILE_INFO": r.get("FILE_INFO", ""),
            })
    # Group by company, period, nature; choose primary and optional results.
    by_key = defaultdict(list)
    for d in all_docs:
        by_key[(d["证券代码"], d["报告期代码"])].append(d)
    selected = []
    for key, docs in by_key.items():
        periodics = [d for d in docs if d["文档性质"] == "定期报告"]
        results = [d for d in docs if d["文档性质"] == "业绩公告"]
        # Periodic: prefer H, then latest; only one.
        h_per = sorted([d for d in periodics if d["来源偏好"] == "H股正式报告"], key=lambda d: d["date"], reverse=True)
        a_per = sorted([d for d in periodics if d["来源偏好"] == "A股转版"], key=lambda d: d["date"], reverse=True)
        chosen_per = h_per[0] if h_per else (a_per[0] if a_per else None)
        # Results: prefer H results; else A-share results report. Choose one primary per period.
        h_res = sorted([d for d in results if d["来源偏好"] == "H股业绩公告"], key=lambda d: d["date"], reverse=True)
        a_res = sorted([d for d in results if d["来源偏好"] == "A股转作业绩报告"], key=lambda d: d["date"], reverse=True)
        chosen_res = h_res[0] if h_res else (a_res[0] if a_res else None)
        for d in docs:
            d["_selected"] = ""
            d["_filename"] = ""
        if chosen_per:
            chosen_per["_filename"] = f"港交所{chosen_per['类型']}.pdf"
            chosen_per["_selected"] = "定期报告-H" if chosen_per["来源偏好"] == "H股正式报告" else "定期报告-A转版"
            selected.append(chosen_per)
        if chosen_res:
            suffix = "业绩公告" if chosen_res["来源偏好"] == "H股业绩公告" else "业绩报告"
            chosen_res["_filename"] = f"港交所{chosen_res['类型']}{suffix}.pdf"
            chosen_res["_selected"] = "业绩公告-H" if chosen_res["来源偏好"] == "H股业绩公告" else "业绩公告-A转版"
            selected.append(chosen_res)
        # audit other candidates
        for d in docs:
            if d not in selected:
                review.append({"公司": d["公司"], "H股代码": d["H股代码"], "title": d["title"], "date": d["date"][:10], "category": d["category"], "url": d["url"], "说明": f"备选未下载（{d['文档性质']}/{d['来源偏好']}），已有更优或同口径版本"})
    # order + uniqueness per year folder
    order = {c["a_code"]: i for i, c in enumerate(companies)}
    selected.sort(key=lambda d: (order.get(d["证券代码"], 99), d["date"], d["报告期代码"], d["_filename"]))
    used = Counter()
    for d in selected:
        key = (d["证券代码"], d["报告年度"], d["_filename"])
        used[key] += 1
        if used[key] > 1:
            stem = d["_filename"][:-4]
            d["_filename"] = f"{stem}_{used[key]}.pdf"
    cand_cols = ["证券代码", "公司", "行业", "H股代码", "报告期", "类型", "文档性质", "来源偏好", "title", "date", "url", "category", "NEWS_ID", "FILE_INFO", "_filename", "_selected"]
    out_rows = []
    for d in selected:
        r = dict(d)
        r["建议文件名"] = d["_filename"]
        r["下载"] = "否" if d["_selected"] == "定期报告-A转版" else "是"
        r["说明"] = "A股转版全文，同目录已有 A 股报告，不重复下载" if d["_selected"] == "定期报告-A转版" else d["_selected"]
        out_rows.append(r)
    write_csv(OUT / "港交所报告候选.csv", out_rows, cand_cols + ["建议文件名", "下载", "说明"])

    # Availability matrix per company/period
    by_cp = defaultdict(list)
    for d in all_docs:
        by_cp[(d["证券代码"], d["报告期代码"])].append(d)
    matrix = []
    for c in companies:
        for year in years:
            for kind, label in KINDS:
                code = f"{year}{kind}"
                docs = by_cp.get((c["a_code"], code), [])
                per = [d for d in docs if d["文档性质"] == "定期报告"]
                res = [d for d in docs if d["文档性质"] == "业绩公告"]
                hper = [d for d in per if d["来源偏好"] == "H股正式报告"]
                aper = [d for d in per if d["来源偏好"] == "A股转版"]
                hres = [d for d in res if d["来源偏好"] == "H股业绩公告"]
                ares = [d for d in res if d["来源偏好"] == "A股转作业绩报告"]
                if hper:
                    status = "已发-定期报告"; source = "H股正式报告"; nper = len(hper)
                elif aper:
                    status = "已发-定期报告"; source = "A股转版（同A股文件）"; nper = len(aper)
                elif hres or ares:
                    status = "已发-仅业绩公告"; source = "H股业绩公告" if hres else "A股转作业绩报告"; nper = 0
                else:
                    status = "未发/未检索到"; source = ""; nper = 0
                end = date(year, *END[kind])
                hd = listing[c["a_code"]]["h_listing_date"]
                if status == "未发/未检索到":
                    if end.isoformat() >= asof:
                        reason = "尚未到披露期"
                    elif date.fromisoformat(hd) and end < date.fromisoformat(hd):
                        reason = f"H股上市前（H股{hd}上市）"
                    else:
                        reason = "上市后未检索到定期报告或业绩公告"
                else:
                    reason = ""
                matrix.append({"证券代码": c["a_code"], "公司": c["a_name"], "H股代码": c["h_code"], "报告期": code, "报告期代码": code, "报告期截止日": end.isoformat(),
                               "状态": status, "来源偏好": source, "定期报告候选数": len(per), "业绩公告候选数": len(res), "原因说明": reason, "H股上市日": hd})
    write_csv(OUT / "港股报告可得性矩阵.csv", matrix, ["证券代码", "公司", "H股代码", "报告期", "报告期截止日", "状态", "来源偏好", "定期报告候选数", "业绩公告候选数", "原因说明", "H股上市日"])
    write_csv(OUT / "修正与复核.csv", review, ["公司", "H股代码", "title", "date", "category", "url", "说明"])

    print("candidates:", len(out_rows), "to download:", sum(1 for x in out_rows if x["下载"] == "是"))
    print("selected counts:", Counter((x["文档性质"], x["来源偏好"]) for x in out_rows))
    print("matrix:", Counter(x["状态"] for x in matrix))
    print("review rows:", len(review), Counter(x["说明"][:20] for x in review).most_common(8))
    print("missing after H-listing:", Counter(x["公司"] for x in matrix if x["状态"] == "未发/未检索到" and x["原因说明"] == "上市后未检索到定期报告或业绩公告"))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asof", default=ASOF)
    main(parser.parse_args().asof)
