"""家电：盈利锚 DCF（未做内需/出口分部），沿用混合盈利锚。"""
from .base import IndustryModel


class Model(IndustryModel):
    sector = '家电'
    family = 'growth'
    method = '盈利锚 DCF（未做内需/出口分部）'

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert not stock.get('forecast_inputs'), stock['code']
            assert stock['val_normal'] is not None, stock['code']
