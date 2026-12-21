# 代码

重算入口为 rebuild.py。industry_valuation.py 和 valuation_engines.py 计算原 104 家的三种估值情景，audit.py 独立检查快照。expansion.py 从同花顺缓存和年报输入计算新增 14 家的 FCFF 与 EV/EBITDA 互检；expansion_backtest.py 复现被否决的扩样价格候选。
