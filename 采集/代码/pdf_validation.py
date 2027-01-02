"""PDF 结构校验 + 财报内容身份校验。

背景：采集清单里已有 PDF 只有"文件存在"这一层判断，无法区分：
  * 结构损坏 / 只有 PDF 头尾的残缺文件；
  * 内容其实是另一家公司、另一报告期或另一报告类型的文件；
  * 文字层缺失、字体编码损坏导致无法确认身份的合法文件。

本模块提供两层校验，均不依赖网络：
  1. ``check_structure``：文件头 ``%PDF-``、文件尾 ``%%EOF``、字节数、
     能被 PDF 解析器打开且至少一页。
  2. ``analyze_text`` / ``validate_pdf``：从文本里核对"公司身份"与"报告期"。

设计要点
--------
* 报告期（年份 + 报告类型）要求**严格匹配**：标题里必须是期望年份的期望报告类型。
  若文本能读出标题但年份/类型对不上，判为 ``mismatch``。
* 公司身份**按证据分级**：
    - 命中公司简称/法定全称/曾用名/英文名，或命中证券代码 => ``match``；
    - 未命中，但出现其他公司的简称/代码/法定名标题 => ``conflict``；
    - 文本不足或字体乱码导致无法判断 => ``unknown``。
  ``conflict`` 与报告期不符一样判为 ``mismatch``；只有 ``unknown`` 才会降级为
  ``unverified``（结构有效但内容无法确认），不会被当作 ``verified``。
* 文本提取优先用 PyMuPDF（对中文 CID 字体、乱码 PDF 的还原明显更稳），
  没有安装时自动退回 pypdf。两者都只作为可选后端，模块导入不强制要求任何
  第三方 PDF 库；结构校验先检查文件头尾与大小，再用 PyMuPDF 确认可打开与
  页数（大文件通常只需几毫秒），PyMuPDF 不可用或打不开时退回 pypdf，
  两者都没有就只做头尾/大小检查。
* 多页策略：先读前 ``FIRST_PAGES`` 页，只有未通过时才继续读更多页，最多
  ``MAX_PAGES`` 页。真实归档里不少报告的标题/公司名在封面目录之后（第 5~20 页），
  只看首页会大面积误杀。
* PDF 元数据标题只作**兜底弱证据**：正文已 verified 时忽略；正文 mismatch 时
  不被元数据推翻；仅当正文为 unverified（封面是图片、文字层按栏错位、无文字层）
  时才看标题（同一套严格规则）：标题能同时确认公司身份与报告期 -> 提升为
  verified；标题明确指向别的公司/报告期 -> 判 mismatch（报告期严格、fail-closed）；
  标题无法判断 -> 维持 unverified。verified 的 reason 会注明"PDF 元数据标题"以便
  审计。真实例：个别中报正文按栏切碎，但 /Title 存的是 UTF-16BE 十六进制
  ``...公司半年度报告全文``。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

MIN_PDF_BYTES = 1024
FIRST_PAGES = 2
MAX_PAGES = 24
# 逐级加大读取页数；只在上一轮没有 verified 时才继续。
PAGE_STEPS: tuple[int, ...] = (FIRST_PAGES, 10, MAX_PAGES)

REPORT_KINDS: tuple[str, ...] = ("一季报", "中报", "三季报", "年报")

STATUS_VERIFIED = "verified"
STATUS_UNVERIFIED = "unverified"
STATUS_MISMATCH = "mismatch"
STATUS_INVALID = "invalid"

COMPANY_MATCH = "match"
COMPANY_UNKNOWN = "unknown"
COMPANY_CONFLICT = "conflict"

PERIOD_MATCH = "match"
PERIOD_UNKNOWN = "unknown"
PERIOD_MISMATCH = "mismatch"

# 报告类型的常见写法（在去空白、转大写后的紧凑文本上匹配）。
# 注意"半年度报告"里包含"年度报告"，"半年报"里包含"年报"，
# 年报模式用负向后顾排除，避免把中报误认成年报。
_KIND_RE: dict[str, str] = {
    "年报": r"(?:(?<!半)年度报告|(?<!半)年报|(?<!SEMI)ANNUALREPORT)",
    # "半度报告"是真实归档里的漏字写法（招商证券 2025 中报页眉"2025年半度报告"）。
    "中报": r"(?:半年度报告|半年度|半度报告|半年报|中期报告|中报|INTERIMREPORT|HALFYEARREPORT|SEMIANNUALREPORT)",
    "一季报": r"(?:第?[一1]季度(?:报告)?|一季报|FIRSTQUARTERREPORT|Q1REPORT)",
    "三季报": r"(?:第?[三3]季度(?:报告)?|三季报|THIRDQUARTERREPORT|Q3REPORT)",
}

# 年份写法：
#   * 阿拉伯数字 20xx；
#   * 中文四位：二零二一 / 二〇二一 / 二O二一 / 二0二一；
#   * 中文通俗缩写：二二一年（2021）、二一年（2021）、二五年（2025）。
_CN_YEAR_DIGITS = "零〇○ＯO0一二三四五六七八九"
_CN_YEAR = f"二[{_CN_YEAR_DIGITS}]{{3}}|二[一二三四五六七八九]{{2}}(?=年)|二[一二三四五六七八九](?=年)"
_YEAR_RE = rf"(?:20\d{{2}}|{_CN_YEAR})"

# 英文标题把年份夹在报告类型中间的写法，例如海尔智家 2017 一季报的
# "FirstQuarter2017Report of Qingdao Haier"；常规的 "AnnualReport2023" /
# "InterimReport2022" 已由 _KIND_RE + extract_periods 的两种顺序覆盖。
_EMBEDDED_YEAR_RE: dict[str, tuple[str, ...]] = {
    "一季报": (
        r"(?:FIRST|1ST)QUARTER({_Y})REPORT".replace("{_Y}", _YEAR_RE),
        r"Q1({_Y})REPORT".replace("{_Y}", _YEAR_RE),
    ),
    "三季报": (
        r"(?:THIRD|3RD)QUARTER({_Y})REPORT".replace("{_Y}", _YEAR_RE),
        r"Q3({_Y})REPORT".replace("{_Y}", _YEAR_RE),
    ),
    "中报": (r"(?:INTERIM|HALFYEAR|SEMIANNUAL)({_Y})REPORT".replace("{_Y}", _YEAR_RE),),
    "年报": (r"ANNUAL({_Y})REPORT".replace("{_Y}", _YEAR_RE),),
}

# 报告期日期区间：真实封面为图片/标题被拆散时，正文"报告期指 YYYY年1月1日至
# YYYY年M月D日"仍能唯一确定报告期。只接受"起始 1 月 1 日、起止同年"，
# 且连接词只允许"指/为/自/从/、本期"等固定写法，避免把"报告期内，公司于
# 2019 年 1 月 1 日至 2019 年 12 月 31 日..."之类的子公司/租期表述误当报告期。
_RANGE_REPORT_RE = re.compile(
    r"(?:本)?报告期(?:[、，,]?(?:本期|本年度))*"
    r"(?:指|为|:)?(?:自|从)?"
    r"((?:19|20)\d{2})年1月1日(?:起)?"
    r"(?:至|到|—|–|-|~|－|―|─)+"
    r"((?:19|20)\d{2})年(\d{1,2})月(\d{1,2})日"
)
_RANGE_END_TO_KIND: dict[tuple[int, int], str] = {
    (3, 31): "一季报",
    (6, 30): "中报",
    (9, 30): "三季报",
    (12, 31): "年报",
}

_CN_DIGIT_VALUE = {
    "零": 0, "〇": 0, "○": 0, "Ｏ": 0, "O": 0, "0": 0,
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}

# pypdf 对部分 Word 导出 PDF 会给出逐字/逐词重复的文本，例如：
#   "22001166年年半半年年度度报报告告"、"20172017年年半半年年度度报报告告"。
# 仅当重复密度很高且含阿拉伯数字时才启用去重变体（中文年份"二二年年报"不动）。
_BLOCK_DUP_RE = re.compile(r"(?<!\d)(\d{4})\1(?!\d)")
_RUN_DUP_RE = re.compile(r"(.)\1+")

# 常见繁体字 -> 简体字（覆盖 50 家标的公司名、报告类型与披露常用词）。
_TRAD_TO_SIMP = {
    "國": "国", "際": "际", "華": "华", "東": "东", "鵬": "鹏", "飲": "饮",
    "電": "电", "氣": "气", "銀": "银", "證": "证", "險": "险", "壽": "寿",
    "儲": "储", "郵": "邮", "設": "设", "農": "农", "業": "业", "團": "团",
    "開": "开", "發": "发", "車": "车", "遠": "远", "運": "运", "輸": "输",
    "視": "视", "動": "动", "聯": "联", "蘇": "苏", "滬": "沪", "雲": "云",
    "鋁": "铝", "務": "务", "碼": "码", "報": "报", "財": "财", "訂": "订",
    "後": "后", "與": "与", "為": "为", "個": "个", "關": "关", "於": "于",
    "這": "这", "優": "优", "質": "质", "實": "实", "現": "现", "營": "营",
    "轉": "转", "換": "换", "紅": "红", "綠": "绿", "數": "数", "據": "据",
    "總": "总", "結": "结", "構": "构", "調": "调", "節": "节", "風": "风",
    "審": "审", "計": "计", "會": "会", "師": "师", "長": "长", "陝": "陕",
    "廣": "广", "產": "产", "權": "权", "責": "责", "獨": "独", "現": "现",
    "貨": "货", "幣": "币", "淨": "净", "潤": "润", "虧": "亏", "損": "损",
    "購": "购", "銷": "销", "產": "产", "營": "营", "禮": "礼", "來": "来",
    "歷": "历", "歲": "岁", "內": "内", "兩": "两", "億": "亿", "萬": "万",
    "關": "关", "係": "系", "這": "这", "邊": "边", "區": "区", "縣": "县",
    "鄉": "乡", "鎮": "镇", "處": "处", "場": "场", "廠": "厂", "樓": "楼",
    "戶": "户", "門": "门", "問": "问", "題": "题", "間": "间", "際": "际",
    "屬": "属", "島": "岛", "灣": "湾", "灘": "滩", "鐵": "铁", "鋼": "钢",
    "銅": "铜", "礦": "矿", "鹽": "盐", "藥": "药", "醫": "医", "療": "疗",
    "環": "环", "衛": "卫", "養": "养", "樂": "乐", "體": "体",
    "語": "语", "讀": "读", "書": "书", "畫": "画", "藝": "艺", "術": "术",
    "學": "学", "習": "习", "試": "试", "驗": "验", "認": "认", "識": "识",
    "論": "论", "評": "评", "價": "价", "議": "议", "錄": "录", "鐘": "钟",
    "錯": "错", "誤": "误", "導": "导", "達": "达", "適": "适", "選": "选",
    "擇": "择", "擔": "担", "據": "据", "擁": "拥", "據": "据", "擬": "拟",
    "擴": "扩", "張": "张", "強": "强", "彈": "弹", "歸": "归", "類": "类",
    "節": "节", "範": "范", "圍": "围", "標": "标", "準": "准", "則": "则",
    "規": "规", "處": "处", "罰": "罚", "獎": "奖", "勵": "励", "補": "补",
    "貼": "贴", "償": "偿", "債": "债", "務": "务", "貸": "贷", "撥": "拨",
    "匯": "汇", "兌": "兑", "換": "换", "佔": "占", "領": "领", "導": "导",
    "遞": "递", "延": "延", "續": "续", "終": "终", "斷": "断", "繼": "继",
    "續": "续", "罷": "罢", "職": "职", "員": "员", "們": "们", "來": "来",
    "僅": "仅", "僅": "仅", "無": "无", "線": "线", "網": "网", "絡": "络",
    "絡": "络", "機": "机", "構": "构", "數": "数", "據": "据", "庫": "库",
    "軟": "软", "體": "体", "訊": "讯", "號": "号", "註": "注", "冊": "册",
    "銷": "销", "駐": "驻", "點": "点", "黨": "党", "監": "监", "督": "督",
    "審": "审", "閱": "阅", "億": "亿", "萬": "万", "仟": "千", "佰": "百",
    "參": "参", "與": "与", "響": "响", "應": "应", "當": "当", "將": "将",
    "從": "从", "來": "来", "給": "给", "對": "对", "於": "于", "較": "较",
    "輕": "轻", "重": "重", "進": "进", "遠": "远", "連": "连", "續": "续",
    "畢": "毕", "竟": "竟", "異": "异", "議": "议", "決": "决", "策": "策",
    "劃": "划", "份": "份", "額": "额", "轉": "转", "載": "载", "為": "为",
    "據": "据", "確": "确", "認": "认", "實": "实", "際": "际", "衡": "衡",
}
_TRAD_TABLE = str.maketrans(_TRAD_TO_SIMP)

# 公司常见别名 / 曾用名 / 英文名（在简称之外补充）。
# 通用匹配仍然以清单"公司"简称 + 证券代码 + 法定全称包含简称为主；
# 这张表只处理"简称不是法定全称子串 / 曾用名 / 繁体英文首页"的已知情况。
# 可按需扩展；未收录的公司依旧可通过简称、法定全称中的简称、证券代码命中。
COMPANY_ALIASES: dict[str, tuple[str, ...]] = {
    "藏格矿业": ("藏格控股", "金谷源控股", "金谷源"),
    "电投能源": ("霍林河露天煤业", "露天煤业", "内蒙古霍林河露天煤业"),
    "海尔智家": ("青岛海尔", "Qingdao Haier"),
    "中国海油": ("中国海洋石油", "CNOOC"),
    "国泰海通": ("国泰君安", "Guotai Junan", "Guotai Haitong"),
    "新华保险": ("新华人寿", "新华人寿保险", "New China Life"),
    "中国太保": ("中国太平洋保险", "太平洋保险", "CPIC"),
    "邮储银行": ("中国邮政储蓄银行", "Postal Savings Bank of China", "PostalSavingsBank"),
    "浦发银行": ("上海浦东发展银行", "浦东发展银行", "SPDB"),
    "国投电力": ("国投电力控股", "SDIC Power"),
    "中国平安": ("中国平安保险", "Ping An"),
    "招商银行": ("China Merchants Bank",),
    "兴业银行": ("Industrial Bank",),
    "江苏银行": ("Bank of Jiangsu",),
    "招商证券": ("China Merchants Securities",),
    "中国银河": ("中国银河证券", "China Galaxy"),
    "海天味业": ("海天调味",),
    "云铝股份": ("云南铝业",),
    "上港集团": ("上海国际港务",),
    "伊利股份": ("伊利实业",),
    "东鹏饮料": ("东鹏饮料集团",),
}

# 证券代码在"公司简称/法定全称"之外，是最稳定的身份证据。
# 去空白后代码常与后面的年份粘在一起（"证券代码：600938 2024年年度报告" →
# "证券代码:6009382024年年度报告"），所以代码后允许紧跟 19xx/20xx 年份。
_CODE_TAIL = r"(?=\D|$|(?:19|20)\d{2})"
_CODE_LABEL_RE = re.compile(
    rf"(?:证券代码|股票代码|公司代码|A股代码|证券代号|股票代号)[:：]?(\d{{6}}){_CODE_TAIL}"
)
_SHORT_NAME_LABEL_RE = re.compile(
    r"(?<![前后原])(?:证券简称|公司简称|股票简称|A股简称|股份简称)[:：]?([\u4e00-\u9fffA-Z0-9*]{2,16})"
)
# 无"证券简称："字样、也没有"股份有限公司"后缀的标题写法，如
# "长江电力2024年年度报告"：从标题区里抓出年份/报告类型紧邻前的公司名片段，
# 若既不是期望公司（含别名）也不是"本公司/本集团/公司"等泛称，则视为其他公司。
_TITLE_SHORT_CORP_RE = re.compile(
    r"(?<![\u4e00-\u9fffA-Za-z])([\u4e00-\u9fff]{2,12}?)"
    r"(?:19|20)\d{2}年"
    r"(?:年度报告|半年度报告|第[一三1-3]季度报告|中期报告|年度报告摘要|半年度报告摘要|季度报告|年报|半年报|一季报|三季报)"
)
# 形如"本公司/本集团/详见公司于/第一节释义/根据…/…的"的片段是叙述或章节标题，
# 不是公司简称：含这些标记或以此类虚词收尾的一律不当作"其他公司"证据。
_GENERIC_TITLE_MARKERS = (
    "公司", "集团", "详见", "参见", "关于", "根据", "依据", "按照", "截至", "其中",
    "以及", "如下", "以下", "前述", "上述", "披露", "公告", "年度", "季度", "报告",
    "摘要", "全文", "目录", "释义", "提示", "正文", "第", "节", "章",
)
_GENERIC_TITLE_SUFFIX = (
    "的", "及", "和", "与", "在", "于", "对", "从", "由", "经", "为", "是",
    "中", "内", "上", "下", "等", "或", "并", "而", "把", "将", "向", "至", "到",
)
# 标题区（紧凑文本前 N 个字符）出现的其他公司法定名。
_LEGAL_NAME_RE = re.compile(r"[\u4e00-\u9fff]{2,24}?(?:股份有限公司|有限责任公司|有限公司)")
_NON_ISSUER_RE = re.compile(
    r"会计|律师事务所|登记结算|证券交易所|资产评估|信用评级|基金管理|托管|保荐|承销|"
    r"财务公司|金融租赁|信托|理财|资产管理|投资管理|创业投资|股权投资|信息技术|"
    r"网络科技|软件|咨询|公证|结算|期货|交易所|研究院|研究所|协会|基金会|清算所|"
    r"银行间市场|中央结算|中国结算|社会保障|社保基金|投资者保护|证券业协会|"
    r"银行业协会|保险行业协会|会计师事务所|律师事务所"
)

_DEFAULT_TITLE_REGION = 600


# ---------------------------------------------------------------------------
# 结果对象
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PdfValidation:
    """单份 PDF 的校验结果。

    ``ok`` 表示"可以安全复用/接受"：结构有效且没有发现内容冲突。
    ``verified`` 为严格模式：公司身份与报告期都已确认。
    """

    status: str
    reason: str
    company_status: str = COMPANY_UNKNOWN
    period_status: str = PERIOD_UNKNOWN
    pages_read: int = 0
    backend: str = ""
    matched_pairs: tuple[tuple[int, str], ...] = ()

    @property
    def ok(self) -> bool:
        return self.status in (STATUS_VERIFIED, STATUS_UNVERIFIED)

    @property
    def verified(self) -> bool:
        return self.status == STATUS_VERIFIED


# ---------------------------------------------------------------------------
# 文本归一化与纯文本分析
# ---------------------------------------------------------------------------


def _strip_noise(text: str) -> str:
    """NFKC + 繁转简 + ASCII 大写 + 去空白/括号。"""
    s = unicodedata.normalize("NFKC", text or "")
    s = s.translate(_TRAD_TABLE).upper()
    s = re.sub(r"[\s\u200b\u200c\u200d\u2060\ufeff]+", "", s)
    s = re.sub(r"[()\[\]{}（）【】〔〕]", "", s)
    return s


def _dup_ratio(s: str) -> float:
    if not s:
        return 0.0
    dup = sum(len(m.group(0)) - 1 for m in _RUN_DUP_RE.finditer(s))
    return dup / len(s)


def _dedupe_variant(s: str) -> str | None:
    """生成针对"重复字符/重复年份"乱码的归一化变体；不需要时返回 None。"""
    if not re.search(r"\d", s):
        return None
    t = _BLOCK_DUP_RE.sub(r"\1", s)
    if _dup_ratio(t) >= 0.30:
        t = _RUN_DUP_RE.sub(r"\1", t)
    return t if t != s else None


def normalize_text(text: str) -> str:
    """基础归一化：供外部/测试复用的单文本规范化。"""
    return _strip_noise(text)


def _variants(text: str) -> list[str]:
    base = _strip_noise(text)
    out = [base]
    alt = _dedupe_variant(base)
    if alt and alt != base:
        out.append(alt)
    return out


def _cn_or_arabic_year(token: str) -> int | None:
    token = token.upper()
    if token.isdigit():
        return int(token)
    digits: list[int] = []
    for ch in token:
        if ch not in _CN_DIGIT_VALUE:
            return None
        digits.append(_CN_DIGIT_VALUE[ch])
    if len(digits) == 4:
        return digits[0] * 1000 + digits[1] * 100 + digits[2] * 10 + digits[3]
    if len(digits) == 3:  # 二二一 -> 2021
        return 2000 + digits[1] * 10 + digits[2]
    if len(digits) == 2:  # 二一 -> 2021, 二五 -> 2025
        return 2020 + digits[1]
    return None


def extract_periods(text: str) -> set[tuple[int, str]]:
    """从归一化文本中抽取所有 ``(年份, 报告类型)`` 邻接对。

    支持年份在报告类型前（"2024年年度报告"、"二零二一年年报"、"二二一年第三季度报告"、
    "2021年度报告"、"2024半年度报告"）以及报告类型在年份前
    （"年度报告2025"、"半年度报告2025"、"Annual Report 2024"）两种排版。
    """
    s = _strip_noise(text)
    found: set[tuple[int, str]] = set()
    for kind in REPORT_KINDS:
        kind_re = _KIND_RE[kind]
        patterns = (
            rf"({_YEAR_RE})(?:年(?:度)?)?(?:OF)?{kind_re}",
            rf"{kind_re}(?:OF)?({_YEAR_RE})",
            *_EMBEDDED_YEAR_RE[kind],
        )
        for pat in patterns:
            for m in re.finditer(pat, s):
                year = _cn_or_arabic_year(m.group(1))
                if year is not None:
                    found.add((year, kind))
    return found


def extract_report_ranges(text: str) -> set[tuple[int, str]]:
    """从"报告期"日期区间抽取 ``(年份, 报告类型)``。

    例：``报告期指 2022 年 1 月 1 日至 2022 年 12 月 31 日`` → ``(2022, "年报")``；
    ``报告期指自 2024 年 1 月 1 日起至 2024 年 6 月 30 日`` → ``(2024, "中报")``。
    只接受起始 1 月 1 日、起止同年且结束日为季末的区间；正文中承诺/租期等
    非报告期日期不会命中。
    """
    s = _strip_noise(text)
    found: set[tuple[int, str]] = set()
    for m in _RANGE_REPORT_RE.finditer(s):
        start_year, end_year, month_s, day_s = m.groups()
        if start_year != end_year:
            continue
        month, day = int(month_s), int(day_s)
        kind = _RANGE_END_TO_KIND.get((month, day))
        if kind is None:
            continue
        found.add((int(start_year), kind))
    return found


def _build_names(company: str, aliases: Iterable[str] = ()) -> list[str]:
    raw: list[str] = [company, *aliases, *COMPANY_ALIASES.get(company, ())]
    out: list[str] = []
    for name in raw:
        n = _strip_noise(name)
        if n and n not in out:
            out.append(n)
    return out


def _assess_company_text(s: str, names: Sequence[str], code: str) -> tuple[str, str]:
    """单个归一化文本变体上的公司身份判断。"""
    if any(n and n in s for n in names):
        return COMPANY_MATCH, "命中公司简称/别名"
    digits = re.sub(r"\D", "", code or "")
    if digits and re.search(rf"(?<!\d){re.escape(digits)}{_CODE_TAIL}", s):
        return COMPANY_MATCH, f"命中证券代码 {digits}"

    # --- 未命中期望身份：寻找"明确属于其他公司"的证据 -----------------------
    for m in _CODE_LABEL_RE.finditer(s):
        other = m.group(1)
        if other and other != digits:
            return COMPANY_CONFLICT, f"标题出现其他证券代码 {other}"
    for m in _SHORT_NAME_LABEL_RE.finditer(s):
        other = m.group(1)
        if other in ("不适用", "无", "不适用如有", "无变更", "未变更"):
            continue
        if not any(n and (n in other or other in n) for n in names):
            return COMPANY_CONFLICT, f"标题出现其他公司简称 {other}"

    region = s[:_DEFAULT_TITLE_REGION]
    # 标题式 "其他公司简称+年份+报告类型"（无"股份有限公司"后缀、无简称标签）。
    for m in _TITLE_SHORT_CORP_RE.finditer(region):
        other = m.group(1)
        if (
            other.startswith(("本", "该", "其", "此"))
            or any(marker in other for marker in _GENERIC_TITLE_MARKERS)
            or other.endswith(_GENERIC_TITLE_SUFFIX)
        ):
            continue
        if any(n and (n in other or other in n) for n in names):
            continue
        return COMPANY_CONFLICT, f"标题出现其他公司简称 {other}"

    # 标题区出现其他公司的法定全称（如"某某股份有限公司 2024 年年度报告"）。
    for m in _LEGAL_NAME_RE.finditer(region):
        cand = m.group(0)
        if any(n and (n in cand or cand in n) for n in names):
            continue
        if _NON_ISSUER_RE.search(cand):
            continue
        return COMPANY_CONFLICT, f"标题出现其他公司名称 {cand}"
    return COMPANY_UNKNOWN, "未找到公司简称/别名/证券代码，也无明确冲突证据"


def _assess_period(pairs: set[tuple[int, str]], year: int, kind: str) -> tuple[str, str]:
    if (year, kind) in pairs:
        return PERIOD_MATCH, f"命中标题 {year}{kind}"
    same_kind = sorted({y for (y, k) in pairs if k == kind})
    same_year = sorted({k for (y, k) in pairs if y == year})
    if same_kind:
        return PERIOD_MISMATCH, f"报告类型为{kind}但年份是 {same_kind}，期望 {year}"
    if same_year:
        return PERIOD_MISMATCH, f"年份为{year}但报告类型是 {same_year}，期望 {kind}"
    if pairs:
        sample = sorted(pairs)[:4]
        return PERIOD_MISMATCH, f"只检出其他报告期 {sample}，期望 {year}{kind}"
    return PERIOD_UNKNOWN, "文本中未读出报告年份/类型"


@dataclass(frozen=True)
class TextAssessment:
    status: str
    reason: str
    company_status: str
    period_status: str
    matched_pairs: tuple[tuple[int, str], ...] = ()


def analyze_text(
    text: str,
    *,
    company: str,
    year: int,
    kind: str,
    code: str = "",
    aliases: Iterable[str] = (),
) -> TextAssessment:
    """纯文本内容校验（不读文件，便于单元测试与复用）。"""
    if kind not in REPORT_KINDS:
        raise ValueError(f"未知报告类型 {kind!r}，应为 {REPORT_KINDS} 之一")
    names = _build_names(company, aliases)
    variants = _variants(text)

    company_status = COMPANY_UNKNOWN
    company_reason = ""
    period_status = PERIOD_UNKNOWN
    period_reason = ""
    all_pairs: set[tuple[int, str]] = set()
    for s in variants:
        if not s:
            continue
        cs, cr = _assess_company_text(s, names, code)
        if cs == COMPANY_MATCH:
            company_status, company_reason = cs, cr
        elif cs == COMPANY_CONFLICT and company_status == COMPANY_UNKNOWN:
            company_status, company_reason = cs, cr
        # 标题式 "YYYY年年度报告 / Annual Report YYYY" 与正文报告期区间互为补充：
        # 有的 PDF 封面是图片或标题被拆散（只能靠区间），有的只写标题不写区间。
        ps_pairs = extract_periods(s) | extract_report_ranges(s)
        all_pairs |= ps_pairs
        ps, pr = _assess_period(ps_pairs, year, kind)
        if ps == PERIOD_MATCH:
            period_status, period_reason = ps, pr
        elif period_status != PERIOD_MATCH and ps == PERIOD_MISMATCH and period_status == PERIOD_UNKNOWN:
            period_status, period_reason = ps, pr
        elif period_status == PERIOD_UNKNOWN and ps == PERIOD_UNKNOWN:
            period_reason = pr

    if not company_reason:
        company_reason = "未找到公司简称/别名/证券代码，也无明确冲突证据"
    if not period_reason:
        period_reason = "文本中未读出报告年份/类型"

    if company_status == COMPANY_CONFLICT or period_status == PERIOD_MISMATCH:
        status = STATUS_MISMATCH
        reason = "；".join(x for x in (company_reason if company_status == COMPANY_CONFLICT else "",
                                       period_reason if period_status == PERIOD_MISMATCH else "") if x)
    elif company_status == COMPANY_MATCH and period_status == PERIOD_MATCH:
        status = STATUS_VERIFIED
        reason = f"公司身份({company_reason})与报告期({period_reason})均匹配"
    else:
        status = STATUS_UNVERIFIED
        parts = [f"身份={company_status}: {company_reason}", f"报告期={period_status}: {period_reason}"]
        reason = "无法完全确认内容：" + "；".join(parts)
    return TextAssessment(
        status=status,
        reason=reason,
        company_status=company_status,
        period_status=period_status,
        matched_pairs=tuple(sorted(all_pairs)),
    )


# ---------------------------------------------------------------------------
# PDF 结构 / 文本提取
# ---------------------------------------------------------------------------


def check_structure(path: str | Path) -> tuple[bool, str, int]:
    """结构校验，返回 ``(是否有效, 原因, 页数)``。"""
    p = Path(path)
    try:
        if not p.exists():
            return False, "文件不存在", 0
        if not p.is_file():
            return False, "不是普通文件", 0
        size = p.stat().st_size
    except OSError as exc:  # pragma: no cover - 权限/磁盘异常
        return False, f"无法读取文件信息: {exc}", 0
    if size < MIN_PDF_BYTES:
        return False, f"文件过小（{size} 字节），不可能是完整财报 PDF", 0
    try:
        with p.open("rb") as fh:
            head = fh.read(1024)
            fh.seek(max(0, size - 8192))
            tail = fh.read()
    except OSError as exc:
        return False, f"无法读取文件: {exc}", 0
    if b"%PDF-" not in head:
        return False, "缺少 %PDF- 文件头", 0
    if b"%%EOF" not in tail:
        return False, "缺少 %%EOF 文件尾", 0

    # 能被解析器打开且至少一页。PyMuPDF 校验大文件通常只要几毫秒，先跑它；
    # 打不开或不可用时再用 pypdf 复核（两者任一可打开即视为结构有效，
    # 与原先"pypdf 优先、PyMuPDF 兜底"的最终判定一致）。
    fitz_error = ""
    pypdf_error = ""
    try:
        import pymupdf  # type: ignore
    except Exception:  # pragma: no cover - 取决于环境
        pymupdf = None
    if pymupdf is not None:
        try:
            doc = pymupdf.open(str(p))
            try:
                n = doc.page_count
            finally:
                doc.close()
            if n > 0:
                return True, f"结构有效（PyMuPDF 可打开，{n} 页）", n
            fitz_error = "页数为 0"
        except Exception as exc:
            fitz_error = f"{type(exc).__name__}: {exc}"

    try:
        import pypdf  # noqa: WPS433 (延迟导入，保持模块导入无三方依赖)
    except Exception:  # pragma: no cover - 取决于环境
        pypdf = None
    if pypdf is not None:
        try:
            reader = pypdf.PdfReader(str(p), strict=False)
            if getattr(reader, "is_encrypted", False):
                try:
                    reader.decrypt("")
                except Exception:
                    pass
            n = len(reader.pages)
            if n <= 0:
                return False, "PDF 页数为 0", 0
            if fitz_error:
                return True, f"结构有效（PyMuPDF 打开失败: {fitz_error}；pypdf 可打开，{n} 页）", n
            return True, f"结构有效（pypdf 可打开，{n} 页）", n
        except Exception as exc:
            pypdf_error = f"{type(exc).__name__}: {exc}"

    if pymupdf is not None or pypdf is not None:
        return (
            False,
            f"PDF 无法打开：PyMuPDF={fitz_error or '不可用'}；pypdf={pypdf_error or '不可用'}",
            0,
        )
    # 两个库都没有时只能依赖头尾/大小，至少保证不崩。
    return True, "仅完成文件头/尾/大小检查（未安装 pypdf/PyMuPDF）", 0


def extract_pages(
    path: str | Path,
    max_pages: int = FIRST_PAGES,
    *,
    backend: str = "auto",
) -> tuple[list[str], str]:
    """抽取前 ``max_pages`` 页文本，返回 ``(页面文本列表, 后端名)``。

    ``backend``：``auto``（优先 PyMuPDF，缺失时 pypdf）、``fitz``、``pypdf``。
    提取失败时返回空列表而不是抛异常（由上层降级为 unverified）。
    """
    p = Path(path)
    order: list[str]
    if backend in ("auto", "fitz"):
        order = ["fitz", "pypdf"] if backend == "auto" else ["fitz"]
    elif backend == "pypdf":
        order = ["pypdf"]
    else:
        order = ["fitz", "pypdf"]

    errors: list[str] = []
    for name in order:
        try:
            if name == "fitz":
                import pymupdf  # type: ignore

                doc = pymupdf.open(str(p))
                try:
                    limit = min(doc.page_count, max_pages)
                    pages = [doc.load_page(i).get_text("text") or "" for i in range(limit)]
                finally:
                    doc.close()
                return pages, "fitz"
            import pypdf

            reader = pypdf.PdfReader(str(p), strict=False)
            if getattr(reader, "is_encrypted", False):
                try:
                    reader.decrypt("")
                except Exception:
                    pass
            limit = min(len(reader.pages), max_pages)
            pages = [reader.pages[i].extract_text() or "" for i in range(limit)]
            return pages, "pypdf"
        except Exception as exc:  # 尝试下一个后端
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
    return [], ""


_PDF_TITLE_MAX = 300


def decode_pdf_title(raw: object) -> str:
    """把 PDF 元数据里的 /Title 还原成字符串。

    老式 Word 导出的 PDF 常把 /Title 存成 UTF-16BE 十六进制串（例如
    ``<4D6963...>``，个别中报即如此），PyMuPDF 与 pypdf 都会原样返回；
    这里统一解码并清掉 NUL 与多余空白。普通字符串/UTF-8、UTF-16(BOM) 字节串
    也兼容。解码失败时原样返回，避免把标题弄丢。
    """
    if raw is None:
        return ""
    if isinstance(raw, (bytes, bytearray)):
        data = bytes(raw)
    else:
        s = str(raw).strip()
        if not s:
            return ""
        if s.startswith("<") and s.endswith(">") and len(s) > 2:
            try:
                data = bytes.fromhex(re.sub(r"\s+", "", s[1:-1]))
            except ValueError:
                return s.replace("\x00", "").strip()[:_PDF_TITLE_MAX]
            if not data:
                return ""
        elif re.fullmatch(r"(?:FEFF|FFFE)(?:[0-9A-Fa-f]{4})+", s):
            try:
                data = bytes.fromhex(s)
            except ValueError:
                return s[:_PDF_TITLE_MAX]
        else:
            return s.replace("\x00", "").strip()[:_PDF_TITLE_MAX]

    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        candidates = ("utf-16",)
    elif b"\x00" in data:
        # 无 BOM 的 UTF-16：按零字节分布猜端序；BE 数据形如 "4D 00 69 00"。
        odd_zeros = data[1::2].count(0)
        even_zeros = data[0::2].count(0)
        candidates = ("utf-16-be", "utf-16-le") if odd_zeros >= even_zeros else ("utf-16-le", "utf-16-be")
    else:
        candidates = ("utf-8", "gb18030", "latin-1")

    text = ""
    for enc in candidates:
        try:
            decoded = data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
        cleaned = decoded.replace("\x00", "").strip().lstrip("\ufeff").strip()
        if cleaned:
            text = cleaned
            break
    return text[:_PDF_TITLE_MAX]


def extract_pdf_title(path: str | Path, *, backend: str = "auto") -> str:
    """读取 PDF 元数据 /Title（内容校验的兜底弱证据）；读取失败/无标题返回空串。"""
    p = Path(path)
    if backend == "pypdf":
        order = ["pypdf"]
    elif backend == "fitz":
        order = ["fitz"]
    else:
        order = ["fitz", "pypdf"]
    for name in order:
        try:
            if name == "fitz":
                import pymupdf  # type: ignore

                doc = pymupdf.open(str(p))
                try:
                    raw = (doc.metadata or {}).get("title")
                finally:
                    doc.close()
            else:
                import pypdf

                reader = pypdf.PdfReader(str(p), strict=False)
                if getattr(reader, "is_encrypted", False):
                    try:
                        reader.decrypt("")
                    except Exception:
                        pass
                meta = reader.metadata
                raw = meta.get("/Title") if meta is not None else None
            title = decode_pdf_title(raw)
            if title:
                return title
        except Exception:  # 元数据只是增强，任何异常都不影响主流程
            continue
    return ""


def _page_windows(steps: Sequence[int] = PAGE_STEPS) -> list[int]:
    out: list[int] = []
    for n in steps:
        if n > 0 and (not out or n > out[-1]):
            out.append(n)
    return out


def _extract_once(
    path: Path,
    n_pages: int,
    extractor: Callable[[Path, int], Sequence[str]] | None,
    backend: str,
) -> tuple[list[str], str]:
    if extractor is not None:
        pages = extractor(path, n_pages)
        return list(pages), "injected"
    return extract_pages(path, n_pages, backend=backend)


class _PageCursor:
    """在同一个已打开的文档上增量抽页。

    ``validate_pdf`` 按 2 → 10 → 24 页逐级读取；原先每一级都重新打开文档并
    重抽前面的页。这里保留同一个解析器句柄与已抽出的页，逐级只追加新页，
    返回的仍是"前 limit 页"的完整列表，文本与 ``extract_pages`` 完全一致。
    任何抽取异常都退回 ``extract_pages`` 的原有降级路径（auto 模式换后端重试）。
    """

    def __init__(self, path: Path, backend: str):
        self.path = path
        self.backend = backend
        self.kind = ""
        self.handle = None
        self.pages: list[str] = []

    def _order(self) -> list[str]:
        if self.backend == "pypdf":
            return ["pypdf"]
        if self.backend == "fitz":
            return ["fitz"]
        return ["fitz", "pypdf"]

    def _open(self) -> None:
        for name in self._order():
            try:
                if name == "fitz":
                    import pymupdf  # type: ignore

                    handle = pymupdf.open(str(self.path))
                else:
                    import pypdf

                    handle = pypdf.PdfReader(str(self.path), strict=False)
                    if getattr(handle, "is_encrypted", False):
                        try:
                            handle.decrypt("")
                        except Exception:
                            pass
            except Exception:  # 尝试下一个后端；全部失败时由调用方走原降级路径
                continue
            self.kind = name
            self.handle = handle
            self.pages = []
            return

    def _extend(self, limit: int) -> tuple[list[str], str]:
        if self.kind == "fitz":
            upto = min(self.handle.page_count, limit)
            for i in range(len(self.pages), upto):
                self.pages.append(self.handle.load_page(i).get_text("text") or "")
        else:
            upto = min(len(self.handle.pages), limit)
            for i in range(len(self.pages), upto):
                self.pages.append(self.handle.pages[i].extract_text() or "")
        return list(self.pages), self.kind

    def read(self, limit: int) -> tuple[list[str], str]:
        if self.handle is None:
            self._open()
            if self.handle is None:
                return extract_pages(self.path, limit, backend=self.backend)
        try:
            return self._extend(limit)
        except Exception:
            self.close()
            return extract_pages(self.path, limit, backend=self.backend)

    def close(self) -> None:
        handle, self.handle = self.handle, None
        if handle is not None and self.kind == "fitz":
            try:
                handle.close()
            except Exception:
                pass


def validate_pdf(
    path: str | Path,
    *,
    company: str,
    year: int,
    kind: str,
    code: str = "",
    aliases: Iterable[str] = (),
    text_extractor: Callable[[Path, int], Sequence[str]] | None = None,
    title_extractor: Callable[[Path], str] | None = None,
    backend: str = "auto",
) -> PdfValidation:
    """校验一份已下载 PDF：先结构，再内容（必要时多页）。

    参数
    ----
    company: 清单里的公司简称（如 "中国海油"）。
    year / kind: 报告期年份与类型（"年报" / "中报" / "一季报" / "三季报"）。
    code: 证券代码（6 位数字，带交易所后缀会被自动去掉非数字字符）。
    aliases: 额外别名；会与内置别名表合并。
    text_extractor: 可注入 ``(path, max_pages) -> Sequence[str]`` 用于离线测试。
    title_extractor: 可注入 ``(path) -> str`` 读取 PDF 元数据标题（兜底弱证据）。
    backend: 文本提取后端，"auto" / "fitz" / "pypdf"。
    """
    p = Path(path)
    struct_ok, struct_reason, page_count = check_structure(p)
    if not struct_ok:
        return PdfValidation(status=STATUS_INVALID, reason=struct_reason)

    aliases = tuple(aliases)
    last: TextAssessment | None = None
    last_pages: list[str] = []
    backend_used = ""
    pages_read = 0
    # 注入提取器由测试控制每次调用参数，保持逐级调用；内置提取器复用同一文档增量抽页。
    cursor = _PageCursor(p, backend) if text_extractor is None else None
    try:
        for limit in _page_windows():
            if page_count and limit > page_count:
                limit = page_count
            if pages_read and limit <= pages_read:
                continue
            if cursor is not None:
                pages, backend_used = cursor.read(limit)
            else:
                pages, backend_used = _extract_once(p, limit, text_extractor, backend)
            pages_read = len(pages)
            # 合并本次抽到的全部页；空文本页也保留分隔符。
            last_pages = pages
            combined = "\n".join(pages)
            last = analyze_text(combined, company=company, year=year, kind=kind, code=code, aliases=aliases)
            if last.status == STATUS_VERIFIED:
                break
            # 已经读到实际页数上限时不再重复。
            if not page_count and len(pages) < limit:
                break
            if page_count and pages_read >= page_count:
                break
    finally:
        if cursor is not None:
            cursor.close()

    # 元数据标题兜底：正文已 verified 时不看标题；正文 mismatch 时不被标题推翻；
    # 只有正文 unverified（封面图片/文字层错位/无文字层）才尝试，且标题自身必须
    # 按同一套严格规则同时确认公司与报告期。
    if last is None or last.status == STATUS_UNVERIFIED:
        try:
            title = (title_extractor(p) if title_extractor is not None else extract_pdf_title(p, backend=backend)) or ""
        except Exception:
            title = ""
        title = title.strip()
        if title:
            title_assessment = analyze_text(
                title, company=company, year=year, kind=kind, code=code, aliases=aliases
            )
            body_pairs = set(last.matched_pairs) if last is not None else set()
            if title_assessment.status == STATUS_VERIFIED:
                return PdfValidation(
                    status=STATUS_VERIFIED,
                    reason=(
                        f"正文文本无法完全确认，但 PDF 元数据标题匹配（{title_assessment.reason}）："
                        f"《{title[:80]}》"
                    ),
                    company_status=title_assessment.company_status,
                    period_status=title_assessment.period_status,
                    pages_read=pages_read,
                    backend=backend_used or "metadata",
                    matched_pairs=tuple(sorted(body_pairs | set(title_assessment.matched_pairs))),
                )
            if title_assessment.status == STATUS_MISMATCH:
                # 正文无法确认，但元数据标题明确写的是别的公司/别的报告期：按
                # "报告期严格" 判 mismatch（fail-closed，宁可重下也不复用疑似错稿）。
                # 正文本身 mismatch 时不会走到这里（上面的条件只对 unverified 开放）。
                return PdfValidation(
                    status=STATUS_MISMATCH,
                    reason=(
                        f"正文文本无法确认，且 PDF 元数据标题与期望不符"
                        f"（{title_assessment.reason}）：《{title[:80]}》"
                    ),
                    company_status=title_assessment.company_status,
                    period_status=title_assessment.period_status,
                    pages_read=pages_read,
                    backend=backend_used or "metadata",
                    matched_pairs=tuple(sorted(body_pairs | set(title_assessment.matched_pairs))),
                )

    if not last_pages or not any(t and t.strip() for t in last_pages):
        # 完全没有文字层：合法扫描件/纯图片 PDF，明确降级，不冒充 verified。
        return PdfValidation(
            status=STATUS_UNVERIFIED,
            reason=f"结构有效但未提取到文本（{struct_reason}；可能无文字层/需 OCR）",
            pages_read=pages_read,
            backend=backend_used,
        )
    assert last is not None
    return PdfValidation(
        status=last.status,
        reason=last.reason,
        company_status=last.company_status,
        period_status=last.period_status,
        pages_read=pages_read,
        backend=backend_used,
        matched_pairs=last.matched_pairs,
    )


__all__ = [
    "COMPANY_ALIASES",
    "FIRST_PAGES",
    "MAX_PAGES",
    "PdfValidation",
    "REPORT_KINDS",
    "TextAssessment",
    "analyze_text",
    "check_structure",
    "decode_pdf_title",
    "extract_pdf_title",
    "extract_pages",
    "extract_periods",
    "extract_report_ranges",
    "normalize_text",
    "validate_pdf",
]
