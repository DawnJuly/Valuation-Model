"""Build the formal HK report manifest from the verified download log."""
from __future__ import annotations

import csv
import pathlib
import shutil

HERE = pathlib.Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
WORK = PROJECT / "采集" / "数据" / "采集缓存" / "hk_reports"
LOG = WORK / "download_log.csv"
CAND = WORK / "out" / "港交所报告候选.csv"
MATRIX = WORK / "out" / "港股报告可得性矩阵.csv"
OUT = PROJECT / "采集" / "数据" / "港股采集清单.csv"
MATRIX_OUT = PROJECT / "采集" / "数据" / "港股报告可得性矩阵.csv"

FIELDS = [
    "证券代码", "公司", "港股代码", "报告期", "报告类型", "文件名",
    "披露日期", "公告标题", "来源", "文档类型", "本地文件",
    "字节数", "页数", "sha256", "来源偏好", "公告编号", "备注",
]


def main():
    if not LOG.is_file():
        raise SystemExit("download_log.csv does not exist yet")
    with LOG.open(encoding="utf-8-sig", newline="") as handle:
        log = list(csv.DictReader(handle))
    bad = [r for r in log if r.get("状态") in ("下载失败", "落盘失败")]
    if bad:
        raise SystemExit(f"{len(bad)} downloads failed; fix before building manifest")
    rows = []
    for record in log:
        filename = record["建议文件名"]
        local = record.get("本地文件", "")
        path = PROJECT / local if local else None
        if path is None or not path.is_file():
            raise SystemExit(f"missing archive file: {filename} {local}")
        if path.name != filename:
            raise SystemExit(f"filename mismatch: {filename} != {path.name}")
        nature = record.get("文档性质", "")
        doc_type = "定期报告" if nature == "定期报告" else "业绩公告"
        hk_code = str(record.get("H股代码", "")).strip()
        if hk_code and not hk_code.endswith(".HK"):
            hk_code = f"{hk_code}.HK"
        rows.append({
            "证券代码": record["证券代码"],
            "公司": record["公司"],
            "港股代码": hk_code,
            "报告期": record["报告期"],
            "报告类型": record["报告类型"],
            "文件名": filename,
            "披露日期": (record.get("date") or "")[:10],
            "公告标题": record.get("title", ""),
            "来源": record.get("url", ""),
            "文档类型": doc_type,
            "本地文件": local,
            "字节数": record.get("字节数", ""),
            "页数": record.get("页数", ""),
            "sha256": record.get("sha256", ""),
            "来源偏好": record.get("来源偏好", ""),
            "公告编号": record.get("NEWS_ID", ""),
            "备注": "A股转作业绩报告" if record.get("来源偏好") == "A股转作业绩报告" else "",
        })
    rows.sort(key=lambda r: (r["证券代码"], r["报告期"], r["报告类型"], r["文件名"]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    if MATRIX.is_file():
        shutil.copy2(MATRIX, MATRIX_OUT)
    print(f"manifest rows={len(rows)} output={OUT}")
    print(f"matrix copied={MATRIX_OUT if MATRIX.is_file() else 'missing'}")


if __name__ == "__main__":
    main()
