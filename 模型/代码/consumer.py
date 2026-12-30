from base import IndustryModel




class FoodBeverage(IndustryModel):
    sector = '食品饮料'
    family = 'growth'
    method = '经营现金流 DCF（按流动资产与负债证据桥接）'

    def group_note(self, ctx, lines, items):
        lines.extend(['', '本组包含乳品、啤酒、调味品、饮料和肉制品。'])

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            if stock['code'] in ctx.data['conflict_revision'].get('cash_bridge', {}):
                assert inputs.get('method') == 'cash_bridge', stock['code']
                assert inputs.get('cash_balance') is not None, stock['code']
            else:
                assert not inputs, stock['code']
