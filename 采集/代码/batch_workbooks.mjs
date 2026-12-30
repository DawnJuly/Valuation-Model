import fs from 'node:fs/promises';
import path from 'node:path';
import {SpreadsheetFile, Workbook} from '@oai/artifact-tool';

const stage = process.argv[2];
const output = process.argv[3];
const demo = process.argv.includes('--demo');
const model = JSON.parse(await fs.readFile(path.join(stage, 'excel_inputs.json'), 'utf8'));
const pdfIndex = new Map(model.announcements.map(row=>[row.symbol+'/'+row.year+'/'+row.period,row]));
const publishOnly = model.publishOnly && new Set(model.publishOnly);
const navy = '#233B50';
const teal = '#336B87';
const pale = '#E7EFF4';
const grey = '#F2F2F2';
const red = '#A12626';
const font = 'Microsoft YaHei';
const monetary = '#,##0.00;(#,##0.00);"-"';
const rate = '0.0%;(0.0%);0.0%';
const multiple = '0.00" 倍";(0.00)" 倍";0.00" 倍"';
const points = '0.00" 个百分点";(0.00)" 个百分点";0.00" 个百分点"';
const auditNumber = '#,##0.00;(#,##0.00);0.00';
const ends = ['03-31','06-30','09-30','12-31'];
const names = ['一季报','中报','三季报','年报'];
const metrics = [
  {group:'盈利'},
  {name:'营业总收入',kind:'flow'}, {name:'营业收入',kind:'flow'}, {name:'营业成本',kind:'flow'},
  {name:'净利润',kind:'flow'}, {name:'归母净利润',kind:'flow'},
  {name:'毛利率',kind:'rate'}, {name:'净利率',kind:'rate'},
  {group:'现金流'},
  {name:'经营现金净流量',kind:'flow'}, {name:'投资现金净流量',kind:'flow'},
  {name:'筹资现金净流量',kind:'flow'}, {name:'购建长期资产支出',kind:'flow'},
  {name:'自由现金流估算',kind:'derived'},
  {group:'资产与负债'},
  {name:'资产总额',kind:'stock'}, {name:'负债总额',kind:'stock'}, {name:'归母股东权益',kind:'stock'},
  {name:'流动资产',kind:'stock'}, {name:'流动负债',kind:'stock'},
  {name:'资产负债率',kind:'rate'}, {name:'流动比率',kind:'multiple'},
];
const rawMetrics = metrics.filter(m=>m.kind==='flow'||m.kind==='stock').map(m=>m.name);
const lineNumbers = Object.fromEntries(metrics.flatMap((m,i)=>m.name ? [[m.name,9+i]] : []));
const rawRows = Object.fromEntries(rawMetrics.map((name,i)=>[name,10+i]));
const fiscalYears = [model.years[0]-1,...model.years];
const startYear = model.years[0];
const endYear = model.years.at(-1);
const yearRange = startYear===endYear ? String(startYear) : startYear+'–'+endYear;
const cell = (s,r,c,v) => {s.getCell(r-1,c-1).values=[[v]];};
const col = number => {
  let x = number, value = '';
  while(x>0){x--;value=String.fromCharCode(65+x%26)+value;x=Math.floor(x/26);}
  return value;
};
const ref = (row,column) => col(column)+row;
const grid = (s,row,column,rows,columns) => s.getRangeByIndexes(row-1,column-1,rows,columns);

function tab(workbook,name,title,widths,rows,notes=[],freeze=0,freezeColumns=0){
  const sheet=workbook.worksheets.add(name);
  sheet.showGridLines=false;
  const used=grid(sheet,1,1,rows,widths.length);
  used.format.font={name:font,size:10,color:navy};
  used.format.verticalAlignment='center';
  grid(sheet,2,1,rows-1,widths.length).format.rowHeight=14;
  widths.forEach((width,i)=>{
    grid(sheet,1,i+1,rows,1).format.columnWidthPx=width;
  });
  grid(sheet,1,1,rows,1).format.columnWidth=2.83203125;
  const titleRange=grid(sheet,2,2,1,widths.length-1);
  titleRange.format.borders={bottom:{style:'thin',color:'#B5C7D3'}};
  const titleCell=sheet.getRange('B2');
  titleCell.format.font={name:font,size:14,color:navy,bold:true};
  titleCell.format.rowHeight=23;
  cell(sheet,2,2,title);
  cell(sheet,3,2,name);
  sheet.getRange('B3').format.font.color=teal;
  notes.forEach((note,i)=>{
    cell(sheet,5+i,2,note);
    sheet.getCell(4+i,1).format.font.italic=true;
  });
  if(freeze) sheet.freezePanes.freezeRows(freeze);
  if(freezeColumns) sheet.freezePanes.freezeColumns(freezeColumns);
  return sheet;
}

