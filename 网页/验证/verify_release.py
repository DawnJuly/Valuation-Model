"""Replay the published snapshot in a private directory. No refresh of external data."""
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from context import ROOT, DATA, MODEL, CACHE
from openpyxl import load_workbook


def run(path,*args):
    subprocess.run([sys.executable,'-X','utf8','-B',str(ROOT/path),*map(str,args)],cwd=ROOT,check=True)


def cells(path):
    book=load_workbook(path,data_only=False)
    try:
        return {s.title:[[(c.value,c.number_format) for c in row] for row in s.iter_rows()] for s in book}
    finally:
        book.close()


with TemporaryDirectory(dir=CACHE) as tmp:
    work=Path(tmp)
    em=work/'em.json'
    run('采集/代码/validate_valuation_percentiles_em.py','--offline','--output',em)
    assert json.loads(em.read_bytes())==json.loads((DATA/'东方财富辅助估值分位.json').read_bytes())
    priced=work/'priced.json'
    snap=work/'model.json'
    run('模型/代码/shared/refresh_prices.py','--snapshot',DATA/'model.json','--ths',DATA/'行情股本与分红.json','--output',priced)
    run('模型/代码/shared/industry_valuation.py','--snapshot',priced,'--output',snap)
    run('模型/代码/shared/audit.py','--snapshot',snap)
    run('模型/代码/shared/rebuild.py','--snapshot',snap,'--write-snapshot','--output',work)
    actual=json.loads(snap.read_bytes())
    assert actual==MODEL,[k for k in MODEL if actual.get(k)!=MODEL[k]]
    reports=list(work.rglob('*.md'))
    assert len(reports) == 5, reports
    for p in reports:
        assert p.read_text('utf8')==(ROOT/p.relative_to(work)).read_text('utf8'),p
    name='投资优先级与估值模型.xlsx'
    rebuilt = cells(work/name)
    assert len(rebuilt) == 7 and rebuilt == cells(ROOT/name), list(rebuilt)
    print('重新发布一致，快照全部字段、',len(reports),'份 Markdown、七张工作表的单元格值及数字格式')
