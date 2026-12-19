"""End-to-end checks of the everyday UI with no director routes and no real data."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from browser_check import ROOT,isolated_server
from playwright.sync_api import sync_playwright, expect

from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.threads import Moment


def sample(db):
    now=time.time()
    b=Brain(Config(db=db,model=""),lambda:now)
    b.s["home"].update(next_move=now+240,next_plan=now+240)
    b.living.step("tea",now-130,"self")
    b.living.effect(now-120)
    b.s["phone"]["notes"].append(dict(id="BV1a23456xyz",title="测试样例 · 雨",topic="雨后的气味",
        at=now-95,url="https://www.bilibili.com/video/BV1a23456xyz/",question="大雨小雨的气味一样吗？",
        quote="用来核对界面的测试摘录",app="bili",parent="",focus="",status="read"))
    b.s["phone"]["notes"].append(dict(id="pp12345678",title="测试样例 · 说法",topic="网络热梗",
        at=now-96,published="2024-07-01",term="灵光一闪",occasion="惊喜",app="culture",
        url="https://www.thepaper.cn/newsDetail_forward_12345678",question="这种说法是怎么流行起来的？",
        quote="这个词用来形容突然有了一个好点子。",parent="",focus="",status="read"))
    b.experience.add(b.s,now-95,"read",ref="BV1a23456xyz")
    with b.store.db:
        mid=b.store.append(now-3,0,"user","测试中提到了加班","text")
        b.experience.register(b.s,now-2,Moment(feeling="担心",strength=.61,
            felt={"心疼":.68,"牵挂":.53,"委屈":.38},
            aims={"陪伴":.77,"设限":.38,"了解":.51}),mid)
        b.correspondence.add("wechat","周末","最近怎么样，周末有去看那场展吗？")
        b.correspondence.add("moments","一小片光","今天把最亮的一抹金色放在了纸的角落。")
    b.close()


def check(url,channel):
    out=ROOT/"var"/"observer"
    out.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel=None if channel=="shell" else channel,
            args=["--disable-webgl","--disable-gpu","--autoplay-policy=no-user-gesture-required"])
        page=browser.new_page(viewport={"width":1440,"height":900},locale="zh-CN")
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("console",lambda m:errors.append(m.text) if m.type=="error" else None)
        calls=[]
        page.on("request",lambda request:calls.append(request.url.split("/api/")[-1]) if "/api/" in request.url else None)
        page.set_default_timeout(8000)
        page.goto(url,wait_until="networkidle")
        def state():
            return page.request.get(url+"/api/state").json()
        def shot(label):
            page.wait_for_timeout(200)
            assert not errors, errors
            bad=page.locator('[data-do^="home:"],[data-do^="wish:"],[data-do^="note:"],[data-do^="fb-"],[data-do^="pose-"],[data-do="read-now"],[data-do="write"],#teach')
            assert not bad.count()
            assert page.evaluate("""()=> [...document.querySelectorAll('#detail,.studio,.cell-screen,.phone-side,.day-head')].every(
                el=>el.clientWidth===0||el.scrollWidth<=el.clientWidth+1 && el.getBoundingClientRect().right<=innerWidth+1)"""),label
            page.screenshot(path=out/(label+".jpg"),quality=92)
        expect(page.locator("#connection")).to_contain_text("Flash 在线")
        assert not state()["state"]["test_controls"]
        page.click('[data-tab="tasks"]')
        expect(page.locator('[data-open="task"]')).to_be_hidden()
        page.click('[data-tab="present"]')
        page.fill("#input","嗯。")
        page.press("#input","Enter")
        expect(page.locator("#speaker-name")).to_have_text("你")
        expect(page.locator("#subtitle")).to_have_text("嗯。")
        expect(page.locator("#interrupt")).to_be_hidden()
        assert state()["choice"]=="留白" and len(state()["messages"])==1
        shot("留白")
        page.click(".emotion")
        expect(page.locator(".feeling-today")).to_be_visible()
        expect(page.locator(".feel-pair")).to_contain_text("心疼")
        expect(page.locator(".feel-pair")).to_contain_text("陪你待会儿")
        shot("心境")
        page.set_viewport_size({"width":370,"height":824})
        shot("心境窄屏")
        page.set_viewport_size({"width":1440,"height":900})
        page.click("#close")
        page.click("#performance")
        expect(page.locator(".tone-lab button")).to_have_count(14)
        page.click('[data-do="dynamics-vivid"]')
        expect(page.locator('[data-do="dynamics-vivid"]')).to_have_class("chip active")
        page.click('[data-do="sample-好奇"]')
        page.wait_for_timeout(700)
        assert any("voice" in url for url in calls)
        shot("声音")
        with page.expect_request("**/api/voice/stream") as req:
            page.click('[data-do="cadence-rethink"]')
        spec=req.value.post_data_json
        assert spec["text"][spec["hold"]]=="气" and spec["beat"]["resume"]=="难过"
        assert spec["text"][spec["beat"]["cut"]:].startswith("不对")
        page.wait_for_timeout(390)
        assert len(state()["messages"])==1
        page.click("#close")
        page.click(".weather")
        assert not page.locator('[data-do="rain"],[data-do="lamp"],[data-do="knock"]').count()
        shot("实景")
        page.click("#close")
        page.click("#day")
        def do(key):
            page.locator('#drawer [data-do="'+key+'"]').first.click()
        for w,h in [(1440,900),(390,844),(360,750)]:
            page.set_viewport_size({"width":w,"height":h})
            do("day:phone")
            expect(page.locator(".reading-note")).to_have_count(2)
            expect(page.locator("#drawer .reading-filters button")).to_have_count(6)
            expect(page.get_by_role("button",name="微信草稿",exact=True)).to_be_visible()
            expect(page.locator("#drawer .phone-offline")).to_contain_text("未连接专用安卓")
            do("desk:wechat")
            expect(page.locator(".post-state")).to_have_text("手机待确认")
            shot(f"微信{w}")
            do("desk:")
            do("desk:moments")
            expect(page.locator(".post-state")).to_have_text("手机待确认")
            shot(f"朋友圈{w}")
            do("desk:")
            expect(page.locator("#drawer .record-grid button")).to_have_count(10)
            expect(page.locator("#drawer .reading-filters")).to_contain_text("新华")
            expect(page.locator("#drawer .reading-filters")).to_contain_text("澎湃")
            shot(f"阅读{w}")
            do("archive:bili")
            expect(page.locator(".reading-note")).to_have_count(1)
            do("archive:zhihu")
            expect(page.locator(".reading-note")).to_have_count(0)
            do("archive:culture")
            expect(page.locator(".reading-note")).to_contain_text("往期")
            expect(page.locator(".reading-note")).to_contain_text("2024-07-01")
            do("archive:news")
            expect(page.locator(".reading-note")).to_have_count(0)
            do("archive:")
            expect(page.locator(".reading-note")).to_have_count(2)
            for key in ("room","works","life"):
                do("day:"+key)
                shot(f"{key}{w}")
        page.click("#close")
        page.click('[data-open="settings"][data-icon="settings"]')
        do("recovery")
        expect(page.locator(".vault-state")).to_be_visible()
        if page.locator('[data-do="make-copy"]').count():
            with page.expect_response("**/api/memory/vault") as response:
                do("make-copy")
            assert response.value.ok and response.value.json()["copies"]>=2
        shot("记忆备份")
        do("settings")
        do("handset")
        expect(page.locator("#drawer-title")).to_have_text("专用手机")
        shot("专用手机")
        assert not any(x.startswith("handset/pair") for x in calls)
        page.click("#close")
        assert not set(calls)&{"phone/read","home/action","home/wish","feedback","phone/feedback","journal","tasks"}
        assert not errors,errors
        assert not state()["state"]["phone"]["attempts"]
        browser.close()
        print("PASS observer UI, silence, voice preview, room & reading history, widths 1440 / 390 / 360")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--browser",default="shell")
    opt=parser.parse_args()
    with TemporaryDirectory() as folder:
        path=Path(folder)/"observer.db"
        sample(path)
        with isolated_server(path,test_controls=False) as url:
            check(url,opt.browser)
