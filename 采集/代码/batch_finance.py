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
DATA = PROJECT.parent / "数据"
ARCHIVE = PROJECT.parents[1] / "财报"
MANIFEST = DATA / "采集清单.csv"
VERIFICATION_DIR = "数据核验"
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
    # The canonical manifest is shared with valuation/archive tools and stores
    # paths relative to the repository root.  For a separate output directory
    # keep them relative to that directory instead.
    manifest_base = ARCHIVE.parent if root.resolve() == ARCHIVE.resolve() else root
    summary = []
    for company in companies:
        for year in years:
            for kind, (_, suffix, _) in PERIODS.items():
                stamp = f"{year}-{suffix}"
                record = reports.get((company.symbol, year, kind), {})
                pdf = company.year_folder(root, year) / (kind + ".pdf")
                if record.get("downloaded") is False:
                    status = "下载失败"
                elif is_pdf(pdf):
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
                    "来源": record.get("url"),
                    "文件": str(pdf.resolve().relative_to(manifest_base.resolve())) if status == "已下载" else None,
                })
    finance.write_csv(root / "采集清单.csv", tuple(summary[0]), summary)
    error_fields = ("证券代码", "报告期", "报告类型", "阶段", "错误")
    if errors or (root / "请求错误.csv").exists():
        finance.write_csv(root / "请求错误.csv", error_fields, errors)
    return sum(row["PDF状态"] == "已下载" for row in summary)


