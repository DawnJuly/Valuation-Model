import json
import os
import sys
from pathlib import Path

from hypothesis import settings

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / '网页'
CACHE = WEB / '.cache'
CACHE.mkdir(exist_ok=True)
os.environ['HYPOTHESIS_STORAGE_DIRECTORY'] = str(CACHE / 'hypothesis')
DATA = ROOT / '模型/数据'
sys.path[:0] = [str(ROOT / d) for d in ('模型/代码', '模型/代码/shared', '采集/代码')]
settings.register_profile('valuation', max_examples=70, deadline=None, derandomize=True, database=None)
settings.load_profile('valuation')


def read(name):
    return json.loads((DATA / name).read_bytes())


MODEL = read('model.json')
STOCKS = {s['code']: s for s in MODEL['stocks']}
