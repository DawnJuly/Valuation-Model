"""Explicit registry of the 21 industry modules."""
import importlib

from .base import IndustryModel

MODULES = (
    ('银行', 'banks'), ('保险', 'insurance'), ('电力', 'electric_power'),
    ('计算机设备', 'computer'), ('高速公路', 'highway'), ('航运', 'shipping'),
    ('化工', 'chemicals'), ('家电', 'home_appliances'), ('煤炭', 'coal'),
    ('汽车及零部件', 'autos'), ('食品饮料', 'food_beverage'), ('白酒', 'baijiu'),
    ('通信', 'telecom'), ('养殖', 'aquaculture'), ('医疗器械', 'medical_devices'),
    ('油气与石化', 'oil_gas'), ('动力电池', 'batteries'), ('医疗研发外包', 'cro'),
    ('创新药', 'innovative_drugs'), ('中药', 'tcm'), ('电气设备', 'electrical'),
)


def _load():
    result = {}
    for sector, module in MODULES:
        item = importlib.import_module(f'industry_models.{module}')
        model = item.Model()
        if not isinstance(model, IndustryModel) or model.sector != sector:
            raise RuntimeError(f'行业模块 {module} 必须注册 {sector}')
        result[sector] = model
    return result


MODELS = _load()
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
