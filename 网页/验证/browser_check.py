"""Playwright smoke and interaction benchmark against the local Spring service."""
import os
import statistics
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
    rows=page.locator('tbody tr')
    expect(rows).to_have_count(len(MODEL['stocks']))
    first=min(STOCKS.values(),key=lambda s:s['full_rank'])
    expect(page.locator('.company h2')).to_have_text(first['name'])
    page.screenshot(path=CACHE/'desktop.png')
    for w in (1280,1140,1024,768,390,360):
        page.set_viewport_size({'width':w,'height':844})
        assert page.evaluate('document.body.scrollWidth <= innerWidth'),w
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
    expect(page.locator('.chart')).to_be_visible()
    page.get_by_role('button',name='10年',exact=True).click()
    expect(page.locator('.period .active')).to_have_text('10年')
    page.get_by_text('评分拆解',exact=True).click()
    expect(page.locator('.factor')).to_have_count(len(MODEL['factors']))
    page.locator('.scopes button').nth(1).click()
    expect(rows).to_have_count(sum(s['selected'] for s in STOCKS.values()))
    page.locator('.scopes button').first.click()
    page.locator('.legend button').first.click()
    expect(rows).to_have_count(sum(s['price_status']=='低于区间' for s in STOCKS.values()))
    page.locator('.filter-tag button').click()
    page.locator('th button').nth(5).click()
    expect(rows.first.locator('.name')).to_have_text(max(STOCKS.values(),key=lambda s:s['fair_gap'])['name'])
    search=page.get_by_label('搜索企业')
    search.fill('601298')
    expect(rows).to_have_count(1)
    expect(page.locator('.company h2')).to_have_text('青岛港')
    expect(page.locator('.detail')).to_contain_text('3.06%')
    page.get_by_label('加入自选').click()
    page.reload(wait_until='networkidle')
    page.locator('.scopes button').nth(2).click()
    expect(rows).to_have_count(1)
    expect(page.locator('.company h2')).to_have_text('青岛港')
    page.get_by_label('移出自选').click()
    expect(rows).to_have_count(0)
    page.get_by_text('查看全部企业').click()
    page.get_by_role('combobox').select_option(label='银行')
    expect(rows).to_have_count(sum(s['sector']=='银行' for s in STOCKS.values()))
    page.locator('nav button').nth(1).click()
    expect(rows).to_have_count(17)
    rows.first.locator('button').click()
    expect(page.get_by_role('combobox')).not_to_have_value('')
    page.locator('nav button').nth(2).click()
    search.fill('宇通客车')
    expect(page.locator('.detail')).to_contain_text('未达标')
    expect(page.locator('.detail')).to_contain_text('已入选')
    page.locator('nav button').nth(3).click()
    expect(page.locator('.rule')).to_have_count(14)
    with page.expect_download() as download:
        page.get_by_label('下载工作簿').click()
    assert download.value.path().read_bytes()==(ROOT/'投资优先级与估值模型.xlsx').read_bytes()
    page.locator('nav button').first.click()
    page.set_viewport_size({'width':390,'height':844})
    page.screenshot(path=CACHE/'mobile.png')
    assert page.locator('.scroll').evaluate('el=>el.scrollWidth<=el.clientWidth')
    rows.first.locator('.name').click()
    expect(page.locator('.detail')).to_be_visible()
    page.screenshot(path=CACHE/'mobile-detail.png')
    page.get_by_label('返回榜单').click()
    expect(page.locator('.detail')).not_to_be_visible()
    with page.expect_response('**/api/model') as new_response:
        page.get_by_label('重新载入快照').click()
    assert new_response.value.ok or new_response.value.status==304
    assert not errors,errors
    browser.close()
    print('Desktop/mobile OK')
