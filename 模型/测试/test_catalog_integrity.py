"""样本目录完整性：正式样本、缓存与归档只能包含当前公司，不能残留已移除公司。"""
from pathlib import Path
import csv
import json
import re
import unittest

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / '采集' / '数据'
MODEL_DATA = REPO / '模型' / '数据'
ARCHIVE = REPO / '财报'
EXPECTED_COUNT = 47

# 已退出样本的历史证券代码；只用于回归检查，不属于项目数据。
RETIRED_CODES = {'600584.SH', '601857.SH', '002156.SZ', '002463.SZ', '601899.SH', '601628.SH',
                 '601898.SH', '600674.SH', '600406.SH', '600026.SH', '600030.SH', '601298.SH', '601319.SH'}


def _rows(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        yield from csv.DictReader(f)


class CatalogIntegrityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows = list(_rows(DATA / 'companies.csv'))
        cls.registry = {row['代码'].strip(): row['公司'].strip() for row in rows}
        cls.rows = rows
        cls.model = json.loads((MODEL_DATA / 'model.json').read_text(encoding='utf-8'))
        cls.codes = set(cls.registry)

    def test_company_registry_is_unique_and_contains_no_retired_company(self):
        self.assertEqual(len(self.rows), EXPECTED_COUNT)
        self.assertEqual(len(self.registry), EXPECTED_COUNT)
        self.assertTrue(all(re.fullmatch(r'\d{6}\.(SH|SZ)', code) for code in self.codes))
        self.assertFalse(self.codes & RETIRED_CODES)

    def test_model_snapshot_has_exactly_the_registry_companies(self):
        stocks = self.model['stocks']
        self.assertEqual(len(stocks), EXPECTED_COUNT)
        self.assertEqual({stock['code'] for stock in stocks}, self.codes)
        self.assertEqual({stock['code']: stock['name'] for stock in stocks}, self.registry)

    def test_archived_company_directories_match_the_registry(self):
        dirs = [company for sector in ARCHIVE.iterdir() if sector.is_dir() and sector.name != '数据核验'
                for company in sector.iterdir() if company.is_dir()]
        self.assertEqual(len(dirs), EXPECTED_COUNT)
        archived = [company.name[:6] for company in dirs]
        self.assertEqual(len(set(archived)), EXPECTED_COUNT)
        self.assertEqual(set(archived), {code.split('.')[0] for code in self.codes})
        by_prefix = {code.split('.')[0]: name for code, name in self.registry.items()}
        for company in dirs:
            self.assertRegex(company.name, r'^\d{6}\S+', str(company))
            self.assertEqual(company.name[6:].strip(), by_prefix[company.name[:6]], str(company))

    def test_quote_and_financial_caches_cover_only_the_registry_companies(self):
        cache = DATA / '采集缓存'
        finance = list((cache / 'finance' / 'ths').iterdir())
        self.assertEqual(len(finance), EXPECTED_COUNT * 3)
        finance_codes = {path.name[:9] for path in finance}
        self.assertEqual(finance_codes, self.codes)
        self.assertEqual({path.name[9:] for path in finance}, {'-benefit.json.gz', '-cash.json.gz', '-debt.json.gz'})

        for directory, pattern, per_code in (('kline', r'^\d{6}\.(SH|SZ)\.json\.gz$', 1),
                                             ('valuation_em', r'^\d{6}\.(SH|SZ)\.json\.gz$', 1),
                                             ('valuation', r'^\d{6}\.(SH|SZ)-(pe|pb)\.json\.gz$', 2)):
            files = [path.name for path in (cache / directory).iterdir() if re.match(pattern, path.name)]
            self.assertEqual(len(files), EXPECTED_COUNT * per_code, directory)
            self.assertEqual({name[:9] for name in files}, self.codes, directory)

        dividends = list(_rows(cache / 'dividends' / '历史分派.csv'))
        self.assertTrue(dividends)
        self.assertLessEqual({row['代码'].strip() for row in dividends}, self.codes)

    def test_auxiliary_registries_reference_only_current_codes(self):
        specs = [
            (DATA / '采集清单.csv', '证券代码'),
            (DATA / '上市前报告补查.csv', '证券代码'),
            (DATA / '报表缺失白名单.csv', '证券代码'),
            (DATA / '港股采集清单.csv', '证券代码'),
            (REPO / '财报' / '采集清单.csv', '证券代码'),
            (MODEL_DATA / '治理公告索引.csv', '代码'),
            (MODEL_DATA / '三年价格回测.csv', '代码'),
            (MODEL_DATA / '两地普通股同日行情.csv', 'A代码'),
        ]
        for path, column in specs:
            values = {row[column].strip() for row in _rows(path)}
            self.assertTrue(values, str(path))
            self.assertLessEqual(values, self.codes, str(path))

        verification = sorted((ARCHIVE / '数据核验').glob('*.csv'))
        self.assertTrue(verification)
        for path in verification:
            values = {row['证券代码'].strip() for row in _rows(path)}
            self.assertTrue(values, str(path))
            self.assertLessEqual(values, self.codes, str(path))

        observations = (MODEL_DATA / '研究观测.jsonl').read_text(encoding='utf-8').splitlines()
        self.assertTrue(observations)
        for line in observations:
            self.assertLessEqual(set(json.loads(line)['stocks']), self.codes)

    def test_auxiliary_valuation_inputs_reference_only_current_codes(self):
        checks = []
        restricted = json.loads((MODEL_DATA / '受限资金.json').read_text(encoding='utf-8'))
        checks.extend(row['code'] for row in restricted['rows'])
        environment = json.loads((MODEL_DATA / '环境义务.json').read_text(encoding='utf-8'))
        checks.extend(row['code'] for row in environment['companies'])
        post = json.loads((MODEL_DATA / '期后资本与分派.json').read_text(encoding='utf-8'))
        checks.extend(row['code'] for row in post['dividends'])
        checks.extend(row['code'] for row in post['capital'])
        insurance = json.loads((MODEL_DATA / '保险内含价值.json').read_text(encoding='utf-8'))
        checks.extend(code for code in insurance if not code.startswith('_'))
        self.assertTrue(checks)
        self.assertLessEqual(set(checks), self.codes)


if __name__ == '__main__':
    unittest.main()
