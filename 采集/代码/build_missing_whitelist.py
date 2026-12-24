"""Build the reviewed exception list for incomplete THS statements.

Only rows that are already at their disclosure deadline can be whitelisted.
The registry is an explicit exception to the publish gate; it does not mark a
report period as complete and does not alter the collection manifest.
"""
from __future__ import annotations

import csv
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "采集" / "数据"
MANIFEST = DATA / "采集清单.csv"
SUPPLEMENT = DATA / "上市前报告补查.csv"
MISSING_BALANCE = DATA / "缺资产负债表历史报告期补查.csv"
TARGET = DATA / "报表缺失白名单.csv"

FIELDS = ["证券代码", "公司", "报告期", "缺少报表", "原因", "依据"]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def build_rows() -> list[dict[str, str]]:
    manifest = read_csv(MANIFEST)
    supplement = {
        (row["证券代码"], row["报告期"]): row for row in read_csv(SUPPLEMENT)
    }
    missing_balance = {
        (row["证券代码"], row["报告期"]): row for row in read_csv(MISSING_BALANCE)
    }
    rows: list[dict[str, str]] = []
    for item in manifest:
        key = (item["证券代码"], item["报告期"])
        if item["同花顺状态"] == "未查到报表":
            audit = supplement.get(key)
            if audit is None:
                raise SystemExit(f"supplement row missing: {key}")
            status = audit["核验状态"]
            local = audit["本地文件"].replace("\\", "/")
            if status == "已核验-定期报告（三表）":
                basis = f"港交所定期报告原件已核验，含三张主表；原件：{local}"
            elif status == "已核验-经营公告（非三表）":
                basis = f"仅取得季度经营公告（经营数据，非三表）；原件：{local}"
            elif status == "已核验-招股书（仅分季收入）":
                basis = f"招股书仅披露分季主营业务收入，不含季度三表；原件：{local}"
            elif status == "已核验-同期比较（2/3表）":
                basis = f"次年同季报告仅列示利润表、现金流量表同期数，缺期末资产负债表；原件：{local}"
            elif status == "未取得原件（仅子公司公告）":
                basis = "同花顺未收录；公告实为子公司人保财险（2328）财务数据，非集团合并口径，不纳入；详见上市前报告补查说明"
            elif status == "未取得原件（有比较数据线索）":
                basis = (
                    "同花顺未收录；无独立季报原件，仅次年一季度业绩公告的2017Q1比较数；"
                    "比较数据线索（非三表）已归档：财报/港口/601298青岛港/2018/港交所一季报比较数据线索.pdf"
                )
            elif status == "未取得原件（未检索到披露）":
                basis = "同花顺未收录；公开渠道未检索到该期独立三表；详见上市前报告补查说明"
            else:
                raise SystemExit(f"unknown audit status: {status!r} for {key}")
            rows.append(
                {
                    "证券代码": item["证券代码"],
                    "公司": item["公司"],
                    "报告期": item["报告期"],
                    "缺少报表": "资产负债表、利润表、现金流量表",
                    "原因": "上市前历史期间，同花顺未收录三表",
                    "依据": basis,
                }
            )
        elif item["同花顺状态"] == "缺少报表":
            audit = missing_balance.get(key)
            if audit is None:
                raise SystemExit(f"missing-balance row missing: {key}")
            conclusion = audit["结论"]
            archived = audit["归档文件"].replace("\\", "/")
            if conclusion == "已补齐三表":
                basis = (
                    "港交所定期报告原件含完整合并三表（IFRS、百万元）；"
                    f"原件：{archived}；不并入同花顺A股金额"
                )
            elif conclusion.startswith("部分可得"):
                basis = (
                    "仅2018Q1业绩公告主要财务数据摘要，非完整三表；该公告同时含2017Q1比较数；"
                    f"比较数据线索已归档：{archived}"
                )
            elif conclusion.startswith("仅子公司三表"):
                basis = "公告仅列人保财险、人保健康子公司个别报表，非集团合并口径，不纳入"
            else:
                basis = "同花顺缓存仅有利润表、现金流量表；公开渠道未取得目标期完整三表，详见《缺资产负债表历史报告期补查说明》"
            rows.append(
                {
                    "证券代码": item["证券代码"],
                    "公司": item["公司"],
                    "报告期": item["报告期"],
                    "缺少报表": "资产负债表",
                    "原因": "上市前历史期间，同花顺缺资产负债表",
                    "依据": basis,
                }
            )
    rows.sort(key=lambda row: (row["证券代码"], row["报告期"]))
    return rows


def main() -> None:
    rows = build_rows()
    with TARGET.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {TARGET} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
