"""证券公司母公司风险控制指标。只接受唯一的当期列，冲突时停止写入。"""
import hashlib
import json
import re
from pathlib import Path

FIELDS = ('风险覆盖率', '资本杠杆率', '流动性覆盖率', '净稳定资金率')


def extract(text):
    values = []
    for field in FIELDS:
        hits = re.findall(r'^\s*' + field + r'[ \t]*(?:[（(]%[）)])?[ \t]+(\d+\.\d+)%?[ \t]+\d+\.\d+', text, re.M)
        if len(set(hits)) != 1:
            raise ValueError(field + '当期列缺失或冲突')
        values.append(float(hits[0])/100)
    return values


def collect(root, stocks, archive=None):
    archive = archive or root
    import subprocess
    target = root/'模型/数据/券商风险指标.json'
    data = json.loads(target.read_text(encoding='utf8')) if target.exists() else {}
    result = {}
    for stock in stocks:
        if stock['sector'] != '证券':
            continue
        code, period = stock['code'], stock['period']
        title = {'03':'一季报','06':'中报','09':'三季报','12':'年报'}[period[5:7]]
        pdf = archive/f"财报/证券/{code[:6]}{stock['name']}/{period[:4]}/{title}.pdf"
        key = hashlib.sha256(pdf.read_bytes()).hexdigest()
        old = data.get(code, {})
        ratios = old.get('ratios') if old.get('sha256') == key and old.get('period') == period else None
        if not ratios:
            text = subprocess.check_output(['pdftotext','-layout','-enc','UTF-8',str(pdf),'-']).decode('utf8')
            if stock['name'] not in text or code[:6] not in text or period[:4] not in text:
                raise ValueError(code+' 报告身份不匹配')
            ratios = extract(text)
        result[code] = dict(period=period, notice=stock['notice'], ratios=ratios,
                            source=pdf.relative_to(archive).as_posix(), sha256=key)
    if result and result != data:
        tmp = target.with_suffix('.tmp')
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n',encoding='utf8')
        tmp.replace(target)


if __name__ == '__main__':
    import sys
    root = Path(__file__).resolve().parents[2]
    model = root/(sys.argv[1] if len(sys.argv)>1 else '模型/数据/model.json')
    collect(root,json.loads(model.read_text(encoding='utf8'))['stocks'])
