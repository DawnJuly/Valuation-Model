import fs from "node:fs/promises";
import path from "node:path";
import { Workbook, SpreadsheetFile } from "@oai/artifact-tool";

const stage = process.argv[2];
const output = process.argv[3];
const data = JSON.parse(await fs.readFile(path.join(stage, "model.json"), "utf8"));
const {stocks, sectors, history, overlap, factors, factor_ids, selection, macro_sources} = data;
const industry=data.industry_valuation;
const policy=data.review_policy;
const reportPeriods=data.periods??{ttm:stocks[0].period,leader_annual:"2025-12-31"};
const closingDate=data.asof;
const [year, month, day]=closingDate.split("-");
const historyCutoff=String(Number(year)-5)+"-"+month+"-"+day;

const quotes = {
  ths: "https://basic.10jqka.com.cn/",
  em: "https://data.eastmoney.com/gzfx/",
  div: "https://data.eastmoney.com/yjfp/",
  buffett: "https://www.berkshirehathaway.com/letters/2007ltr.pdf#page=5",
  valuation: "https://pages.stern.nyu.edu/~adamodar/pdfiles/blog/BanksInvestments2023.pdf#page=12",
};
const wb = Workbook.create();
const order=["投资优先级","行业排名","行业估值","企业估值"];
if(data.cross_listing?.length) order.push("两地定价");
order.push("权重","行业周期展望","公司周期评分","公司护城河评分","龙头核验","财务指标","数据核验","反向DCF","银行DDM","保险NBV","高速逐路","高速情景","来源","计算底稿");
const sheets=new Map(order.map(name=>[name,wb.worksheets.add(name)]));
const ink = "#17354A", blue = "#1667AE", faint = "#EAF0F4", input = "#E8F3FF";
const rowsStart = 8;
const format = {money: '#,##0.00;(#,##0.00);0.00', num:'0.00;(0.00);0.00', pct:'0.0%;(0.0%);0.0%', pct2:'0.00%;(0.00%);0.00%', price3:'0.000', fx5:'0.00000', integer:'0', wide:'0.0'};
const col = index => {
  let n=index+1, result="";
  while(n>0){n--; result=String.fromCharCode(65+n%26)+result; n=Math.floor(n/26);}
  return result;
};
const box = (sheet,row,column,rows,columns) => sheet.getRangeByIndexes(row-1,column,rows,columns);
const put = (sheet,row,column,value) => {box(sheet,row,column,1,1).values=[[value]];};
const firstLetter = 1;
const cell = (keys,key,row) => col(firstLetter+keys.indexOf(key))+row;
const quote = name => "'"+name+"'!";
const source = (name,keys,key,row) => quote(name)+cell(keys,key,row);
const last = rowsStart+stocks.length-1;
const extras = 1;
const extraStart=rowsStart+factors.length;
const factorColumns=factors.map((f,i)=>['factor'+factor_ids[i],f[0],112,'wide']);
const scoreOffset=0;
const historyTitle=last+4;

function page(name,title,notes,columns,rowCount,{freeze = 0, compact=false}={}) {
  const s = sheets.get(name);
  s.showGridLines=false;
  const count = columns.length;
  const used = box(s,1,0,compact ? 7 : rowCount,count+1);
  used.format.font={name:"Microsoft YaHei",size:10,color:ink};
  used.format.verticalAlignment="center";
  if(rowCount>=rowsStart && !compact){
    box(s,rowsStart,1,rowCount-rowsStart+1,count).format.rowHeight=20;
    if(name!=="计算底稿") band(s,rowCount-rowsStart+1,count);
  }
  box(s,1,0,1,1).format.columnWidth=2.83;
  columns.forEach((item,i)=>{box(s,1,i+1,1,1).format.columnWidthPx=item[2]||120;});
  const line=box(s,2,1,1,count);
  line.format.borders={bottom:{style:"thin",color:"#AFC3D1"}};
  const titleBlock=box(s,2,1,1,Math.min(count,4));
  titleBlock.merge();
  titleBlock.format.font={name:"Microsoft YaHei",size:14,bold:true,color:ink};
  titleBlock.format.rowHeight=30;
  put(s,2,1,title);
  put(s,3,1,name);
  box(s,3,1,1,1).format.font.color="#557385";
  const joinedNotes=notes.filter(Boolean).join('  ');
  [joinedNotes].forEach((note,i)=>{
    const noteArea=box(s,5,1,1,Math.min(count,11));
    noteArea.merge();
    noteArea.format.font={color:"#426477",italic:true};
    noteArea.format.wrapText=true;
    noteArea.format.rowHeight=note.length>300?76:note.length>150?58:note.length>80?40:note.length>65?34:21;
    put(s,5,1,note);
  });
  const header=box(s,7,1,1,count);
  header.values=[columns.map(x=>x[1])];
  header.format.fill=faint;
  header.format.font.bold=true;
  header.format.rowHeight=29;
  header.format.wrapText=true;
  header.format.verticalAlignment="center";
  header.format.horizontalAlignment="center";
  s.freezePanes.freezeRows(7);
  if(freeze) s.freezePanes.freezeColumns(freeze+1);
  return s;
}
function display(s,cols,total) {
  cols.forEach((item,i)=>{
    if(item[3]){
      const numeric=box(s,rowsStart,i+1,total,1);
      numeric.setNumberFormat(format[item[3]]);
      numeric.format.horizontalAlignment="right";
    }
  });
}
function sectionBands(sheet, sections) {
  let start=1;
  for(const [name,width] of sections){
    const range=box(sheet,6,start,1,width);
    if(width>1) range.merge();
    range.format.fill="#244D66";
    range.format.font={bold:true,color:"#FFFFFF"};
    range.format.rowHeight=19;
    put(sheet,6,start,name);
    start+=width;
  }
}
function editable(s,row,column,rows,columns) {
  const r=box(s,row,column,rows,columns);
  r.format.fill=input;
  r.format.font.color=blue;
  return r;
}
function band(s,total,count) {
  for(let row=rowsStart;row<rowsStart+total;row+=2) box(s,row,1,1,count).format.fill="#F5F8FA";
}
function rule(target,type,min,max) {
  target.dataValidation={rule:{type,operator:"between",formula1:min,formula2:max},
    errorAlert:{title:"输入超出有效范围",message:"请输入 "+min+" 至 "+max+" 之间的"+(type==="whole"?"整数":"数值")+"。",style:"stop",show:true}};
}

const rankingColumns=[
  ['place','总优先级',78,'integer'],['sector','行业',116],['code','证券代码',102],['name','公司',110],
  ['score','得分 /100',86,'num'],['rank','行业名次',82,'integer'],['full_rank','全样本名次',94,'integer'],
  ['price','收盘价 元',84,'num'],['fair_plo','估值下限 元',107,'num'],['fair_phi','估值上限 元',107,'num'],
  ['price_status','估值状态',95],['fair_gap','价格中值余量',105,'pct'],
  ['penalty','风险扣分',84,'num'],['bonus','十年加分',84,'num'],['coverage','有效权重',88,'pct'],
  ['pe','PE TTM',83,'num'],['pb','PB',70,'num'],['pe_pos','PE历史分位 THS',108,'pct2'],
  ['pb_pos','PB历史分位 THS',108,'pct2'],['div_yield','股息率 TTM',96,'pct']
];
const summaryCols=rankingColumns.filter(([key])=>!['full_rank','fair_gap','penalty','bonus','coverage'].includes(key));
const selectedCount=stocks.filter(s=>s.selected).length;
const top=page("投资优先级","行业均衡研究池 · 未回测",[
  closingDate+" 收盘。按行业名额筛选，最低 "+selection.min_score+" 分。A/H 折价仅对同时低于中性价的公司加 +1/+2 分，计入最终得分。",
  "本表使用 SORT/FILTER 动态数组，需 Excel 365 或 Excel 2021；旧版 Excel 或部分 WPS 可能无法展开。数值为生成时快照。"
],summaryCols,Math.max(rowsStart,rowsStart+selectedCount-1),{freeze:4});
sectionBands(top,[["入选结果",6],["企业估值",4],["市场指标",5]]);
const rankedColumns=new Map(rankingColumns.map(col=>[col[0],col]));
const sectorViewCols=[
  ...['sector','code','name','rank','full_rank','score'].map(k=>rankedColumns.get(k)),
  ['score_base','基础分',82,'num'],rankedColumns.get('bonus'),['ah_bonus','A/H 加分',90,'num'],
  ['leader_bonus','真龙头加分',98,'num'],['buyback_bonus','回购注销加分',106,'num'],rankedColumns.get('penalty'),['equity_penalty','股权扣分原值',108,'num'],
  ['risk_note','扣分依据',230],['selection_reason','入选状态',113],
  ...['price','fair_plo','fair_phi','price_status','fair_gap','pe','pb','div_yield'].map(k=>rankedColumns.get(k)),
  ...factorColumns,rankedColumns.get('coverage'),
  rankedColumns.get('pe_pos'),rankedColumns.get('pb_pos'),
  ['first','本地回算起点',113],['histn','本地回算月数',103,'integer'],
  ['pe_start','同花顺官方样本起点',141],['pe_n','官方PE有效日数',112,'integer'],['pb_n','官方PB有效日数',112,'integer'],
  ['pe25','历史PE P25',103,'num'],['pe75','历史PE P75',102,'num'],['pb25','历史PB P25',103,'num'],['pb75','历史PB P75',103,'num'],
  ['early_n','本地早期回算月数',123,'integer'],
  ...Array.from({length:extras},(_,i)=>['extra'+i,'扩展因子',120,'wide'])
];
const sectorView=page("行业排名",Object.keys(sectors).length + " 个行业的公司优先级",[
  "按行业和综合分排列。最终得分＝基础分＋十年加分＋A/H 加分＋真龙头加分＋回购注销加分－风险扣分。普通发债、减持及股权扣分原值合并封顶6分。价格中值余量不计分。扩展因子默认权重为 0、数值为空，对应列已隐藏；在「权重」表填入非零权重后启用，取消隐藏可查看。亏损、上市不足或基期为负时对应指标留空。"
],sectorViewCols,last,{freeze:3});
sectionBands(sectorView,[["排名与入选",15],["估值与收益",8],["因子得分",factorColumns.length+1],
  ["历史估值样本",11],["扩展因子",extras]]);
band(sectorView,stocks.length,sectorViewCols.length);
display(sectorView,sectorViewCols,stocks.length);

const weightCols=[['name','因子 / 设置',222],['weight','权重 / 参数',95,'wide'],['explain','计分说明',750]];
const weights=page("权重","打分权重与行业入选规则",[
  "权重填非负整数。修改蓝底参数后，公式驱动的排名自动更新。",
  "本表为 "+closingDate+" 生成时快照。扣非盈利韧性、非金融现金转化／财务缓冲等预计算得分不会随表内输入自动重算，须更新源数据并重跑 build_workbook.mjs。"
],weightCols,46);
const extraLabels=["扩展因子"];
box(weights,8,1,factors.length+extras,3).values=[
  ...factors.map(x=>[x[0],x[1],x[2]]),
  ...extraLabels.map((x,i)=>[x,0,"在「财务指标」录入扩展 "+(i+1)+" 的分数。"])
];
const weightInputs=editable(weights,8,2,factors.length+extras,1);
weightInputs.setNumberFormat(format.integer);
rule(weightInputs,"whole",0,1000000);
editable(weights,extraStart,1,extras,1);
put(weights,29,1,"权重合计");
box(weights,29,2,1,1).formulas=[["=SUM(C"+rowsStart+":C"+(extraStart+extras-1)+")"]];
put(weights,29,3,"加权得分＝有数值的因子得分×相应权重之和 ÷ 对应权重之和。0分为有效数据。");
put(weights,30,1,"大组入选比例");
put(weights,30,2,selection.ratio);
put(weights,30,3,"关注公司数高于小组门槛时，按关注公司数乘以比例并向上取整。");
rule(editable(weights,30,2,1,1),"decimal",.01,1);
box(weights,30,2,1,1).setNumberFormat(format.pct);
box(weights,31,1,3,3).values=[
  ["单行业最多入选",selection.cap,"大组和小组均采用这个上限。"],
  ["小组公司数门槛",selection.small_threshold,"关注公司数小于或等于门槛时，使用小组入选名额。"],
  ["小组入选名额",selection.small_limit,"小组入选数同时受关注公司数及单行业上限约束。同分按证券代码升序。"],
];
const selectionInputs=editable(weights,31,2,3,1);
selectionInputs.setNumberFormat(format.integer);
rule(selectionInputs,"whole",1,stocks.length);
put(weights,34,1,"总榜最低得分");
put(weights,34,2,selection.min_score);
put(weights,34,3,"按所有加减分后的未四舍五入最终得分比较，并执行行业名额。");
rule(editable(weights,34,2,1,1),"decimal",0,100);
box(weights,34,2,1,1).setNumberFormat(format.num);
box(weights,40,1,4,3).values=[
  ["十年加分上限",data.risk_settings.long_bonus,"至少 8 年。正扣非率达 80%、90%、十年全正分别取上限的 1/3、2/3、全部；加分计入最终得分。"],
  ["盈利骤降最高扣分",data.risk_settings.earnings_penalty,"同比基期至少 1 亿元。最新滚动及三份年报按降幅和时效计算。"],
  ["重大会计更正扣分",data.risk_settings.correction_penalty,"以近三年核实公告为准。与盈利骤降取较重项。"],
  ["盈利骤降起扣线",data.risk_settings.earnings_cutoff,"跌幅每再增加 1 个百分点线性扣分，超过起扣线 30 个百分点达到上限。"]
];
rule(editable(weights,40,2,3,1),"whole",0,20);
rule(editable(weights,43,2,1,1),"decimal",-1,0);
box(weights,43,2,1,1).setNumberFormat(format.pct);
put(weights,44,1,"发债扣分上限");
put(weights,44,2,data.risk_settings.bond_penalty??0);
put(weights,44,3,"按融资规模分档；银行、保险、证券的持牌经营负债依规则判断。发债、减持及普通股权事项合计最多扣6分。");
put(weights,45,1,"高位减持扣分上限");
put(weights,45,2,data.risk_settings.reduction_penalty??0);
put(weights,45,3,"按核实的高位成交占股本比例分档。调整上限按比例缩放，依据栏列示默认分值。");
put(weights,46,1,"披露数据更正／业绩预告修正扣分上限");
put(weights,46,2,data.risk_settings.disclosure_penalty??0);
put(weights,46,3,"年报数据统计错误、公告数字重大笔误、业绩预告修正等低中度披露质量问题，低于会计差错重述的扣分。");
rule(editable(weights,44,2,3,1),"whole",0,20);

const assumptionsCols=[
  ['sector','行业',126],['typ','估值主口径',industry?209:120],['rlo','折现率 r 低',100,'pct'],['rhi','折现率 r 高',100,'pct'],
  ['glo','永续增长 g 低',100,'pct'],['ghi','永续增长 g 高',100,'pct'],['cycle','周期均分',95,'integer'],
  ['count','关注公司数',90,'integer'],['limit','入选名额上限',102,'integer'],
  ['low','模型倍数低',100,'num'],['high','模型倍数高',100,'num'],
  ['marketlow','历史主倍数中枢 P25',115,'num'],['markethigh','历史主倍数中枢 P75',115,'num'],
  ['focus','跟踪变量',340],['years5','历史合格公司数',118,'integer'],['pe25','历史 PE TTM P25',116,'num'],['pe75','历史 PE TTM P75',116,'num'],['pb25','历史 PB P25',106,'num'],['pb75','历史 PB P75',106,'num'],
  ...industry?[
    ['growth','显式期增长基准',145,'pct'],['down','压力下调',107,'pct'],
    ['up','修复上调',107,'pct'],['horizon','其他路产假设年限',130,'num'],['source','方法来源',290]
  ]:[
    ['psMarginLo','创新药净利率低',116,'pct'],['psMarginHi','创新药净利率高',116,'pct'],['psReturn','创新药再投资回报',118,'pct'],['psRampLo','前五年营收增速低',125,'pct'],['psRampHi','前五年营收增速高',125,'pct']
  ],['actual','实际入选公司数',115,'integer'],
  ...data.forecast_revision?[['conversion','股东现金转化假设',140,'pct']]:[]
];
const sk=assumptionsCols.map(x=>x[0]);
const assumptions=page("行业估值","行业估值假设与倍数区间",[
  industry?"FCFF 行业 r 为企业资本成本，其余为股权回报要求。g 为终值增长；金融股的压力与修复为 ROE 百分点。仅个别公司使用的参数已隐藏，并在行末「专项备注」按公司汇总；取消隐藏可查看和编辑原列（备注为公式，随原列更新）。":
    "r 为要求回报，g 为永续增长。行业区间为公司估值两端的中位数；历史校准要求上市至少五年。仅个别公司使用的参数已隐藏，并在行末「专项备注」按公司汇总；取消隐藏可查看和编辑原列（备注为公式，随原列更新）。",
  "「历史主倍数中枢」是该行业「估值主口径」对应的历史倍数区间；PB 的 P25／P75 分位另见「历史 PB P25／P75」列。"
],assumptionsCols,rowsStart+Object.keys(sectors).length-1,{freeze:1});
const sectorList=Object.entries(sectors);
const sectorRows=new Map(sectorList.map(([s],i)=>[s,rowsStart+i]));
const asValues=sectorList.map(([s,[typ,rl,rh,gl,gh,moat,risk,focus]])=>{
  const members=stocks.filter(x=>x.sector===s);
  const hist=data.valuation_history[s];
  const label={PB:"PB",PE:"PE（扣非）",PS:"PS（商业化）",FCF:"P/FCF（混合）"}[typ];
  const method=industry?.[s];
  return [s,method?.method??label,rl,rh,gl,gh,null,members.length,null,null,null,
    hist[typ==="PB"?3:1],hist[typ==="PB"?4:2],method?.drivers??focus,...hist.slice(0,5),
    ...(method?[method.family==="roy"?null:method.growth,method.down,method.up,method.horizon||null,method.source]
      :typ==="PS"?[...data.innov_margin,data.innov_reinvestment,...data.innov_growth]:[null,null,null,null,null]),null,
    ...data.forecast_revision?[method.conversion||null]:[]];
});
box(assumptions,rowsStart,1,asValues.length,asValues[0].length).values=asValues;
display(assumptions,assumptionsCols,asValues.length);
for(const key of ["focus","source"]){
  box(assumptions,8,1+sk.indexOf(key),asValues.length,1).format.wrapText=true;
}
box(assumptions,8,1,asValues.length,assumptionsCols.length).format.rowHeight=52;
rule(editable(assumptions,rowsStart,3,asValues.length,2),"decimal",.001,1);
rule(editable(assumptions,rowsStart,5,asValues.length,2),"decimal",0,.3);
if(industry){
  rule(editable(assumptions,rowsStart,21,asValues.length,2),"decimal",0,.65);
  for(const [sector,r] of sectorRows){
    if(!["roy","toll"].includes(industry[sector].family))
      rule(editable(assumptions,r,20,1,1),"decimal",0,.65);
    else put(assumptions,r,20,null);
  }
  if(sectorRows.has("高速公路")) rule(editable(assumptions,sectorRows.get("高速公路"),23,1,1),"decimal",1,70);
  if(data.forecast_revision){
    for(const sector of ["汽车及零部件","油气与石化"].filter(sector=>sectorRows.has(sector)))
      rule(editable(assumptions,sectorRows.get(sector),1+sk.indexOf("conversion"),1,1),"decimal",0,1);
  }
}else{
  rule(editable(assumptions,sectorRows.get("创新药"),20,1,5),"decimal",.001,1);
}



