"""通信：资本开支后现金流。"""
from .base import IndustryModel


class Model(IndustryModel):
    sector = '通信'
    family = 'cash'
    method = '资本开支后经营现金流 DCF'

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert not stock.get('forecast_inputs'), stock['code']
            assert stock['val_normal'] is not None, stock['code']
