# -*- coding: utf-8 -*-
"""Emit markdown tables for sens_v2.md -> out/tables.md"""
import csv, json, os
HERE=os.path.dirname(os.path.abspath(__file__)); OUT=os.path.join(HERE,'out')
rows=list(csv.DictReader(open(os.path.join(OUT,'baseline_contrib.csv'),encoding='utf-8-sig')))
for r in rows:
    for k in r:
        if k not in ('code','name','sector','selected','price_status'):
            try: r[k]=float(r[k])
            except Exception: r[k]=0.0
NAME={'f0':'长期资本回报','f1':'扣非盈利韧性','f2':'现金转化/财务缓冲','f3':'三年扣非增长','f4':'分红收益','f6':'模型估值余量','f7':'近期扣非景气','f8':'行业长波情景','f9':'无形资产','f10':'转换成本','f11':'网络效应','f12':'成本优势'}
F=['f0','f1','f2','f3','f4','f6','f7','f8','f9','f10','f11','f12']
sel=[r for r in rows if str(r['selected']) in ('1','1.0','True')]
sel.sort(key=lambda r:r['global_rank'])
out=[]
def md(sub, title, extra=()):
    out.append('### '+title+chr(10))
    hdr='| 名次 | 公司 | 总分 | f6 | 状态 | 质量 | 估值 | 护城河 | 周期 | 前三大贡献因子（占 base） |'
    out.append(hdr); out.append('|---:|---|---:|---:|---|---:|---:|---:|---:|---|')
    for r in sub:
        base=r['score_base']
        mods=[round(100*r[m+'_pts']/base,1) for m in ['质量与增长','估值与分红','护城河','周期']]
        facs=sorted(F,key=lambda f:-r[f+'_pts'])[:3]
        tops='、'.join(f'{NAME[f]} {100*r[f+"_pts"]/base:.1f}%' for f in facs)
        st=r['price_status']
        out.append(f'| {int(r["global_rank"])} | {r["name"]} | {r["score"]:.2f} | {r["f6_score"]:.1f} | {st} | {mods[0]:.1f}% | {mods[1]:.1f}% | {mods[2]:.1f}% | {mods[3]:.1f}% | {tops} |')
    out.append('')
md(sel, '附表 A1 · 入选 37 家逐家贡献拆解（模块贡献占 base=score−bonus+penalty；四模块合计 100%）')
above=[r for r in sel if r['price_status']=='高于区间']
md(above, '附表 A2 · 18 家“高于估值上限”入选者：f6 与靠什么进榜')
out.append('高估幅度 gap% = (fair_mid/price−1)×100 = f6−50（验证：宁德 f6=18.0 → gap −32.0%，与其 price_status 高于区间一致）。'+chr(10))
# factor aggregate
core=json.load(open(os.path.join(OUT,'core.json'),encoding='utf-8'))
rt=json.load(open(os.path.join(OUT,'report_tables.json'),encoding='utf-8'))
out.append('### 附表 A3 · 因子级汇总（权重 vs 平均贡献占比 vs 方差贡献）'+chr(10))
out.append('| 因子 | 权重 | 均值 全71 | 入选37 | 前15 | 占比 全71 | 入选37 | 前15 | 方差贡献 base 全71 | 入选37 | 方差贡献 score 全71 | 入选37 |')
out.append('|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|')
for f in F:
    a=rt['factor']['all'][f]; s=rt['factor']['sel'][f]; t=rt['factor']['top15'][f]
    out.append(f'| {NAME[f]} | {a["w"]} | {a["mean"]:.1f} | {s["mean"]:.1f} | {t["mean"]:.1f} | {a["share"]:.1f}% | {s["share"]:.1f}% | {t["share"]:.1f}% | {a["var_base"]:.1f}% | {s["var_base"]:.1f}% | {a["var_score"]:.1f}% | {s["var_score"]:.1f}% |')
out.append('')
out.append('模块：名义权重 质量43 / 估值28 / 护城河24 / 周期5。平均贡献占比：全71 = 51.2/17.9/26.1/4.8；入选37 = 52.2/19.3/24.3/4.3；前15 = 48.0/25.8/22.4/3.8。方差贡献（base，全71→入选37）：质量 35.9→10.3、估值 62.9→90.6、护城河 2.9→0.15、周期 −1.6→−1.1；含风险 score：质量 34.3→11.1、估值 54.9→87.9、护城河 3.5→0.8、周期 −1.4→−0.9、风险 8.7→1.0。'+chr(10))
# corr table
out.append('### 附表 A4 · 因子相关（|Pearson|≥0.30；n=71，f3 相关 n=68）'+chr(10))
out.append('| 因子对 | Pearson | Spearman | n |'); out.append('|---|---:|---:|---:|')
st=json.load(open(os.path.join(OUT,'structure.json'),encoding='utf-8'))
for c in st['corr']:
    if abs(c['pearson'])>=0.30:
        a,b=c['pair'].split('~'); out.append(f'| {a} {NAME[a]} ~ {b} {NAME[b]} | {c["pearson"]:+.3f} | {c["spearman"]:+.3f} | {c["n"]} |')