const outlookCols=[
  ["sector","行业",120],["short","半年基准",94,"wide"],["medium","3–5 年基准",102,"wide"],["long","8–10 年基准",104,"wide"],
  ["shortWhy","半年判断",370],["mediumWhy","3–5 年判断",395],["longWhy","8–10 年判断",395],["triggers","验证指标",375]
];
const ok=outlookCols.map(([key])=>key);
const outlook=page("行业周期展望","行业周期的三个时间尺度",[
  closingDate+" 情景判断。50 分为中性；蓝底基准分可调，并传导至企业评分。",
  "本表情景文字和初始基准分为生成时快照；修改源文件不会自动更新表内文字。"
],outlookCols,7+sectorList.length,{freeze:1});
box(outlook,8,1,sectorList.length,outlookCols.length).values=sectorList.map(([s])=>[s,...data.outlook[s]]);
display(outlook,outlookCols,sectorList.length);
box(outlook,8,5,sectorList.length,4).format.wrapText=true;
box(outlook,8,1,sectorList.length,outlookCols.length).format.rowHeight=53;
rule(editable(outlook,8,2,sectorList.length,3),"decimal",0,100);

const cycleCols=[
  ["sector","行业",112],["code","证券代码",102],["name","公司",110],
  ["short","半年得分",100,"wide"],["medium","3–5 年得分",107,"wide"],["long","8–10 年得分",110,"wide"],
  ["cycle","周期综合分",105,"wide"],["rationale","公司敞口及判断依据",380],
  ["sb","半年基准",91,"wide"],["sd","半年调整",94,"wide"],
  ["mb","中期基准",91,"wide"],["md","中期调整",94,"wide"],["lb","长期基准",91,"wide"],["ld","长期调整",94,"wide"],
  ["ease","供给恢复调整",117,"wide"],["stress","供应受扰调整",117,"wide"]
];
const ck=cycleCols.map(([key])=>key);
const cx=page("公司周期评分","公司周期分与业务敞口",[
  "评分为行业基准加企业调整。油气情景仅影响半年，0 基准、1 供给恢复、2 供应受扰。"
],cycleCols,last,{freeze:3});
box(cx,6,1,1,8).values=[["半年权重",data.horizon_weights[0],"中期权重",data.horizon_weights[1],
  "长期权重",data.horizon_weights[2],"油气情景",0]];
[2,4,6].forEach(c=>rule(editable(cx,6,c,1,1),"whole",0,100));
rule(editable(cx,6,8,1,1),"whole",0,2);
box(cx,8,1,stocks.length,cycleCols.length).values=stocks.map(s=>{
 const [sd,ease,stress,ld,md]=s.cycle_input;
 return [s.sector,s.code,s.name,null,null,null,null,s.cycle_reason,null,sd,null,md,null,ld,ease,stress];
});
band(cx,stocks.length,cycleCols.length);
[10,12,14,15,16].forEach(c=>rule(editable(cx,8,c,stocks.length,1),"decimal",-100,100));
box(cx,8,8,stocks.length,1).format.wrapText=true;
box(cx,8,1,stocks.length,cycleCols.length).format.rowHeight=53;
display(cx,cycleCols,stocks.length);
for(const [i,s] of stocks.entries()){
 const r=i+8;
 const sr=sectorRows.get(s.sector);
 const c=k=>cell(ck,k,r);
 const bounded=z=>'=MAX(0,MIN(100,'+z+'))';
 for(const [target,base] of [['sb','short'],['mb','medium'],['lb','long']]){
   box(cx,r,1+ck.indexOf(target),1,1).formulas=[['='+source('行业周期展望',ok,base,sr)]];
 }
 box(cx,r,4,1,4).formulas=[[
   bounded(c('sb')+'+'+c('sd')+'+IF($I$6=1,'+c('ease')+',IF($I$6=2,'+c('stress')+',0))'),
   bounded(c('mb')+'+'+c('md')),bounded(c('lb')+'+'+c('ld')),
   '=IFERROR(('+c('short')+'*$C$6+'+c('medium')+'*$E$6+'+c('long')+'*$G$6)/SUM($C$6,$E$6,$G$6),"")'
 ]];
}
const moatCols=[
 ["sector","行业",112],["code","证券代码",102],["name","公司",112],
 ["intangible","无形资产",96,"wide"],["switching","转换成本",96,"wide"],["network","网络效应",96,"wide"],["cost","成本优势",96,"wide"],
 ["why","公司护城河判断",410],["iEvidence","无形资产｜核验内容",395],["sEvidence","转换成本｜核验内容",395],
 ["nEvidence","网络效应｜核验内容",395],["cEvidence","成本优势｜核验内容",395],
 ["roe","三年 ROE 中位数",118,"pct"],["cash","三年现金转化中位数",132,"pct"],["ann","最近财报公告",345],
 ["evidence_type","线索范围",150],["report","年报证据原页",240]
];
const ek=moatCols.map(([key])=>key);
const ev=page("公司护城河评分","公司护城河评分与证据",[
 "四项均为 0–100 分。可查企业核验线索、证据范围和近三年财务表现。"
],moatCols,last,{freeze:3});
box(ev,8,1,stocks.length,moatCols.length).values=stocks.map(s=>[s.sector,s.code,s.name,...s.moat_scores,s.moat,...(data.company_evidence[s.code]??data.evidence[s.sector]).map((text,i)=>s.moat_report?.dimension===i?s.moat_report.fact+" "+s.moat_report.boundary:text),s.roe3,s.cfo3pct,s.pdf,s.moat_evidence_type,s.moat_report?.url??null]);
band(ev,stocks.length,moatCols.length);
rule(editable(ev,8,4,stocks.length,4),"decimal",0,100);
display(ev,moatCols,stocks.length);
box(ev,8,8,stocks.length,5).format.wrapText=true;
box(ev,8,1,stocks.length,moatCols.length).format.rowHeight=53;
const leaderCols=[
 ["group","同花顺细分方向",140],["first_name","第一名",126],["first_code","第一代码",108],["profit1","第一名扣非净利润 亿元",162,"num"],
 ["second_name","第二名",126],["second_code","第二代码",108],["profit2","第二名扣非净利润 亿元",162,"num"],["ratio","第一／第二 倍数",126,"num"],
 ["status","真龙头判定",330],["bonus","额外加分",94,"num"],["period","报告期",122],["metric","利润口径",180],
 ["members","模型内公司及方向名次",300],["note","核验说明",380],["source","同花顺来源",310]
];
const leaderRows=Object.entries(data.leaders).sort(([a],[b])=>a.localeCompare(b,"zh-CN"));
const leaderIndex=new Map(leaderRows.map(([name],i)=>[name,i+8]));
const stockNames=new Map(stocks.map(s=>[s.code,s.name]));
const leaderPage=page("龙头核验","同花顺细分方向真龙头核验（扣非净利润）",[
  "统一比较同花顺细分方向内全市场第一、第二名同一报告期的扣非净利润，单位亿元。仅方向第一名且第一名≥第二名3.00倍才判真龙头，总分加3.0分；第二名及其他名次不加分。",
  "负值或缺失金额不认定，报告期与利润口径逐行列示；细分方向归属、排名、数值与来源以同花顺为准。真龙头加分只进入综合总分，不改变基本面估值。本表为 "+closingDate+" 生成时快照，数值不自动重算。"
],leaderCols,7+leaderRows.length,{freeze:2});
box(leaderPage,8,1,leaderRows.length,leaderCols.length).values=leaderRows.map(([name,l])=>{
 const ranks=Object.entries(l.ranks||{}).sort((a,b)=>a[1]-b[1]).map(([code,rank])=>(stockNames.get(code)||code)+"（第"+rank+"名）").join("、");
 return [name,l.first_name,l.first_code,l.first_amount,l.second_name??"",l.second_code??"",l.second_amount??null,l.ratio??null,l.status??"",l.leader_bonus??0,l.period??"",l.metric??"",ranks,l.note??"",l.evidence_url??""];
});
for(const key of ["status","metric","members","note","source"]){
 box(leaderPage,8,leaderCols.findIndex(c=>c[0]===key)+1,leaderRows.length,1).format.wrapText=true;
}
box(leaderPage,8,1,leaderRows.length,leaderCols.length).format.rowHeight=50;
display(leaderPage,leaderCols,leaderRows.length);
leaderRows.forEach(([,l],i)=>{if(l.is_true_leader) box(leaderPage,8+i,leaderCols.findIndex(c=>c[0]==="status")+1,1,2).format.font={bold:true,color:"#166534"};});
const vc=[
 ["sector","行业",115],["code","证券代码",102],["name","公司",114],["price","收盘 元",86,"num"],
 ["fundLo","基本面低 元",108,"num"],["fundHi","基本面高 元",108,"num"],
 ...industry?[
  ["adjLo","压力情形计分价 元",143,"num"],["central","中性价（计分） 元",137,"num"],
  ["adjHi","修复情形计分价 元",143,"num"],["validity","估值状态",107]
 ]:[
  ["histLo","历史参考低 元",115,"num"],["histHi","历史参考高 元",115,"num"],
  ["adjLo","行业倍数校准后低 元",143,"num"],["adjHi","行业倍数校准后高 元",143,"num"]
 ],["leader_bonus","真龙头加分（计分）",110,"wide"],
 ["finalLo","企业估值低 元",114,"num"],["finalHi","企业估值高 元",114,"num"],["track","龙头核验赛道",122],["status",industry?"方法边界":"历史校准说明",235],
 ["eps_anchor","混合扣非EPS 元",134,"num"],["earnings_ratio","TTM扣非／五年中位",150,"pct"],["earnings_status","盈利基准比较",178],
 ...policy?[["ttmLo",industry?"旧方法 TTM 低 元":"TTM基本面低 元",128,"num"],["ttmHi",industry?"旧方法 TTM 高 元":"TTM基本面高 元",128,"num"],
  ["terminalLo",industry?"中性终值占企业价值":"终值占比低",125,"pct"],["terminalHi",industry?"修复终值占企业价值":"终值占比高",125,"pct"],["valuationProof","估值复核公告",285]]:[],
 ...industry?[
  ["caseLow","压力价 元",102,"num"],["caseBase","中性价 元",102,"num"],["caseHigh","修复价 元",102,"num"],
  ["initial","起点现金流／ROE",145,"money"],["normal","正常现金流／ROE",145,"money"],
  ["coreTerm","核心路产年限",110,"num"],["ev","披露内含价值 亿元",144,"money"],
  ["pev","P/EV 对照",110,"num"],["evScope","P/EV 数据口径",142],["evProof","内含价值公告",270],
  ["histLo","历史参考低 元",115,"num"],["histHi","历史参考高 元",115,"num"],
  ...data.forecast_revision?[
   ["forecastRev","TTM 收入 亿元",122,"money"],["forecastDebt","净融资调整 亿元",138,"money"],
   ["forecastReturn","可持续投入回报",124,"pct"],["forecastGrowth","近期增速调整",124,"pct"],
   ["forecastTax","模型所得税率",112,"pct"],["forecastLicense","单笔许可付款 亿元",142,"money"],
   ["forecastCash","药企净现金调整 亿元",150,"money"],["forecastGap","现价减中性部分价值 元",158,"money"],
   ["innovationMargin","创新药现金利润率假设",157,"pct"],["genericMargin","仿制药现金利润率假设",157,"pct"],
   ...data.special_valuation?[
    ["pipePeak","未上市组合峰值收入 亿元",163,"money"],["pipeMix","后期项目收入占比假设",156,"pct"],
    ["pipeMargin","管线增量现金利润率",142,"pct"],["pipeCost","增量研发支出 亿元",145,"money"],
    ["pipeValue","管线中性 rNPV 元",142,"num"],
    ["partLow","压力输入（分部PE亿元／其他元每股）",163,"money"],["partBase","中性输入（分部PE亿元／其他元每股）",163,"money"],
    ["partHigh","修复输入（分部PE亿元／其他元每股）",163,"money"]
   ]:[]
  ]:[],
  ...data.conflict_revision?[
    ["conflictSignal","历史倍数与估值冲突",155],["bridgeCash","货币资金 亿元",123,"money"],
    ["bridgeTrading","交易性金融资产 亿元",151,"money"],["bridgeFactor","交易资产计入比例",145,"pct"],
    ["bridgeReserve","营运资金保留／收入",145,"pct"],["bridgeNet","净调整 元／股",132,"num"],
    ["serviceSales","服务年化收入 亿元",141,"money"],["serviceMargin","服务现金利润率",140,"pct"]
  ]:[]
 ]:[]
];
const associateCases=["压力","中性","修复"];
const associateInputs=[
  ["associateOutput","巨龙矿产铜 万吨","num",0.01,100],
  ["associateMargin","巨龙每吨对应净利 万元","num",0.01,20],
  ["associatePayout","巨龙分红率","pct",0,1],
  ["associateRate","巨龙股权折现率","pct",.001,.5],
];
if(data.julong_valuation){
  vc.push(["associateOwnership","巨龙持股比例",135,"pct"],["associateYears","巨龙折现年数",130,"num"],
    ["associateReceivable","巨龙应收分红 亿元",152,"money"],
    ...associateInputs.flatMap(([key,title,fmt])=>associateCases.map((label,i)=>[key+i,title+"·"+label,180,fmt])),
    ...associateCases.map((label,i)=>["associatePV"+i,"巨龙权益 元／股·"+label,162,"num"]));
}
if(industry){
 vc.push(["terminalEquityLo","中性终值占股权价值",132,"pct"],["terminalEquityHi","修复终值占股权价值",132,"pct"]);
}
const vk=vc.map(([key])=>key);
const val=page("企业估值","公司基本面估值与真龙头加分",[
 industry?"压力／中性／修复并列。用完整中性价计分。蓝底可修改估值假设，模型说明列标明业务口径。仅少数公司使用的行业专用参数已隐藏，并在行末「专项备注」按公司汇总；取消隐藏可查看和编辑原列（备注为公式，随原列更新）。终值占比分两种口径：“企业价值”分母为预测现金流现值合计、未扣净债务；“股权价值”按归属股东口径计算并从快照静态写入，重债公司更应看后者，改动蓝底假设不会自动回写这一静态列。":
 policy?"PE 盈利锚为 TTM／三年／五年 50%／35%／15%。行业历史倍数校准按默认权重最多调整 ±10%。仅少数公司使用的行业专用参数已隐藏，并在行末「专项备注」按公司汇总；取消隐藏可查看和编辑原列（备注为公式，随原列更新）。":
 "PE 盈利锚按 TTM／三年／五年 30%／50%／20% 混合。历史参考限基本面同端价格的 60%–140%。仅少数公司使用的行业专用参数已隐藏，并在行末「专项备注」按公司汇总；取消隐藏可查看和编辑原列（备注为公式，随原列更新）。",
 "价格列对应：基本面低＝压力价＝模型价格低，基本面高＝修复价＝模型价格高，三档同价列保留以便核对；计分使用中性价（中性情形计分价同时是基础估算的中枢）。"
],vc,last,{freeze:3});
if(!industry){
  put(val,6,1,"行业倍数权重");
  put(val,6,3,data.historical_weight);
  rule(editable(val,6,3,1,1),"decimal",0,1);
  box(val,6,3,1,1).setNumberFormat(format.pct);
}
box(val,8,1,stocks.length,vc.length).values=stocks.map(s=>[
  s.sector,s.code,s.name,s.price,null,null,null,null,null,null,s.leader_bonus??0,null,null,s.leader_group,
  industry?s.val_note:s.history_applied?"具备校准样本":(["PS","FCF"].includes(sectors[s.sector][0])?"模型使用不同倍数口径":s.first>historyCutoff?"公司未验证满 5 年":"同口径样本不足或倍数无效"),
  sectors[s.sector][0]==="PE"?s.eps_anchor:null,s.earnings_ratio,s.anchor_review??s.earnings_status,
  ...policy?[null,null,null,null,s.valuation_review_url??null]:[],
  ...industry?[null,null,null,s.val_start,s.val_normal,s.val_term,
    data.insurance_ev?.[s.code]?.amount??null,null,
    data.insurance_ev?.[s.code]?data.insurance_ev[s.code].scope+" · "+data.insurance_ev[s.code].period:null,
    data.insurance_ev?.[s.code]?.source??null,null,null,
    ...data.forecast_revision?[s.forecast_inputs?.revenue??null,s.forecast_inputs?.bridge??null,
      s.forecast_inputs?.secondary??null,s.forecast_inputs?.extra??null,s.forecast_inputs?.tax??null,
      s.forecast_inputs?.license_payment??null,s.forecast_inputs?.cash_adjustment??null,null,
      s.forecast_inputs?.innovation_cash_margin??null,s.forecast_inputs?.generic_cash_margin??null,
      ...data.special_valuation?[s.forecast_inputs?.pipeline_peak??null,s.forecast_inputs?.pipeline_phase3_mix??null,
         s.forecast_inputs?.pipeline_margin??null,s.forecast_inputs?.pipeline_cost??null,null,
         ...(s.forecast_inputs?.primary_engine==="fcff" ? [null,null,null] : s.forecast_inputs?.segments_values??[null,null,null])]:[]]:[],
    ...data.conflict_revision?[null,s.forecast_inputs?.cash_balance??null,s.forecast_inputs?.trading_assets??null,
      s.forecast_inputs?.financial_asset_factor??null,s.forecast_inputs?.reserve_ratio??null,null,
      s.forecast_inputs?.service_sales??null,s.forecast_inputs?.service_margin??null]:[]]:[],
  ...data.julong_valuation?(
    s.forecast_inputs?.associate ? [
      s.forecast_inputs.associate.ownership,s.forecast_inputs.associate.years,s.forecast_inputs.associate.dividend_receivable,
      ...s.forecast_inputs.associate.production,...s.forecast_inputs.associate.net_profit_per_ton,
      ...s.forecast_inputs.associate.payout,...s.forecast_inputs.associate.discount_rate,null,null,null
    ] : Array(18).fill(null)):[],
  ...industry?[s.terminal_share_equity_lo??null,s.terminal_share_equity_hi??null]:[]
]);
display(val,vc,stocks.length);
box(val,8,1+vk.indexOf("status"),stocks.length,1).format.wrapText=true;
box(val,8,1,stocks.length,vc.length).format.rowHeight=54;
if(industry){
  const startCol=1+vk.indexOf("initial");
  for(const [i,stock] of stocks.entries()){
    const corporate=industry[stock.sector].family!=="roy"&&
      (!stock.forecast_inputs||["pharma_segments","assets","segments_pe"].includes(stock.forecast_inputs.method));
    if(stock.val_start!==null){
      const range=editable(val,rowsStart+i,startCol,1,2);
      rule(range,"decimal",corporate?-10000:-.5,corporate?25000:.6);
      range.setNumberFormat(corporate?format.num:format.pct);
    }
    if(stock.forecast_inputs?.method==="enterprise"){
      rule(editable(val,rowsStart+i,1+vk.indexOf("forecastDebt"),1,1),"decimal",-8000,20000);
      rule(editable(val,rowsStart+i,1+vk.indexOf("forecastReturn"),1,1),"decimal",.001,.8);
    }
    if(stock.forecast_inputs?.method==="pharma_segments"){
      rule(editable(val,rowsStart+i,1+vk.indexOf("innovationMargin"),1,2),"decimal",0,.65);
    }
    if(stock.forecast_inputs?.pipeline_peak){
      rule(editable(val,rowsStart+i,1+vk.indexOf("pipePeak"),1,1),"decimal",0,5000);
      rule(editable(val,rowsStart+i,1+vk.indexOf("pipeMix"),1,2),"decimal",0,1);
      rule(editable(val,rowsStart+i,1+vk.indexOf("pipeCost"),1,1),"decimal",0,2000);
    }
    if(stock.forecast_inputs?.segments_values && stock.forecast_inputs.primary_engine!=="fcff"){
      rule(editable(val,rowsStart+i,1+vk.indexOf("partLow"),1,3),"decimal",0,50000);
    }
    if(stock.forecast_inputs?.method==="cash_bridge"){
      rule(editable(val,rowsStart+i,1+vk.indexOf("bridgeFactor"),1,2),"decimal",0,1);
    }
    if(stock.forecast_inputs?.service_sales){
      rule(editable(val,rowsStart+i,1+vk.indexOf("serviceMargin"),1,1),"decimal",0,.65);
    }
    if(stock.forecast_inputs?.associate){
      rule(editable(val,rowsStart+i,1+vk.indexOf("associateYears"),1,1),"whole",1,50);
      for(const [key,,,floor,ceiling] of associateInputs){
        rule(editable(val,rowsStart+i,1+vk.indexOf(key+0),1,3),"decimal",floor,ceiling);
      }
    }
  }
}

