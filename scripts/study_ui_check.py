"""Integration check of the read-only study tab with a throwaway notebook."""
import json
from pathlib import Path
import tempfile
import time
from browser_check import ROOT,isolated_server
from digitalhuman.store import Store
from digitalhuman import affect
from digitalhuman.threads import Moment
from playwright.sync_api import sync_playwright,expect

def run():
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/"test.db"
        store=Store(path)
        now=time.time()
        with store.db:
            moment=Moment(felt={"感激":.94,"害羞":.54,"好奇":.38},aims={"表达":.7,"保留":.6})
            store.db.execute("INSERT INTO affect_event(at,cue,ref) VALUES (?,'appraisal',?)",
                             (now,json.dumps(affect.frame(moment,now))))
            for n,info in enumerate((
                dict(excerpt="月球绕地球运行时，阳光照亮的部分和地球上看到的部分会发生变化。",problem="月球绕____运行。",title="月相 · 天文资料",url="https://example.org/source",interest="我想看看月亮的形状为什么会变。"),
                dict(problem="输入整数序列 xs，求最大温差。没有读数就返回 0。",title="温差",answer="max(xs)-min(xs) if xs else 0",feedback="5 组输入都算对了。",interest="我想知道该怎么处理没有读数的一天。",url="https://docs.python.org/zh-cn/3/tutorial/",previous=dict(problem="最高与最低温度相差多少？",feedback="没有考虑空序列。",answer="max(xs)-min(xs)")),
                dict(problem="练习 <x-test>",title="安全显示",answer="m < 3",url="javascript:alert(2)",feedback="输入 m = 5，返回 False。")
            )):
                store.db.execute("INSERT INTO study_entry(kind,field,topic,at,due,tries,streak,info) VALUES (?,?,?,?,?,?,?,?)",
                     ("编程" if n else "阅读","Python 编程" if n else "天文",("月相变化","Python · 温差","Python · 比较")[n],1771400000+(3-n)*1800,1881400000,(0,2,1)[n],int(n==1),json.dumps(info)))
        store.close()
        with isolated_server(path,test_controls=False,clock=lambda:now) as url, sync_playwright() as p:
            browser=p.chromium.launch(headless=True,args=["--disable-gpu","--disable-webgl"])
            try:
                for width,height in [(1360,850),(375,812)]:
                    errors=[]
                    page=browser.new_page(viewport={"width":width,"height":height})
                    page.on("pageerror",lambda exc:errors.append(str(exc)))
                    page.set_default_timeout(11000)
                    page.goto(url,wait_until="networkidle")
                    page.locator('#day').click()
                    page.locator('[data-do="day:study"]').click()
                    expect(page.locator(".study-entry")).to_have_count(3)
                    assert page.locator(".study-entry a").count()==2
                    assert page.locator("x-test").count()==0
                    page.locator(".study-entry summary").click()
                    expect(page.locator(".study-entry details")).to_contain_text("没有考虑空序列")
                    box=page.locator("#detail")
                    assert box.evaluate("el=>el.scrollWidth<=el.clientWidth+2")
                    assert not errors,errors
                    page.screenshot(path=ROOT/"var"/f"study-{width}.jpg",quality=88)
                    page.click("#close")
                    if page.locator("#showPanel").is_visible():
                        page.click("#showPanel")
                    page.locator(".emotion").click()
                    expect(page.locator(".feeling-word").first).to_have_text("感激不尽")
                    expect(page.locator('.feel-pair [aria-label="害羞"]')).to_have_attribute(
                        "aria-valuetext","挺害羞，第4档，共六档")
                    assert box.evaluate("el=>el.scrollWidth<=el.clientWidth+2")
                    assert not errors,errors
                    page.screenshot(path=ROOT/"var"/f"mood-{width}.jpg",quality=88)
                    print("PASS",width)
                    page.close()
            finally:
                browser.close()
if __name__=="__main__":run()
