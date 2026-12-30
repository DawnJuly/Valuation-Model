"""Measure completion notice delay on localhost. The isolated task emits timestamps and never goes online."""
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from context import CACHE, DATA, WEB
from playwright.sync_api import sync_playwright

fixture = """import time
from pathlib import Path
delay=float(Path('delay.txt').read_text())
time.sleep(delay)
print('@@43|step-' + str(time.time_ns() // 1000000),flush=True)
time.sleep(1.6)
print('@@100|done-' + str(time.time_ns() // 1000000))
"""


def compare(url, root):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome',headless=True)
        page = browser.new_page()
        page.goto(url,wait_until='networkidle')
        pairs = []
        for delay in [.15,.35,.55,.75,.95,1.15]:
            (root/'delay.txt').write_text(str(delay))
            result = page.evaluate("""async () => {
                const status = document.querySelector('.state')
                const previous = status.textContent
                let step, stepLag
                const pushed = new Promise(resolve => {
                    const watch = new MutationObserver(() => {
                        const text = status.textContent
                        if (!step && text.includes('step-')) {
                            step = Number(status.querySelector('.info span').textContent.slice(5))
                            stepLag = Date.now()-step
                        }
                        if(text!==previous && text.includes('done-')) {
                            const stamp = Number(/done-(\\d+)/.exec(text)[1])
                            watch.disconnect()
                            resolve([stamp, Date.now()-stamp])
                        }
                    })
                    watch.observe(status, {subtree:true,childList:true,characterData:true})
                })
                const response = new Promise(resolve => {
                    const real = window.fetch
                    window.fetch = async (...args) => {
                        const r = await real(...args)
                        if (args[0].endsWith('/reports')) {
                            window.fetch = real
                            resolve()
                        }
                        return r
                    }
                })
                document.querySelector('.actions button:last-child').click()
                await response
                let j, progressLag
                do {
                    await new Promise(r=>setTimeout(r,1600))
                    j = await (await fetch('/api/updates',{cache:'no-store'})).json()
                    if (j.message.startsWith('step-') && progressLag===undefined)
                        progressLag=Date.now()-Number(j.message.slice(5))
                } while (j.state === 'running')
                if (j.state !== 'success') throw Error(j.message)
                const polled = Date.now()
                const [stamp, lag] = await Promise.race([pushed, new Promise((_,reject)=>
                    setTimeout(()=>reject(Error('no completion notice')),4000))])
                if (j.message !== 'done-'+stamp) throw Error('different tasks')
                return [polled-stamp,lag,progressLag,stepLag]
            }""")
            pairs.append(result)
        browser.close()
    for label,offset in [('任务结束',0),('进度变化',2)]:
        observations=[r[offset:offset+2] for r in pairs if None not in r[offset:offset+2]]
        assert len(observations)>=4 and all(min(o)>=0 for o in observations), observations
        a,b=map(statistics.median,zip(*observations))
        print(label,'轮询收到结果、推送写入页面的延迟（毫秒）',observations)
        print('中位数',a,b,'比值',round(a/b,2) if b>0 else '低于时钟分辨率')


if __name__ == '__main__':
    jar = Path(os.environ.get('VALUATION_JAR',WEB/'构建产物/valuation.jar')).resolve(strict=True)
    java = Path(os.environ['JAVA_HOME'])/'bin/java' if os.getenv('JAVA_HOME') else 'java'
    with TemporaryDirectory(dir=CACHE) as folder:
        root=Path(folder)
        model=root/'模型/数据/model.json'
        model.parent.mkdir(parents=True)
        shutil.copyfile(DATA/'model.json',model)
        script=root/'采集/代码/dashboard_update.py'
        script.parent.mkdir(parents=True)
        script.write_text(fixture,encoding='utf8')
        log=root/'service.log'
        with log.open('wb') as output, subprocess.Popen(
                [java,'-Dfile.encoding=UTF-8','-jar',jar,'--server.port=0',
                 f'--valuation.root={root}',f'--valuation.python={sys.executable}'],
                cwd=root,stdout=output,stderr=subprocess.STDOUT) as process:
            try:
                deadline=time.monotonic()+60
                while process.poll() is None and time.monotonic()<deadline:
                    match=re.search(r'Tomcat started on port (\d+)',log.read_text(encoding='utf8',errors='replace'))
                    if match:
                        compare(f'http://127.0.0.1:{match[1]}/',root)
                        break
                    time.sleep(.15)
                else:
                    raise RuntimeError(log.read_text(encoding='utf8',errors='replace')[-800:])
            finally:
                process.terminate()
                try:
                    process.wait(10)
                except subprocess.TimeoutExpired:
                    process.kill()
