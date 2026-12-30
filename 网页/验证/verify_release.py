"""Replay the published snapshot in a private directory. No refresh of external data."""
import json
import hashlib
import subprocess
import sys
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
    run('模型/代码/shared/assemble_model.py','--snapshot',DATA/'model.json','--source',DATA/'行情股本与分红.json','--output',priced)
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