const metricFields = [
 ['sector','行业',112],['code','证券代码',100],['name','公司',114],['date','行情日期',104],['period','财报期',104],['notice','归档披露日',104],
 ['market','总市值 亿元',108,'money'],['price','收盘价 元',90,'num'],['pb','市净率 PB',92,'num'],['pe_dyn','市盈率 动态',92,'num'],
 ['pe','市盈率 TTM',94,'num'],['pe_static','市盈率 静',90,'num'],['div_yield','股息率 TTM',94,'pct'],['dps','近12月每股股息 元',124,'num'],['div_count','除息次数',81,'integer'],
 ['roe','ROE TTM',93,'pct'],['roa','ROA TTM',93,'pct'],['gross','销售毛利率 TTM',116,'pct'],['net_margin','销售净利率 TTM',116,'pct'],['peg','PEG 历史',102,'num'],
 ['leverage','资产负债率',98,'pct'],['rev','营业总收入 TTM 亿元',129,'money'],['parent','归母利润 TTM 亿元',123,'money'],['adj','扣非利润 TTM 亿元',125,'money'],
 ['cfo','经营现金流 TTM 亿元',138,'money'],['ocf_per_share','每股经营现金流 TTM 元',145,'num'],['capex','资本开支 TTM 亿元',134,'money'],['fcf','自由现金流 TTM 亿元',141,'money'],
 ['fcfy','FCF 收益率',96,'pct'],['cover',data.audit_revision?'经营现金／合并净利 TTM':'经营现金／归母 TTM',159,'pct'],['fcf5','五年 FCF 中位数 亿元',137,'money'],['cfo5pct','五年现金转化中位数',136,'pct'],
 ...data.audit_revision?[
   ['cash_net_ttm','合并净利润 TTM 亿元',155,'money'],['cash_parent_share','估值现金归母比例',138,'pct'],
   ['cash_share_basis','现金归属依据',163],['payout_proxy','股息／归母每股盈利 TTM',159,'pct'],
   ['payout_flag','股息覆盖提示',146]
 ]:[],
 ['capex_ratio','资本开支／收入 TTM',128,'pct'],['ps','市销率 TTM',96,'num'],['pcfo','经营现金流倍数 TTM',135,'num'],['earn_yield','归母盈利收益率',111,'pct'],
 ['asset','总资产 亿元',105,'money'],['liab','总负债 亿元',105,'money'],['eq','归母权益 亿元',105,'money'],['shares','总股本 亿股',104,'money'],['bps','每股净资产 元',109,'num'],
 ['growth3','3年扣非TTM复合增速',136,'pct'],['ytd_yoy','前三季扣非同比',107,'pct'],['q_yoy','Q3单季扣非同比',115,'pct'],['roic_ytd','披露ROIC 三季累计',125,'pct'],
 ['roe5','五年ROE中位数',112,'pct'],['adj5','五年扣非中位数 亿元',135,'money'],['eps5','五年扣非EPS 元',128,'num'],
 ['nim','净息差/净利息收益率',144,'pct'],['capital','核心一级资本充足率',133,'pct'],['npl','不良贷款率',97,'pct'],['provision','拨备覆盖率',99,'pct'],
 ['pdf_solvency','综合偿付能力 母公司/单体',155,'pct'],['life_solvency','综合偿付能力 寿险子公司',156,'pct'],
 ['solvency','东财综合偿付能力',113,'pct'],['combined','财险综合成本率',112,'pct'],
 ['insurance_return','保险净投资收益率',124,'pct'],['pdf_nbv','新业务价值 前三季 亿元',144,'money'],['pdf_nbv_yoy','新业务价值 前三季同比',142,'pct'],
  ['pe_pos','PE TTM历史分位 同花顺官方',175,'pct2'],['pb_pos','PB历史分位 同花顺官方',160,'pct2'],
  ['pe_start','同花顺PE/PB样本起始日',142],['pe_points','官方PE百分位点 0–100',156,'num'],['pb_points','官方PB百分位点 0–100',156,'num'],
  ['pe_em_pct','东财PE分位 仅辅助',135,'pct'],['pb_em_pct','东财PB分位 仅辅助',135,'pct'],
 ['pe25','历史PE P25',103,'num'],['pe75','历史PE P75',102,'num'],['pb25','历史PB P25',103,'num'],['pb75','历史PB P75',103,'num'],
  ['first','本地回算首月',122],['histn','本地回算月数',105,'integer'],['pe_n','官方PE有效日数',112,'integer'],['pb_n','官方PB有效日数',112,'integer'],['early_n','本地早期回算月数',123,'integer'],
 ['moat','护城河待核验事项',386],['adj3annual','近三年年报扣非中位数',159,'money'],
 ['eps_anchor','混合扣非EPS 元',132,'num'],['ytd_cagr2','累计扣非两年CAGR',141,'pct'],
 ['f2_solvency','计分综合偿付能力',135,'pct'],['f2_solvency_date','偿付能力期末',112],
 ['f2_solvency_entity','偿付能力主体',138],['f2_solvency_url','偿付能力公告',335],
 ['roe3','三年 ROE 中位数',132,'pct'],['cfo3pct','三年现金转化中位数',140,'pct'],
 ['fcf3','三年 FCF 中位数 亿元',144,'money'],['roe_anchor','混合 ROE',103,'pct'],
 ['fcf_anchor','估值 FCF 锚 亿元',137,'money'],['years10','十年有效年报数',117,'integer'],
 ['profitable10','十年扣非为正年数',133,'integer'],['worst_drop','近期最弱扣非同比',136,'pct'],
 ['worst_period','最低增速报告期',130],['correction','已核实会计更正',126],
 ['correction_note','会计更正说明',330],['correction_url','会计更正公告',345],['bank_url','银行监管指标公告',345],
 ['disclosure_risk','披露数据更正／预告修正风险',172],['bond_risk','近一年发债风险',138],['reduction_risk','近一年高位减持风险',156],
 ['bond_factor','发债扣分系数',112,'pct'],['reduction_factor','减持扣分系数',112,'pct'],
 ['disclosure_factor','披露扣分系数',112,'pct'],['distress_penalty','严重偿债扣分',112,'num'],
 ['equity_penalty','股权事项扣分',112,'num'],['buyback_bonus','回购注销加分',112,'num'],
 ['risk_event_note','治理与股权事项',330],['risk_event_url','相关公告',345],
 ['f2_group_solvency','上市主体综合偿付率',142,'pct'],['f2_group_entity','上市主体名称',142],
 ['growth_note','增长可比性',300],
 ...policy?['TTM','最近年报','前一份年报','前两份年报'].map((label,i)=>['drop'+i,label+'扣非同比',143,'pct']):[],
 ...stocks[0].annual_finance.slice(0,3).map((item,i)=>['annual'+i,item.year+' 扣非 亿元',118,'money'])
];
const metricByKey=new Map(metricFields.map(spec=>[spec[0],spec]));
const financeSections=[
  ['公司',['sector','code','name','period']],
  ['近三年盈利与现金流',['adj','parent','roe','roe3','adj3annual','annual2','annual1','annual0','fcf3','cfo3pct','ytd_cagr2','q_yoy']],
  ...data.audit_revision?[['现金归属与分红覆盖',['cash_net_ttm','cash_parent_share','cash_share_basis','payout_proxy','payout_flag']]]:[],
  ['风险与长期记录',['worst_drop','worst_period','correction','years10','profitable10','correction_note','correction_url','disclosure_risk','bond_risk','reduction_risk','bond_factor','reduction_factor','disclosure_factor','distress_penalty','equity_penalty','buyback_bonus','risk_event_note','risk_event_url']],
  ['五年辅助及估值锚',['roe5','adj5','fcf5','cfo5pct','roe_anchor','fcf_anchor','eps5','eps_anchor']],
];
const firstMetrics=financeSections.flatMap(([,keys])=>keys);
const restMetrics=metricFields.filter(([key])=>!firstMetrics.includes(key));
const metrics=[...firstMetrics.map(key=>metricByKey.get(key)),...restMetrics];
const financeExtraFirst=metrics.length+1;
const financeExtra=extraLabels.map((name,i)=>['extra'+i,name,121,'wide']);
const displayMetrics=[...metrics,...financeExtra];
const mk=metrics.map(x=>x[0]);
const inputs=page("财务指标","公司行情、财报和历史分位",[
  "同花顺为主，TTM 截至 "+stocks[0].period+"。PE TTM、PB历史分位直接取同花顺F10官方估值走势的quantile，原值0–100百分位点除以100记为比例。官方分位驱动历史估值位置因子：每项有效指标计100×(1−分位)，PE、PB均适用时各占一半；TTM归母净利润为正且PE为正时PE适用，PE不适用时只用PB，两项均不适用时留空，不按0分。东财日度分位仅作辅助核验，不替代官方分位，也不计入该因子。本地月度回算只用于历史倍数锚P25/P75和交叉核验，其样本起点及月数与官方日度样本不同。现金归母比例只用于合并现金流估算。分红覆盖按当前股本折算，仅供核查。仅少数公司使用的行业专用参数（保险偿付能力、新业务价值、会计更正等）已隐藏，并在行末「专项备注」按公司汇总；扩展因子默认权重 0、数值为空，对应列已隐藏；取消隐藏可查看和编辑原列。空白为不适用、亏损或未披露。",
  "本表为 "+closingDate+" 生成时快照；除蓝底扩展因子外，改写表内指标不会重算其他得分。计算底稿的扣非盈利韧性及部分现金转化／财务缓冲得分为预计算值，须更新源数据并重跑 build_workbook.mjs。"
],displayMetrics,last,{freeze:3});
sectionBands(inputs,[...financeSections.map(([name,keys])=>[name,keys.length]),["其他财务、行情与历史指标",restMetrics.length],["扩展因子输入",extras]]);
box(inputs,rowsStart,1,stocks.length,metrics.length).values=stocks.map(s=>{
  const drops=new Map((s.risk_history??[]).map(x=>[x.period,x.drop]));
  const keys=['TTM '+s.period,...s.annual_finance.slice(0,3).map(x=>x.year+'-12-31')];
  return metrics.map(([key])=>key.startsWith('annual')?s.annual_finance[Number(key.slice(-1))].adj:
    key.startsWith('drop')?drops.get(keys[Number(key.slice(-1))])??null:s[key]??null);
});
band(inputs,stocks.length,metrics.length);
display(inputs,metrics,stocks.length);
if(data.audit_revision){
  const flag=mk.indexOf('payout_flag')+1, ref=col(flag)+rowsStart;
  box(inputs,rowsStart,flag,stocks.length,1).conditionalFormats.addCustom(
    '=OR('+ref+'="亏损期分红",'+ref+'="股息超过盈利")',{fill:"#FDEDEC",font:{color:"#8C312C",bold:true}});
}
box(inputs,7,financeExtraFirst,1,extras).formulas=[extraLabels.map((_,i)=>"='权重'!B"+(extraStart+i))];
rule(editable(inputs,8,financeExtraFirst,stocks.length,extras),"decimal",0,100);
box(inputs,rowsStart,5,stocks.length,metrics.length-4).format.font.color="#235785";

