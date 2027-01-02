"""Replay the published snapshot in a private directory. No refresh of external data."""
import json
import hashlib
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from context import ROOT, DATA, MODEL, CACHE
from openpyxl import load_workbook


def run(path,*args):
    subprocess.run([sys.executable,'-X','utf8','-B',str(ROOT/path),*map(str,args)],cwd=ROOT,check=True)


def cells(path,snapshot):
    book=load_workbook(path,data_only=False)
    try:
        assert book.properties.identifier=='urn:sha256:'+hashlib.sha256(snapshot.read_bytes()).hexdigest(), path
        return {s.title:[[(c.value,c.number_format) for c in row] for row in s.iter_rows()] for s in book}
    finally:
        book.close()


def check_web_release():
    """网页发布件必须来自当前前后端源文件，且 Java 测试全部通过。"""
    jar = ROOT / '网页/构建产物/valuation.jar'
    dist = ROOT / '网页/前端/dist'
    reports = ROOT / '网页/构建产物/surefire-reports'
    assert jar.is_file() and jar.stat().st_size > 0, '缺少网页发布包'
    assert dist.is_dir(), '缺少前端构建产物'
    assets = sorted(p for p in dist.rglob('*') if p.is_file())
    assert assets, '前端构建产物为空'
    with zipfile.ZipFile(jar) as archive:
        names = set(archive.namelist())
        for asset in assets:
            member = 'BOOT-INF/classes/static/' + asset.relative_to(dist).as_posix()
            assert member in names, f'发布包缺少前端文件 {member}'
            assert archive.read(member) == asset.read_bytes(), f'发布包前端文件与构建产物不一致 {member}'
    sources = [p for p in (ROOT / '网页/后端').rglob('*.java') if p.is_file()]
    sources += [p for p in (ROOT / '网页/前端/src').rglob('*') if p.is_file()]
    for extra in ('网页/前端/package.json', '网页/前端/vite.config.js', '网页/前端/vite.config.ts',
                  '网页/后端/pom.xml', '网页/后端/main/resources/application.properties'):
        path = ROOT / extra
        if path.is_file():
            sources.append(path)
    assert sources, '缺少网页源文件'
    newest = max(sources, key=lambda p: p.stat().st_mtime)
    assert jar.stat().st_mtime + 1 >= newest.stat().st_mtime, f'发布包早于源文件 {newest.relative_to(ROOT)}'
    assert reports.is_dir(), '缺少 Java 测试报告'
    files = sorted(reports.glob('*.txt'))
    assert files, '缺少 Java 测试报告'
    newest_report = max(files, key=lambda p: p.stat().st_mtime)
    assert newest_report.stat().st_mtime + 1 >= newest.stat().st_mtime, (
        f'Java 测试报告早于源文件 {newest.relative_to(ROOT)}，请先运行 start.ps1 -BuildOnly')
    tests = failures = errors = skipped = 0
    for report in files:
        match = re.search(r'Tests run: (\d+), Failures: (\d+), Errors: (\d+), Skipped: (\d+)', report.read_text('utf8'))
        assert match, f'无法识别的 Java 测试报告 {report.name}'
        total, fail, error, skip = map(int, match.groups())
        tests += total
        failures += fail
        errors += error
        skipped += skip
    assert tests > 0 and failures == 0 and errors == 0 and skipped == 0, (
        f'Java 测试未全部通过 tests={tests} failures={failures} errors={errors} skipped={skipped}')
    print(f'网页发布包与当前前端产物一致，Java {tests} 项测试通过')


with TemporaryDirectory(dir=CACHE) as tmp:
    work=Path(tmp)
    em=work/'em.json'
    run('采集/代码/validate_valuation_percentiles_em.py','--offline','--output',em)
    assert json.loads(em.read_bytes())==json.loads((DATA/'东方财富辅助估值分位.json').read_bytes())
    from assemble_model import CACHE as finance, manifest_rows, notices_by_code
    from collect_leaders import from_model
    assert from_model(MODEL,finance,notices_by_code(manifest_rows())) == json.loads((DATA/'同行业核验.json').read_bytes())
    priced=work/'priced.json'
    snap=work/'model.json'
    run('模型/代码/shared/assemble_model.py','--snapshot',DATA/'model.json','--source',DATA/'行情股本与分红.json','--inputs-only','--output',priced)
    run('模型/代码/shared/industry_valuation.py','--snapshot',priced,'--output',snap)
    run('模型/代码/shared/audit.py','--snapshot',snap)
    run('模型/代码/shared/rebuild.py','--snapshot',snap,'--write-snapshot','--output',work)
    actual=json.loads(snap.read_bytes())
    assert actual==MODEL,[k for k in MODEL if actual.get(k)!=MODEL[k]]
    reports=list(work.rglob('*.md'))
    assert len(reports) == 5, reports
    for p in reports:
        report=p.read_text('utf8')
        assert report==(ROOT/p.relative_to(work)).read_text('utf8'),p
        assert 'None起' not in report and '| None |' not in report,p
        for row in report.splitlines():
            if row.startswith('|'):
                assert not {'基础分','加分合计','真龙头加分','风险扣分','A/H 加分','总扣分'} & set(map(str.strip,row.split('|'))),p
    name='投资优先级与估值模型.xlsx'
    rebuilt = cells(work/name,snap)
    assert len(rebuilt) == 7 and rebuilt == cells(ROOT/name,DATA/'model.json'), list(rebuilt)
    print('重新发布一致，快照全部字段、',len(reports),'份 Markdown、七张工作表的单元格值及数字格式')

check_web_release()
