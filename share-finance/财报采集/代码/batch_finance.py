"""Batch A-share PDF archives, company workbooks, and industry comparisons."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import logging
import math
import os
import shutil
import subprocess
import sys
from argparse import Namespace
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import ashare_finance as finance
from batch_reports import CLOCK, PERIODS, collect_reports, is_pdf, read_companies, save_json, update_announcement_index
from batch_xlsx import publish_workbook


PROJECT = Path(__file__).resolve().parent
DATA = PROJECT.parents[1] / "数据"
LOG = logging.getLogger(__name__)


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def value(raw):
    result = finance.number(raw)
    return float(result) if result is not None else None


def create_inputs(companies, years, data_dir, finance_cache, announcements, today):
    targets = {
        company.symbol: {
            "symbol": company.symbol, "name": company.name, "sector": company.sector,
            "periods": {}, "checks": {}, "details": {},
        }
        for company in companies
    }
    for year in years:
        folder = data_dir / str(year)
        for row in csv_rows(folder / "财务分析.csv"):
            targets[row["证券代码"]]["periods"][row["报告期"]] = {
                "values": {key: value(row[key]) for key in finance.AMOUNTS}, "status": row["报表状态"],
            }
        for row in csv_rows(folder / "数据核验.csv"):
            record = [
                row["报告期"], row["报表"], row["科目"], value(row["同花顺金额"]),
                value(row["东方财富金额"]), value(row["差额(同花顺减东方财富)"]), row["核验状态"],
            ]
            targets[row["证券代码"]]["checks"].setdefault(year, []).append(record)
        for table in finance.TABLES:
            for row in csv_rows(folder / f"{table}.csv"):
                company_year = targets[row["SECUCODE"]]["details"].setdefault(year, {})
                company_year.setdefault(table, {})[row["REPORT_DATE"][:10]] = {
                    key[4:]: value(raw) for key, raw in row.items() if key.startswith("THS_") and raw
                }

    baseline = years[0] - 1
    primary_dates = {f"{baseline}-12-31", f"{baseline}-09-30"}
    for symbol, company in targets.items():
        for period in primary_dates:
            company["periods"][period] = {"values": {}, "status": "基准期"}
        for table, kind in finance.THS_TABLES.items():
            cache = finance_cache / "ths" / f"{symbol}-{kind}.json.gz"
            if not cache.exists():
                continue
            with gzip.open(cache, "rt", encoding="utf-8") as stream:
                for row in json.load(stream):
                    period = row["REPORT_DATE"]
                    if period in primary_dates:
                        for label, (owner, field) in finance.AMOUNTS.items():
                            if owner == table:
                                company["periods"][period]["values"][label] = value(
                                    row.get("THS_" + finance.THS_FIELDS[field])
                                )
        for period in primary_dates:
            if all(amount is None for amount in company["periods"][period]["values"].values()):
                company["periods"][period]["status"] = "基准期缺少报表"
    return {
        "companies": list(targets.values()), "years": years, "today": today.isoformat(),
        "announcements": announcements,
        "sourceFields": {finance.THS_FIELDS[field]: label for label, (_, field) in finance.AMOUNTS.items()},
    }


def node_runtime(node_bin, node_modules):
    bundles = []
    if sys.platform == "win32" and (node_bin is None or node_modules is None):
        try:
            packages = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command",
                 "(Get-AppxPackage -Name 'OpenAI.CodexPrimaryRuntime*' | Sort-Object Version -Descending).InstallLocation"],
                capture_output=True, text=True, timeout=15, check=True,
            )
            bundles = [Path(line.strip()) for line in packages.stdout.splitlines() if line.strip()]
        except (OSError, subprocess.SubprocessError):
            pass
    for bundle in bundles:
        node_dir = bundle / "dependencies" / "node"
        if (node_dir / "node_modules" / "@oai" / "artifact-tool").is_dir():
            node_bin = node_bin or node_dir / "bin" / "node.exe"
            node_modules = node_modules or node_dir / "node_modules"
            break
    if node_bin is None:
        node_bin = shutil.which("node")
    if node_modules is None:
        node_modules = next(
            (folder for folder in (PROJECT / "node_modules", PROJECT.parents[1] / "node_modules")
             if (folder / "@oai" / "artifact-tool").is_dir()),
            None,
        )
    if not node_bin or not node_modules or not (node_modules / "@oai" / "artifact-tool").is_dir():
        raise ValueError("找不到 Excel 生成环境。请提供 --node-bin 和含 @oai/artifact-tool 的 --node-modules。")
    return node_bin, node_modules.resolve()


def run_builder(builder, node_bin, node_modules, stage, export):
    with TemporaryDirectory(prefix="ashare-node-") as temp:
        runtime = Path(temp)
        link = runtime / "node_modules"
        if sys.platform == "win32":
            environment = {**os.environ, "ASHARE_NODE_LINK": str(link), "ASHARE_NODE_TARGET": str(node_modules)}
            subprocess.run([
                "powershell.exe", "-NoProfile", "-Command",
                "New-Item -ItemType Junction -Path $env:ASHARE_NODE_LINK -Target $env:ASHARE_NODE_TARGET | Out-Null",
            ], env=environment, check=True)
        else:
            link.symlink_to(node_modules, target_is_directory=True)
        try:
            script = runtime / "build_workbooks.mjs"
            shutil.copyfile(builder, script)
            command = [str(node_bin), "--expose-gc", str(script), str(stage), str(export)]
            tail = deque(maxlen=12)
            with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, encoding="utf-8", errors="replace") as process:
                for line in process.stdout:
                    line = line.rstrip()
                    tail.append(line)
                    if line.startswith(("已生成 ", "共生成 ")):
                        LOG.info("%s", line)
                if process.wait():
                    raise ValueError("Excel 生成失败。\n" + "\n".join(tail))
        finally:
            if sys.platform == "win32":
                link.rmdir()
            else:
                link.unlink()


def report_summary(companies, years, root, announcements, errors, input_data, today):
    reports = {(row["symbol"], row["year"], row["period"]): row for row in announcements}
    periods = {row["symbol"]: row["periods"] for row in input_data["companies"]}
    summary = []
    for company in companies:
        for year in years:
            for kind, (_, suffix, _) in PERIODS.items():
                stamp = f"{year}-{suffix}"
                record = reports.get((company.symbol, year, kind), {})
                pdf = company.folder(root) / str(year) / (kind + ".pdf")
                if is_pdf(pdf):
                    status = "已下载"
                elif stamp > today.isoformat():
                    status = "报告期未结束"
                elif record:
                    status = "下载失败"
                else:
                    status = "未检索到A股公告"
                summary.append({
                    "行业": company.sector, "证券代码": company.symbol, "公司": company.name,
                    "报告期": stamp, "报告类型": kind, "PDF状态": status,
                    "同花顺状态": periods[company.symbol][stamp]["status"],
                    "披露日期": record.get("published"), "公告标题": record.get("title"),
                    "来源": record.get("url"), "文件": str(pdf.relative_to(root)) if status == "已下载" else None,
                })
    finance.write_csv(root / "采集清单.csv", tuple(summary[0]), summary)
    error_fields = ("证券代码", "报告期", "报告类型", "阶段", "错误")
    if errors or (root / "请求错误.csv").exists():
        finance.write_csv(root / "请求错误.csv", error_fields, errors)
    return sum(row["PDF状态"] == "已下载" for row in summary)


def main(argv=None):
    parser = argparse.ArgumentParser(description="按行业批量归档 A 股财报 PDF，生成公司环比、同比和行业对比 Excel。")
    parser.add_argument("--companies", type=Path, default=DATA / "companies.csv", help="UTF-8 CSV，包含代码、公司、行业")
    parser.add_argument("--start-year", type=int, default=2016)
    parser.add_argument("--end-year", type=int, default=2026)
    parser.add_argument("--output", type=Path, default=Path("行业财报"))
    parser.add_argument("--cache-dir", type=Path, default=DATA / "采集缓存")
    parser.add_argument("--finance-cache", type=Path, help="复用已有采集程序的缓存目录")
    parser.add_argument("--reuse-root", type=Path, help="已下载的公司根目录，用于复制已核对的 PDF")
    parser.add_argument("--reuse-index", type=Path, help="已下载 PDF 的公告索引 JSON，配合 --reuse-root")
    parser.add_argument("--pdf-workers", type=int, default=5)
    parser.add_argument("--announcement-delay", type=float, default=1.55, help="公告请求间隔秒数")
    parser.add_argument("--direct", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--node-bin", type=Path)
    parser.add_argument("--node-modules", type=Path)
    args = parser.parse_args(argv)
    if not 2016 <= args.start_year <= args.end_year <= 2026:
        parser.error("请提供 2016 至 2026 年的有效区间。")
    if not 1 <= args.pdf_workers <= 8 or not math.isfinite(args.announcement_delay) or args.announcement_delay < 0:
        parser.error("PDF 下载线程数须在 1 至 8 之间，公告请求间隔须为非负有限数字。")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        companies = read_companies(args.companies)
        node_bin, node_modules = node_runtime(args.node_bin, args.node_modules)
        today = datetime.now(CLOCK).date()
        years = list(range(args.start_year, args.end_year + 1))
        root = args.output.resolve()
        cache = args.cache_dir.resolve()
        finance_cache = args.finance_cache or cache / "finance"
        reuse_index = args.reuse_index
        if reuse_index is None and not args.refresh and (cache / "announcements.json").is_file():
            reuse_index = cache / "announcements.json"
        args.output.mkdir(parents=True, exist_ok=True)
        LOG.info("批量处理 %d 家公司，报告期 %d–%d。", len(companies), years[0], years[-1])
        with TemporaryDirectory(prefix="ashare-excel-") as temp:
            stage = Path(temp)
            opts = Namespace(
                direct=args.direct, cache_dir=finance_cache, refresh=args.refresh, delay=0.2, period="all",
                output=stage / "csv", start_year=years[0], end_year=years[-1], all=False,
            )
            with ThreadPoolExecutor(max_workers=2) as pool:
                pdf = pool.submit(
                    collect_reports, companies, root, cache / "cninfo", years[0], years[-1], today, args.direct,
                    args.announcement_delay, args.pdf_workers, args.reuse_root, reuse_index, args.refresh,
                )
                data_status = finance.run(opts, sorted(company.symbol for company in companies), today)
                announcements, errors = pdf.result()
            update_announcement_index(cache / "announcements.json", announcements)
            if data_status == 1:
                errors.append({"阶段": "财务数据", "错误": "部分同花顺或东方财富请求失败，详见财务采集概况。"})
            workbook_data = create_inputs(companies, years, opts.output, finance_cache, announcements, today)
            pdf_count = report_summary(companies, years, root, announcements, errors, workbook_data, today)
            save_json(stage / "excel_inputs.json", workbook_data)
            exported = stage / "workbooks"
            run_builder(PROJECT / "batch_workbooks.mjs", node_bin, node_modules, stage, exported)
            links = json.loads((stage / "workbook_links.json").read_text(encoding="utf-8"))
            for index, (file, link_data) in enumerate(links.items(), 1):
                generated = Path(file)
                publish_workbook(generated, root / generated.relative_to(exported), link_data)
                if index % 100 == 0:
                    LOG.info("已校验并归档 %d 个 Excel。", index)
        LOG.info("完成。%d 份 PDF，%d 个 Excel，输出 %s", pdf_count, len(links), root)
        return 1 if errors else 0
    except (OSError, ValueError, subprocess.SubprocessError, finance.SourceError) as exc:
        LOG.error("%s", exc)
        return 1
    except KeyboardInterrupt:
        LOG.warning("采集中断。再次运行可继续使用已下载的 PDF 和缓存。")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
