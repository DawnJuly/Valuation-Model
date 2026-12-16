"""Rebuild business-track comparisons from Tonghuashun earnings and Eastmoney checks."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from refresh_prices import ago, update_prices_and_scores


PACKAGE = Path(__file__).resolve().parents[1]
EMPTY = ["", "", None, "", None]


def build_tracks(data, config, primary, secondary):
    annual_day = data["periods"]["leader_annual"]
    ttm_day = data["periods"]["leader_ttm"]
    prior_day = ago(date.fromisoformat(ttm_day), 1).isoformat()
    old_leaders = data["leaders"]
    leaders = {}
    members = {}
    for name, scope in config["tracks"].items():
        rows = []
        for code, company in sorted(scope["peers"].items()):
            amounts = primary.get(code, {})
            annual, prior, current = (amounts.get(period) for period in (annual_day, prior_day, ttm_day))
            ttm = annual + current - prior if None not in (annual, prior, current) else None
            eastmoney = secondary.get(code[:6], {}).get("DEDUCT_PARENT_NETPROFIT")
            rows.append({
                "code": code, "name": company,
                **{key: value / 1e8 if value is not None else None for key, value in
                   zip(("annual", "prior", "current", "ttm", "eastmoney"), (annual, prior, current, ttm, eastmoney))},
                "source": f"https://basic.10jqka.com.cn/{code[:6]}/finance.html",
            })
        ranked = sorted((row for row in rows if row["annual"] is not None),
                        key=lambda row: (-row["annual"], row["code"]))
        top = ranked[:2]
        packed = [[r["code"], r["name"], r["annual"], "同花顺", r["eastmoney"]] for r in top]
        first, second = (packed + [EMPTY, EMPTY])[:2]
        ttm_first, ttm_second = ([r["ttm"] for r in top] + [None, None])[:2]
        rivals = [r for r in rows if r["code"] != first[0] and r["ttm"] is not None]
        rival = max(rivals, key=lambda r: (r["ttm"], r["code"]), default={})
        prior_note = old_leaders.get(name, {})
        leaders[name] = {
            "first": first, "second": second, "sample": len(ranked), "candidate_count": len(rows),
            "ttm_count": sum(row["ttm"] is not None for row in rows),
            "ttm_first": ttm_first, "ttm_second": ttm_second, "ttm_rival": rival.get("ttm"),
            "ttm_rival_name": rival.get("name"), "ttm_period": ttm_day,
            "scope": f'{scope["scope"]}。同花顺分类为{scope["ths_class"]}。候选 {len(rows)} 家',
            "classification_url": scope["source"],
            "quality_note": scope.get("quality_note", prior_note.get("quality_note")),
            "quality_url": scope.get("quality_url", prior_note.get("quality_url")),
            "hold": bool(scope.get("hold")),
        }
        members[name] = rows
    for stock in data["stocks"]:
        track = config["mapping"][stock["code"]]
        if stock["code"] not in config["tracks"][track]["peers"]:
            raise ValueError(f'{stock["code"]} 缺少在 {track} 的同行记录')
        stock.setdefault("valuation_track", stock["track"])
        stock["track"] = track
    data["leaders"] = leaders
    data["leader_members"] = members
    data.pop("chemical_track_verification", None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=PACKAGE / "数据/model.json")
    parser.add_argument("--peer-input", type=Path, help="已有的同花顺扣非数据；省略时在线获取")
    parser.add_argument("--direct", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    def load(path):
        return json.loads(path.read_text(encoding="utf-8"))

    data = load(args.snapshot)
    config = load(PACKAGE / "数据/细分赛道同行池.json")
    secondary = load(PACKAGE / f'数据/同行扣非年报-{data["periods"]["leader_annual"][:4]}.json')
    if args.peer_input:
        primary = load(args.peer_input)
    else:
        from fetch_ths_inputs import peer_profits

        codes = sorted({code for track in config["tracks"].values() for code in track["peers"]})
        with ThreadPoolExecutor(max_workers=8) as pool:
            primary = dict(zip(codes, pool.map(lambda code: peer_profits(code, args.direct), codes)))
        if not any(primary.values()):
            parser.error("同花顺未返回扣非数据，保留现有模型")
    build_tracks(data, config, primary, secondary)
    update_prices_and_scores(data, ago(date.fromisoformat(data["asof"]), 5).isoformat())
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