function header(s,row,values,start=2){
  const range=grid(s,row,start,1,values.length);
  range.values=[values];
  range.format.fill=grey;
  range.format.font.bold=true;
  range.format.horizontalAlignment='center';
}
function band(s,row,text,end){
  cell(s,row,1,'x');
  s.getCell(row-1,0).format.font.color='#91A9B5';
  cell(s,row,2,text);
  const area=grid(s,row,2,1,end-1);
  area.format.fill=pale;
  area.format.font.bold=true;
}
function sourceLink(sheet, cellAddress, url, label){
  const range=sheet.getRange(cellAddress);
  range.values=[[label]];
  range.format.font={name:font,size:10,color:'#235785',underline:'single'};
  hyperlinkJobs.push({sheet:sheet.name, cell:cellAddress, url});
}
let hyperlinkJobs=[];

function inputBlock(sheet,company,dates,headerRow,periodLabels){
  header(sheet,headerRow,['科目','单位',...periodLabels]);
  cell(sheet,headerRow+1,2,'报告状态');
  grid(sheet,headerRow+1,4,1,dates.length).values=[dates.map(d=>company.periods[d].status)];
  const matrix=rawMetrics.map(name=>[name,'元',...dates.map(d=>company.periods[d].values[name]??null)]);
  grid(sheet,headerRow+2,2,matrix.length,matrix[0].length).values=matrix;
  const numbers=grid(sheet,headerRow+2,4,rawMetrics.length,dates.length);
  numbers.format.horizontalAlignment='right';
  numbers.setNumberFormat(auditNumber);
  numbers.format.font.color='#184B87';
  const states=grid(sheet,headerRow+1,4,1,dates.length);
  states.format.horizontalAlignment='center';
  dates.forEach((day,i)=>{
    if(company.periods[day].status==='报告期未结束'){
      const state=sheet.getCell(headerRow,i+3);
      state.format.fill='#FAEBD0';
      state.format.font.color='#8A551C';
    }
  });
}

