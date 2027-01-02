"""只读正式快照与三表缓存，生成逐企业的现金及少数权益敏感性。"""
from pathlib import Path
from statistics import median
from copy import deepcopy
import json
import math
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / name) for name in ('模型/代码/shared','模型/代码','采集/代码')]
from assemble_model import CACHE
from history import field, table_cache, ttm
from industry_valuation import run_cases


def amount(table, day, key, rolling=False):
    x = (ttm if rolling else field)(table, day, key)
    return x / 1e8 if x is not None else None


def show(x):
    return '—' if x is None else f'{x:.2f}'


def share_of_profit(net, parent):
    if net is None or net <= 0 or parent is None or not 0 <= parent <= net:
        return None
    return 1-parent/net


def diagnose(data):
    rows, enterprises, owners = [], [], []
    for s in data['stocks']:
        d = s.get('central_dcf')
        f = s.get('forecast_inputs') or {}
        valid = d and not (s.get('publication_hold') or s.get('val_partial'))
        events = [e for e in data.get('dividends', []) if e[0] == s['code'][:6]
                  and s['period'] < e[1] <= data['asof'] and e[3] > 0]
        name, day = s['name'], s['period']
        paid = sum(e[3]*e[4]/1e9 for e in events)
        sector = s['sector']
        restricted = s.get('restricted_cash_deduct_yi')
        if not valid:
            rows.append([name, sector, show(paid), '—', '—', '—', show(restricted), '—', '独立口径'])
            continue
        def value(row):
            return run_cases(deepcopy(row), data['industry_valuation'][sector],
                             data['sectors'][sector], data['asof'])[1]
        if not math.isclose(value(s),s['val_central_final'],abs_tol=1e-8):
            raise ValueError(name+' 估值底稿不一致')
        if s.get('cash_distributed') is not None and not math.isclose(paid, s['cash_distributed'], abs_tol=1e-8):
            raise ValueError(name+' 期后派现未调和')
        a,b,p = [table_cache(CACHE, s['code'], k) for k in ('cash','debt','benefit')]
        gross = amount(b,day,'cash')
        equiv = amount(a,day,'period_cash_and_equivalents_overage')
        interest = amount(p,day,'financial_interest_income',True)
        diff = gross-equiv if None not in (gross,equiv) else None
        bridge, base, shares = d['bridge'], s['val_central_final'], s['shares']
        method = f.get('method')
        flag = 'FCFF' if method == 'enterprise' else '股权'
        rows.append([name,sector,show(paid),show(gross),show(equiv),show(diff),show(restricted),show(interest),flag])
        if method == 'enterprise':
            nci = amount(b,day,'minority_equity')
            rates = []
            for year in s['annual_finance'][:3]:
                dt = str(year['year'])+'-12-31'
                q = share_of_profit(amount(p,dt,'net_profit'), amount(p,dt,'parent_holder_net_profit'))
                if q is not None:
                    rates.append(q)
            q = (f.get('economic_minority') or {}).get('share')
            if q is None:
                q = median(rates) if len(rates)>=2 else None
            book_only = deepcopy(s)
            if book_only.get('forecast_inputs'):
                book_only['forecast_inputs'].pop('economic_minority', None)
            book_trial = value(book_only)
            enabled = bool(f.get('economic_minority'))
            profit_trial = show(base) if enabled else '—'
            # 末期下一年 FCFF 由现值精确反推，无需复制引擎的税率和利润率规则。
            terminal = d['terminal']*shares*(1+d['rate'])**d['years']*(d['rate']-d['growth'])
            nopat = f['revenue']*f['anchor']*(1-f['tax'])
            normalized = nopat*(1-d['growth']/f['secondary'])
            proxy = s.get('fcf3')
            if normalized > 0 and proxy is not None and proxy > 0:
                scaled = max(0.,bridge + (base-bridge)*proxy/normalized)
            else:
                scaled = None
            enterprises.append([name,show(base),show(nci),f'{q:.1%}' if q is not None else '—',
                                '是' if enabled else '否',show(book_trial),profit_trial,
                                show(terminal),show(normalized),show(proxy),show(scaled)])
        else:
            cash = s.get('excess_cash_ps') or 0
            narrow = None
            if diff is not None and s.get('cash_parent_share') is not None:
                extra = max(0., diff - (restricted or 0.))
                narrow = base - min(max(cash,0.), extra*s['cash_parent_share']/shares)
            shock = None
            if not method and cash > 0 and interest and s.get('val_normal'):
                tax = amount(p,day,'income_tax_expense',True)
                pretax = amount(p,day,'profit_total',True)
                if pretax and pretax > 0 and tax is not None and 0<=tax<=pretax:
                    lost = .60*interest*(1-tax/pretax)*s['cash_parent_share']
                    shock = cash+(base-cash)*max(0.,1-lost/s['val_normal'])
            owners.append([name,show(base),show(cash),show(narrow),show(shock),
                           show(s.get('dps')/d['rate'] if s.get('dps') is not None else None)])
    return rows, enterprises, owners