out.append('')
# scenarios table
sc=list(csv.DictReader(open(os.path.join(OUT,'scenarios.csv'),encoding='utf-8-sig')))
want=['默认','护城河权重归零','周期权重归零','龙头溢价归零','PE仅用TTM扣非','ROE评分统一22%上限','最低分改为60',
'f0权重+50%','f0权重-50%','f1权重+50%','f1权重-50%','f2权重+50%','f2权重-50%','f3权重+50%','f3权重-50%','f4权重+50%','f4权重-50%','f6权重+50%','f6权重-50%','f7权重+50%','f7权重-50%','f8权重+50%','f8权重-50%','f9权重+50%','f9权重-50%','f10权重+50%','f10权重-50%','f11权重+50%','f11权重-50%','f12权重+50%','f12权重-50%',
'质量与增长组权重+50%','质量与增长组权重-50%','估值与分红组权重+50%','估值与分红组权重-50%','护城河组权重+50%','护城河组权重-50%','周期组权重+50%','周期组权重-50%',
'12因子等权(各8.33)','四模块等权(各25%)','质量↔估值模块权重互换','质量↔护城河模块权重互换','估值↔护城河模块权重互换','估值↔周期模块权重互换','护城河↔周期模块权重互换','f0↔f6权重互换(12↔20)',
'估值模块权重10%','估值模块权重20%','估值模块权重30%','估值模块权重40%','f6估值余量权重10%','f6估值余量权重25%','f6估值余量权重30%',
'去掉f0(长期资本回报)','去掉f1(扣非盈利韧性)','去掉f2(现金转化／财务缓冲)','去掉f3(三年扣非增长)','去掉f4(分红收益)','去掉f6(模型估值余量)','去掉f7(近期扣非景气)','去掉f8(行业长波情景)','去掉f9(无形资产)','去掉f10(转换成本)','去掉f11(网络效应)','去掉f12(成本优势)','去掉估值模块(f4+f6)','去掉护城河模块','去掉周期模块','去掉质量模块',
'bonus归零','penalty归零','bonus与penalty均归零','bonus上限1分','bonus上限2分','仅保留会计差错惩罚','仅保留业绩下滑惩罚',
'无历史校准(历史权重0%)','历史权重50%','历史权重100%','ROE统一20%上限','ROE统一25%上限','缺失因子填充=0','缺失因子填充=mean','缺失因子填充=sector',
'最低分50','最低分52','最低分54','最低分56','最低分57','最低分58','最低分60','最低分65','取消55分门槛',
'统一每行业前3','统一每行业前5','取消cap(保留50%与55分)','全市场按分取前37(无行业名额)','全市场按分取前36','取消行业名额+取消55门槛(全市场≥55)',
'全市场前37+12因子等权','全市场前37+TTM扣非','估值40%+最低分60','等权+最低分60','护城河归零+全市场前37','TTM扣非+最低分60','TTM扣非+护城河归零']
d={r['name']:r for r in sc}
out.append('### 附表 A5 · 156 个情景中的关键行（完整表见 out/scenarios.csv）'+chr(10))
out.append('| 情景 | 家数 | 对称差 | 前10重合 | 前15重合 | 全71 ρ | 全71 τ | 前三 | 移出 | 移入 |')
out.append('|---|---:|---:|---:|---:|---:|---:|---|---|---|')
for n in want:
    r=d.get(n)
    if not r: out.append(f'| {n} | — |'); continue
    rm='、'.join(r['removed'].split('|')) if r['removed'] else '—'
    ad='、'.join(r['added'].split('|')) if r['added'] else '—'
    t3='、'.join(r['top3'].split('|'))
    out.append(f'| {n} | {r["n"]} | {r["symdiff"]} | {r["top10_overlap"]} | {r["top15_overlap"]} | {float(r["spearman_all"]):.3f} | {float(r["kendall_all"]):.3f} | {t3} | {rm} | {ad} |')
out.append('')
# oldnew table (|dscore|>=1.0 or selected changed)
o=list(csv.DictReader(open(os.path.join(OUT,'oldnew.csv'),encoding='utf-8-sig')))
out.append('### 附表 A6 · .2→.3 变化最大的公司（|Δ分|≥1 或入选状态变化；完整 71 行见 out/oldnew.csv）'+chr(10))
out.append('| 公司 | .2 分 | .3 分 | Δ分 | 名次 .2→.3 | 入选 .2→.3 | 因子效应 | 权重效应 | 风险效应 |')
out.append('|---|---:|---:|---:|---|---|---:|---:|---:|')
o2=[r for r in o if abs(float(r['dscore']))>=1.0 or r['selected_2']!=r['selected_3']]
o2.sort(key=lambda r:-abs(float(r['dscore'])))
for r in o2:
    out.append(f'| {r["name"]} | {float(r["score_2"]):.2f} | {float(r["score_3"]):.2f} | {float(r["dscore"]):+.2f} | {r["rank2"]}→{r["rank3"]} | {r["selected_2"]}→{r["selected_3"]} | {float(r["factor_effect"]):+.2f} | {float(r["weight_effect"]):+.2f} | {float(r["risk_effect"]):+.1f} |')
out.append('')
open(os.path.join(OUT,'tables.md'),'w',encoding='utf-8').write(chr(10).join(out))
print('written', len(out), 'lines')
