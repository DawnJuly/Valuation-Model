"""Industry valuation and audit rules indexed by sector."""
from .financials import Banks, Insurance
from .infrastructure import ElectricPower, Highway, Shipping, Telecom
from .materials import Chemicals, Coal, OilGas
from .manufacturing import (Computer, Autos, Electrical, Batteries, HomeAppliances, PrintedCircuitBoard,
                            IntegratedCircuitPackaging, GlassFiber, SyntheticResin)
from .consumer import Baijiu, FoodBeverage, Aquaculture
from .healthcare import Cro, MedicalDevices, InnovativeDrugs, Tcm
from .specialized import Apparel, EnergyEquipment, NonFerrousMetals, Ports, Securities


MODELS = {model.sector: model for model in (
    Banks(),
    Insurance(),
    ElectricPower(),
    Computer(),
    Highway(),
    Shipping(),
    Chemicals(),
    HomeAppliances(),
    Coal(),
    Autos(),
    FoodBeverage(),
    Baijiu(),
    Telecom(),
    Aquaculture(),
    MedicalDevices(),
    OilGas(),
    Batteries(),
    Cro(),
    InnovativeDrugs(),
    Tcm(),
    Electrical(),
    NonFerrousMetals(),
    Securities(),
    Apparel(),
    EnergyEquipment(),
    Ports(),
    PrintedCircuitBoard(),
    IntegratedCircuitPackaging(),
    GlassFiber(),
    SyntheticResin(),
  )}
SECTORS = tuple(MODELS)


def models():
    return dict(MODELS)


def for_sector(sector):
    try:
        return MODELS[sector]
    except KeyError:
        raise KeyError(f'缺少行业模型：{sector}') from None


def validate_profiles(profiles):
    if set(profiles) != set(SECTORS):
        raise ValueError('行业估值配置须与当前细分行业一一对应')
    for sector, model in MODELS.items():
        if profiles[sector]['family'] != model.family:
            raise ValueError(f'{sector} 估值方法族不一致：配置 {profiles[sector]["family"]}，模块 {model.family}')
        if profiles[sector].get('method') != model.method:
            raise ValueError(f'{sector} 估值方法名称不一致：配置 {profiles[sector].get("method")}，模块 {model.method}')


def apply_score_rules(data):
    """Attach module-owned score rules to stage data for Excel formula generation."""
    for sector, model in MODELS.items():
        if sector in data.get('industry_valuation', {}):
            data['industry_valuation'][sector]['score'] = model.score_rules()
    return data