function sourceRef(name,row,column){
  return "'"+name+"'!"+ref(row,column);
}
function excelDate(value){
  return (Date.parse(value+'T00:00:00Z')-Date.UTC(1899,11,30))/86400000;
}
function asYear(value){
  return 'IF('+value+'="","",'+value+'/100000000)';
}
function asQuarter(current,prior){
  return 'IF(OR('+current+'="",'+prior+'=""),"",('+current+'-'+prior+')/100000000)';
}
function calcMetric(name,letter){
  const at = key=>letter+lineNumbers[key];
  let numerator, denominator;
  if(name==='自由现金流估算'){
    const cash=at('经营现金净流量'),capex=at('购建长期资产支出');
    return '=IF(OR('+cash+'="",'+capex+'=""),"",'+cash+'-'+capex+')';
  }
  if(name==='毛利率'){
    const sales=at('营业收入'), cost=at('营业成本');
    return '=IF(OR('+sales+'="",'+cost+'="",'+sales+'<=0),"n.a.",IFERROR(('+sales+'-'+cost+')/'+sales+',"n.a."))';
  }
  if(name==='净利率'){
    numerator=at('净利润'); denominator=at('营业总收入');
  }else if(name==='资产负债率'){
    numerator=at('负债总额'); denominator=at('资产总额');
  }else{
    numerator=at('流动资产'); denominator=at('流动负债');
  }
  return '=IF(OR('+numerator+'="",'+denominator+'="",'+denominator+'<=0),"n.a.",IFERROR('+numerator+'/'+denominator+',"n.a."))';
}
function growth(curr,prior,kind){
  const body=kind==='rate'?'('+curr+'-'+prior+')*100'
         :kind==='multiple'?curr+'-'+prior:'('+curr+'-'+prior+')/ABS('+prior+')';
  return '=IF(OR('+curr+'="",'+prior+'=""),"n.a.",IFERROR('+body+',"n.a."))';
}
function amountFormat(kind){
  if(kind==='rate')return rate;
  if(kind==='multiple')return multiple;
  return monetary;
}
function changeFormat(kind){
  if(kind==='rate')return points;
  if(kind==='multiple')return multiple;
  return rate;
}
function unit(kind){
  if(kind==='rate')return '%';
  if(kind==='multiple')return '倍';
  return '亿元';
}
function writeMetricLabels(sheet,row,metric){
  cell(sheet,row,2,metric.name);
  cell(sheet,row,3,unit(metric.kind));
  const label=sheet.getCell(row-1,1);
  if(['营业总收入','归母净利润','经营现金净流量','资产总额'].includes(metric.name))
    label.format.font.bold=true;
  if(metric.kind==='rate'||metric.kind==='multiple')label.format.font.italic=true;
}
function results(sheet,row,colStart,formulas,format){
  const target=grid(sheet,row,colStart,1,formulas.length);
  target.formulas=[formulas];
  target.setNumberFormat(format);
  target.format.horizontalAlignment='right';
}

