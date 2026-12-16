import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


PACKAGE = Path(__file__).resolve().parents[1]
MODEL = PACKAGE / '数据/model.json'
SOURCE = PACKAGE / '数据/同花顺输入-2026-12-16.json'


@unittest.skipUnless((PACKAGE.parent / '数据/采集缓存/finance/ths').is_dir(), '需要本机同花顺缓存')
class RefreshWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.original = json.loads(MODEL.read_text(encoding='utf-8'))

    def run_cli(self, filename, output, *args):
        subprocess.run(
            [sys.executable, '-B', str(PACKAGE / '代码' / filename), '--snapshot', str(MODEL),
             '--output', str(output), *args],
            env={**os.environ, 'PYTHONIOENCODING': 'utf-8'}, check=True, capture_output=True, text=True,
            encoding='utf-8',
        )
        return json.loads(output.read_text(encoding='utf-8'))

    def test_reestimate_preserves_published_version_and_comparison_baseline(self):
        with TemporaryDirectory() as temp:
            result = self.run_cli('industry_valuation.py', Path(temp) / 'model.json')
        for key in ('model_version', 'prior_audit', 'previous_valuation'):
            self.assertEqual(result.get(key), self.original.get(key), key)

    def test_replaying_close_preserves_existing_monthly_valuations(self):
        with TemporaryDirectory() as temp:
            result = self.run_cli('refresh_prices.py', Path(temp) / 'model.json', '--ths', str(SOURCE))
        self.assertEqual(result['history'], self.original['history'])
        for old, new in zip(self.original['stocks'], result['stocks']):
            for key in ('pe_pos', 'pb_pos', 'em_close', 'em_div_yield'):
                self.assertEqual(old[key], new[key], (old['code'], key))

    def test_new_close_without_eastmoney_does_not_reuse_previous_quote(self):
        source = json.loads(SOURCE.read_text(encoding='utf-8'))
        day = source['asof'].replace('-', '')
        source['asof'] = '2026-12-17'
        source['price_fallback'] = {}
        for prices in source['prices'].values():
            prices['20261217'] = prices[day]
        with TemporaryDirectory() as temp:
            path = Path(temp)
            ths = path / 'market.json'
            ths.write_text(json.dumps(source), encoding='utf-8')
            result = self.run_cli('refresh_prices.py', path / 'model.json', '--ths', str(ths))
        self.assertEqual(result['asof'], '2026-12-17')
        for old, new in zip(self.original['stocks'], result['stocks']):
            self.assertTrue(all(new.get(key) is None for key in
                                ('em_close', 'em_pe', 'em_pb', 'em_shares', 'em_div_yield')), new['code'])
            self.assertEqual(old.get('q3em'), new.get('q3em'))