def parse_args(argv=None, today=None):
    """Parse batch options and resolve the default end year at runtime."""
    today = today or datetime.now(CLOCK).date()
    parser = argparse.ArgumentParser(description="按行业/公司/年份批量归档 A 股财报 PDF，生成公司环比、同比和行业对比 Excel。")
    parser.add_argument("--companies", type=Path, default=DATA / "companies.csv", help="UTF-8 CSV，包含代码、公司、行业")
    parser.add_argument("--start-year", type=int, default=finance.MIN_YEAR)
    parser.add_argument("--end-year", type=int, default=None, help="结束年，默认当前年份")
    parser.add_argument("--output", type=Path, default=ARCHIVE, help="输出目录，默认项目财报目录")
    parser.add_argument("--cache-dir", type=Path, default=DATA / "采集缓存")
    parser.add_argument("--finance-cache", type=Path, help="复用已有采集程序的缓存目录")
    parser.add_argument("--reuse-root", type=Path, help="已有财报根目录，用于按行业/公司/年份或旧布局复制已核对的 PDF")
    parser.add_argument("--reuse-index", type=Path, help="已下载 PDF 的公告索引 JSON，配合 --reuse-root")
    parser.add_argument("--pdf-workers", type=int, default=5)
    parser.add_argument("--announcement-delay", type=float, default=1.55, help="公告请求间隔秒数")
    parser.add_argument("--direct", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument(
        "--missing-whitelist", type=Path, default=finance.DEFAULT_MISSING_WHITELIST,
        help="缺失报表白名单 CSV；未列入的缺失报告期会阻止发布",
    )
    parser.add_argument("--allow-partial-overwrite", action="store_true",
                        help="允许局部范围覆盖已有输出目录；会覆盖全期清单和比较工作簿，通常仅用于测试")
    parser.add_argument("--node-bin", type=Path)
    parser.add_argument("--node-modules", type=Path)
    args = parser.parse_args(argv)
    try:
        years = finance.resolve_year_range(args.start_year, args.end_year, today)
    except ValueError as exc:
        parser.error(str(exc))
    args.end_year = years[-1]
    if not 1 <= args.pdf_workers <= 8 or not math.isfinite(args.announcement_delay) or args.announcement_delay < 0:
        parser.error("PDF 下载线程数须在 1 至 8 之间，公告请求间隔须为非负有限数字。")
    return args, today, years


def is_full_scope(companies, years, today, reference=None):
    """Return whether the run covers every configured company and year to date."""
    if years != list(range(finance.MIN_YEAR, today.year + 1)):
        return False
    reference = read_companies(DATA / "companies.csv") if reference is None else reference
    return {(company.symbol, company.sector, company.name) for company in companies} == {
        (company.symbol, company.sector, company.name) for company in reference
    }


def ensure_safe_output(root, full_scope, allow_partial_overwrite=False):
    """Refuse a scoped run against an existing archive that holds broader outputs."""
    if full_scope:
        return
    if root.exists() and not root.is_dir():
        raise ValueError(f"输出路径不是目录：{root}")
    if root.is_dir() and any(root.iterdir()) and not allow_partial_overwrite:
        raise ValueError(
            "局部范围运行不得写入已有输出目录，以免覆盖全期采集清单及行业对比、逐年同比工作簿。"
            "请将 --output 指向全新的独立目录；确需覆盖时显式加 --allow-partial-overwrite。"
        )


def persist_verification(data_dir, years, root):
    """Copy per-year finance verification CSVs out of the temporary stage."""
    sources = [(year, data_dir / str(year) / "数据核验.csv") for year in years]
    missing = [str(source) for _, source in sources if not source.is_file()]
    if missing:
        raise ValueError("缺少财务核验文件：" + "、".join(missing))
    destination = root / VERIFICATION_DIR
    written = []
    for year, source in sources:
        target = destination / f"{year}.csv"
        with finance.atomic_path(target) as temporary:
            shutil.copyfile(source, temporary)
        written.append(target)
    return written


def sync_manifest(root, manifest=None, archive=None):
    """Publish the archive manifest to the canonical data directory when root is the archive."""
    manifest = MANIFEST if manifest is None else manifest
    archive = ARCHIVE if archive is None else archive
    if root.resolve() != archive.resolve():
        return False
    source = root / "采集清单.csv"
    if not source.is_file():
        raise ValueError(f"输出目录缺少采集清单，无法同步：{source}")
    with finance.atomic_path(manifest) as temporary:
        shutil.copyfile(source, temporary)
    LOG.info("已同步正式采集清单：%s", manifest)
    return True


def main(argv=None):
    args, today, years = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        companies = read_companies(args.companies)
        root = args.output.resolve()
        full_scope = is_full_scope(companies, years, today)
        ensure_safe_output(root, full_scope, args.allow_partial_overwrite)
        node_bin, node_modules = node_runtime(args.node_bin, args.node_modules)
        cache = args.cache_dir.resolve()
        finance_cache = args.finance_cache or cache / "finance"
        reuse_index = args.reuse_index
        if reuse_index is None and (cache / "announcements.json").is_file():
            reuse_index = cache / "announcements.json"
        args.output.mkdir(parents=True, exist_ok=True)
        LOG.info("批量处理 %d 家公司，报告期 %d–%d。", len(companies), years[0], years[-1])
        with TemporaryDirectory(prefix="ashare-excel-") as temp:
            stage = Path(temp)
            opts = Namespace(
                direct=args.direct, cache_dir=finance_cache, refresh=args.refresh, delay=0.2, period="all",
                output=stage / "csv", start_year=years[0], end_year=years[-1], all=False,
                missing_whitelist=args.missing_whitelist,
            )
            with ThreadPoolExecutor(max_workers=2) as pool:
                pdf = pool.submit(
                    collect_reports, companies, root, cache / "cninfo", years[0], years[-1], today, args.direct,
                    args.announcement_delay, args.pdf_workers, args.reuse_root, reuse_index, args.refresh,
                )
                data_status = finance.run(opts, sorted(company.symbol for company in companies), today)
                announcements, errors = pdf.result()
            update_announcement_index(cache / "announcements.json", announcements)
            if data_status != 0:
                if data_status == 3:
                    LOG.error("财务采集发现未列入白名单的缺失报告期（状态码 3），已停止发布清单、工作簿和正式采集清单。")
                else:
                    LOG.error("财务采集失败（状态码 %s），已停止发布清单和工作簿。", data_status)
                return data_status
            workbook_data = create_inputs(companies, years, opts.output, finance_cache, announcements, today)
            save_json(stage / "excel_inputs.json", workbook_data)
            exported = stage / "workbooks"
            run_builder(PROJECT / "batch_workbooks.mjs", node_bin, node_modules, stage, exported)
            links = json.loads((stage / "workbook_links.json").read_text(encoding="utf-8"))
            for index, (file, link_data) in enumerate(links.items(), 1):
                generated = Path(file)
                publish_workbook(generated, root / generated.relative_to(exported), link_data)
                if index % 100 == 0:
                    LOG.info("已校验并归档 %d 个 Excel。", index)
            # Publish metadata only after the builder and every workbook succeeded:
            # a Node/Excel failure must not leave a new manifest pointing at old workbooks.
            persist_verification(opts.output, years, root)
            pdf_count = report_summary(companies, years, root, announcements, errors, workbook_data, today)
            if full_scope:
                if not sync_manifest(root):
                    LOG.info("输出目录不是默认财报目录：未同步正式采集清单，文件路径相对于该输出目录。")
            else:
                LOG.info("局部范围运行：未同步正式采集清单，未覆盖的跨期工作簿仍是此前生成的结果。")
        LOG.info("财务核验 CSV：%s", (root / VERIFICATION_DIR).resolve())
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