function yearlyWorkbook(company,year){
  const workbook=Workbook.create();
  const dates=ends.map(d=>year+'-'+d);
  const basis=company.periods[dates.at(-1)].basis;
  const fieldByName=Object.fromEntries(Object.entries(model.sourceFields).map(([k,v])=>[v,k]));
  const awaitingAnnual=company.periods[dates.at(-1)].status==='报告期未结束';
  const view=tab(workbook,'年内环比',company.name+' '+year+' 年内财务环比',
    [22,235,51,115,115,115,115,16,132,132,132],37,
    [basis?'季度金额按原报分季表及同口径累计值列示。原始页见报告原值。单位为亿元。':'金额以人民币亿元计。利润和现金流为单季值，资产负债为季末值。',
     awaitingAnnual?'年报待披露。第四季度金额留空，n.a. 表示指标无法计算。':'金额环比以上季度金额绝对值为分母。n.a. 表示指标无法计算。'],7,3);
  const actual=tab(workbook,'报告原值',company.name+' '+year+' 年合并报表原值',
    [22,320,60,169,169,169,169],33,
    ['', '利润与现金流为年初至报告期末的累计值。资产负债为期末值。'],8,3);
  const tables=['资产负债表','利润表','现金流量表'];
  const details=company.details[year]??{};
  for(const table of tables){
    const all=details[table]??{};
    const keys=[...new Set(dates.flatMap(d=>Object.keys(all[d]??{})))].sort((a,b)=>
      Number(!model.sourceFields[a])-Number(!model.sourceFields[b])||a.localeCompare(b));
    const sheet=tab(workbook,table,company.name+' '+year+' 年'+table,
      [22,278,340,157,157,157,157],Math.max(15,9+keys.length),
      [table==='资产负债表'?'合并报表期末金额，单位人民币元。':'合并报表年初至报告期末累计金额，单位人民币元。'],7);
    header(sheet,7,['科目／字段名','同花顺字段',...dates.map(excelDate)]);
    grid(sheet,7,4,1,4).setNumberFormat('yyyy-mm-dd');
    if(keys.length){
      // Keep the source field code when a Chinese label has not been mapped, so every row remains identifiable.
      const data=keys.map(field=>[model.sourceFields[field]??field,field,...dates.map(d=>all[d]?.[field]??null)]);
      grid(sheet,8,2,data.length,6).values=data;
      const range=grid(sheet,8,4,data.length,4);
      range.setNumberFormat(auditNumber);
      range.format.horizontalAlignment='right';
      range.format.font.color='#184B87';
    }
  }

  const checks=company.checks[year]??[];
  const audit=tab(workbook,'数据核验',company.name+' '+year+' 年财务数据核验',
    [22,120,112,167,155,155,135,114],Math.max(14,9+checks.length),
    ['金额以同花顺为来源；东方财富仅用于独立核验，差异只记录、不覆盖金额。差额绝对值 ≤ 1 元标为一致。单位为人民币元。'],7);
  sourceLink(audit,'B6',emUrl(company),'东方财富 F10');
  header(audit,7,['报告期','报表','科目','同花顺金额','东方财富金额','差额','核验状态']);
  if(checks.length){
    grid(audit,8,2,checks.length,7).values=checks.map(r=>[excelDate(r[0]),...r.slice(1)]);
    grid(audit,8,2,checks.length,1).setNumberFormat('yyyy-mm-dd');
    grid(audit,8,5,checks.length,3).setNumberFormat(auditNumber);
    grid(audit,8,7,checks.length,1).conditionalFormats.addCustom('=ABS(G8)>1',
      {fill:'#FBE6E6',font:{bold:true,color:red}});
  }else{
    cell(audit,8,2,'本年无可核验记录');
  }

  sourceLink(actual,'B5',thsUrl(company),'同花顺 F10');
  inputBlock(actual,company,dates,8,names);
  if(basis){
    sourceLink(actual,'E5',basis.annual,'年报分季表');
    sourceLink(actual,'F5',basis.nine_month,'三季报合并报表');
  }
  band(actual,25,'原始披露文件',7);
  header(actual,26,['文件','状态','披露日期','原始公告']);
  dates.forEach((day,i)=>{
    const r=27+i;
    const item=pdfIndex.get(company.symbol+'/'+year+'/'+names[i]);
    cell(actual,r,2,names[i]+'.pdf');
    cell(actual,r,3,item?(item.downloaded?'已下载':'下载失败'):company.periods[day].status==='报告期未结束'?'待披露':'暂无公告');
    if(item){
      cell(actual,r,4,excelDate(item.published));
      actual.getCell(r-1,3).setNumberFormat('yyyy-mm-dd');
      sourceLink(actual,'E'+r,item.url,item.url.includes('cninfo.com.cn')?'巨潮资讯 PDF':'交易所公告 PDF');
    }
  });
  header(view,7,['科目','单位','第一季度','第二季度','第三季度','第四季度',null,'二季度环比','三季度环比','四季度环比']);
  view.getRange('H7').format.fill='#FFFFFF';
  if(awaitingAnnual){
    view.getRange('G7').format.fill='#FAEBD0';
    view.getRange('K7').format.fill='#FAEBD0';
  }
  metrics.forEach((metric,i)=>{
    const row=i+9;
    if(metric.group){band(view,row,metric.group,11);return;}
    writeMetricLabels(view,row,metric);
    const current=dates.map((_,j)=>{
      if(!rawRows[metric.name])return calcMetric(metric.name,col(j+4));
      const line=rawRows[metric.name];
      const source=sourceRef(actual.name,line,j+4);
      if(metric.kind==='flow'&&basis){
        const key=fieldByName[metric.name];
        const q=basis['q'+(j+1)][key];
        if(q!=null)return '='+q+'*'+basis.unit+'/100000000';
        if(key in basis.first){
          const ytd=[0,basis.first[key],basis.half[key],basis.original[key]];
          if(j===3)return '=(' +source+'-('+ytd[j]+')*'+basis.unit+')/100000000';
          return '=('+ytd[j+1]+'-('+ytd[j]+'))*'+basis.unit+'/100000000';
        }
      }
      if(metric.kind==='flow'&&j>0){
        const previous=sourceRef(actual.name,line,j+3);
        return '='+asQuarter(source,previous);
      }
      return '='+asYear(source);
    });
    results(view,row,4,current,amountFormat(metric.kind));
    const changes=Array.from({length:3},(_,j)=>growth(ref(row,j+5),ref(row,j+4),metric.kind));
    results(view,row,9,changes,changeFormat(metric.kind));
  });
  return {workbook, view, actual, audit};
}