def table(header, items):
    return ['| '+' | '.join(row)+' |' for row in [header,['---']*len(header),*items]]


def main():
    data=json.loads((ROOT/'模型/数据/model.json').read_bytes())
    rows, enterprises, owners=diagnose(data)
    out=['# 全样本现金流交叉检验','',f"估值日 {data['asof']}。金额为亿元，股价为元。敏感性各自独立，均不回写价格、评级或排名。横线表示不适用、无可靠输入或不满足实验前提。",
         '', '## 期后分红与现金分类','',
         '期后派现按财报期末后至估值日已除息的普通股现金汇总；企业现金流和股权现金流路径已在估值中扣除，银行、保险、证券、高速公路与港口按各自口径独立处理。受限资金取模型扣除额，即受限明细与“货币资金减现金等价物”差额的孰低值；二者口径不同，差额不能全部视为受限。利息收入取滚动财务费用项下金额。','']
    out += table(['企业','行业','期后派现','货币资金','现金及等价物','差额','受限资金','利息收入','口径'], rows)
    out += ['', '## 企业现金流','',
            '企业主值已对满足条件的公司按近三年少数股东损益占比启用经济少数股东，其余保留账面少数股东权益。下表并列账面少数试算价（移除经济少数规则后的重算值）与实际主值；利润份额试算价仅在经济少数启用时列示，未启用时以横线表示。利润份额随周期波动，不能替代子公司的独立估值。','',
            '终值首年为显式期后第一年 FCFF。按当期收入折算的稳态现金为收入×中性经营利润率×(1−税率)×(1−永续增长/再投资回报率)。用近三年经营净现金减购建支出的中位数替代这项稳态现金，等比例缩放显式期和终值现值，净调整固定。历史差额含营运资金和扩产波动，试算只用于衡量敏感性。','']
    out += table(['企业','中性价','账面少数','少数利润份额','经济少数启用','账面少数试算价','利润份额试算价','终值首年','当期规模稳态现金','三年现金中位','现金试算价'], enterprises)
    out += ['', '## 股权现金流','',
            '窄现金实验在模型已扣受限资金的基础上，再扣货币资金与现金等价物差额中超过受限扣除额的部分，并乘归母比例。利息实验在模型已按超额现金占比扣减部分利息之后，再假设全部滚动财务利息收入都来自已单列资产，按盈利权重60%、滚动有效税率与归母比例追加扣减；它未加回模型已扣部分，也未扣现金端40%，是偏保守的增量上界，不是全额口径的替代值，仅作敏感性。二者均不适用于专用预测企业。','',
            '股利实验以滚动实派每股现金除以股权折现率，假设下一年起永远持平，不加现金桥和回购。它描述分红情景，未必等于可分配能力。','']
    out += table(['企业','中性价','每股单列现金','窄现金试算价','利息试算价','固定派息试算价'], owners)
    target=Path(__file__).with_name('现金流交叉检验.md')
    target.write_text('\n'.join(out)+'\n',encoding='utf8')
    print(len(rows),len(enterprises),len(owners))


if __name__ == '__main__':
    main()
