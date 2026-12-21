"""Unified growth-manufacturing sectors valued by the two-engine expansion forecast."""
from .base import IndustryModel

EXPANSION_METHOD = '分部收入 FCFF＋EV/EBITDA 互检'


class _ExpansionSector(IndustryModel):
    family = 'growth'
    method = EXPANSION_METHOD

    def forecast(self, env):
        from expansion import forecast_for_env
        return forecast_for_env(env)

    def audit(self, ctx):
        for stock in ctx.sector(self.sector):
            inputs = stock.get('forecast_inputs') or {}
            assert inputs.get('method') == 'expansion_dual', stock['code']
            assert len(inputs.get('cases') or []) == 3, stock['code']
            assert len(inputs.get('ev_cases') or []) == 3, stock['code']


class PrintedCircuitBoard(_ExpansionSector):
    sector = '印制电路板'
    forecast_sectors = ('印制电路板',)


class IntegratedCircuitPackaging(_ExpansionSector):
    sector = '集成电路封测'
    forecast_sectors = ('集成电路封测',)


class GlassFiber(_ExpansionSector):
    sector = '玻璃玻纤'
    forecast_sectors = ('玻璃玻纤',)


class SyntheticResin(_ExpansionSector):
    sector = '合成树脂'
    forecast_sectors = ('合成树脂',)