function annualWorkbook(company){
  const workbook=Workbook.create();
  const widths=[22,234,49,...Array(fiscalYears.length).fill(123)];
  const full=tab(workbook,'全年同比',company.name+' '+yearRange+' 年财务同比',widths,60,
    ['金额以人民币亿元计。利润和现金流取全年累计值，资产负债取年末值。',
     fiscalYears[0]+' 年为同比基准。n.a. 表示指标无法计算。'],7,3);
  const sept=tab(workbook,'前三季度同比',company.name+' '+yearRange+' 年前三季度同比',widths,60,
    ['金额以人民币亿元计。利润和现金流取 1–9 月累计值，资产负债取 9 月末值。',
     '金额同比以上年同期金额绝对值为分母。n.a. 表示指标无法计算。'],7,3);
  const actual=tab(workbook,'报告原值',company.name+' 年度及前三季度合并报表原值',
    [22,225,49,...Array(fiscalYears.length).fill(157)],49,
    ['', fiscalYears[0]+' 年数据用于计算首年同比。金额以人民币元计。'],8,3);
  sourceLink(actual,'B5',thsUrl(company),'同花顺 F10');
  sourceLink(actual,'E5',emUrl(company),'东方财富 F10');
  const labels=fiscalYears.map((year,i)=>i===0?year+' 基准':String(year));
  const endColumn=col(widths.length);
  for(const [sheet,suffix,sourceHeader] of [[full,'12-31',8],[sept,'09-30',29]]){
    const dates=fiscalYears.map(d=>d+'-'+suffix);
    const future=company.periods[dates.at(-1)].status==='报告期未结束';
    inputBlock(actual,company,dates,sourceHeader,labels);
    header(sheet,7,['科目','单位',...labels]);
    cell(sheet,8,2,'报告状态');
    grid(sheet,8,4,1,dates.length).values=[dates.map(d=>company.periods[d].status)];
    grid(sheet,8,4,1,dates.length).format.horizontalAlignment='center';
    band(sheet,32,'较上年同期',widths.length);
    header(sheet,33,['科目','单位',...labels]);
    if(future){
      sheet.getRange(endColumn+'7:'+endColumn+'8').format.fill='#FAEBD0';
      sheet.getRange(endColumn+'33').format.fill='#FAEBD0';
    }
    metrics.forEach((metric,i)=>{
      const row=i+9;
      const compare=i+34;
      if(metric.group){band(sheet,row,metric.group,widths.length);band(sheet,compare,metric.group,widths.length);return;}
      writeMetricLabels(sheet,row,metric);
      cell(sheet,compare,2,metric.name);
      cell(sheet,compare,3,metric.kind==='rate'?'百分点':metric.kind==='multiple'?'倍':'%');
      const amounts=dates.map((_,j)=>{
        if(!rawRows[metric.name])return calcMetric(metric.name,col(j+4));
        return '='+asYear(sourceRef(actual.name,rawRows[metric.name]+sourceHeader-8,j+4));
      });
      results(sheet,row,4,amounts,amountFormat(metric.kind));
      const changes=dates.slice(1).map((_,j)=>growth(ref(row,j+5),ref(row,j+4),metric.kind));
      results(sheet,compare,5,changes,changeFormat(metric.kind));
    });
  }
  return {workbook,view:full,actual,sept};
}

const peerAmounts = [
  '营业总收入','归母净利润','净利润','经营现金净流量','资产总额','负债总额','归母股东权益',
];
const peerMetrics = [
  ['营业总收入','亿元','amount'], ['营业总收入同比','%','growth','营业总收入'],
  ['归母净利润','亿元','amount'], ['归母净利润同比','%','growth','归母净利润'],
  ['经营现金净流量','亿元','amount'], ['资产总额','亿元','amount'],
  ['归母股东权益','亿元','amount'], ['资产负债率','%','ratio','负债总额','资产总额'],
  ['净利率','%','ratio','净利润','营业总收入'], ['ROE','%','roe'],
];