const rankCols=[
 ['sector','行业',114],['code','证券代码',102],['name','公司',112],
 ['rank','行业名次',82,'integer'],['score','得分 /100',92,'num'],['coverage','有效权重',94,'pct'],
 ['selected','入选',66],['global_rank','总优先级',86,'integer'],['price','收盘价 元',90,'num'],['fair_mlo','模型倍数低',104,'num'],['fair_mhi','模型倍数高',104,'num'],
 ['fair_plo','模型价格低 元',112,'num'],['fair_phi','模型价格高 元',112,'num'],
 ['fair_gap','价格中值余量',110,'pct'],['typ','模型口径',104],['pe','PE TTM',85,'num'],['pb','PB',77,'num'],
  ['pe_pos','PE历史分位 THS',125,'pct2'],['pb_pos','PB历史分位 THS',125,'pct2'],['div_yield','股息率 TTM',104,'pct'],
 ...factorColumns,
 ...extraLabels.map((x,i)=>['extra'+i,x,126,'wide']),
];
const historyKeys=['first','pe_start','histn','pe_n','pb_n','pe25','pe75','pb25','pb75','early_n'];
rankCols.push(...historyKeys.map(k=>metrics.find(m=>m[0]===k)));
rankCols.push(['price_status','估值状态',98],['full_rank','全样本名次',100,'integer'],['selection_reason','名额核对',113],
  ['score_base','基础分',82,'num'],['bonus','十年加分',82,'num'],['penalty','风险扣分',82,'num'],['risk_note','扣分依据',230],['ah_bonus','A/H相对价值加分',120,'num'],
  ['leader_bonus','真龙头加分',96,'num'],['rev_margin','现价隐含正常营业利润率（辅助）',120,'pct2'],['rev_label','反向估值可行性（辅助）',160]);
