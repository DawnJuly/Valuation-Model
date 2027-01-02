"""Exercise the two update flows without contacting providers or changing published files."""
import os
import gzip
import json
import subprocess
import sys
import time as timer
from copy import deepcopy
from datetime import date, timedelta
import hashlib
import tempfile
import unittest
from datetime import datetime, time
from pathlib import Path
from unittest.mock import patch

from context import CACHE, ROOT
from hypothesis import given, settings, strategies as st
import dashboard_update as jobs
import batch_finance as batch
import batch_reports as cn
from hk_reports import fetch_titles as titles
from hk_reports import hk_download as hk


class UpdateChecks(unittest.TestCase):
    @given(st.dates(min_value=date(1900,1,1)), st.integers(0,23), st.integers(0,59))
    def test_close_requires_weekday_and_both_markets_closed(self, day, hour, minute):
        now = datetime.combine(day,time(hour,minute),tzinfo=jobs.BJ)
        close=date.fromisoformat(jobs.close_date(now))
        self.assertLess(close.weekday(),5)
        self.assertLessEqual(datetime.combine(close,time(16),tzinfo=jobs.BJ),now)
        self.assertFalse(any((close+timedelta(days=i)).weekday()<5
            for i in range(1,(day-close).days+int(hour>=16))))

    def test_common_close_excludes_holidays_and_unfinished_day(self):
        ceiling=jobs.close_date(datetime(2026,12,29,1,tzinfo=jobs.BJ))
        self.assertEqual(ceiling,'2026-12-28')
        days=[[f'2026-12-{i}',0,1] for i in [24,25,28,29]]
        self.assertEqual(jobs.common_close(ceiling,days,days),ceiling)
        self.assertEqual(jobs.common_close(ceiling,days,days[:1]+days[-1:]),'2026-12-24')
        with self.assertRaises(ValueError):
            jobs.common_close(ceiling,days,[])

    @settings(max_examples=12)
    @given(st.integers(0,3), st.booleans(), st.binary(min_size=1,max_size=64))
    def test_publish_rolls_back_existing_and_new_files(self, fail_at, existing, content):
        with tempfile.TemporaryDirectory(dir=CACHE) as folder:
            root = Path(folder)
            stage = root/'job'
            stage.mkdir()
            paths = [Path('cache.gz'), Path('report.md'), jobs.BOOK, jobs.MODEL]
            for path in paths:
                (stage/path).parent.mkdir(parents=True,exist_ok=True)
                (stage/path).write_bytes(content+b'!')
                if existing:
                    (root/path).parent.mkdir(parents=True,exist_ok=True)
                    (root/path).write_bytes(content)
            replace = os.replace
            def fail(src,dst):
                if src == stage/paths[fail_at]:
                    raise PermissionError('locked')
                replace(src,dst)
            with patch.object(os,'replace',side_effect=fail), self.assertRaises(PermissionError):
                jobs.publish(root,stage,paths,root/'backup')
            for path in paths:
                self.assertEqual((root/path).exists(),existing)
                if existing:
                    self.assertEqual((root/path).read_bytes(),content)

    @settings(max_examples=8)
    @given(st.binary(min_size=1,max_size=80))
    def test_hk_reuse_requires_unchanged_identity_and_bytes(self, content):
        with tempfile.TemporaryDirectory(dir=CACHE) as folder, patch.object(hk,'PROJECT',Path(folder)):
            relative = Path('财报/银行/000001测试/2025/港交所年报.pdf')
            dest = Path(folder) / relative
            dest.parent.mkdir(parents=True)
            dest.write_bytes(content)
            row = dict(证券代码='000001.SZ',行业='银行',公司='测试',建议文件名=dest.name,
                       报告期='2025-12-31',NEWS_ID='100',url='example',title='年报',date='2026-03-31')
            prior = {relative:dict(公告编号='100',来源='example',披露日期=row['date'],公告标题='年报',
                                  字节数=str(len(content)),页数='1',sha256=hashlib.sha256(content).hexdigest())}
            self.assertTrue(hk.verified_local(row,prior))
            self.assertIsNone(hk.verified_local(dict(row,NEWS_ID='101'),prior))
            dest.write_bytes(bytes([content[0]^1])+content[1:])
            self.assertIsNone(hk.verified_local(row,prior))

    def test_exclusive_update_lock_is_released(self):
        with tempfile.TemporaryDirectory(dir=CACHE) as folder:
            with jobs.single_writer(Path(folder)):
                with self.assertRaises(RuntimeError), jobs.single_writer(Path(folder)):
                    self.fail('two publishers')
            with jobs.single_writer(Path(folder)):
                pass

    @given(st.integers(1,500),st.integers(1,500))
    def test_market_stage_progress_stays_in_order_and_cancellable(self, a, b):
        i, n = min(a,b), max(a,b)
        events = [
            ('update_daily_market.py',f'行情核验 {i}/{n}'),
            ('update_daily_market.py',f'日线补缺与核验 {i}/{n}'),
            ('update_daily_market.py',f'同花顺估值走势 {i}/{n}'),
            ('validate_valuation_percentiles_em.py',f'[{i}/{n}] 600018.SH 上港集团 EM PE=50 PB=20'),
            ('collect_kline.py',f'日线核验 {i}/{n}')]
        steps = [jobs.stage_progress(*event) for event in events]
        self.assertEqual(steps,sorted(steps))
        self.assertTrue(all(8<=pct<96 and f'{i}/{n}' in msg for pct,msg in steps))

    def test_market_pipeline_uses_staged_close_and_publishes_model_last(self):
        with tempfile.TemporaryDirectory(dir=CACHE) as folder:
            stage = Path(folder)
            jobs.prepare(ROOT,stage,'market')
            day = jobs.read(stage/jobs.MODEL)['asof']
            (stage/jobs.BOOK).write_bytes(b'fixture')
            (stage/'priced.json').write_bytes((stage/jobs.MODEL).read_bytes())
            with patch.object(jobs,'run',return_value='日线已核对，0 家待核。') as run:
                self.assertIn('0 家待核',jobs.update_market(stage,day))
            scripts = [Path(call.args[3]).name for call in run.call_args_list]
            self.assertIn('cross_listing.py',scripts)
            for call in (run.call_args_list[0], run.call_args_list[scripts.index('collect_kline.py')]):
                self.assertEqual(call.args[-2:],('--chart-quotes','chart-quotes.json'))
            self.assertEqual(scripts[-2:],['industry_valuation.py','rebuild.py'])
            self.assertIn('--inputs-only',run.call_args_list[scripts.index('assemble_model.py')].args)
            self.assertEqual(set(scripts[-5:-2]),{'collect_leaders.py','cross_listing.py','collect_kline.py'})
            outputs=list(jobs.outputs(stage,'market'))
            self.assertEqual(outputs[-1],jobs.MODEL)
            report = Path('财报/护城河与估值分析.md')
            self.assertEqual(outputs.count(report), 1)
            self.assertLess(outputs.index(report), outputs.index(jobs.MODEL))
            self.assertIn(Path('采集/数据/采集缓存/kline/600018.SH.json.gz'),outputs)
            self.assertIn(Path('采集/数据/采集缓存/kline/除权参考.json.gz'),outputs)

    @given(st.integers(1,999999))
    def test_same_period_correction_triggers_recalculation(self,cost):
        with tempfile.TemporaryDirectory(dir=CACHE) as folder:
            stage = Path(folder)
            files = stage/jobs.DATA/'采集缓存/finance/ths'
            files.mkdir(parents=True)
            file = files/'000001.SZ-benefit.json.gz'
            def save(n, mtime):
                file.write_bytes(gzip.compress(json.dumps({'THS_operating_cost':n}).encode(),mtime=mtime))
            save(cost,1)
            memo={}
            original=jobs.financial_digest(stage,memo)
            with patch.object(jobs.gzip,'decompress',side_effect=AssertionError('重复解压')):
                self.assertEqual(original,jobs.financial_digest(stage,memo))
            save(cost,2)
            self.assertEqual(original,jobs.financial_digest(stage,memo))
            save(cost+1,2)
            self.assertNotEqual(original,jobs.financial_digest(stage,memo))

    def test_reports_run_both_sources_without_replacing_model(self):
        with patch.object(jobs,'run') as run, patch('batch_finance.node_runtime',return_value=('node','modules')):
            jobs.update_reports(ROOT)
        scripts = [Path(call.args[3]).name for call in run.call_args_list]
        self.assertEqual(scripts[-1],'archive_readmes.py')
        self.assertEqual([s for s in scripts if s!='batch_finance.py'],
            ['fetch_titles.py','hk_select.py','hk_download.py','build_manifest.py','archive_readmes.py'])
        self.assertIn('--incremental',run.call_args_list[scripts.index('batch_finance.py')].args)
        self.assertIn('--reuse-verified',run.call_args_list[scripts.index('hk_download.py')].args)

    @given(st.integers(1,10000), st.sampled_from(['A 股公告','A 股原件','工作簿生成','工作簿核验']))
    def test_progress_moves_with_real_counts_in_every_phase(self,n,phase):
        def step(i):
            return jobs.stage_progress('batch_finance.py', f'INFO {phase} {i}/{n} · 600018.SH 上港集团。')
        self.assertLess(step(0)[0],step(n)[0])
        self.assertLessEqual(step(n//2)[0],step(n)[0])
        self.assertNotIn('。。',step(n)[1])
        self.assertLess(step(n)[0],96)

    @given(st.integers(-2,12), st.booleans(),st.booleans())
    def test_overlap_requires_recent_complete_scope_and_intact_index(self,age,scope,valid):
        today=date(2026,12,27)
        full=(today-timedelta(days=age)).isoformat()
        state=dict(full=full,through=today.isoformat(),index='a',scope='all')
        since=batch.incremental_start(state,today,'all' if scope else 'some','a' if valid else 'b')
        self.assertEqual(since, today-timedelta(days=3) if 0<=age<7 and scope and valid else None)

    @given(st.integers(0,8),st.booleans(),st.booleans())
    def test_hk_window_requires_matching_stock_and_complete_history(self,age,ok,same):
        c={'stock_id':'42'}
        raw=dict(completed=ok,records=[{}],recordCnt=1,company=c,
                 query=dict(lang='ZH',stockId='42' if same else '43',fromDate='20160101',toDate='20261217'))
        self.assertEqual(titles.window(raw,c,f'202612{17+age}'),'20261214' if age<7 and same and ok else '20160101')

    @given(st.sets(st.integers(1,25)),st.sets(st.integers(1,25)))
    def test_hk_merge_keeps_old_identifiers_and_accepts_corrections(self,past,new):
        def rows(ids,value):
            return [dict(NEWS_ID=i,title=value,date_time_iso='2026-12-24') for i in ids]
        previous=dict(records=rows(past,'A'),query=dict(toDate='20261224'))
        current=dict(records=rows(new,'B'),query=dict(fromDate='20261221'),completed=True)
        merged=titles.merge_window(previous,current)
        self.assertEqual(merged['recordCnt'],len(past | new))
        self.assertEqual({r['NEWS_ID']:r['title'] for r in merged['records']},
                         {i:('B' if i in new else 'A') for i in past | new})
        with self.assertRaises(ValueError):
            titles.merge_window(previous,dict(current,completed=False))

    @settings(max_examples=10)
    @given(st.binary(min_size=1,max_size=80),st.integers(0,2**31))
    def test_compression_headers_do_not_republish_equal_financial_data(self,content,stamp):
        with tempfile.TemporaryDirectory(dir=CACHE) as temp:
            base=Path(temp)/'ths'
            base.mkdir()
            a,b=base/'a.gz',base/'b.gz'
            a.write_bytes(gzip.compress(content,mtime=stamp))
            b.write_bytes(gzip.compress(content,mtime=stamp+1))
            self.assertTrue(jobs.unchanged(a,b))
            b.write_bytes(gzip.compress(content+b'!',mtime=stamp))
            self.assertFalse(jobs.unchanged(a,b))

    @settings(max_examples=12)
    @given(st.binary(min_size=1,max_size=256),st.integers(0,2))
    def test_cancel_publish_first_decision_wins(self,content,first):
        with tempfile.TemporaryDirectory(dir=CACHE) as temp:
            flag=Path(temp)/'decision'
            with patch.dict(os.environ,VALUATION_DECISION=str(flag)):
                if first==0:
                    jobs.begin_publish()
                    with self.assertRaises(FileExistsError):
                        flag.touch(exist_ok=False)
                else:
                    flag.write_bytes(content)
                    with self.assertRaises(jobs.Cancelled):
                        jobs.begin_publish()
                    self.assertEqual(flag.read_bytes(),content)

    def test_cancels_silent_process_with_descendants(self):
        with tempfile.TemporaryDirectory(dir=CACHE) as temp:
            folder=Path(temp)
            flag=folder/'cancel'
            script=folder/'wait.py'
            script.write_text("import subprocess,sys,time\n"
                    "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(20)'])\n"
                    "print('ready',flush=True)\ntime.sleep(20)",encoding='utf8')
            start=timer.monotonic()
            with patch.dict(os.environ,VALUATION_DECISION=str(flag)),subprocess.Popen(
                    [sys.executable,str(script)],start_new_session=os.name!='nt',
                    stdout=subprocess.PIPE,text=True) as process:
                lines=jobs.child_lines(process)
                self.assertEqual(next(lines),'ready')
                flag.touch()
                with self.assertRaises(jobs.Cancelled):
                    next(lines)
                self.assertIsNotNone(process.poll())
            self.assertLess(timer.monotonic()-start,10)

    @settings(max_examples=10)
    @given(st.integers(-2,11),st.booleans(),st.binary(min_size=1,max_size=24))
    def test_recent_scan_never_hides_same_size_change_or_expiry(self,minutes,change,raw):
        now=datetime(2026,12,27,15,tzinfo=jobs.BJ)
        with tempfile.TemporaryDirectory(dir=CACHE) as temp:
            root=Path(temp)
            for d in ('财报','采集/代码','采集/数据','模型/代码','模型/数据'):(root/d).mkdir(parents=True)
            pdf=root/'财报/a.pdf'
            pdf.write_bytes(raw)
            stamp=pdf.stat()
            mark=root/'checked'
            mark.write_text(json.dumps(dict(digest=jobs.archive_digest(root),
                started=(now-timedelta(minutes=minutes)).isoformat())),encoding='utf8')
            if change:
                pdf.write_bytes(bytes([raw[0]^1])+raw[1:])
                os.utime(pdf,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
            self.assertEqual(bool(jobs.recent_check(root,mark,now)),0<=minutes<10 and not change)

    @settings(max_examples=12)
    @given(st.integers(1,10**7),st.sampled_from(['checks','details','periods']))
    def test_only_affected_company_year_and_aggregates_rebuild(self,amount,field):
        company=dict(symbol='000001.SZ',name='甲',sector='行业',periods={'2024-03-31':{},'2025-03-31':{}},
                     checks={2024:[],2025:[]},details={2024:{},2025:{}})
        data=dict(years=[2024,2025],companies=[company,dict(deepcopy(company),symbol='000002.SZ',name='乙')],
                  announcements=[],sourceFields={})
        before=batch.workbook_keys(data)
        company[field]['2025-03-31' if field=='periods' else 2025]=amount
        after=batch.workbook_keys(data)
        expected={'行业/000001甲/2025/年内财务环比.xlsx'}
        if field=='periods':
            expected.update(['行业/000001甲/逐年财务同比.xlsx','行业/行业财务对比.xlsx'])
        self.assertEqual({name for name in before if before[name]!=after[name]},expected)

    @settings(max_examples=8)
    @given(st.binary(min_size=1,max_size=128))
    def test_workbook_must_exist_and_match_both_hashes(self,content):
        with tempfile.TemporaryDirectory(dir=CACHE) as temp:
            root=Path(temp)
            name="a.xlsx"
            expect={name:dict(input="valid",file=hashlib.sha256(content).hexdigest())}
            plan=lambda value:batch.changed_books(root,{name:value},expect)
            self.assertEqual(plan("valid"),[name])
            (root/name).write_bytes(content)
            self.assertEqual(plan("valid"),[])
            self.assertEqual(plan("different"),[name])
            (root/name).write_bytes(content+b'!')
            self.assertEqual(plan("valid"),[name])

    @settings(max_examples=8)
    @given(st.binary(min_size=1,max_size=64))
    def test_ashare_reuse_requires_exact_content_and_same_announcement(self,body):
        row=dict(code='600000',title='年报',year=2025,period='年报',published='2026-03-31',
                 url='https://example.invalid/a.pdf',content_status='verified')
        with tempfile.TemporaryDirectory(dir=CACHE) as temp:
            pdf=Path(temp)/'年报.pdf'
            pdf.write_bytes(body)
            prior=dict(row,content_sha256=cn.pdf_digest(pdf))
            with patch.object(cn,'assess_pdf',side_effect=RuntimeError('needs validation')):
                client=cn.Cninfo(True,0)
                client.download(dict(row),pdf,None,prior)
                with self.assertRaises(RuntimeError):
                    client.download(dict(row,title='年报（更正）'),pdf,None,prior)
                pdf.write_bytes(bytes([body[0]^1])+body[1:])
                with self.assertRaises(RuntimeError):
                    client.download(dict(row),pdf,None,prior)

    @settings(max_examples=12)
    @given(st.integers(0,3), st.booleans())
    def test_inventory_separates_missing_local_files_and_unpublished_periods(self,absent,wrong_size):
        with tempfile.TemporaryDirectory(dir=CACHE) as temp:
            root=Path(temp)
            a=root/'财报/一季报.pdf'
            h=root/'财报/港交所中报.pdf'
            a.parent.mkdir()
            if not absent&1:
                a.write_bytes(b'x'*1200)
            if not absent&2:
                h.write_bytes(b'y'*(1200+int(wrong_size)))
            a_rows=[{'PDF状态':'已下载','文件':'财报/一季报.pdf'},
                    {'PDF状态':'未检索到A股公告','文件':''}]
            h_rows=[{'本地文件':'财报/港交所中报.pdf','字节数':'1200'}]
            with patch.object(jobs,'records',side_effect=[a_rows,h_rows]):
                n,missing=jobs.scan_archive(root)
            self.assertEqual(n,2)
            self.assertEqual(a.relative_to(root) in missing,bool(absent&1))
            self.assertEqual(h.relative_to(root) in missing,bool(absent&2) or wrong_size)

    @settings(max_examples=10)
    @given(st.integers(1,1000),st.booleans())
    def test_announcement_changes_invalidate_the_right_workbooks(self,n,downloaded):
        company=dict(symbol='000001.SZ',name='甲',sector='同行',periods={},checks={},details={})
        row=dict(symbol=company['symbol'],year=2020,period='年报',published='2021-03-25',
                 downloaded=downloaded,url=f'https://example.invalid/{n}')
        data=dict(years=[2020,2021],companies=[company,dict(company,symbol='000002.SZ',name='乙')],
                  announcements=[row],sourceFields={})
        before=batch.workbook_keys(data)
        row['url']+='-corrected'
        after=batch.workbook_keys(data)
        self.assertEqual({k for k in before if before[k]!=after[k]},
                         {'同行/000001甲/2020/年内财务环比.xlsx','同行/行业财务对比.xlsx'})

class IndependentStages(unittest.TestCase):
    @given(st.sampled_from(['collect_market_checks.py','validate_valuation_percentiles_em.py']))
    def test_both_checks_are_required_before_downstream_reads(self, failing):
        from threading import Barrier
        join=Barrier(2,timeout=3)
        called=[]
        def run(stage, percent, label, script, *args, **kwargs):
            name=Path(script).name
            if name in ('collect_market_checks.py','validate_valuation_percentiles_em.py'):
                join.wait()
                if name==failing:
                    raise RuntimeError(failing)
            called.append(name)
        with patch.object(jobs,'run',side_effect=run),patch.object(jobs,'progress'):
            with self.assertRaisesRegex(RuntimeError,failing):
                jobs.update_market(ROOT,jobs.read(ROOT/jobs.MODEL)['asof'])
        self.assertEqual(called[0],'update_daily_market.py')
        self.assertEqual(len(called),2)
        self.assertNotIn('collect_facts.py',called)

    @given(st.binary(min_size=1,max_size=100))
    def test_corrupted_deflate_is_never_a_cache_hit(self, data):
        with tempfile.TemporaryDirectory(dir=CACHE) as folder:
            base=Path(folder)
            for name in ('财报','采集/数据/ths','采集/代码'):
                (base/name).mkdir(parents=True)
            target=base/'采集/数据/ths/bad.gz'
            other=base/'good.gz'
            other.write_bytes(gzip.compress(data))
            broken=bytearray(other.read_bytes())
            broken[10] |= 6
            target.write_bytes(broken)
            now=datetime.now(jobs.BJ)
            marker=base/'marker'
            marker.write_text(json.dumps(dict(started=now.isoformat(),digest='irrelevant')))
            self.assertIsNone(jobs.recent_check(base,marker,now))
            self.assertFalse(jobs.unchanged(target,other))
