"""Headless Chrome load and interaction benchmark for the local dashboard.

Measures browser-side milestones only (no server restart): cold context load,
warm reload, and event-to-DOM / event-to-next-paint latency for common actions.
Run against a live service, e.g.:
  python -X utf8 -B 网页/验证/web_interaction_bench.py --url http://127.0.0.1:8765/ --json 网页/.cache/interaction.json
"""
import argparse
import json
import statistics
import urllib.request

from playwright.sync_api import sync_playwright

INIT = r"""
(() => {
  const bench = window.__bench = { rowsAt: null, detailAt: null, chartAt: null, longTasks: [] };
  try {
    new PerformanceObserver(list => {
      for (const e of list.getEntries()) bench.longTasks.push({ start: e.startTime, duration: e.duration });
    }).observe({ type: 'longtask', buffered: true });
  } catch {}
  try {
    new PerformanceObserver(list => {
      const entries = list.getEntries();
      bench.lcp = entries.at(-1)?.startTime ?? null;
    }).observe({ type: 'largest-contentful-paint', buffered: true });
  } catch {}
  const mark = () => {
    const now = performance.now();
    if (bench.rowsAt == null && document.querySelector('.list tbody tr')) bench.rowsAt = now;
    if (bench.detailAt == null && document.querySelector('.detail .company h2')) bench.detailAt = now;
    if (bench.chartAt == null && document.querySelector('.candles .plot rect')) bench.chartAt = now;
  };
  new MutationObserver(mark).observe(document, { childList: true, subtree: true, attributes: true });
})();
"""

MEASURE = r"""
([triggerSrc, doneSrc, timeout]) => new Promise(resolve => {
  const trigger = new Function(triggerSrc);
  const done = new Function('return (' + doneSrc + ')')();
  const start = performance.now();
  let domAt = null;
  const ok = () => { try { return !!done(); } catch { return false; } };
  const observer = new MutationObserver(() => { if (domAt == null && ok()) domAt = performance.now() - start; });
  observer.observe(document.body, { childList: true, subtree: true, attributes: true, characterData: true });
  trigger();
  let finished = false;
  const finish = () => {
    if (finished) return;
    finished = true;
    observer.disconnect();
    const paintAt = performance.now() - start;
    resolve({ dom: domAt, paint: paintAt });
  };
  const tick = () => {
    if (finished) return;
    if (domAt == null && ok()) domAt = performance.now() - start;
    if (domAt != null) requestAnimationFrame(() => requestAnimationFrame(finish));
    else if (performance.now() - start > timeout) finish();
    else requestAnimationFrame(tick);
  };
  tick();
})
"""

SNAPSHOT = r"""
() => {
  const b = window.__bench || {};
  const nav = performance.getEntriesByType('navigation')[0] || {};
  const paint = Object.fromEntries(performance.getEntriesByType('paint').map(e => [e.name, e.startTime]));
  const pick = prefix => performance.getEntriesByType('resource').filter(e => e.name.includes(prefix));
  const brief = e => ({ name: e.name.replace(location.origin, ''), start: e.startTime, end: e.responseEnd,
    duration: e.duration, transfer: e.transferSize, encoded: e.encodedBodySize, decoded: e.decodedBodySize });
  const res = performance.getEntriesByType('resource').map(brief);
  const find = pred => res.find(pred) || null;
  return {
    fcp: paint['first-contentful-paint'] ?? null,
    lcp: b.lcp ?? null,
    rowsAt: b.rowsAt, detailAt: b.detailAt, chartAt: b.chartAt,
    dcl: nav.domContentLoadedEventEnd, load: nav.loadEventEnd, responseEnd: nav.responseEnd,
    longTasks: b.longTasks || [],
    html: { transfer: nav.transferSize, encoded: nav.encodedBodySize, decoded: nav.decodedBodySize, duration: nav.duration },
    model: find(r => r.name.includes('/api/model')),
    exrights: find(r => r.name.includes('/api/ex-rights')),
    kline: find(r => r.name.includes('/api/kline/')),
    updates: find(r => r.name.includes('/api/updates')),
    js: res.filter(r => r.name.endsWith('.js')),
    css: res.filter(r => r.name.endsWith('.css')),
  };
}
"""


def med(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 2) if values else None


