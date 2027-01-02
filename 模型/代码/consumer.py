from base import IndustryModel




class FoodBeverage(IndustryModel):
    sector = '食品饮料'
    family = 'growth'
    method = '统一所有者收益 DCF'

    def group_note(self, ctx, lines, items):
        lines.extend(['', '本组包含乳品、啤酒、调味品、饮料和肉制品。'])

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            if inputs.get('method') == 'cash_bridge':
                assert inputs.get('cash_balance') is not None, stock['code']
                assert inputs.get('reserve_ratio') is not None, stock['code']
                assert inputs.get('financial_asset_factor') is not None, stock['code']
            else:
                assert not inputs, stock['code']