rankCols.push(...['equity_penalty','buyback_bonus'].map(k=>metrics.find(m=>m[0]===k)));
const rk=rankCols.map(x=>x[0]);
const rank=page("计算底稿","公司评分及历史估值来源",[
  "这一页保留公式及月度数据，供行业排名、行业估值与投资优先级引用。",
  "本表为 "+closingDate+" 生成时快照。扣非盈利韧性及非金融现金转化／财务缓冲得分为生成器预计算的静态值，其余主体得分与综合分为公式；修改财务指标不会自动重算静态列，须重跑 build_workbook.mjs。"
],rankCols,last);
display(rank,rankCols,stocks.length);
const rbox=(s,r,c,n,m)=>box(s,r,c,n,m);
const rankCol=key=>col(1+rk.indexOf(key));
const rcell=(key,r)=>rankCol(key)+r;
const absRange=key=>"$"+rankCol(key)+"$"+rowsStart+":$"+rankCol(key)+"$"+last;
stocks.forEach((s,i)=>{rbox(rank,rowsStart+i,1,1,3).values=[[s.sector,s.code,s.name]];});
const factorKeys=[...factorColumns.map(([id])=>id),...extraLabels.map((_,i)=>'extra'+i)];
const fx=[];
const factorsRaw=[];
const scoreBaseFx=[];
function valuationFormula(stock,row,want,view="model") {
  const sr=sectorRows.get(stock.sector);
  const assumption=k=>source("行业估值",sk,k,sr);
  const roe=source("财务指标",mk,view==="ttm"?"roe":"roe_anchor",row);
  const typ=sectors[stock.sector][0];
  const asset=k=>source("财务指标",mk,k,row);
  const rates=[assumption("rlo"),assumption("rhi")];
  const growth=[assumption("glo"),assumption("ghi")];
  const gmax=growth[1];
  const common=[rates[0]+">0",rates[0]+"<="+rates[1],growth[0]+"<="+gmax];
  let scenarios;
  let multiplier="";
  if(typ==="PS"){
    const margins=[assumption("psMarginLo"),assumption("psMarginHi")];
    const reinvest=assumption("psReturn");
    common.push(rates[0]+">"+gmax,reinvest+">"+gmax,margins[0]+">0",margins[0]+"<="+margins[1],asset("rev")+">0",asset("shares")+">0");
    const ramp=[assumption("psRampLo"),assumption("psRampHi")];
    common.push(ramp[0]+"<="+ramp[1]);
    if(policy) common.push(ramp[1]+"<="+reinvest);
    scenarios=rates.flatMap(r=>growth.flatMap(g=>margins.flatMap(m=>ramp.map(h=>{
      const cashMargin=m+"*(1-"+g+"/"+reinvest+")";
      const discountedSales="((1+"+h+")/(1+"+r+"))";
      const phase=[1,2,3,4,5].map(t=>"("+t+"/5)*"+discountedSales+"^"+t).join("+");
      const terminal=discountedSales+"^5*(1+"+g+")/("+r+"-"+g+")";
      const phaseMargin=policy?m+"*(1-"+h+"/"+reinvest+")":cashMargin;
      const total="("+phaseMargin+"*("+phase+")+"+cashMargin+"*("+terminal+"))";
      return view==="terminal"?cashMargin+"*("+terminal+")/"+total:total;
    }))));
  }else if(typ==="FCF"){
    common.push(rates[0]+">"+gmax,asset("fcf_anchor")+">0",asset("shares")+">0");
    scenarios=rates.flatMap(r=>growth.map(g=>"(1+"+g+")/("+r+"-"+g+")"));
  }else{
    const pb=typ==="PB";
    const anchor=pb?asset("bps"):view==="ttm"?"("+asset("adj")+"/"+asset("shares")+")":asset("eps_anchor");
    if(view==="ttm") multiplier="*"+anchor;
    const adj=g=>"MIN("+g+",0.8*"+roe+")";
    common.push(roe+">0",anchor+">0",rates[0]+">"+adj(gmax));
    scenarios=rates.flatMap(r=>growth.map(raw=>{
      const g=adj(raw);
      return pb?"("+roe+"-"+g+")/("+r+"-"+g+")":"(1-"+g+"/"+roe+")*(1+"+g+")/("+r+"-"+g+")";
    }));
  }
  return '=IFERROR(IF(AND('+common.join(",")+'),'+want+'('+scenarios.join(",")+')'+multiplier+',""),"")';
}
function pipelinePV(stock,v,rate,position){
  const forecast=stock.forecast_inputs;
  const probability=`MIN(1,.578*.906*(${v("pipeMix")}+(1-${v("pipeMix")})*.289)*${[.75,1,1.2][position]})`;
  const delay=[2,0,-1][position], launch=forecast.pipeline_years_to_launch+delay;
  const years=Math.max(1,forecast.pipeline_sales_years-delay);
  const factors=Array.from({length:years},(_,j)=>{
    const i=j+1, scale=Math.min(1,i/[6,5,4][position])*[.65,.80,.90][position]**Math.max(0,i-years+3);
    return `${scale}/(1+${rate})^${launch+i}`;
  }).join("+");
  const costs=`(.5/(1+${rate})+.3/(1+${rate})^2+.2/(1+${rate})^3)`;
  return `(${v("pipePeak")}*${[.55,1,1.5][position]}*${v("pipeMargin")}*${probability}*(${factors})-${v("pipeCost")}*${costs})`;
}
function scenarioFormula(stock,row,position,terminalOnly=false,reverseMargin=false){
  if(stock.val_start===null||stock.val_normal===null) return '=""';
  const method=industry[stock.sector], sr=sectorRows.get(stock.sector);
  const a=k=>source("行业估值",sk,k,sr), v=k=>cell(vk,k,row);
  const f=k=>source("财务指标",mk,k,row);
  const initial=v("initial"), normal=v("normal"), shares=f("shares");
  const rate=[a("rhi"),"AVERAGE("+a("rlo")+","+a("rhi")+")",a("rlo")][position];
  const growth=[a("glo"),"AVERAGE("+a("glo")+","+a("ghi")+")",a("ghi")][position];
  const adjustment=["-"+a("down"),"0",a("up")][position];
  const tests=["COUNT("+initial+","+normal+")=2",normal+">0",shares+">0",
    a("glo")+">=0",a("glo")+"<="+a("ghi"),a("ghi")+"<"+a("rlo"),a("rlo")+"<="+a("rhi")];
  if(data.audit_revision){
    const needs=["rlo","rhi","glo","ghi","down","up"];
    if(!["roy","toll"].includes(method.family)) needs.push("growth");
    if(stock.forecast_inputs?.method==="owner_cycle") needs.push("conversion");
    tests.push("COUNT("+needs.map(a).join(",")+")="+needs.length);
  }
  let value;
  if(stock.forecast_inputs){
    const pathway=stock.forecast_inputs.method, revenue=v("forecastRev");
    const h=["0.5","1","1.5"][position]+"*("+a("growth")+"+("+(stock.forecast_inputs.growth_offset??0)+"))";
    let flows, terminal, bridge="0", investment="";
    if(pathway==="unavailable") return '=""';
    if(pathway==="assets"){
      if(terminalOnly) return '=""';
      const forecast=stock.forecast_inputs;
      const short=(forecast.short_factors??[.85,.95,1])[position];
      const long=(forecast.long_factors??[.45,.65,.85])[position];
      let core="0";
      if(forecast.operating_margins){
        const margin=forecast.operating_margins[position];
        const multiplier=margin>=0?`(1+${growth})/(${rate}-${growth})`:
          "("+[1,2,3,4,5].map(i=>`(1+${rate})^-${i}`).join("+")+")";
        core=`${revenue}*${margin}*${multiplier}`;
      }
      value=`(${initial}*${short}+${normal}*${long}-${v("forecastDebt")}+${core})/${shares}`;
      return '=IFERROR(IF(AND('+tests.join(",")+'),MAX(0,'+value+'),""),"")';
    }else if(pathway==="segments_pe"){
      if(terminalOnly) return '=""';
      const subtotal=v(["partLow","partBase","partHigh"][position]);
      value=`${subtotal}/(1+${rate})/${shares}`;
      return '=IFERROR(IF(AND('+tests.join(",")+',ISNUMBER('+subtotal+')),'+value+',"") ,"")';
    }else if(pathway==="segment_fcff"){
      const path=stock.forecast_inputs.cash_paths[position];
      const wacc=`(${rate}+(${path.rate_spread}))`;
      const g=`(${growth}+(${path.growth_spread}))`;
      const exit=stock.forecast_inputs.primary_engine==="ev_ebitda";
      const explicit=path.annual_cash.slice(0,exit?3:6).map((amount,i)=>`(${amount})/(1+${wacc})^${i+1}`).join("+");
      const tv=exit?`(${stock.forecast_inputs.exit_ebitda[position]}*${stock.forecast_inputs.exit_multiples[position]})/(1+${wacc})^3`:`((${path.nopat})*(1+${g})-${path.capital}*${g})/(${wacc}-${g})/(1+${wacc})^${path.annual_cash.length}`;
      const operations=`(${explicit}+${tv})`;
      tests.push(`${wacc}>${g}`,`${g}>=0`,`ISNUMBER(${v("forecastDebt")})`);
      if(terminalOnly) tests.push(`${operations}>0`);
      value=terminalOnly ? `(${tv})/${operations}` : `MAX(0,(${operations}-${v("forecastDebt")})/${shares})`;
      return `=IFERROR(IF(AND(${tests.join(",")}),${value},""),"")`;
    }else if(["segment_fcff","ev_ebitda","normalized_pe","book_nav","sotp_core_investments"].includes(pathway)){
      if(terminalOnly) return '=""';
      const subtotal=v(["partLow","partBase","partHigh"][position]);
      return '=IFERROR(IF(AND('+tests.join(",")+',ISNUMBER('+subtotal+')),'+subtotal+',"") ,"")';
    }else if(pathway==="pharma_segments"){
      const gi=`(${(stock.forecast_inputs.innovation_growth??.12)+[-.065,0,.065][position]}+${a("growth")}-.075)`, gm=[-.12,-.075,-.025][position];
      tests.push("COUNT("+v("innovationMargin")+","+v("genericMargin")+")=2");
      const innov=t=>`${initial}*(1+${gi})^${Math.min(t,5)}*(1+(${gi}+${growth})/2)^${Math.max(0,t-5)}*${v("innovationMargin")}*(1+${adjustment})`;
      const generic=t=>`${normal}*(1+${gm})^${t}*${v("genericMargin")}*(1+${adjustment})`;
      flows=[1,2,3,4,5,6,7,8].map(t=>`(${innov(t)}+${generic(t)})/(1+${rate})^${t}`);
      terminal=`(${innov(8)}*(1+${growth})/(${rate}-${growth})+${generic(8)}*.98/(${rate}+.02))/(1+${rate})^8`;
      bridge=`(-${v("forecastCash")}-${v("forecastLicense")}/(1+${rate}))`;
    }else{
      tests.push(revenue+">0");
      const end=reverseMargin?"__MARGIN__":`(${normal}*(1+${adjustment}))`;
      if(pathway==="cash_bridge"){
        tests.push("ISNUMBER("+v("bridgeNet")+")");
        const start=`${revenue}*${initial}`, target=`(${revenue}*${end}*(1+${h})^5)`;
        flows=[1,2,3,4,5].map(t=>`((1-${t}/5)*${start}+${target}*${t}/5)/(1+${rate})^${t}`);
        terminal=`${target}*(1+${growth})/(${rate}-${growth})/(1+${rate})^5`;
        bridge=`(-${v("bridgeNet")}*${shares})`;
      }else if(pathway==="enterprise"||pathway==="owner_cycle"){
        const enterprise=pathway==="enterprise", roic=v("forecastReturn");
        if(enterprise) tests.push(roic+">0","ISNUMBER("+v("forecastDebt")+")");
        const tax=v("forecastTax"), conversion=a("conversion");
        const payout=enterprise?`(1-${tax})*(1-MAX(0,${h})/${roic})`:conversion;
        const maturity=enterprise?`(1-${tax})*(1-${growth}/${roic})`:conversion;
        const margin=t=>stock.forecast_inputs.direct_cash_path
          ? `(${initial}+(${end}*${payout}-${initial})*${t}/3)`
          : `(${initial}+(${end}-${initial})*${stock.forecast_inputs.midcycle_path?.[t-1]??(t/3)})*${payout}`;
        flows=[1,2,3].map(t=>`${revenue}*(1+${h})^${t}*${margin(t)}/(1+${rate})^${t}`);
        terminal=`${revenue}*(1+${h})^3*(1+${growth})*${end}*${maturity}/(${rate}-${growth})/(1+${rate})^3`;
        bridge=enterprise?v("forecastDebt"):"0";
        if(enterprise && stock.forecast_inputs.investment_value){
          const amount=Number(stock.forecast_inputs.investment_value[position]);
          tests.push("ISNUMBER("+amount+")");
          investment=`+${amount}/${shares}`;
        }
      }else{
        const fast=`MAX(-.035,MIN(.28,${h}+${v("forecastGrowth")}*${[.5,1,1.5][position]}))`;
        const first=`MAX(-.4,MIN(.4,${initial}))`;
        let cash=t=>`${revenue}*(1+${fast})^${Math.min(t,4)}*(1+(${fast}+${growth})/2)^${Math.max(0,t-4)}*(${first}+(${end}-${first})*${t}/8)`;
        if(stock.forecast_inputs.service_sales){
          const service=v("serviceSales"), serviceMargin=v("serviceMargin"), sh=stock.forecast_inputs.service_growth[position];
          tests.push("ISNUMBER("+serviceMargin+")");
          const start=`(${revenue}*${first}-${service}*${serviceMargin})`;
          const goal=`(${revenue}*${end}-${service}*${serviceMargin}*(1+${adjustment}))`;
          cash=t=>`((${start}*(1-${t}/8)+${goal}*${t}/8)*(1+${fast})^${Math.min(t,4)}*(1+(${fast}+${growth})/2)^${Math.max(0,t-4)}+${service}*${serviceMargin}*(1+${adjustment}*${t}/8)*(1+${sh})^${Math.min(t,4)}*(1+(${sh}+${growth})/2)^${Math.max(0,t-4)})`;
        }
        flows=[1,2,3,4,5,6,7,8].map(t=>`(${cash(t)})/(1+${rate})^${t}`);
        terminal=`(${cash(8)})*(1+${growth})/(${rate}-${growth})/(1+${rate})^8`;
        if(stock.forecast_inputs.pipeline_peak) bridge=`(-${v("forecastCash")})`;
      }
    }
    let pipeline="0";
    if(stock.forecast_inputs.pipeline_peak){
      pipeline=pipelinePV(stock,v,rate,position);
      tests.push("COUNT("+["pipePeak","pipeMix","pipeMargin","pipeCost"].map(v).join(",")+")=4");
    }
    const total=`(${flows.join("+")}+${terminal}+${pipeline})`;
    let associate="0";
    if(stock.forecast_inputs.associate){
      associate=v("associatePV"+position);
      tests.push("ISNUMBER("+associate+")");
    }
    value=terminalOnly?`${terminal}/${total}`:`(${total}-${bridge})/${shares}+${associate}${investment}`;
    if(reverseMargin){
      // The enterprise DCF is affine in its mature margin before the equity floor.
      const intercept=value.replaceAll("__MARGIN__","0");
      const atOne=value.replaceAll("__MARGIN__","1");
      tests.push(v("price")+">0",v("forecastReturn")+">MAX("+h+","+growth+")",
        v("forecastTax")+">=0",v("forecastTax")+"<1");
      const implied=`(${v("price")}-(${intercept}))/((${atOne})-(${intercept}))`;
      // Keep the reverse margin and its feasibility label in helper cells on the
      // hidden calculation sheet. Excel caps formulas at 8,192 characters; the
      // DCF is affine in the mature margin, so repeating it inside one note
      // formula (several times for the label checks) would exceed that limit.
      const hm=source("计算底稿",rk,"rev_margin",row), hl=source("计算底稿",rk,"rev_label",row);
      // v() returns bare 企业估值 cells for use on the valuation sheet. The helper
      // cells live on 计算底稿, so qualify every bare reference before writing them.
      const qualify=s=>{
        const tokens=vk.map(k=>cell(vk,k,row)).sort((a,b)=>b.length-a.length);
        return s.replace(new RegExp("(^|[^A-Za-z0-9_!'])("+tokens.join("|")+")(?![0-9A-Za-z_])","g"),"$1'企业估值'!$2");
      };
      // Feasibility labels. A margin above 100% (or far above both the current
      // normal margin and 2x it) means the operating assets cannot justify the
      // price under the model; a zero/negative result means even a zero margin
      // already covers the price. Rounding at 4 decimals keeps the displayed
      // "100.00%" / "0.00%" consistent with its label.
      const shown=`ROUND(${hm},4)`;
      const label=`IF(${shown}>=1,"超出可解释范围：>100%，经营资产不足以支撑现价；",IF(${shown}<=0,"不可实现：零利润率下估值已不低于现价；",IF(AND(${shown}>=2*${normal},${shown}-${normal}>=0.1),"超出正常可实现范围：为当前正常利润率的 "&TEXT(${hm}/${normal},"0.0")&" 倍，经营资产不足以支撑现价；",IF(${shown}<0.02,"极低：市场隐含盈利能力接近盈亏平衡；",""))))`;
      const premiumNote='""';
      const nonOperating=stock.forecast_inputs.associate
        ? `"；含联营权益 "&TEXT(${v("associatePV1")},"0.00")&" 元/股，其他非经营资产仅计超额现金"`
        : stock.forecast_inputs.investment_value
          ? `"；含投资组合加回 "&TEXT(${Number(stock.forecast_inputs.investment_value[1])}/${shares},"0.00")&" 元/股，其余非经营资产未计"`
          : `"；非经营资产仅计超额现金，其余未计"`;
      const marginFormula=`=IFERROR(IF(AND(${qualify(tests.join(","))}),${qualify(implied)},""),"")`;
      const labelFormula=`=IFERROR(IF(ISNUMBER(${hm}),${qualify(label)},""),"")`;
      const noteFormula=`=IFERROR(IF(ISNUMBER(${hm}),"现价隐含正常营业利润率 "&TEXT(${hm},"0.00%")&"（"&${hl}&"未加估值溢价"&${premiumNote}&"；当前正常利润率 "&TEXT(${normal},"0.00%")&${nonOperating}&"）","反推条件不足"),"反推条件不足")`;
      return {margin:marginFormula,label:labelFormula,note:noteFormula};
    }
    if(terminalOnly) tests.push(total+">0");
  }else if(method.family==="roy"){
    if(terminalOnly) return '=""';
    if(method.target_pev && stock.ev_amount){
      const tp=method.target_pev, ev=v("ev");
      // Listed insurers with an NBV layer use that layer's disclosed low/mid/high
      // target P/EV. The industry range remains the fallback for other insurers.
      const layer=stock.nbv_layer;
      const target=layer?[layer.target_pev_low,layer.target_pev_mid,layer.target_pev_high][position]:[tp[0],(tp[0]+tp[1])/2,tp[1]][position];
      tests.push("ISNUMBER("+ev+")",ev+">0",shares+">0");
      value=`${ev}*${target}/${shares}`;
    }else{
      const book=f("bps"), target="MAX(0,"+normal+"+"+adjustment+")";
      // Banks use disclosed FY2025 cash DPS / FY2025 parent earnings. TTM dividends
      // span two interim payments and one annual payment for some banks, which would
      // overstate payout and understate ROY. Other ROY sectors retain TTM payout_proxy.
      const payout=(stock.sector==="银行" && stock.payout_fy2025!=null)?String(stock.payout_fy2025):f("payout_proxy");
      const retention="IF(ISNUMBER("+payout+"),MAX(0,MIN(1,1-"+payout+")),0)";
      tests.push(book+">0");
      let opening = "1";
      const excess = [];
      for (let t = 1; t <= 5; t++) {
        const roe = `(${initial}+(${target}-${initial})*${t}/5)`;
        excess.push(`(${roe}-${rate})*${opening}/(1+${rate})^${t}`);
        opening += `*(1+${roe}*${retention})`;
      }
      const terminal=`(${target}-${rate})*${opening}/(${rate}-${growth})/(1+${rate})^5`;
      value=`${book}*(1+${excess.join("+")}+${terminal})`;
    }
  }else if(method.family==="toll"){
    if(terminalOnly) return '=""';
    const annuity=years=>`(1-((1+${growth})/(1+${rate}))^${years})/(${rate}-${growth})`;
    const coreShare=method.core_share??0.45;
    tests.push(a("horizon")+">0");
    value=`${normal}*(1+${adjustment})*(${coreShare}*${annuity(v("coreTerm"))}+${1-coreShare}*${annuity(a("horizon"))})/${shares}`;
  }else{
    const expansion=["0.5","1","1.5"][position]+"*"+a("growth");
    const target=`(${normal}*(1+${adjustment})*(1+${expansion})^5)`;
    const flow=[1,2,3,4,5].map(t=>`(${initial}+(${target}-${initial})*${stock.cycle_progress?.[t-1]??(t/5)})/(1+${rate})^${t}`);
    const terminal=`${target}*(1+${growth})/(${rate}-${growth})/(1+${rate})^5`;
    value=terminalOnly?`${terminal}/(${flow.join("+")}+${terminal})`:`(${flow.join("+")}+${terminal})/${shares}`;
    if(terminalOnly) tests.push(`(${flow.join("+")}+${terminal})>0`);
  }
  return '=IFERROR(IF(AND('+tests.join(",")+'),MAX(0,'+value+'),""),"")';
}
function basisFormula(stock,row){
  const f=k=>source("财务指标",mk,k,row), typ=sectors[stock.sector][0];
  return typ==="PS"?"("+f("rev")+"/"+f("shares")+")":typ==="FCF"?"("+f("fcf_anchor")+"/"+f("shares")+")":f(typ==="PB"?"bps":"eps_anchor");
}
for(const [i,s] of stocks.entries()){
  const row=rowsStart+i;
  const a=k=>rcell(k,row);
  const b=k=>source("财务指标",mk,k,row);
  const sectorStart=rowsStart+stocks.findIndex(x=>x.sector===s.sector);
  const sectorLen=stocks.filter(x=>x.sector===s.sector).length;
  const sr=sectorRows.get(s.sector);
  const srange=rcell('score',sectorStart)+":"+rcell('score',sectorStart+sectorLen-1);
  const scode=rcell('code',sectorStart)+":"+rcell('code',sectorStart+sectorLen-1);
  // 估值缺失（估值待复核/不可估值）的公司排在行业名次末位，不占行业名额。
  const sstatus=rcell('price_status',sectorStart)+":"+rcell('price_status',sectorStart+sectorLen-1);
  const higher='COUNTIF('+srange+',">"&'+a('score')+')-COUNTIFS('+sstatus+',"估值缺失",'+srange+',">"&'+a('score')+')';
  const tie='COUNTIFS('+srange+','+a('score')+','+scode+',"<"&'+a('code')+')-COUNTIFS('+sstatus+',"估值缺失",'+srange+','+a('score')+','+scode+',"<"&'+a('code')+')';
  const pricedCount='('+sectorLen+'-COUNTIF('+sstatus+',"估值缺失"))';
  // 估值缺失公司排在全部可估值公司之后；它们之间按得分与代码排序，
  // 不能把“可估值但得分更高”的家数再加一次（否则会超出行业公司数）。
  const vhigher='COUNTIFS('+sstatus+',"估值缺失",'+srange+',">"&'+a('score')+')';
  const vtie='COUNTIFS('+sstatus+',"估值缺失",'+srange+','+a('score')+','+scode+',"<"&'+a('code')+')';
  const rankFormula='=IF(ISNUMBER('+a('score')+'),IF('+a('price_status')+'="估值缺失",'
    +pricedCount+'+1+'+vhigher+'+'+vtie+',1+'+higher+'+'+tie+'),"")';
  const terms=factorKeys.map((k,j)=>({v:a(k),w:"'权重'!$C$"+(8+j)}));
  const eligible=terms.map(({v,w})=>"IF(ISNUMBER("+v+"),"+w+",0)").join(",");
  const points=terms.map(({v,w})=>"IF(ISNUMBER("+v+"),"+v+"*"+w+",0)").join(",");
  const total="'权重'!$C$29";
  const on= "'行业估值'!"+cell(sk,"limit",sr);
  const sumOrder='COUNTIFS('+absRange('selected')+',"是",'+absRange('score')+',">"&'+a('score')+')'
    +'+COUNTIFS('+absRange('selected')+',"是",'+absRange('score')+','+a('score')+','+absRange('code')+',"<"&'+a('code')+')';
  const readKey=k=>'=IF(ISNUMBER('+b(k)+'),'+b(k)+',"")';
  const vr="'企业估值'!";
  const qualified=a('score');
  scoreBaseFx.push(['=IFERROR(SUM('+points+')/SUM('+eligible+'),"")']);
  fx.push([
    rankFormula,
    '=IF(ISNUMBER('+a('score_base')+'),MAX(0,MIN(100,'+a('score_base')+'+'+a('bonus')+'+'+a('ah_bonus')+'+'+a('buyback_bonus')+'+'+a('leader_bonus')+'-'+a('penalty')+')),"")',
    '=IF('+total+'>0,SUM('+eligible+')/'+total+',"")',
    '=IF(AND(ISNUMBER('+a('rank')+'),'+a('rank')+'<='+on+','+qualified+">='权重'!$C$34"+
      (industry?",ISNUMBER("+source("企业估值",vk,"central",row)+")":"")+'),"是","")',
    '=IF('+a('selected')+'="是",1+'+sumOrder+',"")',
    readKey('price'),...industry?["fundLo","fundHi"].map(key=>{
      const address=source("企业估值",vk,key,row),basis=basisFormula(s,row);
      return '=IFERROR(IF(AND(ISNUMBER('+address+'),'+basis+'>0),'+address+'/'+basis+',"") ,"")';
    }):[valuationFormula(s,row,'MIN'),valuationFormula(s,row,'MAX')],
    '=IF(ISNUMBER('+vr+'M'+row+'),'+vr+'M'+row+',"")',
    '=IF(ISNUMBER('+vr+'N'+row+'),'+vr+'N'+row+',"")',
    '=IF(AND(ISNUMBER('+a('fair_plo')+'),'+a('price')+'>0),AVERAGE('+a('fair_plo')+','+a('fair_phi')+')/'+a('price')+'-1,"")',
    '='+source('行业估值',sk,'typ',sr),readKey('pe'),readKey('pb'),
    readKey('pe_pos'),readKey('pb_pos'),readKey('div_yield'),
  ]);
  factorsRaw.push(factor_ids.map(id=>[1,2].includes(id)?s["factor"+id]:null));
}
rbox(rank,rowsStart,4,fx.length,fx[0].length).formulas=fx;
rbox(rank,rowsStart,1+rk.indexOf("factor0"),stocks.length,factors.length).values=factorsRaw;
for(const [i,s] of stocks.entries()){
  const row=rowsStart+i;
  const read=k=>source('财务指标',mk,k,row);
  const bounded=(v, fn)=>'=IF(ISNUMBER('+v+'),MAX(0,MIN(100,'+fn+')),"")';
  const roe=read('roe_anchor'), growth=read('growth3'), yieldRate=read('div_yield');
  const rules=industry&&industry[s.sector]&&industry[s.sector].score;
  const scale=rules&&Number.isFinite(rules.roe_cap)?rules.roe_cap:(s.sector==="银行"?0.17:s.sector==="保险"?0.20:0.22);
  box(rank,row,1+rk.indexOf('factor0'),1,1).formulas=[[bounded(roe,roe+'/'+scale+'*100')]];
  box(rank,row,1+rk.indexOf('factor3'),1,2).formulas=[[
    bounded(growth,'('+growth+'+0.15)/0.35*100'),bounded(yieldRate,'('+yieldRate+'-0.025)/0.055*100')
  ]];
  if(s.sector==="保险"){
    const solvency=read('f2_solvency');
    const range=rules&&rules.insurance&&rules.insurance.range;
    const lo=range?range[0]:1, hi=range?range[1]:2.5;
    box(rank,row,1+rk.indexOf('factor2'),1,1).formulas=[[bounded(solvency,'('+solvency+'-'+lo+')/'+(hi-lo)+'*100')]];
  }
  if(s.sector==="银行"){
    const capital=read('capital'), npl=read('npl'), provision=read('provision');
    const pct=expression=>'MAX(0,MIN(100,'+expression+'))';
    const buf=rules&&rules.bank_buffer;
    const cr=buf?buf.capital:[0.08,0.16], nr=buf?buf.npl:[0.004,0.025], pr=buf?buf.provision:[1.5,3.0];
    const weights=policy?(buf?buf.weights:[0.4,0.4,0.2]):[0.5,0.5,0];
    const parts=[pct('('+capital+'-'+cr[0]+')/'+(cr[1]-cr[0])+'*100'),
                 pct('('+nr[1]+'-'+npl+')/'+(nr[1]-nr[0])+'*100'),
                 pct('('+provision+'-'+pr[0]+')/'+(pr[1]-pr[0])+'*100')];
    const grade=weights.map((w,i)=>w?String(w).replace(/^0\./,'.')+'*'+parts[i]:'').filter(Boolean).join('+');
    const inputs=weights[2]?[capital,npl,provision]:[capital,npl];
    box(rank,row,1+rk.indexOf('factor2'),1,1).formulas=[['=IF(COUNT('+inputs.join(',')+')='+inputs.length+','+grade+',"")']];
  }
}
rbox(rank,rowsStart,1+rk.indexOf("factor6"),stocks.length,2).formulas=stocks.map((s,i)=>{
  const row=rowsStart+i;
  const margin=rcell('fair_gap',row);
  if(industry){
    const central=source("企业估值",vk,"central",row), price=rcell("price",row);
    const q=source('财务指标',mk,'q_yoy',row), ytd=source('财务指标',mk,'ytd_cagr2',row);
    const bounded=v=>'IF(ISNUMBER('+v+'),MAX(-0.25,MIN(0.25,'+v+')),0)';
    const grade='50+50*TANH(LN('+central+'/'+price+')/'+policy.valuation_scale+')';
    const reviewed=s.valuation_review_hold?'MIN(50,'+grade+')':grade;
    return ['=IFERROR(IF(ISNUMBER('+central+'),IF('+central+'>0,'+reviewed+',0),50),"")',
            '=IFERROR(50+200*('+bounded(q)+'+'+bounded(ytd)+')/COUNT('+q+','+ytd+'),"")'];
  }
  const q=source('财务指标',mk,'q_yoy',row), ytd=source('财务指标',mk,'ytd_cagr2',row);
  const bounded=v=>'IF(ISNUMBER('+v+'),MAX(-0.25,MIN(0.25,'+v+')),0)';
  const smooth=policy?'50+50*TANH(LN(1+'+margin+')/'+policy.valuation_scale+')':'MAX(0,MIN(100,100*('+margin+'+0.5)))';
  const score=policy&&s.valuation_review_hold?'MIN(50,'+smooth+')':smooth;
  return ['=IFERROR(IF(ISNUMBER('+margin+'),'+score+',"") ,"")',
          '=IFERROR(50+200*('+bounded(q)+'+'+bounded(ytd)+')/COUNT('+q+','+ytd+'),"")'];
});
rbox(rank,rowsStart,1+rk.indexOf("factor5"),stocks.length,1).formulas=stocks.map((_,i)=>{
  const row=rowsStart+i;
  const read=k=>source('财务指标',mk,k,row);
  const parent=read('parent'), pe=read('pe'), pb=read('pb'), pePos=read('pe_pos'), pbPos=read('pb_pos');
  const peValid='AND(ISNUMBER('+parent+'),'+parent+'>0,ISNUMBER('+pe+'),'+pe+'>0,ISNUMBER('+pePos+'),'+pePos+'>=0,'+pePos+'<=1)';
  const pbValid='AND(ISNUMBER('+pb+'),'+pb+'>0,ISNUMBER('+pbPos+'),'+pbPos+'>=0,'+pbPos+'<=1)';
  const formula='=IF(OR('+peValid+','+pbValid+'),(IF('+peValid+',100*(1-'+pePos+'),0)+IF('+pbValid+',100*(1-'+pbPos+'),0))/(IF('+peValid+',1,0)+IF('+pbValid+',1,0)),"")';
  return [formula];
});
rbox(rank,rowsStart,1+rk.indexOf("factor8"),stocks.length,5).formulas=stocks.map((s,i)=>{
  return ['cycle','intangible','switching','network','cost'].map(key=>{
    const c=key==='cycle'?source('公司周期评分',ck,'cycle',rowsStart+i):source('公司护城河评分',ek,key,rowsStart+i);
    const value=key!=='cycle'&&policy&&!(s.code in data.company_evidence)&&!(s.moat_report?.supported&&['intangible','switching','network','cost'][s.moat_report.dimension]===key)?'50+'+policy.generic_moat_multiplier+'*('+c+'-50)':c;
    return '=IF(ISNUMBER('+c+'),'+value+',"")';
  });
});
box(rank,8,1+rk.indexOf("extra0"),stocks.length,extras).formulas=stocks.map((s,i)=>financeExtra.map((m,j)=>{
 const v="'财务指标'!"+col(financeExtraFirst+j)+(i+8);
 return '=IF(ISNUMBER('+v+'),'+v+',"")';
}));
box(rank,8,1+rk.indexOf("first"),stocks.length,historyKeys.length).formulas=stocks.map((s,i)=>historyKeys.map(k=>{
 const v=source("财务指标",mk,k,i+8);
 return (k==="first"||k==="pe_start")?'='+v:'=IF(ISNUMBER('+v+'),'+v+',"")';
}));
rbox(rank,7,1+rk.indexOf("extra0"),1,extras).formulas=[extraLabels.map((_,i)=>"='权重'!B"+(extraStart+i))];
box(rank,rowsStart,1+rk.indexOf('price_status'),stocks.length,3).formulas=stocks.map((_,i)=>{
  const a=k=>rcell(k,rowsStart+i);
  const r=absRange;
  const cmp='COUNTIFS('+r('score')+','+a('score')+','+r('code')+',"<"&'+a('code')+')';
  const qualified=a('score');
  return [
    '=IF(AND(ISNUMBER('+a('fair_plo')+'),ISNUMBER('+a('fair_phi')+'),'+a('price')+'>0),IF('+a('price')+'<'+a('fair_plo')+',"低于区间",IF('+a('price')+'>'+a('fair_phi')+',"高于区间","区间内")),"估值缺失")',
    '=IF(ISNUMBER('+a('score')+'),1+COUNTIF('+r('score')+',">"&'+a('score')+')+'+cmp+',"")',
    '=IF('+a('selected')+'="是","已入选",IF(NOT(ISNUMBER('+a('score')+')),"得分缺失",'+
      (industry?'IF(NOT(ISNUMBER('+source("企业估值",vk,"central",rowsStart+i)+')),"估值待复核",':'')+
      'IF('+qualified+"<'权重'!$C$34,\"低于最低分\",\"超过行业名额\")))"+(industry?')':'')
  ];
});
box(rank,rowsStart,1+rk.indexOf("score_base"),stocks.length,1).formulas=scoreBaseFx;
box(rank,rowsStart,1+rk.indexOf("bonus"),stocks.length,3).formulas=stocks.map((_,i)=>{
  const v=k=>source('财务指标',mk,k,rowsStart+i);
  const years=v('years10'),positive=v('profitable10'),worst=v('worst_drop'),correct=v('correction');
  const cut="'权重'!$C$43";
  const drop='AND(ISNUMBER('+worst+'),'+worst+'<='+cut+')';
  const shockItems=policy?[1,1,.75,.5].map((weight,i)=>{
    const change=v('drop'+i);
    return 'IF(ISNUMBER('+change+'),'+weight+'*MAX(0,MIN(1,('+cut+'-'+change+')/'+policy.shock_saturation_width+')),0)';
  }):[];
  const shock=policy?'\'权重\'!$C$41*MAX('+shockItems.join(',')+')':"IF("+drop+",'权重'!$C$41,0)";
  const correction='IF('+correct+',\'权重\'!$C$42,0)';
  // bond_factor 已由计分程序按金融持牌机构豁免及普通企业规模档位算好。
  const bond = "IF("+v('bond_risk')+","+v('bond_factor')+"*'权重'!$C$44,0)";
  const sale = "IF("+v('reduction_risk')+","+v('reduction_factor')+"*'权重'!$C$45,0)";
  const disclosure = "IF("+v('disclosure_risk')+","+v('disclosure_factor')+"*'权重'!$C$46,0)";
  const conduct = 'MIN(6,'+v('equity_penalty')+'+'+bond+'+'+sale+')+'+disclosure+'+'+v('distress_penalty');
  const baseNote=policy?'IF(AND('+correction+'>0,'+correction+'>='+shock+'),"重大会计差错，取较重项",IF('+shock+'>0,"按降幅与时间计算盈利压力",""))':
    'IF('+correct+',"已核实会计差错更正","")&IF(AND('+correct+','+drop+'),"；","")&IF('+drop+', "扣非骤降 "&'+v('worst_period')+',"")';
  const riskNote=v('risk_event_note');
  const note=baseNote+'&IF(LEN('+riskNote+')>0,IF(LEN('+baseNote+')>0,"；","")&'+riskNote+',"")';
  return [
    '=IF('+years+'<8,0,IF('+positive+'=10,3,IF('+positive+'/'+years+'>=0.9,2,IF('+positive+'/'+years+'>=0.8,1,0))))*\'权重\'!$C$40/3',
    policy?'=MAX('+correction+','+shock+')+'+conduct:'='+correction+'+'+shock+'+'+conduct,
    '='+note
  ];
});
{
  for(const key of ['equity_penalty','buyback_bonus']){
    box(rank,rowsStart,1+rk.indexOf(key),stocks.length,1).formulas=stocks.map((s,i)=>['='+source('财务指标',mk,key,rowsStart+i)]);
  }
  const crossCount=data.cross_listing?.length??0;
  const cross=quote("两地定价");
  const ahBonus=stocks.map((s,i)=>{
    if(!crossCount) return [0];
    const row=rowsStart+i, lastCross=rowsStart+crossCount-1;
    const code=rcell('code',row);
    return ['=IFERROR(INDEX('+cross+'$'+col(16)+'$'+rowsStart+':$'+col(16)+'$'+lastCross+',MATCH('+code+','+cross+'$'+col(1)+'$'+rowsStart+':$'+col(1)+'$'+lastCross+',0)),0)'];
  });
  box(rank,rowsStart,1+rk.indexOf("ah_bonus"),stocks.length,1).formulas=ahBonus;
}
// 真龙头加分是独立计分项，只在评分和上榜时读取，不进入估值或现金流公式。
box(rank,rowsStart,1+rk.indexOf("leader_bonus"),stocks.length,1).values=stocks.map(s=>[s.leader_bonus??0]);