function industryWorkbook(sector,companies){
  const workbook=Workbook.create();
  const annual=tab(workbook,'年度对比',sector+' '+yearRange+' 年公司财务对比',
    [22,160,100,...model.years.map(()=>125)],10+peerMetrics.length*(companies.length+1),
    ['金额以人民币亿元计。利润和现金流取全年累计值，资产负债取年末值。',
     '同比使用上年同期金额的绝对值作分母。n.a. 表示指标无法计算。'],7,3);
  const sept=tab(workbook,'前三季度对比',sector+' '+yearRange+' 年前三季度公司对比',
    [22,160,100,...model.years.map(()=>125)],10+peerMetrics.length*(companies.length+1),
    ['利润和现金流取 1–9 月累计值，资产负债取 9 月末值。金额以人民币亿元计。',
     'ROE 以累计归母净利润除以期初、期末平均归母权益。n.a. 表示指标无法计算。'],7,3);
  const source=tab(workbook,'报告原值',sector+' 合并报表对比数据',
    [22,188,100,...fiscalYears.map(()=>156)],13+2*companies.length*(peerAmounts.length+1),
    ['来源为各公司同花顺 F10。金额以人民币元计。',fiscalYears[0]+' 年只用于计算首年同比和期初权益。'],7,3);
  const coverage=tab(workbook,'数据覆盖',sector+' 公司报告期数据覆盖',
    [22,150,110,105,146,146,146,146,107],9+companies.length*model.years.length,
    ['财务数据状态来自同花顺。PDF 数按已下载公告统计。'],7,3);
  header(coverage,7,['公司','证券代码','年份','一季报','中报','三季报','年报','已下载 PDF']);
  const coverageRows=[];
  companies.forEach(company=>{
    model.years.forEach(year=>{
      const states=ends.map(suffix=>company.periods[year+'-'+suffix]?.status ?? '未采集');
      const downloads=names.filter(kind=>pdfIndex.get(company.symbol+'/'+year+'/'+kind)?.downloaded).length;
      coverageRows.push([company.name,company.symbol,year,...states,downloads]);
    });
  });
  grid(coverage,8,2,coverageRows.length,8).values=coverageRows;
  grid(coverage,8,4,coverageRows.length,6).format.horizontalAlignment='center';

  const references=new Map();
  let inputRow=7;
  for(const [period,suffix] of [['年度','12-31'],['前三季度','09-30']]){
    header(source,inputRow,['科目','证券代码',...fiscalYears.map((y,i)=>i===0?y+' 基准':String(y))]);
    inputRow++;
    for(const company of companies){
      band(source,inputRow,period+' '+company.name,3+fiscalYears.length);
      sourceLink(source,'C'+inputRow,thsUrl(company),'同花顺 F10');
      inputRow++;
      for(const label of peerAmounts){
        const amounts=fiscalYears.map(year=>company.periods[year+'-'+suffix]?.values?.[label]??null);
        grid(source,inputRow,2,1,2+amounts.length).values=[[label,company.symbol,...amounts]];
        const raw=grid(source,inputRow,4,1,amounts.length);
        raw.setNumberFormat(auditNumber);
        raw.format.font.color='#184B87';
        raw.format.horizontalAlignment='right';
        references.set(suffix+'/'+company.symbol+'/'+label,inputRow++);
      }
    }
    inputRow+=2;
  }

  for(const [sheet,suffix] of [[annual,'12-31'],[sept,'09-30']]){
    header(sheet,7,['公司','证券代码',...model.years.map(String)]);
    let row=8;
    for(const [label,units,kind,numerator,denominator] of peerMetrics){
      band(sheet,row++,label+'（'+units+'）',3+model.years.length);
      for(const company of companies){
        cell(sheet,row,2,company.name);
        cell(sheet,row,3,company.symbol);
        const read=(key,j,ending=suffix)=>sourceRef(source.name,
          references.get(ending+'/'+company.symbol+'/'+key),j+4);
        const formulas=model.years.map((_,j)=>{
          const i=j+1;
          if(kind==='amount')return '='+asYear(read(label,i));
          if(kind==='growth')return growth(read(numerator,i),read(numerator,i-1),'flow');
          const top=read(kind==='roe'?'归母净利润':numerator,i);
          if(kind==='roe'){
            const current=read('归母股东权益',i);
            const opening=read('归母股东权益',i-1,'12-31');
            return '=IF(OR('+top+'="",'+current+'="",'+opening+'="",'+current+'<=0,'+opening
              +'<=0),"n.a.",IFERROR('+top+'/AVERAGE('+current+','+opening+'),"n.a."))';
          }
          const base=read(denominator,i);
          return '=IF(OR('+top+'="",'+base+'="",'+base+'<=0),"n.a.",IFERROR('+top+'/'+base+',"n.a."))';
        });
        results(sheet,row++,4,formulas,kind==='amount'?monetary:rate);
      }
    }
  }
  return {workbook,view:annual,actual:source,sept,coverage};
}

