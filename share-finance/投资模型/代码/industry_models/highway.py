"""高速公路：有限期路产现金流。"""
from .base import IndustryModel


class Model(IndustryModel):
    sector = '高速公路'
    family = 'toll'
    method = '有限期路产现金流'
    core_share = .45

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            assert stock['val_term'] is not None and 4 < stock['val_term'] < 6, stock['code']
            assert stock['val_start'] is not None and stock['val_normal'] is not None, stock['code']
            assert '核心路产' in stock['val_note'], stock['code']