for (const [j,[sector]] of sectorList.entries()) {
  const row=rowsStart+j;
  const start=rowsStart+stocks.findIndex(s=>s.sector===sector);
  const end=start+stocks.filter(s=>s.sector===sector).length-1;
  const basis=key=>quote('计算底稿')+rcell(key,start)+":"+rcell(key,end);
  const compact=key=>'=IF(COUNT('+basis(key)+'),MEDIAN('+basis(key)+'),"")';
  box(assumptions,row,7,1,1).formulas=[['=IFERROR(AVERAGE('+source("公司周期评分",ck,'cycle',start)+':'+cell(ck,'cycle',end)+'),"")']];
  const count=cell(sk,'count',row);
  const max="'权重'!$C$31", cutoff="'权重'!$C$32", small="'权重'!$C$33";
  const proportional="ROUNDUP("+count+"*'权重'!$C$30,0)";
  box(assumptions,row,9,1,3).formulas=[[
    "=MIN("+count+","+max+",IF("+count+"<="+cutoff+","+small+","+proportional+"))",
    compact('fair_mlo'),compact('fair_mhi')
  ]];
  box(assumptions,row,1+sk.indexOf('actual'),1,1).formulas=[['=COUNTIF('+basis('selected')+',"是")']];
}
for(const [i,s] of stocks.entries()){
  const row=i+8, typ=sectors[s.sector][0], pb=typ==="PB";
  const f=k=>source("财务指标",mk,k,row);
  const base=k=>quote("计算底稿")+rcell(k,row);
  const lr=leaderIndex.get(s.leader_group), sr=sectorRows.get(s.sector);
  const hl=source("行业估值",sk,pb?"pb25":"pe25",sr);
  const hh=source("行业估值",sk,pb?"pb75":"pe75",sr);
  const basis=typ==="PS"?"("+f("rev")+"/"+f("shares")+")":typ==="FCF"?"("+f("fcf_anchor")+"/"+f("shares")+")":f(pb?"bps":"eps_anchor");
  const current=f(pb?"pb":"pe"), price=f("price");
  const fundamentals=k=>'=IF(AND(ISNUMBER('+base(k)+'),'+basis+'>0),'+base(k)+'*'+basis+',"")';
  const historical=h=>(industry?s.history_reference:s.history_applied)?'=IFERROR('+h+'*'+price+'/'+current+',"")':'=""';
  const blend=(v,h)=>'=IF(ISNUMBER('+v+row+'),IF(ISNUMBER('+h+row+'),(1-$D$6)*'+v+row+'+$D$6*MAX(0.6*'+v+row+',MIN(1.4*'+v+row+','+h+row+')),'+v+row+'),"")';
  const priceOut=extreme=>'=IF(COUNT(J'+row+':K'+row+')=2,'+extreme+'(J'+row+':K'+row+'),"")';
  if(industry){
    const c=k=>cell(vk,k,row), cases=c("caseLow")+":"+c("caseHigh");
    const edge=k=>s.val_partial?'=""':'=IF(COUNT('+cases+')=3,'+k+'('+cases+'),"")';
    const cashBridge=s.forecast_inputs?.method==='cash_bridge';
    // 真龙头只加综合得分；估值三情景保持基本面口径。
    const withPremium=k=>s.val_partial?'=""':'=IF(ISNUMBER('+c(k)+'),'+c(k)+',"")';
    box(val,row,5,1,9).formulas=[[
      edge("MIN"),edge("MAX"),withPremium("caseLow"),withPremium("caseBase"),withPremium("caseHigh"),
      '='+base("price_status"),
      null,withPremium("fundLo"),withPremium("fundHi")
    ]];
    box(val,row,vk.indexOf("caseLow")+1,1,3).formulas=[[
      scenarioFormula(s,row,0),scenarioFormula(s,row,1),scenarioFormula(s,row,2)
    ]];
    if(s.forecast_inputs?.associate){
      const shares=f("shares"), years=c("associateYears"), ownership=c("associateOwnership");
      box(val,row,1+vk.indexOf("associatePV0"),1,3).formulas=[associateCases.map((_,i)=>{
        const output=c("associateOutput"+i), margin=c("associateMargin"+i);
        const payout=c("associatePayout"+i), rate=c("associateRate"+i), receivable=c("associateReceivable");
        const required=[output,margin,payout,rate,years,ownership,receivable,shares];
        return `=IFERROR(IF(AND(COUNT(${required.join(",")})=8,${output}>0,${margin}>0,${years}>0,${rate}>0,${payout}>=0,${payout}<=1),(${output}*${margin}*${ownership}*${payout}*(1-1/(1+${rate})^${years})/${rate}+${receivable})/${shares},""),"")`;
      })];
    }
    if(s.forecast_inputs?.pipeline_peak){
      const centralRate="AVERAGE("+source("行业估值",sk,"rlo",sr)+","+source("行业估值",sk,"rhi",sr)+")";
      box(val,row,vk.indexOf("pipeValue")+1,1,1).formulas=[[
        '=IFERROR(IF(ISNUMBER('+c("caseBase")+'),'+pipelinePV(s,c,centralRate,1)+'/'+f("shares")+',""),"")'
      ]];
    }
    if(data.conflict_revision){
      const peers=[f("pe_pos"),f("pb_pos")];
      const count=rule=>peers.map(v=>'IF(AND(ISNUMBER('+v+'),'+v+rule+'),1,0)').join("+");
      const signal=(expr,label)=>'IF('+expr+'=2,"'+label+'（双项）",IF('+expr+'=1,"'+label+'（单项）",""))';
      box(val,row,vk.indexOf("conflictSignal")+1,1,1).formulas=[[
        '=IF('+c("validity")+'="高于区间",'+signal(count("<=.25"),"低分位／高于区间")+
        ',IF('+c("validity")+'="低于区间",'+signal(count(">=.75"),"高分位／低于区间")+
        ',IF(AND('+c("validity")+'="区间内",'+price+'<'+c("central")+'),'+signal(count(">=.75"),"高分位／低于中性")+', "")))'
      ]];
      if(cashBridge){
        box(val,row,vk.indexOf("bridgeNet")+1,1,1).formulas=[[
          '=IF(COUNT('+c("bridgeFactor")+','+c("bridgeReserve")+')=2,(MAX(0,'+c("bridgeCash")+'+'+c("bridgeTrading")+'*'+c("bridgeFactor")+'-'+c("forecastRev")+'*'+c("bridgeReserve")+')-'+c("forecastDebt")+')/'+f("shares")+',"")'
        ]];
      }
    }
    box(val,row,vk.indexOf("histLo")+1,1,2).formulas=[[historical(hl),historical(hh)]];
    if(s.val_partial){
      box(val,row,vk.indexOf("forecastGap")+1,1,1).formulas=[['=IF(ISNUMBER('+c("caseBase")+'),'+price+'-'+c("caseBase")+',"")']];
    }
    box(val,row,21,1,2).formulas=[[scenarioFormula(s,row,1,true),scenarioFormula(s,row,2,true)]];
    if(data.insurance_ev?.[s.code]){
      const market=f("market"), embedded=c("ev");
      box(val,row,vk.indexOf("pev")+1,1,1).formulas=[['=IFERROR('+market+'/'+embedded+',"")']];
    }
  }else box(val,row,5,1,9).formulas=[[
    fundamentals("fair_mlo"),fundamentals("fair_mhi"),historical(hl),historical(hh),blend("F","H"),blend("G","I"),
    null,priceOut("MIN"),priceOut("MAX")
  ]];
  // 真龙头加分计入综合分，不属于估值现金流或企业价值调整；按股票写入静态分值。
  put(val,row,1+vk.indexOf("leader_bonus"),s.leader_bonus??0);
  if(policy && (pb||typ==="PE")){
    box(val,row,19,1,2).formulas=[[valuationFormula(s,row,'MIN','ttm'),valuationFormula(s,row,'MAX','ttm')]];
  }
  if(policy && !industry && typ==="PS"){
    box(val,row,21,1,2).formulas=[[valuationFormula(s,row,'MIN','terminal'),valuationFormula(s,row,'MAX','terminal')]];
  }
}
const rankRanges = key => quote('计算底稿')+absRange(key);
const industryViewRows=[];
for(const sector of new Set(stocks.map(s=>s.sector))){
  const start=8+stocks.findIndex(s=>s.sector===sector);
  const count=stocks.filter(s=>s.sector===sector).length;
  const end=start+count-1;
  const within=key=>quote('计算底稿')+"$"+rankCol(key)+"$"+(start+scoreOffset)+":$"+rankCol(key)+"$"+(end+scoreOffset);
  for(let i=1;i<=count;i++){
    industryViewRows.push(sectorViewCols.map(([key,, , kind])=>{
      const value="INDEX("+within(key)+",MATCH("+i+","+within('rank')+",0))";
      return kind?'=IFERROR(IF(ISNUMBER('+value+'),'+value+',"") ,"")':'=IFERROR('+value+',"")';
    }));
  }
}
box(sectorView,rowsStart,1,stocks.length,sectorViewCols.length).formulas=industryViewRows;
box(sectorView,7,sectorViewCols.length-extras+1,1,extras).formulas=[extraLabels.map((_,i)=>"='权重'!B"+(extraStart+i))];
{
  const orderRange=rankRanges("global_rank");
  const include="ISNUMBER("+orderRange+")";
  const order="FILTER("+orderRange+","+include+")";
  const viewFormulas=summaryCols.map(([key,,,kind])=>{
    if(key==="place") return '=IFERROR(SORT('+order+'),"")';
    const data=rankRanges(key);
    const values=kind?'IF(ISNUMBER('+data+'),'+data+',"")':data;
    return '=IFERROR(SORTBY(FILTER('+values+','+include+'),'+order+',1),"")';
  });
  box(top,rowsStart,1,1,summaryCols.length).formulas=[viewFormulas];
  box(top,5,1,1,1).formulas=[['="'+closingDate+' 收盘。"&COUNT('+orderRange+')&" 家入选，其中 "&COUNTIFS('+rankRanges("selected")+',"是",'+rankRanges("price_status")+',"高于区间")&" 家高于估值上限。门槛 "&\'权重\'!C34&" 分，按行业筛选。"']];
  display(top,summaryCols,Math.max(1,selectedCount));
}
for(const [sheet,columns] of [[top,summaryCols],[sectorView,sectorViewCols]]){
  const status=1+columns.findIndex(([key])=>key==='price_status');
  const ref=col(status)+rowsStart;
  box(sheet,rowsStart,status,stocks.length,1).conditionalFormats.addCustom('='+ref+'="高于区间"',{
    fill:"#FDEDEC",font:{color:"#8C312C"}
  });
  const penalty=1+columns.findIndex(([key])=>key==='penalty');
  if(penalty){
    box(sheet,rowsStart,penalty,stocks.length,1).conditionalFormats.add("cellIs",{
      operator:"greaterThan",formula:0,format:{fill:"#FDEDEC",font:{color:"#8C312C",bold:true}}
    });
  }
}
box(top,rowsStart,1,stocks.length,summaryCols.length).conditionalFormats.addCustom(
  '=AND(ISNUMBER($B'+rowsStart+'),MOD(ROW(),2)=0)',{fill:"#F5F8FA"});
summaryCols.forEach(([, , , kind],i)=>{
  if(kind && selectedCount<stocks.length){
    const firstAdditional=rowsStart+Math.max(1,selectedCount);
    box(top,firstAdditional,i+1,last-firstAdditional+1,1).conditionalFormats.addCustom(
      '=ISNUMBER('+col(i+1)+firstAdditional+')',{numberFormat:format[kind]});
  }
});