function thsUrl(company){
  return 'https://basic.10jqka.com.cn/astockpc/astockmain/index.html#/financen?code='+company.symbol.slice(0,6);
}
function emUrl(company){
  const [digits,exchange]=company.symbol.split('.');
  return 'https://emweb.securities.eastmoney.com/PC_HSF10/NewFinanceAnalysis/Index?type=web&code='+exchange.toLowerCase()+digits;
}

const links={};
let built=0;
async function save(payload,filename,preview){
  const {workbook}=payload;
  workbook.recalculate();
  if(preview){
    const scan=await workbook.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!',
      options:{useRegex:true,maxResults:10}});
    console.log(scan.ndjson);
    for(const sheet of workbook.worksheets.items){
      const config={sheetName:sheet.name,range:sheet.name==='全年同比'?'A1:J23':'A1:J25',scale:1,format:'png'};
      try{
        const image=await workbook.render(config);
        await fs.writeFile(path.join(stage,preview+'-'+sheet.name+'.png'),new Uint8Array(await image.arrayBuffer()));
      }catch(err){console.log('Render '+sheet.name+' '+err.message);}
    }
  }
  await fs.mkdir(path.dirname(filename),{recursive:true});
  const file=await SpreadsheetFile.exportXlsx(workbook);
  await file.save(filename);
  links[filename]=hyperlinkJobs;
  built++;
  if (publishOnly && (built%10===0 || built===publishOnly.size)) console.log('工作簿生成 '+built+'/'+publishOnly.size);
  if(built%25===0 && global.gc) global.gc();
}

function requested(filename){
  return !publishOnly || publishOnly.has(path.relative(output,filename).split(path.sep).join('/'));
}

if(demo){
  const company=model.companies.find(c=>c.symbol==='600900.SH')??model.companies[0];
  hyperlinkJobs=[];
  await save(yearlyWorkbook(company,endYear),path.join(stage,'demo-quarter.xlsx'),'quarter');
  hyperlinkJobs=[];
  await save(annualWorkbook(company),path.join(stage,'demo-annual.xlsx'),'annual');
  const peers=model.companies.filter(c=>c.sector===company.sector);
  if(peers.length>1){
    hyperlinkJobs=[];
    await save(industryWorkbook(company.sector,peers),path.join(stage,'demo-sector.xlsx'),'sector');
  }
}else{
  const sectors=new Map();
  for(const company of model.companies){
    if(!sectors.has(company.sector))sectors.set(company.sector,[]);
    sectors.get(company.sector).push(company);
  }
  for(const [sector,companies] of sectors){
    if(companies.length<2)continue;
    const file=path.join(output,sector,'行业财务对比.xlsx');
    if(!requested(file))continue;
    hyperlinkJobs=[];
    await save(industryWorkbook(sector,companies),file);
  }
  for(const company of model.companies){
    const annual=path.join(output,company.sector,company.symbol.slice(0,6)+company.name,'逐年财务同比.xlsx');
    if(requested(annual)){
      hyperlinkJobs=[];
      await save(annualWorkbook(company),annual);
    }
    for(const year of model.years){
      const file=path.join(output,company.sector,company.symbol.slice(0,6)+company.name,String(year),'年内财务环比.xlsx');
      if(!requested(file))continue;
      hyperlinkJobs=[];
      await save(yearlyWorkbook(company,year),file);
    }
  }
}
await fs.writeFile(path.join(stage,demo?'demo_links.json':'workbook_links.json'),JSON.stringify(links),'utf8');
console.log('共生成 '+built+' 个 Excel。');
