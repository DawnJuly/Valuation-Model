"""白酒：盈利锚 DCF（未做量价/渠道分部），沿用混合盈利锚。"""
from .base import IndustryModel


class Model(IndustryModel):
    sector = '白酒'
    family = 'growth'
    method = '盈利锚 DCF（未做量价/渠道分部）'

    def group_note(self, ctx, lines, items):
        lines.extend(['', '白酒单独排名，估值参数沿用拆分时的设置。可从报告末尾打开公司财报目录。'])

    def closing_note(self, ctx, lines, items):
        if ctx.data.get('review_policy'):
            lines.extend(['五粮液的近 12 个月股息含同一财年的中期和年度派息，持续性需结合盈利和现金覆盖判断。近期景气采用重述后可比单季同比；跨口径 CAGR 留空。', ''])

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert not stock.get('forecast_inputs'), stock['code']
            assert stock['val_normal'] is not None, stock['code']