function rawSheet(name,title,notes,cols,records,options={}) {
  const stamp="本表为 "+closingDate+" 生成时快照，表内数值不随源数据修改自动重算。";
  const stamped=name==="来源"?notes:(notes.length>1?[notes[0],notes[1]+" "+stamp]:[notes[0],stamp]);
  const sheet=page(name,title,stamped,cols,records.length+7,{compact:records.length>100,...options});
  box(sheet,rowsStart,1,records.length,cols.length).values=records;
  display(sheet,cols,records.length);
  return sheet;
}
const overlapByCode=new Map();
if(data.cross_listing?.length){
  rawSheet("两地定价","同一发行人普通股的跨市场价格",[
    "折溢价＝A股收盘÷（港股收盘×当日每港元人民币参考汇率）−1。负值表示A股折价。价格均未复权，两地收盘时间不同。",
    "中性价取不含任何龙头溢价的基本面中性价。仅当折价≥3%且A股收盘低于中性价时加 +1/+2 分（上限 +2），计入最终得分和入选判断；A/H折价只预测相对收敛，不保证A股绝对收益。"
  ],[
    ["a","A股代码",110],["name","公司",105],["hk","港股代码",90],["hkName","港股简称",135],["date","交易日期",110],
    ["aClose","A股收盘 元",110,"money"],["hkClose","港股收盘 港元",120,"price3"],["fx","人民币/港元",125,"fx5"],
    ["converted","港股折合人民币",140,"money"],["spread","A股折溢价",110,"pct2"],["central","中性价 元",110,"money"],
    ["count","近三年观测月数",130,"integer"],["pct","自身历史分位",125,"pct"],["review","研究提示",175],
    ["tier","A/H档位",100],["bonus","相对价值加分",110,"num"]
  ],data.cross_listing,{freeze:2});
}
for(const row of overlap){
 const a=overlapByCode.get(row[0])??[];
 a.push(row);
 overlapByCode.set(row[0],a);
}
for(const rows of overlapByCode.values()) rows.sort((a,b)=>a[1].localeCompare(b[1]));
const periods=Math.max(...Array.from(overlapByCode.values(),rows=>rows.length));
const comparisonFields=[
  ["同日交易日",112],["本地回算PE",102,"num"],["东财PE 辅助",102,"num"],["PE倍数差",96,"pct"],
  ["本地回算PB",102,"num"],["东财PB 辅助",102,"num"],["PB倍数差",96,"pct"],
 ["回算财报期",114],["回算披露日",114]
];
const auditCols=[
 ['sector','行业',109],['code','证券代码',106],['name','公司',110],['check','核验摘要',150],['period','财报期',108],
 ['price','未复权收盘 元',117,'num'],['em_close','东财收盘 元',108,'num'],['close_gap','收盘差 元',91,'num'],
 ['div_yield','同花顺股息率 TTM',138,'pct'],['em_div_yield','东财快照股息率',132,'pct'],['div_gap','股息率差',100,'pct'],
 ['q3ths','同花顺归母 亿元',133,'money'],['q3em','东财归母 亿元',123,'money'],['q3diff','归母偏差',98,'pct'],
 ['adjths','同花顺扣非 亿元',133,'money'],['adjem','东财扣非 亿元',123,'money'],['adjdiff','扣非偏差',98,'pct'],
 ['asset','同花顺资产 亿元',133,'money'],['assets_em','东财资产 亿元',123,'money'],['assets_diff','资产偏差',98,'pct'],
 ['pe','同花顺回算PE TTM',139,'num'],['em_pe','东财 PE TTM',109,'num'],
 ['pb','同花顺回算PB',126,'num'],['em_pb','东财 PB',102,'num'],
 ['shares','同花顺股本 亿股',122,'money'],['em_shares','东财股本 亿股',122,'money'],
 ['bps','普通股每股净资产 元',149,'num'],['bps_eq','归母权益／总股本 元',144,'num'],['bps_gap','两种BPS差 元',122,'num'],
 ['fcf','快照FCF 亿元',116,'money'],['fcf_check','经营现金流减资本开支',152,'money'],['fcf_gap','FCF算术差额 亿元',130,'money'],
 ['notice','季报披露日',110],['pdf','季报公告原址',345],['div_source','同花顺分红原址',330],['share_source','同花顺股本原址',330],
 ['valuation_source','收盘与估值口径',245],['close_url','替代收盘来源',338]
];
const fixedAudit=auditCols.length;
for(let i=0;i<periods;i++){
  auditCols.push(...comparisonFields.map(([label,width,fmt],j)=>["overlap"+i+"_"+j,"回算"+(i+1)+"｜"+label,width,fmt]));
}
const audit=rawSheet('数据核验','主数据交叉核验及本地回算倍数核对',[
  "归母、扣非取累计数，资产取季末。收盘以同花顺为主，替代来源逐行列示。差额以模型采用值减东财；缺少同日东财行情或当期核对字段时对应列留空。右侧为本地回算月线与东财同日倍数核验，不是官方历史分位；主分位为同花顺F10 quantile，东财日度分位另列为辅助。"
],auditCols,stocks.map(s=>{
 const rows=overlapByCode.get(s.code)??[];
 const bpsEq=s.eq!==null&&s.shares>0?s.eq/s.shares:null;
 const fcfCheck=[s.cfo,s.capex,s.fcf].every(v=>typeof v==="number")?s.cfo-s.capex:null;
 const noEm=s.em_close==null&&s.em_div_yield==null;
 const closeGap=s.em_close==null?null:s.price-s.em_close;
 const divGap=s.em_div_yield==null||s.div_yield==null?null:s.div_yield-s.em_div_yield;
 const checks={bps_eq:bpsEq,bps_gap:bpsEq!==null&&s.bps!==null?s.bps-bpsEq:null,
   fcf_check:fcfCheck,fcf_gap:fcfCheck!==null?s.fcf-fcfCheck:null,close_gap:closeGap,div_gap:divGap};
 const comparable=[s.q3diff,s.adjdiff,s.assets_diff];
 const missing=comparable.some(v=>v==null);
 const financial=comparable.some(v=>v!=null&&Math.abs(v)>.01);
 checks.check=missing?(noEm?"东财行情与财务字段缺失":"缺东财财务核对字段"):
  noEm?(financial?"东财行情缺失；财务差异超 1%":"东财行情缺失；财务三项匹配"):
  closeGap===null||divGap===null?"部分东财字段缺失":
  Math.abs(closeGap)>.01?"收盘价有差异":Math.abs(divGap)>.0001?"股息率有差异":
  financial?"财报差异超 1%":"主要字段匹配";
 return [...auditCols.slice(0,fixedAudit).map(([k])=>checks[k]??s[k]??null),
   ...Array.from({length:periods},(_,i)=>rows[i]?.slice(1)??comparisonFields.map(()=>null))].flat();
}),{freeze:3});
for(const key of ["pdf","div_source","share_source"]){
  box(audit,8,auditCols.findIndex(c=>c[0]===key)+1,stocks.length,1).format.wrapText=true;
}
box(audit,8,1,stocks.length,auditCols.length).format.rowHeight=46;
sectionBands(audit,[["公司与核验结果",5],["行情与股息",6],["财务三项核对",9],["倍数与股本",6],
 ["财务算术",6],["公告及数据来源",4],["本地回算与东财倍数核对（非主分位）",periods*comparisonFields.length]]);
const cols = (specs)=>specs.map((x,i)=>[String(i),...x]);
const dcols = specs=>specs.map((x,i)=>[String(i),x[0],typeof x[1]==="number"?x[1]:({price3:100,num:105,pct:100,pct2:110,money:125,integer:80,text:155}[x[1]]??110),typeof x[1]==="string"&&x[1]!=="text"?x[1]:null]);
function appendSection(s,r,title,note,fields,records){
  box(s,r,1,1,4).merge();
  put(s,r,1,title);
  box(s,r,1,1,4).format.font={name:"Microsoft YaHei",size:14,bold:true,color:ink};
  put(s,r+1,1,note);
  const header=box(s,r+2,1,1,fields.length);
  header.values=[fields.map(f=>f[0])];
  header.format.fill=faint;
  header.format.font.bold=true;
  header.format.rowHeight=34;
  header.format.wrapText=true;
  box(s,r+3,1,records.length,fields.length).values=records;
  fields.forEach((f,i)=>{if(f[1]) box(s,r+3,i+1,records.length,1).setNumberFormat(format[f[1]]);});
}
appendSection(rank,historyTitle,"本地回算月线底稿（P25/P75倍数锚，不是官方分位）",
 "同花顺未复权价、股本和财报回算。用于相对估值的月线倍数锚和核验；官方PE/PB历史分位以同花顺F10 quantile为准，见财务指标。市场时间按收盘，财报时间按披露日。",
 [["证券代码"],["公司"],["采样交易日"],["未复权收盘价 元","num"],["总市值 亿元","money"],["市盈率 TTM","num"],["市净率 PB","num"],["估值或股价来源"],["回算财报期"],["回算披露日"]],
 history.map(row=>row.map((v,i)=>i===4&&typeof v==="number"?v/1e8:v)));
const diagnostic = data.diagnostics ?? {};
const reversal = diagnostic.reverse_dcf ?? [];
if(reversal.length){
  const report=rawSheet("反向DCF","国电南瑞、海康威视：现价隐含的八年DCF假设",[
    "同口径复刻主模型的八年收入×线性现金利润率DCF，只把单变量反推到现价，其余固定中心值；反推值不是预测，不回写参数，不参与评分。",
    "现金利润率=归母口径FCF/营收；历史最高为2021–2025年度合并FCF/营收×当前归母现金占比的代理值。"
  ],dcols([
    ["公司",120],["现价 元","price3"],["压力价 元","price3"],["中性价 元","price3"],["修复价 元","price3"],
    ["缺口 元/股","price3"],["缺口 亿元","money"],["现价÷中性","num"],["现价÷修复","num"],
    ["所需r","pct2"],["较中心r降 bp","width"],["所需g","pct2"],["所需前四年h","pct2"],["h超增长通道 pp","num"],["所需期末现金率","pct2"],
    ["五年历史最高归母现金率代理","pct2"],["r降至模型下沿且期末达历史最高时 元","price3"],["该联合边界仍低于现价","text"],["所需r下终值占比","pct"],["诊断要点",420]
  ]),reversal.map(d=>[
    d.name,d.price,d.stress,d.central,d.recovery,d.gap_per_share,d.gap_market_value,d.price_to_central,d.price_to_recovery,
    d.r_only.required,d.r_only.required_drop_bp,d.g_only.required,d.h_only.required,d.h_only.extra_required*100,d.end_only.required,
    d.history_max,d.value_rlo_with_history_max_margin,d.history_margin_reaches_price_at_rlo?"否，仍低于现价":"是，联合边界可超过现价",d.r_only.terminal_share,
    (d.h_only.extra_required>d.h_only.extra_allowed_upper?"单靠增长需h="+(d.h_only.required*100).toFixed(2)+"%，超过增长通道上限；":"")+
    "单靠折现率需"+(d.r_only.required*100).toFixed(3)+"%，"+(d.r_only.required<d.r_only.model_rlo?"低于模型r带下沿；":"仍在模型r带内；")+
    "单靠期末现金率需"+(d.end_only.required*100).toFixed(2)+"%"+ (d.requires_above_history_margin?"，高于五年历史最高归母代理。":"。")
  ]));
  box(report,8,20,reversal.length,1).format.wrapText=true;
  box(report,8,1,reversal.length,20).format.rowHeight=48;
}
const ddmRows = diagnostic.bank_ddm ?? [];
if(ddmRows.length){
  const report=rawSheet("银行DDM","12家银行：两阶段清洁盈余股利贴现交叉估值",[
    "仅在主PB-ROE/剩余收益之外交叉诊断，不替代主法、不进评分。五年ROE线性收敛，派息率线性降至1−g/终期ROE；终值后清洁盈余恒等式给出终值价值。",
    "派息基数用2025年度现金DPS÷2025年度归母；TTM分红跨期会使交行、邮储等派息率偏高。压力：r12.5%/g1.5%/ROE−1pct；修复：r8.5%/g3.5%/ROE+0.3pct；非统计置信区间。"
  ],dcols([
    ["公司",115],["现价 元","price3"],["每股净资产 元","price3"],["ROE TTM","pct"],["正常化ROE","pct"],["2025年度DPS 元","price3"],["2025派息率","pct"],
    ["DDM压力 元","price3"],["DDM中性 元","price3"],["DDM修复 元","price3"],["隐含要求回报r","pct2"],["现价÷DDM中性","num"],["现价区间","text"],
    ["主模型RI中性 元","price3"],["DDM÷RI−1","pct2"],["与主法一致（±10%）","text"],["当前PB","num"],["DDM隐含PB","num"],
    ["r=9.5%","price3"],["r=11.5%","price3"],["g=2.0%","price3"],["g=3.0%","price3"],["正常ROE−1pct","price3"],["正常ROE+1pct","price3"],["派息率+5pct","price3"],["派息率−5pct","price3"]
  ]),ddmRows.map(d=>[
    d.name,d.price,d.bps,d.roe_ttm,d.roe_normal,d.dps_fy2025,d.payout_fy2025,d.ddm_low,d.ddm_central,d.ddm_high,d.ddm_implied_coe,d.price/d.ddm_central,d.price_zone,
    d.ri_primary,d.ddm_vs_ri_pct/100,d.consistent_with_ri?"是":"否",d.current_pb,d.ddm_implied_pb,
    d.sensitivity.r9_5,d.sensitivity.r11_5,d.sensitivity.g2_0,d.sensitivity.g3_0,d.sensitivity.roe_minus_1pp,d.sensitivity.roe_plus_1pp,d.sensitivity.payout_plus_5pp,d.sensitivity.payout_minus_5pp
  ]));
  box(report,8,1,ddmRows.length,26).format.rowHeight=21;
}
const nbvRows = diagnostic.insurance_nbv ?? [];
if(nbvRows.length){
  const report=rawSheet("保险NBV","保险：按2026H1 NBV增速与NBV利润率分层",[
    "两因子各0/1/2分，S=成长分+利润率分；目标P/EV中值=0.55+0.10×S，三档为中值±0.05倍（封顶0.95）。增速低<8%/中8–20%/高≥20%；利润率低<18%/中18–22%/高≥22%；是透明规则而非统计置信区间或券商目标。",
    "EV日为2026-06-30、现价2026-12-22；未加EV至年末时间价值。国寿全公司NBVM、人保NBVM为派生代理；人保仅有寿险+健康EV，仅供人身险备忘，主模型仍用剩余收益，不能与集团市值直接P/EV比较。"
  ],dcols([
    ["公司",115],["质量档位","text"],["NBV增速","pct"],["NBV利润率","pct"],["利润率口径与限制",300],["2026H1 NBV 亿元","money"],["集团/寿险EV 亿元","money"],["每股EV 元","price3"],
    ["分层目标P/EV低","num"],["分层目标P/EV中","num"],["分层目标P/EV高","num"],["模型压力价 元","price3"],["模型中性价 元","price3"],["模型修复价 元","price3"],["现价 元","price3"],["当前P/EV","num"],["NBV质量分","integer"],["结论",340]
  ]),nbvRows.map(d=>[
    d.name,d.tier,d.nbv_yoy_pct,d.nbvm_pct,d.nbvm_basis,d.nbv_yi,d.eligible_for_group_target?(d.ev_yi??data.insurance_ev?.[d.code]?.amount??null):null,d.ev_per_share,
    d.target_pev_low,d.target_pev_mid,d.target_pev_high,d.val_stress,d.val_central,d.val_recovery,d.price,d.current_pev,d.score,
    d.eligible_for_group_target?("P/EV分层价已进入主模型；Q3最新分化见交叉诊断报告"):("仅人身险EV备忘：参考价"+(d.memo_human_life_target_price_low??0).toFixed(2)+"/"+(d.memo_human_life_target_price_mid??0).toFixed(2)+"/"+(d.memo_human_life_target_price_high??0).toFixed(2)+"元；不进入集团P/EV或评分")
  ]));
  box(report,8,5,nbvRows.length,1).format.wrapText=true;
  box(report,8,18,nbvRows.length,1).format.wrapText=true;
  box(report,8,1,nbvRows.length,18).format.rowHeight=46;
}
const roadCase=diagnostic.highway_roads;
if(roadCase?.base_illustrative?.rows?.length){
  const baseRoad=roadCase.base_illustrative;
  const actualStatus=r=>r.term_status==="unpriced"?("未核定（基准按"+Math.round(r.years_to_expiry)+"年情景假设）"):r.expiry;
  const roadReport=rawSheet("高速逐路","宁沪高速：有限收费期、逐路经营自由现金流与账面桥接",[
    "仅作宁沪高速的交叉诊断，不替换主模型的高速公路经营现金流代理，不回写参数或分值。以2026H1分部披露年化×2，按各路收费到期日逐期贴现；100%路产EV再经其他资产、总负债、少数股东权益桥接至归母每股价值。",
    "期限未核定的锡宜、宁扬在基准示意中暂按10年；其他非收费资产按账面，纯维护capex按通行费收入4%假设。结果高度依赖这些假设，是条件情景而非目标价、统计置信区间或可交易高频定价。"
  ],dcols([
    ["路产编号",90],["路产单元／经营主体",245],["归母持股","pct"],["收费到期／未核定状态",175],["模型剩余年限 年","num"],
    ["通行费收入 H1 亿元","money"],[" EBIT H1 亿元","money"],["特许经营权摊销 H1 亿元","money"],["其他折旧摊销分摊 H1 亿元","money"],["税后EBIT H1 亿元","money"],
    ["维护capex H1 亿元","money"],["税后总部管理费分摊 H1 亿元","money"],["经营自由现金流 H1 亿元","money"],["年化经营自由现金流 亿元","money"],
    ["100%路产现值 亿元","money"],["归属母公司现值 亿元","money"],["EBIT利润率","pct2"],["拆分口径与估计说明",420]
  ]),baseRoad.rows.map(r=>[
    r.id,r.name,r.ownership,actualStatus(r),r.years_to_expiry,r.revenue_h1/1e8,r.ebit_h1/1e8,r.concession_amort_h1/1e8,r.other_da_alloc_h1/1e8,r.after_tax_ebit_h1/1e8,
    r.maint_capex_h1/1e8,r.alloc_unallocated_sga_aftertax_h1/1e8,r.fcf_h1/1e8,r.annual_fcf_runrate/1e8,r.ev100/1e8,r.pv_attributable_to_parent/1e8,r.ebit_margin_on_rev,r.split_note
  ]),{freeze:2});
  box(roadReport,8,2,baseRoad.rows.length,1).format.wrapText=true;
  box(roadReport,8,18,baseRoad.rows.length,1).format.wrapText=true;
  box(roadReport,8,1,baseRoad.rows.length,18).format.rowHeight=36;
}
if(roadCase){
  const baseRoad=roadCase.base_illustrative;
  const combined=roadCase.combined_scenarios??[], sens=roadCase.sensitivities??[];
  const cnName={combined_downside:"综合压力",combined_mid:"综合基准（示意）",combined_upside:"综合修复"};
  const groupCn={discount_rate:"折现率",growth:"永续增长",traffic_or_tariff_level:"通行费量价水平",maintenance_capex_pct_revenue:"维护性资本开支",tax_rate:"所得税率",unpriced_life_years:"未核定路期限",other_assets_markdown:"其他资产账面价值",core_extension_upper_bound:"沪宁收费期零capex延长上限"};
  const fmtPct=v=>String(Math.round(v*10000)/100)+"%";
  const pct=v=>(v>0?"+":"")+fmtPct(v);
  const testLabel=x=>{
    if(x.group==="discount_rate") return "WACC "+fmtPct(x.value);
    if(x.group==="growth") return "永续增长 "+pct(x.value);
    if(x.group==="traffic_or_tariff_level") return "通行费收入（量×价）"+pct(x.value);
    if(x.group==="maintenance_capex_pct_revenue") return "维护capex=通行费收入×"+fmtPct(x.value);
    if(x.group==="tax_rate") return "所得税率 "+fmtPct(x.value);
    if(x.group==="unpriced_life_years") return x.value===0?"不纳入未核定期限路段（仅已知到期日）":"未核定期限路段按 "+x.value+" 年";
    if(x.group==="other_assets_markdown") return x.value>=0?"其他资产账面减值 "+fmtPct(x.value):"其他资产账面增值 "+fmtPct(-x.value);
    if(x.group==="core_extension_upper_bound") return x.value===0?"沪宁不延长收费期":"沪宁收费期延长 "+x.value+" 年（零追加capex，偏松上限）";
    return x.label;
  };
  const combinedRows=combined.map(d=>{
    const a=d.assumptions;
    return ["综合情景",cnName[d.name]??d.name,d.value_per_share,d.value_per_share-baseRoad.value_per_share,roadCase.capital_structure.price/d.value_per_share,
      a.r,a.g,a.maint_rate,a.tax_rate,null,a.unpriced_years,a.other_asset_haircut,0,d.ev_toll_100/1e8,d.parent_equity_value/1e8,
      "联合参数同时变化；不是单变量敏感性，不是目标价或统计置信区间"];
  });
  const sensRows=sens.map(x=>{
    let r=null,g=null,m=null,t=null,shock=null,life=null,hair=null,ext=null;
    if(x.group==="discount_rate") r=x.value; else if(x.group==="growth") g=x.value;
    else if(x.group==="traffic_or_tariff_level") shock=x.value; else if(x.group==="maintenance_capex_pct_revenue") m=x.value;
    else if(x.group==="tax_rate") t=x.value; else if(x.group==="unpriced_life_years") life=x.value;
    else if(x.group==="other_assets_markdown") hair=x.value; else if(x.group==="core_extension_upper_bound") ext=x.value;
    return [groupCn[x.group]??x.group,testLabel(x),x.value_per_share,x.change_vs_base,roadCase.capital_structure.price/x.value_per_share,
      r,g,m,t,shock,life,hair,ext,x.ev_toll_100/1e8,null,
      x.group==="traffic_or_tariff_level"?"成本固定，仅税费及维护capex随收入变动，单变量测试":x.group==="core_extension_upper_bound"?"仅延长核心路产、不扣追加资本开支，是偏松上限":x.group==="other_assets_markdown"?"其他非收费资产整体按同一比例调整，未逐项重估":"其余参数维持基准示意值"];
  });
  const roadScenario=rawSheet("高速情景","宁沪高速：联合压力、修复与单变量敏感性",[
    "基准示意：r=8%、永续增长1.5%、维护capex=通行费收入4%、税率25%、未核定期限路段10年、其他资产按账面。压力：r9%/g0%/维护6%/未核定期5年/其他资产−10%；修复：r7%/g3%/维护2%/未核定期20年/其他资产不减值。",
    "机械WACC因用市价权重而循环，取8%独立基准并测试7–10.75%；归母股权=100%路产EV+其他资产账面（或折减）−总负债−少数股东权益；敏感性未重复扣少数股东权益，是归属前股权价值。均为条件情景，不应把基准7.68元当作目标价。"
  ],dcols([
    ["情景类别",140],["情景／测试项",330],["每股价值 元","price3"],["较基准 元/股","price3"],["现价÷价值","num"],["WACC","pct2"],["永续增长 g","pct2"],
    ["维护capex／收入","pct2"],["所得税率","pct2"],["通行费收入冲击","pct2"],["未核定期限 年","num"],["其他资产折扣","pct2"],["沪宁延长 年","num"],
    ["收费口径EV 亿元","money"],["归母股权价值 亿元","money"],["说明",360]
  ]),[["综合情景","综合压力（联合参数）",...combinedRows[0].slice(2)],...combinedRows.slice(1).map(r=>r),...sensRows],{freeze:2});
  box(roadScenario,8,2,combined.length+sens.length,1).format.wrapText=true;
  box(roadScenario,8,16,combined.length+sens.length,1).format.wrapText=true;
  box(roadScenario,8,1,combined.length+sens.length,16).format.rowHeight=32;
}

