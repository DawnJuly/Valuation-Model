"""Batch A-share PDF archives, company workbooks, and industry comparisons."""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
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
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import ashare_finance as finance
from batch_reports import (CLOCK, PERIODS, collect_reports, is_pdf, read_companies,
                           same_announcement, save_json, update_announcement_index)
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

    evidence = PROJECT.parents[1]/'模型/数据/季度披露口径.json'
    if evidence.exists():
        for code, records in json.loads(evidence.read_bytes()).items():
            if code not in targets:
                continue
            for period, detail in records.items():
                if period in targets[code]['periods']:
                    targets[code]['periods'][period]['basis'] = detail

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
                    if line.startswith(("已生成 ", "共生成 ", "工作簿生成 ")):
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
                elif stamp >= today.isoformat():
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
    parser.add_argument("--asof", type=date.fromisoformat, help="基准日，限制公告范围和默认终年")
    parser.add_argument("--companies", type=Path, default=DATA / "companies.csv", help="UTF-8 CSV，包含代码、公司、行业")
    parser.add_argument("--start-year", type=int, default=finance.MIN_YEAR)
    parser.add_argument("--end-year", type=int, default=None, help="结束年，默认当前年份")
    parser.add_argument("--output", type=Path, default=ARCHIVE, help="输出目录，默认项目财报目录")
    parser.add_argument("--cache-dir", type=Path, default=DATA / "采集缓存")
    parser.add_argument("--finance-cache", type=Path, help="复用已有采集程序的缓存目录")
    parser.add_argument("--reuse-root", type=Path, help="已有财报根目录，用于按行业/公司/年份或旧布局复制已核对的 PDF")
    parser.add_argument("--reuse-index", type=Path, help="已下载 PDF 的公告索引 JSON，配合 --reuse-root")
    parser.add_argument("--pdf-workers", type=int, default=5)
    parser.add_argument("--finance-workers", type=int, default=4, help="三表采集与核验的并发线程数（1 为串行，请求启动间隔仍由 --delay 控制）")
    parser.add_argument("--announcement-delay", type=float, default=1.55, help="公告请求间隔秒数")
    parser.add_argument("--direct", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--incremental", action="store_true", help="按本地公告与工作簿校验记录增量核对")
    parser.add_argument(
        "--missing-whitelist", type=Path, default=finance.DEFAULT_MISSING_WHITELIST,
        help="缺失报表白名单 CSV；未列入的缺失报告期会阻止发布",
    )
    parser.add_argument("--allow-partial-overwrite", action="store_true",
                        help="允许局部范围覆盖已有输出目录；会覆盖全期清单和比较工作簿，通常仅用于测试")
    parser.add_argument("--node-bin", type=Path)
    parser.add_argument("--node-modules", type=Path)
    args = parser.parse_args(argv)
    if args.asof is not None:
        if args.asof > today:
            parser.error("财报基准日不能晚于今天")
        today = args.asof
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


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def workbook_keys(data):
    """Hash all dependencies consumed by the three workbook layouts, keyed by relative path."""
    templates = [digest(PROJECT / name) for name in ("batch_workbooks.mjs", "batch_xlsx.py")]
    reports = {}
    for r in data["announcements"]:
        reports.setdefault((r["symbol"],r["year"]), {})[r["period"]] = [
            r.get("downloaded"),r.get("published"),r.get("url")]
    def key(*items):
        payload = json.dumps([templates,items], sort_keys=True, separators=(",",":"), allow_nan=False)
        return hashlib.sha256(payload.encode()).hexdigest()
    keys, peers = {}, {}
    for c in data["companies"]:
        code, name, sector = c["symbol"], c["name"], c["sector"]
        base = f"{sector}/{code[:6]}{name}"
        annual = key(code,name,sector,data["years"],c["periods"])
        keys[base+"/逐年财务同比.xlsx"] = annual
        coverage = []
        for year in data["years"]:
            dates = {d:v for d,v in c["periods"].items() if d.startswith(f"{year}-")}
            docs = reports.get((code,year),{})
            coverage.append(docs)
            keys[f"{base}/{year}/年内财务环比.xlsx"] = key(
                code,name,year,dates,c["checks"].get(year),c["details"].get(year),docs,data["sourceFields"])
        peers.setdefault(sector,[]).append([annual, coverage])
    for sector,inputs in peers.items():
        if len(inputs)>1:
            keys[sector+"/行业财务对比.xlsx"] = key(sector,inputs)
    return keys


def changed_books(root, keys, previous):
    return [name for name,value in keys.items() if not previous.get(name,{}).get("file")
            or previous[name].get("input") != value or digest(root/name) != previous[name]["file"]]


def read_cache(path):
    try:
        data = json.loads(path.read_bytes())
        return data if isinstance(data,dict) else {}
    except (ValueError, OSError):
        return {}


def incremental_start(state, today, scope, index):
    # A complete history check at least weekly. Re-read three overlapping calendar days.
    try:
        full, last = date.fromisoformat(state["full"]), date.fromisoformat(state["through"])
        if (state["scope"]==scope and index and state["index"]==index and full<=last<=today
                and (today-full).days < 7):
            return last - timedelta(days=3)
    except (KeyError, TypeError, ValueError):
        pass
    return None


def build_books(data, previous, args, root, stage):
    LOG.info("正在检查工作簿输入与本地文件")
    keys = {}
    plan = None
    if previous is not None:
        keys = workbook_keys(data)
        plan = changed_books(root, keys, previous)
        LOG.info("工作簿复用 %d/%d · 需生成 %d 份", len(keys)-len(plan),len(keys),len(plan))
        if not plan:
            return keys, 0
        data["publishOnly"] = plan
    save_json(stage / "excel_inputs.json", data)
    exported = stage / "workbooks"
    node, modules = node_runtime(args.node_bin, args.node_modules)
    if plan:
        LOG.info("工作簿生成 0/%d",len(plan))
    run_builder(PROJECT / "batch_workbooks.mjs", node, modules, stage, exported)
    links = json.loads((stage / "workbook_links.json").read_text(encoding="utf-8"))
    files = {Path(f).relative_to(exported).as_posix():links[f] for f in links}
    if plan is not None and set(files) != set(plan):
        raise ValueError("工作簿生成清单与所需文件不一致")
    for i, (file, link_data) in enumerate(files.items(), 1):
        publish_workbook(exported/file, root/file, link_data)
        if i % 10 == 0 or i==len(files):
            LOG.info("工作簿核验 %d/%d",i,len(files))
    return keys,len(files)


def main(argv=None):
    args, today, years = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        companies = read_companies(args.companies)
        root = args.output.resolve()
        full_scope = is_full_scope(companies, years, today)
        ensure_safe_output(root, full_scope, args.allow_partial_overwrite)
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
                workers=args.finance_workers, missing_whitelist=args.missing_whitelist,
            )
            index_path = cache / "announcements.json"
            state_path = cache / "cninfo" / "checked.json"
            incremental = args.incremental and not args.refresh and full_scope and root==ARCHIVE.resolve()
            state = read_cache(state_path) if incremental else {}
            scope = [digest(args.companies), years]
            since = incremental_start(state,today,scope,digest(index_path))
            params = (companies,root,cache/"cninfo",years[0],years[-1],today,args.direct,
                      args.announcement_delay,args.pdf_workers,args.reuse_root,reuse_index,args.refresh)
            if since:
                prior = {(r["symbol"],r["year"],r["period"]):r for r in json.loads(index_path.read_bytes())}
                announcements, errors = collect_reports(*params, since=since)
                changed = [r for r in announcements
                           if not same_announcement(prior.get((r["symbol"],r["year"],r["period"]),{}),r)]
                opts.refresh_symbols = {r["symbol"] for r in changed}
                opts.refresh_years = {r["year"] for r in changed}
                LOG.info("正在核对三表 · %d 家公告有变化",len(opts.refresh_symbols))
                data_status = finance.run(opts,sorted(c.symbol for c in companies),today)
            else:
                opts.refresh = args.refresh or incremental
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pdf = pool.submit(collect_reports,*params)
                    data_status = finance.run(opts,sorted(c.symbol for c in companies),today)
                    announcements, errors = pdf.result()
            update_announcement_index(index_path, announcements)
            if errors and incremental:
                raise ValueError(f"公告或文件核验失败 {len(errors)} 项，停止发布。{errors[0]}")
            if data_status != 0:
                if data_status == 3:
                    LOG.error("财务采集发现未列入白名单的缺失报告期（状态码 3），已停止发布清单、工作簿和正式采集清单。")
                else:
                    LOG.error("财务采集失败（状态码 %s），已停止发布清单和工作簿。", data_status)
                return data_status
            workbook_data = create_inputs(companies, years, opts.output, finance_cache, announcements, today)
            keys, built = build_books(workbook_data, state.get("books",{}) if incremental else None, args, root, stage)
            # Publish metadata only after the builder and every workbook succeeded:
            # a Node/Excel failure must not leave a new manifest pointing at old workbooks.
            persist_verification(opts.output, years, root)
            pdf_count = report_summary(companies, years, root, announcements, errors, workbook_data, today)
            if full_scope:
                if not sync_manifest(root):
                    LOG.info("输出目录不是默认财报目录：未同步正式采集清单，文件路径相对于该输出目录。")
            else:
                LOG.info("局部范围运行：未同步正式采集清单，未覆盖的跨期工作簿仍是此前生成的结果。")
            if incremental:
                save_json(state_path, dict(scope=scope, index=digest(index_path), through=today.isoformat(),
                          full=state["full"] if since else today.isoformat(),
                          books={name:{"input":key,"file":digest(root/name)} for name,key in keys.items()}))
        LOG.info("财务核验 CSV：%s", (root / VERIFICATION_DIR).resolve())
        LOG.info("完成。%d 份 PDF，生成 %d 个 Excel，输出 %s", pdf_count, built, root)
        return 1 if errors else 0
    except (OSError, ValueError, subprocess.SubprocessError, finance.SourceError) as exc:
        LOG.error("%s", exc)
        return 1
    except KeyboardInterrupt:
        LOG.warning("采集中断。再次运行可继续使用已下载的 PDF 和缓存。")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
