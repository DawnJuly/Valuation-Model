"""看板更新入口。只接受固定任务，全部脚本在隔离副本运行，验证后发布。"""
import argparse
import csv
import gzip
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, Thread

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / '网页/.cache'
DATA = Path('采集/数据')
MODEL = Path('模型/数据/model.json')
SHARED = '模型/代码/shared/'
CODE = '采集/代码/'
HK = CODE + 'hk_reports/'
BOOK = Path('投资优先级与估值模型.xlsx')
BJ = timezone(timedelta(hours=8))


def progress(percent, message):
    print(f'@@{percent}|{message}', flush=True)


def records(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def read(path):
    return json.loads(path.read_bytes())


def close_date(now):
    bj=now.astimezone(BJ)
    day=bj.date()-timedelta(days=int(bj.hour<16))
    while day.weekday()>=5:
        day-=timedelta(days=1)
    return day.isoformat()


def common_close(ceiling, mainland, hongkong):
    def dates(rows):
        return {r[0] for r in rows if len(r)>=3 and r[0]<=ceiling and
                datetime.strptime(r[0],'%Y-%m-%d').weekday()<5 and 0<float(r[2])<float('inf')}
    common=dates(mainland)&dates(hongkong)
    if not common:
        raise ValueError('未取得 A/H 共同交易日，已保留已发布快照')
    return max(common)


def market_date(now, published):
    ceiling=close_date(now)
    if ceiling<=published:
        return ceiling
    import requests
    from update_daily_market import kline_days
    start=(datetime.fromisoformat(ceiling)-timedelta(days=35)).date().isoformat()
    def calendar(symbol):
        with requests.Session() as client:
            return kline_days(client,symbol,start,ceiling,2)
    with ThreadPoolExecutor(2) as pool:
        return common_close(ceiling,*pool.map(calendar,('sh000001','hkHSI')))


@contextmanager
def single_writer(folder):
    # 同一仓库即使启动多个端口也只能发布一个任务。进程退出时操作系统释放锁。
    with (folder / 'update.lock').open('a+b') as lock:
        try:
            if os.name == 'nt':
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError('已有更新任务在执行，请稍后重试。') from exc
        yield


def link_or_copy(src, dest):
    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(src, dest)


def archive_copy(src, dest):
    # PDF 与工作簿均先写临时文件再原子替换。清单和说明必须独立复制。
    check_cancelled()
    if Path(src).suffix.lower() in ('.pdf','.xlsx'):
        link_or_copy(src, dest)
    else:
        shutil.copy2(src, dest)


def prepare(root, stage, kind):
    ignore = shutil.ignore_patterns('__pycache__', 'node_modules', '*.tmp', '*.part', '~$*', '核验证据')
    shutil.copytree(root / '采集/代码', stage / '采集/代码', ignore=ignore)
    shutil.copytree(root / DATA, stage / DATA, ignore=ignore)
    if kind == 'market' or (root / MODEL).exists():
        for name in ('模型/代码', '模型/数据'):
            shutil.copytree(root / name, stage / name, ignore=ignore)
    if kind != 'market' and (root / '财报').is_dir():
        shutil.copytree(root / '财报', stage / '财报', copy_function=archive_copy, ignore=ignore)


class Cancelled(Exception):
    pass


def decision():
    path = os.environ.get('VALUATION_DECISION')
    return Path(path) if path else None


def check_cancelled():
    flag = decision()
    if flag and flag.exists():
        raise Cancelled()


def begin_publish():
    flag = decision()
    if flag:
        try:
            flag.touch(exist_ok=False)
        except FileExistsError:
            raise Cancelled() from None


def terminate_tree(child):
    if child.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run(['taskkill.exe', '/F', '/T', '/PID', str(child.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    else:
        os.killpg(child.pid, signal.SIGKILL)
    if child.poll() is None:
        child.kill()
    child.wait()


def child_lines(process):
    # Network reads and Node exports can be silent for minutes. Keep cancellation independent of stdout.
    lines = Queue()
    def pump():
        try:
            for line in process.stdout:
                lines.put(line.rstrip())
        finally:
            lines.put(None)
    reader = Thread(target=pump, daemon=True)
    reader.start()
    try:
        while True:
            check_cancelled()
            try:
                line = lines.get(timeout=.2)
            except Empty:
                continue
            if line is None:
                break
            yield line
        while process.poll() is None:
            check_cancelled()
            try:
                process.wait(.2)
            except subprocess.TimeoutExpired:
                pass
    except BaseException:
        terminate_tree(process)
        raise
    finally:
        reader.join(timeout=3)


def stage_progress(script, text):
    text = text.removeprefix('INFO ').rstrip('。')
    if script.endswith(('update_daily_market.py', 'collect_kline.py')):
        for phase, start, width in [('行情核验', 8, 10), ('日线补缺与核验', 18, 6),
                                    ('同花顺估值走势', 24, 13), ('日线核验', 62, 11)]:
            match = re.fullmatch(phase + r' (\d+)/(\d+)', text)
            if match and 0 < int(match[1]) <= int(match[2]):
                return start + width * int(match[1]) // int(match[2]), text
    if script.endswith('validate_valuation_percentiles_em.py'):
        match = re.match(r'\[(\d+)/(\d+)\] (\S+) (\S+) EM ', text)
        if match and 0 < int(match[1]) <= int(match[2]):
            return (38 + 7 * int(match[1]) // int(match[2]),
                    f'东方财富估值核验 {match[1]}/{match[2]} · {match[3]} {match[4]}')
    if script.endswith('fetch_titles.py') and text.endswith(' OK'):
        i, total, name = text.split(' ', 2)
        if i.isdigit() and total.isdigit():
            return 8 + 12 * int(i) // max(1, int(total)), f'港交所公告 {i}/{total} · {name[:-3]}'
    if script.endswith('hk_download.py'):
        match = re.match(r'\[(\d+)/(\d+)\]', text)
        if match:
            return 26 + 12 * int(match[1]) // max(1, int(match[2])), f'港股原件 {match[1]}/{match[2]}'
    if script.endswith('batch_finance.py'):
        for prefix, start, width in [('A 股公告',43,18), ('A 股原件',61,10),
                                     ('工作簿生成',75,10), ('工作簿核验',85,5)]:
            match = re.match(prefix + r' (\d+)/(\d+)', text)
            if match:
                return start + width * int(match[1]) // max(1, int(match[2])), text[:110]
        if text.startswith(('正在核对三表','工作簿复用','正在检查工作簿')):
            return 72, text[:110]
    return None


def run(stage, percent, label, script, *args, emit=None):
    check_cancelled()
    emit = emit or progress
    emit(percent, label)
    cmd = [sys.executable, '-X', 'utf8', '-u', '-B', script, *map(str, args)]
    env = {k:v for k,v in os.environ.items() if k not in ('HK_CAND','HK_TMP','HK_LOG','HK_FAIL','PYTHONOPTIMIZE')}
    tmp = stage / '.tmp'
    tmp.mkdir(exist_ok=True)
    env.pop("VALUATION_RESUME",None)
    if script.endswith("batch_finance.py") and os.getenv("VALUATION_FORCE") != "1":
        resume = CACHE/"report-resume"
        resume.mkdir(parents=True,exist_ok=True)
        env["VALUATION_RESUME"] = str(resume)
    env.update(TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp))
    with subprocess.Popen(cmd, cwd=stage, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          start_new_session=os.name != 'nt', text=True, encoding='utf8', errors='replace') as process:
        last = ''
        step = percent
        for line in child_lines(process):
            print('  ' + line, flush=True)
            if line.strip():
                last = line.strip()
                update = stage_progress(script, last)
                if update:
                    step = max(step,update[0])
                    emit(step,update[1])
                elif last.startswith('INFO 三表核对'):
                    emit(step,last[5:])
        if process.returncode:
            raise RuntimeError(f'{label}失败。{last[:180]}')
        return last


def scan_archive(root):
    a = records(root / DATA / '采集清单.csv')
    h = records(root / DATA / '港股采集清单.csv')
    entries = [(r['文件'], None) for r in a if r['PDF状态']=='已下载']
    entries.extend((r['本地文件'], int(r['字节数'])) for r in h)
    missing = []
    for i,(name,size) in enumerate(entries,1):
        if i % 100 == 0:
            check_cancelled()
        relative = Path(name.replace('\\','/'))
        if not relative.parts or relative.parts[0] != '财报' or '..' in relative.parts or relative.suffix.lower() != '.pdf':
            raise ValueError('清单中的财报路径无效')
        path = root / relative
        if not path.is_file() or (path.stat().st_size != size if size else path.stat().st_size < 1000):
            missing.append(relative)
    return len(entries), missing


def archive_digest(root):
    """Compare bytes, not just file times. Ignore temporary files and research evidence.

    Model code and model data are part of the digest: a rule or parameter edit
    must invalidate the reports cache and rebuild the workbook just like a
    financial-report edit does.
    """
    paths = []
    def fail(error):
        raise error
    for folder in ('财报', '采集/代码', '采集/数据', '模型/代码', '模型/数据'):
        for base,dirs,files in os.walk(root/folder,onerror=fail):
            dirs[:] = [d for d in dirs if d not in ('核验证据','__pycache__','node_modules','_chem_work')
                       and not d.startswith('_')]
            paths.extend((Path(base)/name).relative_to(root) for name in files
                         if not name.startswith('~$') and not name.startswith('_')
                         and not name.endswith(('.tmp','.part','.pyc','.log'))
                         and '.tmp.' not in name)
    def fingerprint(path):
        check_cancelled()
        digest = hashlib.sha256()
        opener = gzip.open if path.suffix=='.gz' and path.parent.name=='ths' else open
        with opener(root/path,'rb') as data:
            for chunk in iter(lambda:data.read(1024*1024),b''):
                digest.update(chunk)
        return path.as_posix().encode()+b'\0'+digest.digest()
    result = hashlib.sha256()
    with ThreadPoolExecutor(max_workers=6) as pool:
        for data in pool.map(fingerprint,sorted(paths)):
            result.update(data)
    return result.hexdigest()


def recent_check(root, marker, now):
    try:
        checked = read(marker)
        started = datetime.fromisoformat(checked['started'])
        if (started.date()==now.date() and timedelta(0)<=now-started<timedelta(minutes=10)
                and checked['digest']==archive_digest(root)):
            return started.strftime('%H:%M')
    except (OSError, EOFError, TypeError, KeyError, ValueError, zlib.error):
        pass
    return None


def update_market(stage, day):
    before = read(stage / MODEL)
    if before['asof'] > day:
        raise ValueError('目标日早于已发布快照，已取消。')
    chart_quotes = 'chart-quotes.json'
    run(stage, 8, '抓取共同交易日收盘、分红和同花顺分位', CODE+'update_daily_market.py',
        '--asof', day, '--share-checks', 'share-checks.json', '--chart-quotes', chart_quotes)
    # 两支只读同一收盘日，分别写独立行情和辅助分位。下游须等两支全部完成。
    progress(37, '核对独立股本、市值、倍数和历史分位')
    with ThreadPoolExecutor(max_workers=2) as pool:
        checks = pool.submit(run, stage, 37, '读取同日独立股本、市值与倍数',
                             CODE+'collect_market_checks.py', '--share-checks', 'share-checks.json', emit=lambda *_: None)
        run(stage, 40, '核对东方财富估值分位', CODE+'validate_valuation_percentiles_em.py')
        checks.result()
    source = MODEL.with_name('行情股本与分红.json')
    market = read(stage / source)
    if market['asof'] != day:
        raise ValueError('未取得目标日行情，休市或数据源尚未更新。')
    raw = stage/DATA/'采集缓存/dividends/em_sharebonus.json.gz'
    covered = raw.is_file() and json.loads(gzip.decompress(raw.read_bytes())).get('asof') == day
    run(stage, 45, '同步同花顺财务指标与巨潮治理公告', CODE+'collect_facts.py',day)
    run(stage, 46, '核对实施分派和年度支付率', CODE+'collect_dividend_history.py',
        '--refresh-ths', *([] if covered else ['--refresh']))
    priced = 'priced.json'
    run(stage, 52, '逐家选择已披露报告并重算三表', SHARED+'assemble_model.py',
        '--snapshot', MODEL, '--source', source, '--inputs-only', '--output', priced)
    from broker_risk import collect
    collect(stage, read(stage/priced)['stocks'], archive=ROOT)
    # 日线与除权参考必须先于 β 回归。同行、两地行情和日线写入不同文件。
    with ThreadPoolExecutor(max_workers=2) as pool:
        leaders = pool.submit(run, stage, 57, '按已披露年报或中报切换比较期',
                              CODE+'collect_leaders.py', '--snapshot', priced, emit=lambda *_: None)
        pairs = pool.submit(run, stage, 57, '核对 A/H 同日行情和汇率',
                            SHARED+'cross_listing.py', '--fetch', '--snapshot', priced, emit=lambda *_: None)
        chart_summary = run(stage, 62, '同步日线与除权参考', CODE+'collect_kline.py',
                            '--snapshot', priced, '--chart-quotes', chart_quotes)
        leaders.result()
        pairs.result()
    run(stage, 74, '重算行业估值', SHARED+'industry_valuation.py', '--snapshot', priced, '--output', MODEL)
    run(stage, 89, '生成估值工作簿和报告', SHARED+'rebuild.py', '--write-snapshot')
    result = read(stage / MODEL)
    stocks = result['stocks']
    codes = {s['code'] for s in before['stocks']}
    if (result['asof'] != day or len(stocks) != len(codes) or {s['code'] for s in stocks} != codes
            or any(s['date'] != day or s['price'] != market['prices'][s['code']][day.replace('-', '')]
                   for s in stocks) or not (stage / BOOK).is_file()):
        raise ValueError('发布前日期、公司范围或收盘价不一致。')
    for name, key in [('筛选指标.json','asof'),('同花顺财务指标.json','asof'),('治理公告跟踪.json','through')]:
        if read(stage/MODEL.with_name(name))[key] != day:
            raise ValueError(name+' 未覆盖目标行情日')
    ranks = {s['code']:s['full_rank'] for s in before['stocks']}
    ordered = sorted(stocks,key=lambda s:(-s['score'],s['code']))
    if any(s['full_rank']!=i for i,s in enumerate(ordered,1)):
        raise ValueError('全样本排名与得分顺序不一致。')
    moved = sum(s['full_rank']!=ranks[s['code']] for s in stocks)
    held = sum(bool(s.get('publication_hold')) for s in stocks)
    substitutes = sum(bool(s.get('pe_fallback')) and not s.get('publication_hold') for s in stocks)
    return (f'{day} 发布 {len(stocks)-held} 家估值，{substitutes} 家采用东财 PE，'
            f'{held} 家暂停估值，{moved} 家名次变动，'
            f'{sum(s["selected"] for s in stocks)} 家入选。{chart_summary}')


def financial_digest(stage, memo=None):
    """比较实际三表内容。压缩时间戳变化不触发重算。"""
    digest = hashlib.sha256()
    for path in sorted((stage/DATA/'采集缓存/finance/ths').glob('*.json.gz')):
        digest.update(path.name.encode('utf8'))
        raw = path.read_bytes()
        # 只在同一个隔离任务内复用。文件名、长度与时间戳都不足以识别同日修订。
        entry = memo.get(path) if memo is not None else None
        if entry is None or entry[0] != raw:
            entry = (raw, hashlib.sha256(gzip.decompress(raw)).digest())
            if memo is not None:
                memo[path] = entry
        digest.update(entry[1])
    return digest.digest()


def update_reports(stage):
    verified = {}
    before_finance = financial_digest(stage, verified)
    a_codes = {r['代码'] for r in records(stage / DATA / 'companies.csv')}
    h_codes = {r['a_code'] for r in records(stage / HK / 'companies_h.csv')}
    if not a_codes or not h_codes or not h_codes <= a_codes:
        raise ValueError('A 股与港股公司清单不匹配。')
    old_h = records(stage / DATA / '港股采集清单.csv')
    old_a = records(stage / DATA / '采集清单.csv')
    # Distinct sources and separate files. A progress event can only advance its own portion.
    lock = Lock()
    parts = [0,0]
    def report(branch, start, step, message):
        with lock:
            parts[branch] = max(parts[branch],step-start)
            progress(8+sum(parts),message)

    def hk_step(step, message):
        report(0,8,step,message)
    def a_step(step, message):
        report(1,43,step,message)

    def hong_kong():
        run(stage, 8, f'检索港交所公告 · {len(h_codes)} 家', HK+'fetch_titles.py', '--incremental', emit=hk_step)
        run(stage, 21, '筛选定期报告与业绩公告', HK+'hk_select.py', '--asof', read(stage/MODEL)['asof'], emit=hk_step)
        run(stage, 26, '核对港股原件并补齐缺件', HK+'hk_download.py', '--reuse-verified', emit=hk_step)
        run(stage, 39, '生成港股清单与可得性矩阵', HK+'build_manifest.py', emit=hk_step)
        hk_step(43,'港股公告与原件核对完成')

    with ThreadPoolExecutor(max_workers=1) as pool:
        hk_job = pool.submit(hong_kong)
        run(stage, 43, f'核对 A 股公告 · {len(a_codes)} 家', CODE+'batch_finance.py',
            '--incremental', '--asof', read(stage/MODEL)['asof'], emit=a_step)
        a_step(90,'A 股三表与工作簿核对完成')
        hk_job.result()
    h = records(stage / DATA / '港股采集清单.csv')
    def coverage(rows):
        return {(r['证券代码'],r['报告期'],r['文档类型']) for r in rows}
    if coverage(old_h) - coverage(h):
        raise ValueError('新港股目录遗漏了已归档的报告期或类型，已停止发布，请复核港交所公告。')
    run(stage, 91, '重建财报目录说明', CODE+'archive_readmes.py')
    a = records(stage / DATA / '采集清单.csv')
    def downloaded(rows):
        return {(r['证券代码'], r['报告期']) for r in rows if r['PDF状态'] == '已下载'}
    if downloaded(old_a) - downloaded(a):
        raise ValueError('新 A 股清单遗漏了原有报告，已停止发布。')
    if ({r['证券代码'] for r in a} != a_codes or {r['证券代码'] for r in h} != h_codes
            or any(r['PDF状态'] == '下载失败' for r in a)):
        raise ValueError('财报清单覆盖不完整，已停止发布。')
    if (stage/MODEL).is_file():
        day = read(stage/MODEL)['asof']
        def available(rows):
            return sorted(tuple(sorted(r.items())) for r in rows if r.get('披露日期') and r['披露日期']<=day)
        if before_finance != financial_digest(stage, verified) or available(a) != available(old_a):
            run(stage,92,'按报告期结转年度分红',CODE+'collect_dividend_history.py')
            run(stage,93,'匹配已披露的三表',SHARED+'assemble_model.py','--inputs-only','--output','priced.json')
            from broker_risk import collect
            collect(stage, read(stage/'priced.json')['stocks'])
            run(stage,93,'核对同行同周期扣非利润',CODE+'collect_leaders.py','--snapshot','priced.json')
            run(stage,94,'校验财报与估值',SHARED+'industry_valuation.py','--snapshot','priced.json','--output',MODEL)
            run(stage,95,'发布同日模型',SHARED+'rebuild.py','--write-snapshot')
    return f'已核对 A 股 {len(a_codes)} 家、港股 {len(h_codes)} 家。归档共 {len(downloaded(a))} 份 A 股报告、{len(h)} 份港股文件。'


OBSERVATIONS = MODEL.with_name('研究观测.jsonl')
FACTS = ('price','shares','period','notice','cfo','capex','parent','rev','gross',
         'div_yield','div_year','div_cash','div_count','div_yield_3y','dps','payout_avg','payout_cum','dividend_streak','pe','pb',
         'pe_pos','pb_pos','pe_fallback','roe','capital','npl','provision','f2_solvency',
         'governance_note','ah_spread','leader_rank','publication_hold','val_central_final',
         'adj','q_yoy','ytd_cagr2','roe5','fcf','payout_flag','annual_payout','risk_inputs',
         'capital_events','governance_notices','moat_scores','cycle_input','val_stress','val_recovery',
         'broker_ratios','core_solvency','financial_pass','income_flags','income_review',
         'eligible','eligibility_reasons','score','rank','full_rank','selected')


def observation(model):
    return {s['code']:{k:s.get(k) for k in FACTS} for s in model['stocks']}


def observed_on(path, day):
    """只返回指定收盘日首次发布的观测，不从现在的三表重算过去。"""
    with path.open(encoding='utf8') as stream:
        for line in stream:
            record=json.loads(line)
            if record['asof']==day:
                return record['stocks']
    raise LookupError(day+' 缺少发布观测')


def record_observation(stage, before, result):
    """每次正式发布保留事实截面。回放只读，研究可继续采用后续更正。"""
    path=stage/OBSERVATIONS
    prior=observation(before)
    current=observation(result)
    if path.exists() and prior==current and before['asof']==result['asof']:
        return
    sectors={s['code']:s['sector'] for s in result['stocks']}
    transitions=[]
    for code,row in current.items():
        if row['selected']==prior.get(code,{}).get('selected', False):
            continue
        # 行业末席可能由另一家公司的数据变化触发，记录同行的输入差异。
        changed={}
        for peer,values in current.items():
            if sectors[peer]==sectors[code]:
                past = prior.get(peer, {})
                diff={k:[past.get(k),v] for k,v in values.items() if past.get(k)!=v}
                if diff:
                    changed[peer]=diff
        transitions.append(dict(code=code,selected=row['selected'],sector=sectors[code],changes=changed))
    def write(f, day, rows, changes):
        f.write(json.dumps(dict(asof=day,stocks=rows,transitions=changes),ensure_ascii=False,
                           allow_nan=False,separators=(',',':'))+'\n')
    empty=not path.exists()
    with path.open('a',encoding='utf8',newline='\n') as f:
        if empty:
            write(f,before['asof'],prior,[])
        if prior!=current or before['asof']!=result['asof']:
            write(f,result['asof'],current,transitions)


def outputs(stage, kind):
    if kind == 'market' or (stage / BOOK).is_file():
        for name in ('券商风险指标.json','独立行情核对.json','同行业核验.json','筛选指标.json','同花顺财务指标.json','治理公告跟踪.json'):
            if (stage/MODEL.with_name(name)).exists():
                yield MODEL.with_name(name)
        yield from (MODEL.with_name(name) for name in ('行情股本与分红.json', '同花顺估值分位.json',
                    '东方财富辅助估值分位.json', '两地普通股同日行情.csv'))
        if kind=='market':
            for path in (stage / DATA / '采集缓存/finance/ths').glob('*.json.gz'):
                yield path.relative_to(stage)
            peer = DATA/'采集缓存/leaders/行业对比.json'
            if (stage/peer).exists():
                yield peer
        for folder in (('valuation','valuation_em','dividends','kline') if kind=='market' else ()):
            for path in (stage / DATA / '采集缓存' / folder).glob('*.json.gz'):
                yield path.relative_to(stage)
        yield Path('财报/护城河与估值分析.md')
        for folder in ('模型/研究',):
            for path in (stage / folder).rglob('*.md'):
                yield path.relative_to(stage)
        yield Path('投资优先级汇总.md')
        yield BOOK
    if kind != 'market':
        for folder in ('财报', DATA / '采集缓存'):
            for path in (stage / folder).rglob('*'):
                if path == stage / '财报/护城河与估值分析.md':
                    continue
                if path.is_file() and path.suffix.lower() in {'.pdf','.xlsx','.csv','.md','.json','.gz','.txt'}:
                    yield path.relative_to(stage)
        for name in ('港股报告可得性矩阵.csv','港股采集清单.csv','采集清单.csv'):
            yield DATA / name
    if kind=='market' or (stage/BOOK).is_file():
        if (stage/OBSERVATIONS).exists():
            yield OBSERVATIONS
        yield MODEL


def unchanged(old, new):
    if old.suffix == '.gz' and old.parent.name == 'ths':
        # gzip headers contain the temporary filename and time. Preserve identical financial content.
        try:
            return gzip.decompress(old.read_bytes()) == gzip.decompress(new.read_bytes())
        except (EOFError, OSError, zlib.error):
            return False
    return old.stat().st_size == new.stat().st_size and old.read_bytes() == new.read_bytes()


def publish(root, stage, paths, backup):
    # 所有替换在同一卷。最后换入正式模型，异常时按逆序恢复。
    changed = []
    try:
        for path in paths:
            new, old = stage / path, root / path
            if not new.is_file() or not old.resolve().is_relative_to(root):
                raise ValueError(f'发布文件缺失或路径无效 {path}')
            saved = None
            if old.exists():
                if old.samefile(new) or unchanged(old, new):
                    continue
                saved = backup / path
                saved.parent.mkdir(parents=True, exist_ok=True)
                link_or_copy(old, saved)
            old.parent.mkdir(parents=True, exist_ok=True)
            os.replace(new, old)
            changed.append((old, saved))
    except BaseException:
        failures = []
        for old, saved in reversed(changed):
            try:
                if saved is None:
                    old.unlink(missing_ok=True)
                else:
                    os.replace(saved, old)
            except OSError:
                failures.append(str(old))
        if failures:
            raise RuntimeError(f'回滚未完成，备份保存在 {backup}，请检查 {failures[0]}')
        shutil.rmtree(backup, ignore_errors=True)
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('task', choices=('market', 'reports'))
    task = parser.parse_args().task
    started = datetime.now(BJ)
    marker = CACHE / 'reports-check.json'
    day = None
    CACHE.mkdir(parents=True, exist_ok=True)
    with single_writer(CACHE), tempfile.TemporaryDirectory(dir=CACHE, prefix='job-') as folder:
        stage = Path(folder)
        check_cancelled()
        if task=='market':
            model=read(ROOT/MODEL)
            published=model['asof']
            day=market_date(started,published)
            if day < published:
                raise ValueError(f'共同交易日 {day} 早于快照 {published}，已阻止倒退')
            if (day==published and started.date().isoformat()>day and
                    all((ROOT/MODEL.with_name(name)).is_file() and read(ROOT/MODEL.with_name(name)).get(key)==day
                        for name,key in [('筛选指标.json','asof'),('同花顺财务指标.json','asof'),('治理公告跟踪.json','through')]) and
                    all(not s.get('publication_hold') and not s.get('pe_fallback')
                        and s.get('pe_pos') is not None and s.get('pb_pos') is not None for s in model['stocks'])):
                begin_publish()
                progress(100,f'最近共同收盘日 {day}，{len(model["stocks"])} 家已发布。')
                return
        if task == 'reports':
            progress(1, '扫描本地财报目录')
            count, missing = scan_archive(ROOT)
            if not missing and os.getenv('VALUATION_FORCE') != '1' and marker.exists():
                progress(2,'正在比对财报、清单与工作簿内容')
                checked = recent_check(ROOT,marker,started)
                if checked:
                    begin_publish()
                    progress(100,f'{checked} 已联网核对，本地 {count} 份原件、工作簿与采集数据均无变化。')
                    return
            progress(3, f'已扫描 {count} 份原件，{len(missing)} 份缺失或大小异常，准备核对公告与内容')
        else:
            progress(2, '准备独立工作目录')
        prepare(ROOT, stage, task)
        message = update_market(stage, day) if day else update_reports(stage)
        if (stage/BOOK).is_file() and (ROOT/MODEL).is_file():
            record_observation(stage, read(ROOT/MODEL), read(stage/MODEL))
        if task == 'reports' and datetime.now(BJ)-started < timedelta(minutes=10):
            progress(94,'复核财报、清单与工作簿内容')
            check = Path('网页/.cache/reports-check.json')
            (stage/check).parent.mkdir(parents=True,exist_ok=True)
            (stage/check).write_text(json.dumps(dict(started=started.isoformat(),digest=archive_digest(stage))))
        else:
            check = None
        begin_publish()
        progress(96, '核对完成，正在发布')
        backup = Path(tempfile.mkdtemp(dir=CACHE, prefix='rollback-'))
        try:
            paths = list(outputs(stage,task))
            if check:
                paths.append(check)
            publish(ROOT, stage, paths, backup)
        except PermissionError as exc:
            raise RuntimeError('文件被占用，请关闭 Excel 或 PDF 后重试。') from exc
        else:
            shutil.rmtree(backup, ignore_errors=True)
            if task == 'reports':
                for saved in (CACHE/'report-resume').glob('*.json.gz'):
                    saved.unlink(missing_ok=True)
    progress(100, message)


if __name__ == '__main__':
    try:
        main()
    except Cancelled:
        progress(-2, '已终止更新')
        sys.exit(130)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        progress(-1, str(exc).replace('\n', ' ')[:250])
        sys.exit(1)