rawSheet('来源','主要数据源和估值依据',[
  "同花顺提供主数据，东方财富作对照。保险监管指标和会计更正参考公司公告。",
],cols([['来源',215],['网址',830]]),[
 ['主源 · 同花顺财务与行情入口（按证券代码进入个股页）',quotes.ths],
 ['主源 · 同花顺未复权日线地址格式（{code}为证券代码，{year}为年份）','https://d.10jqka.com.cn/v6/line/hs_{code}/00/{year}.js'],
 ['主源 · 同花顺股本页地址格式（{code}为证券代码）','https://basic.10jqka.com.cn/{code}/equity.html'],
 ['主源 · 同花顺分红页地址格式（{code}为证券代码）','https://basic.10jqka.com.cn/{code}/bonus.html'],
 ['辅助 · 东方财富估值',quotes.em],['辅助 · 东方财富分红',quotes.div],
 ['辅助 · 东方财富财报数据','https://data.eastmoney.com/bbsj/'],
 ['伯克希尔2007年致股东信',quotes.buffett],['Damodaran银行估值',quotes.valuation],
 ['Damodaran股票估值','https://pages.stern.nyu.edu/~adamodar/pdfiles/uValue/uValuebook.pdf#page=93'],
 ...data.audit_revision?[
 ['少数股东与合并现金流','https://pages.stern.nyu.edu/~adamodar/New_Home_Page/littlebook/valuepershare.htm'],
 ['CFA · 企业与股权现金流','https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/free-cash-flow-valuation']
 ]:[],
 ...macro_sources
]);

wb.recalculate();
const scores=rbox(rank,rowsStart,4,stocks.length,5).values;
function validateBaseline() {
  const mismatches=scores.flatMap((v,i)=>{
    const s=stocks[i];
    return v[0]===s.rank && typeof v[1]==="number" && Math.abs(v[1]-s.score)<1e-6 &&
      Math.abs(v[2]-s.weight_coverage)<1e-6 && (v[3]==="是")===s.selected &&
      (!s.selected||v[4]===s.global_rank)?[]:[[s.code,s.rank,s.score,s.weight_present,v]];
  });
  if(mismatches.length) throw new Error("Model results mismatched: "+JSON.stringify(mismatches.slice(0,15)));
}
validateBaseline();
const sortedCodes=stocks.slice().sort((a,b)=>a.sector===b.sector?a.rank-b.rank:stocks.indexOf(a)-stocks.indexOf(b)).map(s=>s.code);
const displayed=box(sectorView,rowsStart,2,stocks.length,1).values.flat();
if(JSON.stringify(sortedCodes)!==JSON.stringify(displayed)) throw new Error("Industry view sort mismatch");
if(process.argv.includes('--test-inputs')){
  // 唯一扩展因子：启用、归一化、加分与复原。
  const changed=stocks.findIndex(s=>s.rank>1);
  const code=stocks[changed].code, extra=financeExtraFirst;
  put(weights,extraStart,1,"验证因子");
  put(weights,extraStart,2,200);
  put(inputs,rowsStart+changed,extra,100);
  wb.recalculate();
  const value=rbox(rank,rowsStart+changed,5,1,1).values[0][0];
  const observed=box(top,8,3,1,1).values[0][0];
  const base=stocks[changed];
  const expected=Math.min(100,Math.max(0,(base.score_base*base.weight_present+20000)/(base.weight_present+200)+base.bonus-base.penalty+(base.ah_bonus??0)+(base.buyback_bonus??0)+(base.leader_bonus??0)));
  if(Math.abs(value-expected)>1e-8||observed!==code) throw new Error("Extra factor verification failed "+JSON.stringify({value,expected,code,observed}));
  put(weights,extraStart,2,0);
  put(weights,extraStart,1,extraLabels[0]);
  box(inputs,rowsStart+changed,extra,1,1).values=[[null]];
  wb.recalculate();
  validateBaseline();
  // 真龙头：加分进入综合得分，不改估值；去掉加分后得分只少加分额。
  const leaderIndexInStocks=stocks.findIndex(s=>s.is_true_leader);
  if(leaderIndexInStocks<0) throw new Error("No verified true leader in the 50-company model");
  const leaderStock=stocks[leaderIndexInStocks], valRow=rowsStart+leaderIndexInStocks;
  const scoreBefore=scores[leaderIndexInStocks][1];
  const valuationBefore=box(val,valRow,1+vk.indexOf("caseBase"),1,1).values[0][0];
  if(Math.abs(leaderStock.leader_bonus-3)>1e-9||!data.leaders[leaderStock.leader_group].is_true_leader) throw new Error("Leader bonus baseline mismatch");
  if(stocks.some(s=>s.leader_bonus>0 && !s.is_true_leader)) throw new Error("Non-leader received a bonus");
  put(val,valRow,1+vk.indexOf("leader_bonus"),0);
  wb.recalculate();
  const scoreAfter=rbox(rank,valRow,5,1,1).values[0][0];
  const should=Math.min(100,Math.max(0,scoreBefore-leaderStock.leader_bonus));
  if(Math.abs(scoreAfter-should)>1e-8) throw new Error("Leader bonus did not affect score: "+JSON.stringify({scoreBefore,scoreAfter,should,leaderStock:leaderStock.code}));
  const valuationAfter=box(val,valRow,1+vk.indexOf("caseBase"),1,1).values[0][0];
  if(valuationAfter!==valuationBefore) throw new Error("Leader bonus changed valuation, expected score only");
  put(val,valRow,1+vk.indexOf("leader_bonus"),leaderStock.leader_bonus);
  wb.recalculate();
  validateBaseline();
}
// Keep the addresses of editable assumptions stable. The publisher groups their
// columns and the visible notes recalculate from the original cells.
const compactLayout={hidden:{},links:[],notes:{}};
function compactParameters(sheet, columns, rowCount) {
  if(rowCount<=5) return;
  const records=box(sheet,rowsStart,1,rowCount,columns.length).values;
  const present=v=>v!==null && v!==undefined && v!=="";
  const sparse=[];
  columns.forEach((spec,i)=>{
    if(records.filter(row=>present(row[i])).length<=5) sparse.push(i);
  });
  const hasMarketNotes=sheet===val && industry && stocks.some(s=>s.forecast_inputs?.method==="enterprise");
  if(!sparse.length && !hasMarketNotes) return;
  compactLayout.hidden[sheet.name]=sparse.map(i=>i+2);
  if(!hasMarketNotes && !records.some(row=>sparse.some(i=>present(row[i])))) return;
  const noteColumn=columns.length+1;
  const header=box(sheet,7,noteColumn,1,1);
  header.values=[["专项备注"]];
  header.format.columnWidthPx=520;
  header.format.fill=faint;
  header.format.font={name:"Microsoft YaHei",size:10,color:ink,bold:true};
  header.format.horizontalAlignment="center";
  const noteCells=[];
  records.forEach((row,offset)=>{
    const fields=sparse.filter(i=>present(row[i]));
    const r=rowsStart+offset;
    const lines=[];
    if(sheet===val && industry && stocks[offset].forecast_inputs?.method==="enterprise"){
      const rev=scenarioFormula(stocks[offset],r,1,false,true);
      if(rev && typeof rev==="object"){
        box(rank,r,1+rk.indexOf('rev_margin'),1,2).formulas=[[rev.margin,rev.label]];
        lines.push({formulas:[rev.note.slice(1)],length:110});
      }else lines.push({formulas:[rev.slice(1)],length:110});
    }
    if(!fields.length && !lines.length) return;
    let link;
    for(let pos=0;pos<fields.length;pos++){
      const i=fields[pos];
      const [,label,,fmt]=columns[i];
      const ref=col(i+1)+r;
      const mask=fmt?.startsWith('pct')?'0.00%':fmt==='integer'?'0':'#,##0.00';
      const numberText=(address,valueMask)=>/(年限|年数)$/.test(label)
        ? 'IF('+address+'="","—",IF(MOD('+address+',1)=0,TEXT('+address+',"0"),TEXT('+address+',"0.00")))'
        : 'IF('+address+'="","—",TEXT('+address+',"'+valueMask+'"))';
      let formula;
      let length;
      const base=label.split('·')[0];
      if(label===base+'·压力' && columns[fields[pos+1]]?.[1]===base+'·中性' &&
          columns[fields[pos+2]]?.[1]===base+'·修复'){
        const values=fields.slice(pos,pos+3).map(j=>{
          const address=col(j+1)+r;
          return numberText(address,mask);
        });
        formula='"'+base+'（压力 / 中性 / 修复） "&'+values.join('&" / "&');
        length=base.length+27;
        pos+=2;
      }else if(typeof row[i]==="string" && /^https?:\/\//.test(row[i]) && !link){
        link=row[i];
        formula='"'+label+'（点击备注打开）"';
        length=label.length+8;
      }else{
        const value=typeof row[i]==="number" ? numberText(ref,mask) : ref;
        formula='IF('+ref+'="","","'+label.replaceAll('"','""')+' "&'+value+')';
        length=label.length+(typeof row[i]==="string"?String(row[i]).length:10);
      }
      const line=lines.at(-1);
      if(line && line.length+length+2<=34){
        line.formulas.push(formula);
        line.length+=length+2;
      }else lines.push({formulas:[formula],length});
    }
    const target=box(sheet,r,noteColumn,1,1);
    target.formulas=[['='+lines.map(line=>line.formulas.join('&"； "&')).join('&CHAR(10)&')]];
    target.format.font={name:"Microsoft YaHei",size:10,color:link?blue:ink};
    target.format.wrapText=true;
    target.format.verticalAlignment="center";
    target.format.rowHeight=Math.min(405,Math.max(24,lines.reduce((n,line)=>n+Math.ceil(line.length/34),0)*16+6));
    if(link) compactLayout.links.push({sheet:sheet.name,cell:col(noteColumn)+r,url:link});
    noteCells.push(col(noteColumn)+r);
  });
  compactLayout.notes[sheet.name]=[col(noteColumn)+'7',...noteCells];
}
compactParameters(val,vc,stocks.length);
compactParameters(inputs,displayMetrics,stocks.length);
compactParameters(sectorView,sectorViewCols,stocks.length);
compactParameters(assumptions,assumptionsCols,Object.keys(sectors).length);
await fs.writeFile(path.join(stage,"compact-layout.json"),JSON.stringify(compactLayout));
const result=await SpreadsheetFile.exportXlsx(wb);
await result.save(output);
if(process.argv.includes('--render')){
  for(const [name,area] of [["投资优先级","A1:O15"],["行业排名","A1:Q15"],["数据核验","A1:O15"],["财务指标","A1:O15"]]){
    try{
      const png=await wb.render({sheetName:name,range:area,scale:1});
      await fs.writeFile(path.join(stage,name+".png"),new Uint8Array(await png.arrayBuffer()));
    }catch(e){console.warn("preview",name,String(e));}
  }
}
console.log("validated", JSON.stringify(scores.filter(x=>x[3]==="是").length), "selected");
