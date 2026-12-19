"""Shared contract for the 21 industry models."""
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import common


@dataclass
class ReportContext:
    """Read-only context passed to industry report hooks."""
    data: dict
    stocks: list
    factors: list
    factor_ids: list
    sectors: dict
    selection: dict
    n: Callable
    p: Callable
    interval: Callable
    web: Callable
    local: Callable
    table: Callable
    small: Callable
    group: Callable
    mid: Callable
    band: Callable


@dataclass
class AuditContext:
    """Read-only context passed to industry audit hooks."""
    data: dict
    stocks: list
    cache: Path

    def sector(self, name):
        return [s for s in self.stocks if s['sector'] == name]


class IndustryModel:
    """Base class. A subclass owns one sub-industry's rules and exceptions."""

    sector = ''
    family = ''
    roe_cap = 0.22
    method = ''
    forecast_sectors = ()
    legacy_range = None
    core_share = None
    special_without_forecast = False

    def inputs(self, stock, profile, asof, conflict_review=False):
        """Return (start, normal, core_term, limitation) for anchor-based families."""
        return common.inputs_for(self, stock, profile, asof, conflict_review)

    def wants_forecast(self, stock, liquidity=False):
        return bool(liquidity) or stock['sector'] in self.forecast_sectors

    def forecast(self, env):
        """Build forecast_inputs. Enabled families must return a dict; others return None."""
        return None

    def apply_special(self, env, forecast, special):
        """Overlay company-specific assumptions (cash bridge, segments, pipeline, NAV)."""
        forecast.update(special)
        forecast['partial'] = False
        return forecast

    def score_rules(self):
        """Rules injected into stage model.json for Excel formulas."""
        return {'roe_cap': self.roe_cap, 'bank_buffer': None, 'insurance': None}

    # Report hooks: each hook writes only its own industry's section, at the
    # anchor where the generic report expects it. Default: nothing to add.
    def after_valuation(self, ctx, lines, items):
        pass

    def group_note(self, ctx, lines, items):
        pass

    def legacy_method(self, ctx, lines, items):
        pass

    def quality_note(self, ctx, lines, items):
        pass

    def cycle_note(self, ctx, lines, items):
        pass

    def valuation_detail(self, ctx, lines, items):
        pass

    def closing_note(self, ctx, lines, items):
        pass

    def audit(self, ctx):
        pass