def p95(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    return round(values[min(len(values) - 1, int(0.95 * len(values) + 0.999)) - 1], 2)


def load_once(page, url):
    page.goto(url, wait_until='load')
    page.wait_for_selector('.candles .plot rect', timeout=15000)
    page.wait_for_timeout(150)
    return page.evaluate(SNAPSHOT)


def wait_chart(page, name, price):
    page.wait_for_function(
        """([name, price]) => {
          const h = document.querySelector('.company h2');
          const plot = document.querySelector('.candles .plot');
          return h && h.textContent === name && plot && plot.getAttribute('aria-label').includes('收盘价 ' + price) && plot.querySelectorAll('rect').length > 0;
        }""",
        arg=[name, price], timeout=10000)
    page.wait_for_timeout(60)


def measure_action(page, trigger, done, timeout=2500):
    result = page.evaluate(MEASURE, [trigger, done, timeout])
    if result['dom'] is None:
        raise RuntimeError(f'action did not finish: {trigger}')
    page.wait_for_timeout(80)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--url', default='http://127.0.0.1:8765/')
    parser.add_argument('--load-runs', type=int, default=5)
    parser.add_argument('--warm-runs', type=int, default=5)
    parser.add_argument('--samples', type=int, default=9)
    parser.add_argument('--json')
    args = parser.parse_args()
    url = args.url

    with urllib.request.urlopen(url.rstrip('/') + '/api/model') as response:
        model = json.loads(response.read())
    period = sorted({s['period'] for s in model['stocks'] if s.get('period')})
    selected = sorted((s for s in model['stocks'] if s.get('selected')), key=lambda s: s['global_rank'])
    a, b = selected[0], selected[1]
    fmt = lambda n: f'{n:,.2f}'
    count_selected, count_all = len(selected), len(model['stocks'])
    search_stock = b
    report = {'url': url, 'asof': model['asof'], 'stocks': count_all, 'selected': count_selected,
              'period': period[0] if len(period) == 1 else period}

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome', headless=True)
        cold = []
        for _ in range(args.load_runs):
            context = browser.new_context(viewport={'width': 1440, 'height': 940})
            context.add_init_script(INIT)
            page = context.new_page()
            cold.append(load_once(page, url))
            context.close()
        report['cold'] = cold

        context = browser.new_context(viewport={'width': 1440, 'height': 940})
        context.add_init_script(INIT)
        page = context.new_page()
        load_once(page, url)
        warm = [load_once(page, url) for _ in range(args.warm_runs)]
        report['warm'] = warm

        # Keep the first two rows warm; the current chart and its next neighbour are prefetched.
        wait_chart(page, a['name'], fmt(a['price']))
        page.evaluate("""() => {
          window.__lat = async ([trigger, done, timeout]) => {
            const start = performance.now();
            let domAt = null;
            const ok = () => { try { return !!new Function('return (' + done + ')')(); } catch { return false; } };
            const obs = new MutationObserver(() => { if (domAt == null && ok()) domAt = performance.now() - start; });
            obs.observe(document.body, { childList: true, subtree: true, attributes: true, characterData: true });
            new Function(trigger)();
            await new Promise(resolve => {
              let finished = false;
              const finish = () => { if (finished) return; finished = true; obs.disconnect(); resolve(); };
              const tick = () => {
                if (finished) return;
                if (domAt == null && ok()) domAt = performance.now() - start;
                if (domAt != null) requestAnimationFrame(() => requestAnimationFrame(finish));
                else if (performance.now() - start > timeout) finish();
                else requestAnimationFrame(tick);
              };
              tick();
            });
            return { dom: domAt, paint: performance.now() - start };
          };
        }""")

        def action(trigger, done, timeout=2500):
            result = page.evaluate("([t,d,timeout]) => window.__lat([t,d,timeout])", [trigger, done, timeout])
            if result['dom'] is None:
                raise RuntimeError(f'action did not finish: {trigger}')
            page.wait_for_timeout(60)
            return result

        actions = {}
        def record(name, fn):
            samples = [fn() for _ in range(args.samples)]
            actions[name] = samples

        # 1) Switch company between the first two rows (both charts cached after the first cycle).
        def switch_company():
            target = b if (page.locator('.company h2').inner_text() == a['name']) else a
            other = a if target is b else b
            row_index = 1 if target is b else 0
            trigger = f"document.querySelectorAll('.list tbody tr .name')[{row_index}].click()"
            done = ("(() => { const h=document.querySelector('.company h2'); const p=document.querySelector('.candles .plot');"
                    f" return h && h.textContent==={json.dumps(target['name'])} && p && p.getAttribute('aria-label').includes('收盘价 {fmt(target['price'])}') && p.querySelectorAll('rect').length>0; }})()")
            return action(trigger, done)
        page.evaluate("document.querySelectorAll('.list tbody tr .name')[0].click()")
        wait_chart(page, a['name'], fmt(a['price']))
        record('company_switch', switch_company)

        # 2) Sort by market cap (descending, then ascending).
        def sort_market():
            current = page.locator('th[data-column=market]').get_attribute('aria-sort')
            expected = 'ascending' if current == 'descending' else 'descending'
            trigger = "document.querySelector('th[data-column=market] button').click()"
            done = f"document.querySelector('th[data-column=market]').getAttribute('aria-sort')==={json.dumps(expected)}"
            return action(trigger, done)
        record('sort_market', sort_market)
        page.wait_for_timeout(150)

        # 3) Search by code and clear.
        # Fill and clear are measured as one pair inside the page so both share the same clock.
        def search_pair():
            return page.evaluate("""async ([code, name]) => {
              const input=document.querySelector('input[type=search][aria-label="搜索企业"]');
              const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
              const wait = (done, timeout=2000) => new Promise(resolve => {
                const start=performance.now();
                const ok=()=>{ try { return !!done(); } catch { return false; } };
                if(ok()) return resolve({dom:0,paint:0});
                const obs=new MutationObserver(()=>{ if(ok()){ const dom=performance.now()-start; obs.disconnect(); requestAnimationFrame(()=>requestAnimationFrame(()=>resolve({dom,paint:performance.now()-start}))); } });
                obs.observe(document.body,{childList:true,subtree:true,attributes:true,characterData:true});
                setTimeout(()=>{ obs.disconnect(); resolve({dom:null,paint:null}); }, timeout);
              });
              setter.call(input, code); input.dispatchEvent(new Event('input',{bubbles:true}));
              const fill=await wait(()=>document.querySelectorAll('.list tbody tr').length===1 && document.querySelector('.list tbody tr .name')?.textContent.includes(name));
              await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
              setter.call(input,''); input.dispatchEvent(new Event('input',{bubbles:true}));
              const clear=await wait(()=>document.querySelectorAll('.list tbody tr').length>1 && document.querySelector('.company h2')?.textContent);
              await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
              return {fill, clear};
            }""", [search_stock['code'], search_stock['name']])
        search_samples = [search_pair() for _ in range(args.samples)]
        if any(s['fill']['dom'] is None or s['clear']['dom'] is None for s in search_samples):
            raise RuntimeError('search fill/clear did not finish')
        page.wait_for_timeout(100)
        actions['search_fill'] = [s['fill'] for s in search_samples]
        actions['search_clear'] = [s['clear'] for s in search_samples]

        # 4) Switch scope: sample pool and back.
        def scope_switch():
            current = page.locator('.scopes .active').inner_text()
            to_sample = current == '研究池'
            trigger = "document.querySelectorAll('.scopes button')[2].click()" if to_sample else "document.querySelectorAll('.scopes button')[0].click()"
            want = '样本池' if to_sample else '研究池'
            expected = count_all if to_sample else count_selected
            done = (f"document.querySelector('.scopes .active')?.textContent.trim().startsWith({json.dumps(want)})"
                    f" && document.querySelectorAll('.list tbody tr').length==={expected}")
            return action(trigger, done)
        record('scope_switch', scope_switch)

        # 5) Detail tab: score breakdown and back to valuation (K-line remounts).
        def detail_tab():
            current = page.locator('.tabs .active').inner_text()
            if current == '估值分析':
                trigger = "document.querySelectorAll('.tabs button')[1].click()"
                done = "document.querySelectorAll('.detail .factor').length>0 && document.querySelector('.tabs .active')?.textContent==='评分拆解'"
            else:
                trigger = "document.querySelectorAll('.tabs button')[0].click()"
                done = ("(() => { const p=document.querySelector('.candles .plot');"
                        " return document.querySelector('.tabs .active')?.textContent==='估值分析' && p && p.querySelectorAll('rect').length>0; })()")
            return action(trigger, done)
        record('detail_tab', detail_tab)
        # Odd sample counts leave the score tab active; restore the chart tab before timing K-line controls.
        if page.locator('.tabs .active').inner_text() != '估值分析':
            page.locator('.tabs button').nth(0).click()
            page.wait_for_selector('.candles .plot rect', timeout=5000)
            page.wait_for_timeout(80)

        # 6) K-line period and indicator switches.
        def period_switch():
            target = '周K' if page.locator('.candles .head-row .choices button[aria-pressed=true]').inner_text() == '日K' else '日K'
            trigger = f"[...document.querySelectorAll('.candles .head-row .choices button')].find(b=>b.textContent==={json.dumps(target)}).click()"
            done = ("(() => { const p=document.querySelector('.candles .plot');"
                    f" return p && p.getAttribute('aria-label').includes({json.dumps(target)}) && p.querySelectorAll('rect').length>0; }})()")
            return action(trigger, done)
        record('kline_period', period_switch)

        def indicator_switch():
            target = 'KDJ' if page.locator('.technical .choices button[aria-pressed=true]').inner_text() == 'MACD' else 'MACD'
            trigger = f"[...document.querySelectorAll('.technical .choices button')].find(b=>b.textContent==={json.dumps(target)}).click()"
            done = ("(() => { const p=document.querySelector('.technical .study-plot');"
                    f" return p && p.getAttribute('aria-label').startsWith({json.dumps(target)}) && document.querySelectorAll('.technical .readings span').length>0; }})()")
            return action(trigger, done)
        record('kline_indicator', indicator_switch)

        # 7) Page navigation: industry page and back to overview (K-line remounts).
        def page_switch():
            on_overview = page.locator('.list').count() > 0
            if on_overview:
                trigger = "[...document.querySelectorAll('nav button')].find(b=>b.textContent.includes('行业对比')).click()"
                done = "document.querySelector('.report h1')?.textContent==='行业对比'"
            else:
                trigger = "[...document.querySelectorAll('nav button')].find(b=>b.textContent.includes('估值总览')).click()"
                done = ("(() => { const p=document.querySelector('.candles .plot');"
                        " return document.querySelectorAll('.list tbody tr').length>0 && p && p.querySelectorAll('rect').length>0; })()")
            return action(trigger, done)
        record('page_switch', page_switch)
        # Odd sample counts can end on the industry report; return to the overview for the refresh step.
        if page.locator('.list').count() == 0:
            page.locator('nav button', has_text='估值总览').click()
            page.wait_for_selector('.list tbody tr', timeout=5000)
            page.wait_for_selector('.candles .plot rect', timeout=5000)
            page.wait_for_timeout(80)

        # 8) Reload snapshot (304) and wait for the chart to be usable again.
        def refresh():
            result = action(
                'document.querySelector(\'button[aria-label="重新载入快照"]\').click()',
                '(() => { const b=document.querySelector(\'button[aria-label="重新载入快照"]\'); return !b.disabled && document.querySelector(\'.feedback\')?.textContent===\'快照没有变化\'; })()')
            page.wait_for_selector('.candles .plot rect', timeout=5000)
            page.wait_for_timeout(120)
            return result
        record('refresh_304', refresh)

        report['actions'] = actions
        context.close()
        browser.close()

    summary = {}
    def add_load_group(name, rows):
        out = {
            'fcp': med([r['fcp'] for r in rows]),
            'lcp': med([r['lcp'] for r in rows]),
            'dcl': med([r['dcl'] for r in rows]),
            'load': med([r['load'] for r in rows]),
            'rows_ms': med([r['rowsAt'] for r in rows]),
            'detail_ms': med([r['detailAt'] for r in rows]),
            'chart_ms': med([r['chartAt'] for r in rows]),
            'longtasks': med([len(r['longTasks']) for r in rows]),
            'longtask_ms': med([sum(t['duration'] for t in r['longTasks']) for r in rows]),
            'longtask_max': med([max((t['duration'] for t in r['longTasks']), default=0) for r in rows]),
        }
        for key in ('model', 'exrights', 'kline', 'updates', 'js', 'css'):
            vals = []
            for r in rows:
                v = r[key]
                if isinstance(v, list):
                    vals.append(sum(x['encoded'] for x in v))
                elif v:
                    vals.append(v['encoded'])
            out[key + '_bytes'] = med(vals)
        out['model_duration'] = med([(r['model'] or {}).get('duration') for r in rows])
        out['kline_duration'] = med([(r['kline'] or {}).get('duration') for r in rows])
        summary[name] = out
        print(f"\n[{name}] n={len(rows)}")
        print('  FCP', out['fcp'], 'ms | LCP', out['lcp'], 'ms | rows', out['rows_ms'], '| detail', out['detail_ms'], '| chart', out['chart_ms'])
        print('  long tasks', out['longtasks'], 'total', out['longtask_ms'], 'ms | max', out['longtask_max'], 'ms')
        print('  model', out['model_duration'], 'ms /', out['model_bytes'], 'B | kline', out['kline_duration'], 'ms /', out['kline_bytes'], 'B | js', out['js_bytes'], 'B | css', out['css_bytes'], 'B')
    add_load_group('cold', cold)
    add_load_group('warm', warm)

    actions_summary = {}
    print('\n[interactions] event -> DOM update / next paint, ms (median, p95)')
    for name, samples in report['actions'].items():
        if name.startswith('search_'):
            dom = [s['dom'] for s in samples]
            paint = [s['paint'] for s in samples]
        else:
            dom = [s['dom'] for s in samples]
            paint = [s['paint'] for s in samples]
        entry = {'dom_median': med(dom), 'dom_p95': p95(dom), 'paint_median': med(paint), 'paint_p95': p95(paint),
                 'samples': len(samples)}
        actions_summary[name] = entry
        print(f"  {name:18s} {entry['dom_median']:7.2f} / {entry['paint_median']:7.2f}   p95 {entry['dom_p95']:7.2f} / {entry['paint_p95']:7.2f}")
    report['summary'] = {'load': summary, 'actions': actions_summary}
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print('\nJSON:', args.json)


if __name__ == '__main__':
    main()
