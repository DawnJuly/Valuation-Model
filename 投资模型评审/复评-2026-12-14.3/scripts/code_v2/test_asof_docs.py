# -*- coding: utf-8 -*-
import json, sys
from pathlib import Path
sys.path.insert(0, r'D:/Files/06_财报/a_share_finance/投资模型/代码')
import generate_reports
d=json.loads(Path(r'D:/Files/06_财报/a_share_finance/投资模型/数据/model.json').read_text(encoding='utf-8'))
d['asof']='2027-01-15'
out=Path(r'D:/Files/06_财报/投资模型评审/复评-2026-12-14.3/scripts/code_v2/out/reports_asof')
generate_reports.generate(d,out)
print('done')
