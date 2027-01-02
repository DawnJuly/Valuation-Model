"""Playwright smoke and interaction benchmark against the local Spring service."""
import os
import gzip
import json
import time
import statistics
import re
from context import CACHE, MODEL, ROOT, STOCKS
from playwright.sync_api import sync_playwright, expect

url=os.environ.get('VALUATION_URL','http://127.0.0.1:8765/')
errors=[]
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True)
    page=browser.new_page(viewport={'width':1440,'height':940})
    page.on('pageerror',lambda exc: errors.append(str(exc)))
    page.on('console',lambda msg:errors.append(msg.text) if msg.type=='error' else None)
    page.goto(url,wait_until='networkidle')
    rows=page.locator('.list tbody tr, .report tbody tr')
    expect(page.locator('h1')).to_have_text('优质企业榜')
    expect(page.locator('nav button')).to_have_text(['估值总览','行业对比','模型说明'])
    expect(page.locator('.brand')).to_have_text('价值研究')
    expect(page).to_have_title(re.compile('价值研究'))
    expect(page.locator('.actions button').first).to_have_css('background-color','rgb(34, 94, 220)')
    expect(page.locator('.scopes button')).to_have_text(['研究池','自选','样本池'])
    expect(page.locator('.scopes .active')).to_have_text('研究池')
    expect(rows).to_have_count(sum(s['selected'] for s in STOCKS.values()))
    first=min((s for s in STOCKS.values() if s['selected']),key=lambda s:s['full_rank'])
    expect(page.locator('.company h2')).to_have_text(first['name'])
    if page.get_by_label('收起更新结果').count():
        page.get_by_label('收起更新结果').click()
    expect(page.locator('.gapline b')).to_have_text(f"{first['val_central_final']/first['price']-1:+.2%}")
    if parts := first.get('central_dcf'):
        expect(page.locator('.dcf dd')).to_have_count(6)
        expect(page.locator('.dcf dd').nth(1)).to_have_text(f"{parts['terminal']:.2f}")
    expect(page.locator('.detail')).not_to_contain_text('中值空间')
    expect(page.locator('.price-scale')).to_have_accessible_name(re.compile(first['price_status']))
    for viewport in (1440, 390):
        page.set_viewport_size({'width':viewport,'height':940})
        if viewport == 390:
            rows.first.locator('.name').click()
        for block in page.locator('.prices > div').all():
            sizes = block.evaluate("el=>[...el.children].map(x=>parseFloat(getComputedStyle(x).fontSize))")
            assert sizes == [12,14], sizes
        if viewport == 390:
            page.get_by_label('返回榜单').click()
    page.set_viewport_size({'width':1440,'height':940})
    page.screenshot(path=CACHE/'light.png')
    # 右侧显示财务指标和日线，左侧拉到末列。
    page.locator('.list .scroll').evaluate('el=>el.scrollLeft=el.scrollWidth')
    expect(page.locator('.detail .candles')).to_be_visible()
    page.locator('.detail').evaluate("el=>{el.scrollTop=el.querySelector('.candles').getBoundingClientRect().top-el.getBoundingClientRect().top+el.scrollTop-6}")
    expect(page.locator('.candles .plot')).to_be_visible()
    page.screenshot(path=CACHE/'board-financials.png')
    page.locator('.list .scroll').evaluate('el=>el.scrollLeft=0')
    page.locator('.detail').evaluate('el=>el.scrollTop=0')
    page.evaluate('window.scrollTo(0,0)')
    def check_board(label, expected):
        expect(page.locator('.list footer')).to_contain_text(label)
        expect(rows).to_have_count(len(expected))
        actual=rows.evaluate_all('''els=>Object.fromEntries(els.map(el=>[
            el.querySelector('td small').innerText.slice(0,6),el.querySelector('.rank').innerText]))''')
        assert actual=={s['code'][:6]:str(n) if n is not None else '—' for s,n in expected},(actual,expected)
    pool=sorted((s for s in STOCKS.values() if s['selected']),key=lambda s:s['full_rank'])
    check_board('研究池排名',[(s,i) for i,s in enumerate(pool,1)])
    last=pool[-1]
    rows.last.locator('.name').click()
    expect(page.locator('.rank-summary')).to_contain_text(f"研究池第 {len(pool)} 名")
    expect(page.locator('.rank-summary')).to_contain_text(f"样本池第 {last['full_rank']} 名")
    expect(page.locator('.rank-summary span')).to_have_count(2)
    expect(page.locator('.list th')).to_have_text(['排名','企业 / 行业','综合得分','总市值 / 亿','收盘价',
        '中性价','中性价空间','市盈率 TTM','市净率 MRQ','PEG','ROE TTM','毛利率 TTM','自由现金流 TTM / 亿'])
    expect(page.get_by_text('历史收盘价',exact=False)).to_have_count(0)
    expect(page.locator('.list tbody polyline, .list tbody svg:not(.lucide)')).to_have_count(0)
    page.screenshot(path=CACHE/'pool-ranks.png')
    slider=page.get_by_role('slider',name='横向滚动表头')
    expect(slider).to_be_visible()
    slider.press('End')
    scroller=page.locator('.list .scroll')
    assert scroller.evaluate('el=>el.scrollLeft>0 && Math.abs(el.clientWidth+el.scrollLeft-el.scrollWidth)<2')
    scroller.evaluate('el=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
    assert scroller.evaluate('''el=>{
        const end=el.querySelector('th[data-column=name]').getBoundingClientRect().right
        const cells=[...el.querySelectorAll('tbody tr:first-child td')]
        return cells.every(cell=>{
            const box=cell.getBoundingClientRect()
            return box.left>=end-1 || box.right<=end+1 || getComputedStyle(cell.firstElementChild).clipPath!=='none'
        })
    }''')
    page.screenshot(path=CACHE/'column-scroll.png')
    slider.press('Home')
    assert scroller.evaluate('el=>el.scrollLeft===0')
    # 表头偏好只改变显示。不可隐藏企业身份，其他列按保存顺序展示并可按原始值排序。
    editor=page.get_by_role('dialog',name='编辑表头')
    edit=page.get_by_role('button',name='编辑表头')
    edit.click()
    assert set(editor.locator('.column-catalog h3').all_text_contents())=={'研究','估值','财务','分红'}
    expect(editor).not_to_contain_text(re.compile('每股股息|每股净资产|每股经营现金流|中值空间|红利质量|财报期|披露日|涨跌|开盘价|最高价|最低价|成交额|成交量|基础分|加分|扣分|行业排名|自选排名'))
    page.screenshot(path=CACHE/'columns.png')
    editor.locator('[data-key="pb"]').drag_to(editor.locator('[data-key="score"]'))
    expect(editor.locator('.chosen>div').nth(1)).to_have_attribute('data-key','pb')
    editor.get_by_text('恢复默认').click()
    for label in ('归母净利润 TTM / 亿','扣非净利润 TTM / 亿'):
        editor.get_by_role('checkbox',name=label).check()
    editor.get_by_label('搜索指标').fill('ROA TTM')
    editor.get_by_role('checkbox',name='ROA TTM').check()
    editor.get_by_label('上移ROA TTM').click()
    editor.get_by_label('移除中性价',exact=True).click()
    editor.get_by_text('保存表头').click()
    page.reload(wait_until='networkidle')
    expect(page.locator('th[data-column=val_central_final]')).to_have_count(0)
    expect(page.locator('.list th').nth(-2)).to_contain_text('ROA TTM')
    for key in ('peg','roa','parent','adj','fcf'):
        cells=rows.locator(f'td[data-column={key}]').all_text_contents()
        expected=['—' if s[key] is None else (f"{s[key]:.2%}" if key=='roa' else f"{s[key]:,.2f}") for s in pool]
        assert cells==expected,(key,cells,expected)
    page.locator('th[data-column=roa] button').click()
    expect(rows.first.locator('.name')).to_have_text(max(pool,key=lambda s:s['roa'])['name'])
    edit.click()
    editor.get_by_label('移除总市值 / 亿').click()
    editor.get_by_text('取消').click()
    expect(page.locator('th[data-column=market]')).to_have_count(1)
    page.evaluate("""localStorage.setItem('valuation-columns',JSON.stringify(
        ['fair_gap','dps','bps','cfo_per_share','period','centralGap','notice','dividend_quality_label','price']))""")
    page.reload(wait_until='networkidle')
    expect(page.locator('.list th')).to_have_count(3)
    expect(page.locator('.list th').nth(1)).to_have_attribute('data-column','central_gap')
    assert page.evaluate("JSON.parse(localStorage.getItem('valuation-columns'))")==['central_gap','price']
    edit.click()
    editor.get_by_text('恢复默认').click()
    editor.get_by_text('保存表头').click()
    expect(page.locator('th[data-column=val_central_final]')).to_have_count(1)
    expect(page.locator('th[data-column=roa]')).to_have_count(0)
    page.locator('nav button').first.click()
    page.locator('th button').nth(3).click()
    check_board('研究池排名',[(s,i) for i,s in enumerate(pool,1)])
    page.get_by_label('搜索企业').fill(last['code'])
    check_board('研究池排名',[(last,len(pool))])
    page.get_by_role('button',name='研究池入选',exact=False).click()
    check_board('研究池排名',[(s,i) for i,s in enumerate(pool,1)])
    page.locator('.scopes button').last.click()
    check_board('样本池排名',[(s,s['full_rank']) for s in STOCKS.values()])
    excluded=next((s for s in STOCKS.values() if s['eligible'] and not s['selected']),None)
    if excluded:
        page.get_by_role('combobox').select_option(label=excluded['sector'])
        check_board('样本池排名',[(s,s['full_rank']) for s in STOCKS.values() if s['sector']==excluded['sector']])
        rows.filter(has_text=excluded['name']).locator('.name').click()
        expect(page.locator('.rank-summary')).not_to_contain_text('研究池第')
        expect(page.locator('.detail .picked')).to_have_count(0)
        page.screenshot(path=CACHE/'industry-ranks.png')
    page.locator('nav button').first.click()
    expect(page.locator('.company h2')).to_have_text(first['name'])
    candles=page.locator('.candles')
    expect(candles.locator('.ohlc')).to_contain_text(MODEL['asof'])
    chart_dir=ROOT/'采集/数据/采集缓存/kline'
    def prices(stock):
        return json.loads(gzip.decompress((chart_dir/(stock['code']+'.json.gz')).read_bytes()))['bars']
    def check_marks():
        expect(candles.locator('.plot .extreme text')).to_have_count(2)
        # 读可见影线的实际屏幕位置，核对引线端点，价格标签必须完全位于图内。
        assert candles.locator('.plot').evaluate('''svg=>{
          const box=svg.getBoundingClientRect()
          const wicks=[...svg.querySelectorAll('g[stroke]>line')]
          return wicks.length && ['high','low'].every((kind,i)=>{
            const mark=svg.querySelector('[data-extreme='+kind+']')
            const y=(i?Math.max:Math.min)(...wicks.map(w=>Number(w.getAttribute(i?'y2':'y1'))))
            const label=mark.querySelector('text').getBoundingClientRect()
            return Math.abs(mark.querySelector('path').getPointAtLength(0).y-y)<0.05 &&
              label.left>=box.left && label.right<=box.right && label.top>=box.top && label.bottom<=box.bottom
          })
        }''')
    def assert_quote(stock):
        snap=candles.locator('.fundamentals')
        expect(snap).to_contain_text(MODEL['asof'])
        for field in ('market','pe','pb','roe','div_yield'):
            val=stock[field]
            expect(snap.locator(f'[data-field="{field}"] b')).to_have_text(
                f'{val:.2%}' if field in ('roe','div_yield') else f'{val:,.2f}')
        expect(candles.locator('.price-type')).to_have_text('不复权')
        expect(candles.get_by_role('button',name=re.compile('复权'))).to_have_count(0)
        expect(candles.locator('.move-pct')).to_have_text(re.compile(r'^[+-]?\d+\.\d{2}%$'))
        expect(candles.locator('.ohlc')).to_contain_text('涨跌 ')
        check_marks()
    assert_quote(first)
    initial=prices(first)[-candles.locator('.plot rect').count():]
    for key,i,extreme in [('high',2,max),('low',3,min)]:
        label=candles.locator(f'[data-extreme={key}] text')
        expect(label).to_contain_text(f'{extreme(b[i] for b in initial):,.2f}')
    for p in ['周K','月K','季K','年K','日K']:
        candles.get_by_role('button',name=p,exact=True).click()
        expect(candles.locator('.ohlc')).to_contain_text(f"{first['price']:,.2f}")
        expect(candles.locator('.plot')).to_have_attribute('aria-label',re.compile(p))
        check_marks()
    plot = candles.locator('.plot')
    expect(plot.locator('path[data-ma]')).to_have_count(7)
    for n in (5,10,20,30,60,90,250):
        ma = candles.get_by_role('button', name='MA'+str(n),exact=True)
        expect(ma).to_have_attribute('aria-pressed','true')
        ma.click()
        expect(plot.locator('path[data-ma]')).to_have_count(6)
        ma.click()
        expect(plot.locator('path[data-ma]')).to_have_count(7)
    candles.get_by_text('全隐',exact=True).click()
    expect(plot.locator('path[data-ma]')).to_have_count(0)
    candles.get_by_text('全显',exact=True).click()
    expect(plot.locator('path[data-ma]')).to_have_count(7)
    candles.get_by_role('button',name='成交额',exact=True).click()
    expect(candles.locator('.activity .total')).to_contain_text('亿元')
    expect(candles.locator('.activity .total')).not_to_contain_text('—')
    for metric in ['KDJ','RSI','BIAS','BOLL','MACD']:
        candles.get_by_role('button',name=metric,exact=True).click()
        expect(candles.locator('.technical .study-plot')).to_have_attribute('aria-label',re.compile(metric))
        expect(candles.locator('.activity .total')).to_contain_text('亿元')
        assert '—' not in candles.locator('.technical .readings').inner_text()
    candles.get_by_label('放大行情图').click()
    expect(page.locator('dialog.chart-dialog')).to_be_visible()
    assert_quote(first)
    page.mouse.move(0,0)
    page.screenshot(path=CACHE/'行情图.png')
    candles.locator('.technical .study-plot').hover(position={'x':280,'y':40})
    cross = candles.locator('.study-plot .cross, .plot .cross line:first-child')
    expect(cross).to_have_count(3)
    assert len(set(cross.evaluate_all("els=>els.map(e=>e.getAttribute('x1'))")))==1
    expect(candles.locator('.ohlc')).not_to_contain_text(MODEL['asof'])
    before = plot.locator('rect').count()
    candles.get_by_label('缩小时间范围').click()
    assert plot.locator('rect').count()<before
    check_marks()
    candles.get_by_label('还原行情图').click()
    expect(plot.locator('rect')).to_have_count(before)
    page.keyboard.press('Escape')
    expect(page.locator('dialog.chart-dialog')).not_to_be_visible()
    candles.get_by_role('button',name='成交量',exact=True).click()
    expect(candles.locator('.activity .total')).to_contain_text('万股')
    expect(candles.locator('.technical .study-plot')).to_have_attribute('aria-label',re.compile('MACD'))
    candles.get_by_label('较早行情').click()
    check_marks()
    expect(candles.locator('.ohlc')).not_to_contain_text(MODEL['asof'])
    candles.get_by_label('较近行情').click()
    expect(candles.locator('.ohlc')).to_contain_text(MODEL['asof'])
    candles.locator('.plot').press('ArrowLeft')
    expect(candles.locator('.ohlc')).not_to_contain_text(MODEL['asof'])
    candles.locator('.plot').press('ArrowRight')
    expect(candles.locator('.ohlc')).to_contain_text(MODEL['asof'])
    page.get_by_role('button',name='更新范围').click()
    expect(page.get_by_text('ROE、毛利率采用各公司已核验的财报。',exact=False)).to_be_visible()
    page.get_by_role('button',name='更新范围').click()
    page.get_by_label('切换深色').click()
    page.reload(wait_until='networkidle')
    expect(page.get_by_label('切换浅色')).to_be_visible()
    page.screenshot(path=CACHE/'desktop.png')
    page.get_by_label('切换浅色').click()
    page.locator('.scopes button').last.click()
    for w in (1351,1280,1140,1024,961,768,390,375,360):
        page.set_viewport_size({'width':w,'height':844})
        assert page.evaluate('document.body.scrollWidth <= innerWidth'),w
        scroller=page.locator('.list .scroll')
        name=rows.first.locator('td[data-column=name]')
        scroller.evaluate('el=>el.scrollLeft=0')
        anchor=name.bounding_box()['x']
        distance=scroller.evaluate('el=>{el.scrollLeft=el.scrollWidth;return el.scrollLeft}')
        assert distance>0 and abs(name.bounding_box()['x']-anchor)<1,w
        expect(rows.first.locator('td[data-column=gross]')).to_be_visible()
        scroller.evaluate('el=>el.scrollLeft=0')
    page.set_viewport_size({'width':1440,'height':940})
    clicks=page.evaluate("""async () => {
        const times=[]
        for(let i=0;i<32;i++) {
          const el=document.querySelectorAll('tbody .name')[i%6]
          const start=performance.now()
          el.click()
          await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))
          times.push(performance.now()-start)
          if(document.querySelector('.company h2').innerText!==el.innerText)throw Error('wrong company')
        }
        return times
    }""")
    print('切换公司至第二次动画帧 ms',round(statistics.median(clicks),2),'p95',round(sorted(clicks)[30],2))
    print('首个页面 FCP ms',page.evaluate("performance.getEntriesByName('first-contentful-paint')[0]?.startTime"))
    expect(page.locator('.chart')).to_have_count(0)
    expect(candles.locator('.plot')).to_be_visible()
    page.get_by_text('评分拆解',exact=True).click()
    expect(page.locator('.factor')).to_have_count(len(MODEL['factors']))
    expect(page.locator('.factor').nth(4)).to_contain_text('分红收益')
    expect(page.locator('.factor').nth(5)).to_contain_text('红利质量')
    focused = next(s for s in STOCKS.values() if s['name']==page.locator('.company h2').inner_text())
    extra=sum(focused[k] for k in ('bonus','ah_bonus','buyback_bonus','leader_bonus'))
    expect(page.locator('.score-equation b')).to_have_text([
        f"{focused['score_base']:.2f}", f'{extra:+.2f}' if extra else '0.00',
        f"−{focused['penalty']:.2f}" if focused['penalty'] else '0.00', f"{focused['score']:.2f}"])
    for factor, (label,weight,*_) in zip(MODEL['factor_ids'], MODEL['factors']):
        row = page.locator('.factor').filter(has=page.get_by_text(label,exact=True))
        value = focused['factor'+str(factor)]
        expect(row.locator('small')).to_have_text(f'{weight}%')
        expect(row.locator('b')).to_have_text('—' if value is None else f'{value:,.2f}')
        width = row.locator('.track i').evaluate('el=>parseFloat(el.style.width)')
        assert abs(width-(value or 0)) < .001, (label, width, value)
    page.locator('.detail').screenshot(path=CACHE/'score-detail.png')
    scroller=page.locator('.list .scroll')
    for position in (72,310,10000):
        before=scroller.evaluate('''(el,y)=>{el.scrollTop=y; el.scrollLeft=y; return [el.scrollTop,el.scrollLeft]}''', position)
        assert before[0]>0 and before[1]>0
        with page.expect_response('**/api/model') as refresh:
            page.get_by_label('重新载入快照').click()
        assert refresh.value.status==304
        expect(page.get_by_role('status')).to_have_text('快照没有变化')
        assert scroller.evaluate('el=>[el.scrollTop,el.scrollLeft]')==before
        expect(page.locator('.company h2')).to_have_text(focused['name'])
    scroller.evaluate('el=>el.scrollTo(0,0)')
    page.locator('.scopes button').first.click() # selected
    expect(rows).to_have_count(sum(s['selected'] for s in STOCKS.values()))
    page.locator('.scopes button').last.click()
    page.locator('.legend button').first.click()
    expect(rows).to_have_count(sum(s['price_status']=='低于区间' for s in STOCKS.values()))
    page.locator('.filter-tag button').filter(has_text='低于区间').click()
    page.locator('th[data-column=central_gap] button').click()
    expect(rows.first.locator('.name')).to_have_text(max((s for s in STOCKS.values() if s.get('central_gap') is not None and not s.get('publication_hold')),key=lambda s:s['central_gap'])['name'])
    search=page.get_by_label('搜索企业')
    search.fill('600377')
    expect(rows).to_have_count(1)
    expect(page.locator('.company h2')).to_have_text('宁沪高速')
    expressway=STOCKS['600377.SH']
    expect(page.locator('.detail')).to_contain_text(f"{expressway['div_yield']:.2%}")
    expect(page.locator('.sample-window')).to_contain_text('PE 来源')
    expect(page.locator('.sample-window')).to_contain_text('PB 来源')
    for metric in ('pe','pb'):
        if expressway.get(metric+'_pos') is not None:
            for suffix in ('_start','_end','_n'):
                expect(page.locator('.sample-window')).to_contain_text(str(expressway[metric+suffix]))
    expect(page.locator('.quote-check')).to_have_count(0)
    page.get_by_label('加入自选').click()
    page.reload(wait_until='networkidle')
    page.locator('.scopes button').nth(1).click()
    expect(rows).to_have_count(1)
    expect(page.locator('.company h2')).to_have_text('宁沪高速')
    page.locator('.scopes button').last.click()
    search.fill('000651')
    gree = STOCKS['000651.SZ']
    expect(page.locator('.company h2')).to_have_text(gree['name'])
    expect(candles.locator('.ohlc')).to_contain_text(MODEL['asof'])
    assert_quote(gree)
    candles.get_by_role('button',name='季K',exact=True).click()
    page.locator('.detail').evaluate("el=>{el.scrollTop=el.querySelector('.candles').getBoundingClientRect().top-el.getBoundingClientRect().top+el.scrollTop-6}")
    page.screenshot(path=CACHE/'gree-chart.png')
    # 除权季度要保留交易原价。停牌跨过整季时不产生空 K 线。
    bars=prices(gree)
    steps=len({(stamp[:4],(int(stamp[5:7])-1)//3) for stamp,*_ in bars if stamp>'2015-09-30'})
    plot.focus()
    for _ in range(steps):
        page.keyboard.press('ArrowLeft')
    expect(candles.locator('.ohlc')).to_contain_text('2015-09-30')
    expect(candles.locator('.fundamentals')).to_contain_text(MODEL['asof'])
    for field in ('开 63.90','高 64.87','低 15.72'):
        expect(candles.locator('.ohlc')).to_contain_text(field)
    check_marks()
    expect(candles.locator('.ohlc')).to_contain_text('收 16.18')
    expect(candles.locator('.ohlc')).to_contain_text('可比前收 30.31')
    expect(candles.locator('.ohlc')).to_contain_text('涨跌 -14.13')
    detail=page.locator('.detail')
    detail.screenshot(path=CACHE/'gree-quarter.png')
    expect(candles.locator('.move-pct')).to_have_text('-46.62%')
    page.get_by_text('评分拆解',exact=True).click()
    detail=page.locator('.detail')
    expect(detail.locator('.moat-item')).to_have_count(4)
    expect(detail).not_to_contain_text('→')
    evidence={e['dimension']:e for e in gree['moat_dimensions']}
    for i,(label,weight,_,key) in zip(MODEL['factor_ids'],MODEL['factors']):
        if key not in evidence:
            continue
        item=evidence[key]
        heading=detail.get_by_text(label,exact=True)
        expect(heading).to_have_count(1)
        card=detail.locator('.moat-item').filter(has=page.get_by_text(label,exact=True))
        expect(card.locator('summary .evidence-grade')).to_have_text(item['grade']+' 级')
        expect(card.locator('summary b')).to_have_text(f"{gree['factor'+str(i)]:.2f}")
        expect(card.locator('summary small')).to_have_text(f"{weight}%")
        assert len(re.findall(r'\d+\.\d{2}',card.locator('summary').inner_text()))==1
        card.locator('summary').click()
        expect(card.locator('.evidence-note')).to_be_visible()
        expect(card.locator('.evidence-note')).to_contain_text(item['fact'])
        expect(card.locator('a')).to_have_attribute('href',item['url'])
        card.locator('summary').click()
    detail.locator('.moat-item').nth(1).locator('summary').click()
    detail.evaluate('el=>el.scrollTop=el.scrollHeight')
    detail.screenshot(path=CACHE/'gree-score.png')
    search.fill('601318')
    page.get_by_label('加入自选').click()
    page.get_by_text('评分拆解',exact=True).click()
    pingan = STOCKS['601318.SH']
    cards=page.locator('.detail .moat-item')
    expect(cards).to_have_count(4)
    expect(cards.locator('.evidence-note').nth(1)).not_to_be_visible()
    cards.first.locator('summary').click()
    item=pingan['moat_dimensions'][0]
    expect(cards.first).to_contain_text(item['fact'])
    expect(cards.first.locator('a')).to_have_attribute('href',item['url'])
    cards.first.scroll_into_view_if_needed()
    page.screenshot(path=CACHE/'moat.png')
    if pingan['eligible'] and not pingan['selected']:
        expect(page.locator('.detail .why')).to_contain_text(f"行业第 {pingan['rank']} 名，超出行业名额")
    scroll_top=page.locator('.detail').evaluate('el=>{ el.scrollTop=118; return el.scrollTop }')
    assert scroll_top > 0
    with page.expect_response('**/api/model') as response:
        page.get_by_label('重新载入快照').click()
    assert response.value.status==304
    expect(page.get_by_role('status')).to_have_text('快照没有变化')
    expect(page.locator('.tabs .active')).to_have_text('评分拆解')
    expect(search).to_have_value('601318')
    assert page.locator('.detail').evaluate('el=>el.scrollTop')==scroll_top
    page.locator('.compare-button').click()
    dialog=page.get_by_role('dialog')
    expect(dialog).to_be_visible()
    expect(dialog.locator('thead th')).to_have_count(3)
    expect(dialog).not_to_contain_text(re.compile('每股股息|每股净资产|每股经营现金流|中值空间|红利质量|财报期|披露日'))
    expect(dialog.locator('tbody th').filter(has_text='中性价空间')).to_have_count(1)
    compare_stocks=sorted((expressway, STOCKS['601318.SH']),key=lambda s:s['full_rank'])
    for i,stock in enumerate(compare_stocks):
        expect(dialog.locator('thead th').nth(i+1)).to_contain_text(stock['name'])
        expect(dialog.get_by_role('row',name='中性价 ',exact=False).first.locator('td').nth(i)).to_have_text(f"{stock['val_central_final']:,.2f}")
    page.screenshot(path=CACHE/'comparison.png')
    page.set_viewport_size({'width':360,'height':840})
    assert dialog.evaluate('el=>el.getBoundingClientRect().width<=innerWidth')
    page.screenshot(path=CACHE/'comparison-mobile.png')
    page.keyboard.press('Escape')
    expect(dialog).not_to_be_visible()
    page.set_viewport_size({'width':1440,'height':940})
    search.fill('')
    page.locator('.scopes button').nth(1).click()
    check_board('样本池排名',[(s,s['full_rank']) for s in compare_stocks])
    rows.first.locator('.name').click()
    page.get_by_label('移出自选').click()
    check_board('样本池排名',[(compare_stocks[1],compare_stocks[1]['full_rank'])])
    page.locator('.scopes button').nth(1).click()
    expect(rows).to_have_count(1)
    page.get_by_label('移出自选').click()
    expect(rows).to_have_count(0)
    page.get_by_text('查看样本池').click()
    page.get_by_role('combobox').select_option(label='银行')
    expect(rows).to_have_count(sum(s['sector']=='银行' for s in STOCKS.values()))
    page.locator('nav button').nth(1).click()
    expect(rows).to_have_count(len({s['sector'] for s in STOCKS.values()}))
    rows.first.locator('button').click()
    expect(page.get_by_role('combobox')).not_to_have_value('')
    page.locator('nav button').first.click()
    expect(page.locator('.scopes .active')).to_have_text('研究池')
    expect(page.locator('.scopes button')).to_have_text(['研究池','自选','样本池'])
    expect(page.locator('.report-period')).to_contain_text(first['period'])
    page.get_by_text('红利与风险',exact=True).click()
    expect(page.locator('.detail')).to_contain_text(first['dividend_quality_label'])
    if first.get('dividend_window'):
        expect(page.locator('.detail')).to_contain_text('、'.join(map(str, first['dividend_window'])))
    page.locator('nav button').nth(2).click()
    expect(page.locator('.report')).to_contain_text('7 倍及以上加 3 分')
    expect(page.locator('.rule')).to_have_count(len(MODEL['factors']))
    expect(page.locator('.rule').nth(5)).to_contain_text('红利质量')
    with page.expect_download() as download:
        page.get_by_label('下载工作簿').click()
    assert download.value.path().read_bytes()==(ROOT/'投资优先级与估值模型.xlsx').read_bytes()
    page.locator('nav button').first.click()
    page.set_viewport_size({'width':390,'height':844})
    page.mouse.move(0,0)
    expect(page.locator('.feedback')).to_have_count(0)
    page.screenshot(path=CACHE/'mobile.png')
    assert page.locator('.list .scroll').evaluate('el=>el.scrollWidth>el.clientWidth')
    edit.click()
    assert editor.evaluate('el=>el.scrollWidth<=el.clientWidth')
    page.screenshot(path=CACHE/'mobile-columns.png')
    editor.get_by_text('取消').click()
    rows.first.locator('.name').click()
    expect(page.locator('.detail')).to_be_visible()
    expect(candles.locator('.plot')).to_be_visible()
    assert page.locator('.detail').evaluate('el=>el.scrollWidth<=el.clientWidth')
    check_marks()
    page.screenshot(path=CACHE/'mobile-detail.png')
    candles.get_by_role('button',name='季K').click()
    candles.get_by_role('button',name='成交额').click()
    expect(candles.locator('.activity .total')).to_contain_text('亿元')
    candles.get_by_role('button',name='BIAS').click()
    expect(candles.locator('.technical .readings')).to_contain_text('BIAS6')
    expect(candles.locator('.plot')).to_have_attribute('aria-label',re.compile('季K'))
    page.get_by_text('评分拆解',exact=True).click()
    detail.locator('.moat-item summary').first.click()
    expect(detail.locator('.evidence-note').first).to_be_visible()
    assert detail.evaluate('el=>el.scrollWidth<=el.clientWidth')
    detail.screenshot(path=CACHE/'mobile-moat.png')
    page.get_by_text('估值分析',exact=True).click()
    page.get_by_label('返回榜单').click()
    expect(page.locator('.detail')).not_to_be_visible()
    with page.expect_response('**/api/model') as new_response:
        page.get_by_label('重新载入快照').click()
    assert new_response.value.status==304
    # Removing the last star must also close the mobile sheet. Opening the full list should not reopen it.
    rows.first.locator('.name').click()
    page.get_by_label('加入自选').click()
    page.get_by_label('返回榜单').click()
    page.locator('.scopes button').nth(1).click()
    rows.first.locator('.name').click()
    page.get_by_label('移出自选').click()
    expect(rows).to_have_count(0)
    page.get_by_text('查看样本池').click()
    expect(page.locator('.detail')).not_to_be_visible()
    # A held company must be masked even if a stale price was sent by the server.
    payload=page.request.get(url.rstrip('/')+'/api/model').json()
    held=next(s for s in payload['stocks'] if s['code']==first['code'])
    held.update(publication_hold='股本待核', period_status='沿用上期', val_central_final=98765,
                val_note='隐藏价格提示', eligibility_reasons=['股本待核'], rank=None, eligible=False)
    page.route('**/api/model', lambda route:route.fulfill(json=payload))
    page.get_by_label('重新载入快照').click()
    row=rows.filter(has_text=held['name']).first
    expect(row.locator('[data-column=name]')).to_contain_text('暂停估值')
    expect(row.locator('td[data-column=val_central_final]')).to_have_text('—')
    row.locator('.name').click()
    expect(page.locator('.price-scale')).to_have_count(0)
    expect(page.locator('.publication-hold')).to_contain_text('股本待核')
    expect(page.locator('.report-period')).to_contain_text('沿用上期')
    expect(page.locator('.detail')).not_to_contain_text('隐藏价格提示')
    expect(page.locator('.prices')).not_to_contain_text('中性价')
    expect(page.locator('.rank-summary span')).to_have_count(1)
    page.get_by_label('返回榜单').click()
    page.unroute('**/api/model')
    # Simulate broken JSON from the server without changing the published snapshot.
    page.route('**/api/model', lambda route:route.fulfill(status=200,content_type='application/json',body='{'))
    page.get_by_label('重新载入快照').click()
    expect(page.get_by_role('alert')).to_contain_text('当前保留上次载入的数据')
    expect(rows).to_have_count(len(MODEL['stocks']))
    page.unroute('**/api/model')
    page.get_by_role('button',name='重试').click()
    expect(page.get_by_role('alert')).not_to_be_visible()
    # 除权参考错日不阻塞看板。不能回退为直接比较未换算的收盘价。
    page.route('**/api/ex-rights',lambda route:route.fulfill(json={'asof':'2000-01-01','rows':{}}))
    page.reload(wait_until='networkidle')
    rows.first.locator('.name').click()
    expect(candles.locator('.move-pct')).to_have_text('—')
    expect(candles.locator('.ohlc')).to_contain_text(f"收 {first['price']:,.2f}")
    check_marks()
    page.unroute('**/api/ex-rights')
    # Older chart responses must never be shown alongside a different valuation day.
    page.route('**/api/kline/*',lambda route:route.fulfill(json=dict(code=first['code'],
               bars=[['2001-01-02',1,1,1,1,100]])))
    page.reload(wait_until='networkidle')
    rows.first.locator('.name').click()
    expect(candles).to_contain_text('暂无与估值日匹配的日线')
    expect(page.locator('.chart')).to_have_count(0)
    expect(page.locator('.prices')).to_contain_text(f"{first['price']:,.2f}")
    page.unroute('**/api/kline/*')
    candles.get_by_role('button',name='重试').click()
    expect(candles.locator('.plot')).to_be_visible()
    page.get_by_label('返回榜单').click()
    # The browser tests never start a live crawl. Exercise both controls against fixture job responses.
    panel=page.get_by_role('region',name='数据更新')
    market=panel.get_by_role('button',name='刷新收盘价')
    reports=panel.get_by_role('button',name='更新全部财报')
    if page.get_by_label('收起更新结果').count():
        page.get_by_label('收起更新结果').click()
    page.set_viewport_size({'width':375,'height':820})
    page.evaluate('window.EventSource = undefined')
    requests_seen=[]
    epoch = int(time.time()*1000)
    def update_reply(route):
        req=route.request
        if req.method=='POST':
            assert req.headers['x-valuation-update']=='1'
            if '/cancel?' in req.url:
                assert req.url.endswith('?startedAt='+str(epoch+3))
                requests_seen.append('cancel')
                route.fulfill(status=202,json=dict(kind='reports',state='cancelling',message='正在终止',
                                                    startedAt=epoch+3,percent=43))
                return
            requests_seen.append(req.url.split('/')[-1])
            route.fulfill(status=202,json=dict(kind=requests_seen[-1],state='running',message='核对数据',
                                              startedAt=epoch+len(requests_seen),percent=43))
        elif requests_seen[-1]=='cancel':
            route.fulfill(json=dict(kind='reports',state='cancelled',message='已终止',startedAt=epoch+3,percent=43))
        else:
            route.fulfill(json=dict(kind=requests_seen[-1],state='success',message='完成验证',
                                    startedAt=epoch+len(requests_seen),percent=100))
    page.route(re.compile(r'/api/updates(?:/(?:market|reports|cancel\?startedAt=\d+))?$'),update_reply)
    with page.expect_response('**/api/model') as after:
        market.click()
        expect(panel).to_contain_text('43%')
        expect(reports).to_be_disabled()
    assert after.value.status==304
    expect(panel).to_contain_text('完成验证')
    reports.click()
    expect(market).to_be_disabled()
    expect(panel).to_contain_text('完成验证')
    reports.click()
    expect(panel.get_by_role('button',name='暂停并终止')).to_be_visible()
    assert page.evaluate('document.body.scrollWidth<=innerWidth')
    page.screenshot(path=CACHE/'mobile-updating.png')
    panel.get_by_role('button',name='暂停并终止').click()
    expect(panel).to_contain_text('已终止')
    expect(reports).to_be_enabled()
    assert requests_seen==['market','reports','reports','cancel']
    assert not errors,errors
    browser.close()
    print('Desktop/mobile OK')
