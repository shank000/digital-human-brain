"""Browser acceptance of the complete room, the screen mirror, works and account handoff.
Uses a fresh DB. Only --live touches DeepSeek. No site, user profile or device is opened."""
import argparse
import tempfile
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright, expect
from browser_check import isolated_server, ROOT


def check(url, channel, live):
    out=ROOT/"var"/("studio-live" if live else "studio-test")
    out.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel=None if channel=="shell" else channel,
            args=["--disable-webgl","--disable-gpu","--autoplay-policy=no-user-gesture-required"])
        pg=browser.new_page(viewport={"width":1360,"height":856},locale="zh-CN")
        errors=[]
        pg.on("pageerror",lambda e:errors.append(str(e)))
        pg.on("console",lambda m:errors.append(m.text) if m.type=="error" else None)
        pg.set_default_timeout(13000)
        pg.goto(url,wait_until="networkidle")
        expect(pg.locator("#connection")).to_contain_text("Flash 在线")
        def shot(file,delay=200):
            pg.wait_for_timeout(delay)
            pg.screenshot(path=out/(file+".jpg"),quality=94)
        def state():
            return pg.request.get(url+"/api/state").json()
        def send(msg):
            pg.fill("#input",msg)
            pg.press("#input","Enter")
        def fits():
            assert pg.evaluate("""()=> [...document.querySelectorAll('#detail,.studio,.cell-screen,.phone-side,.things')].every(el=>
              el.scrollWidth<=el.clientWidth+1 && el.getBoundingClientRect().right<=innerWidth+1)"""),pg.viewport_size
        def do(action):
            pg.locator('#drawer [data-do="'+action+'"]').first.click()
        def wait_idle():
            expect(pg.locator("#interrupt")).to_be_hidden(timeout=49000)
        shot("主界面")
        pg.click("#room-peek")
        expect(pg.locator(".studio.big canvas")).to_be_visible()
        shot("她的画室")
        # Reuse the same synthesized shower so a difference requires an actual
        # state-dependent acoustic change. No sound is captured from the machine.
        def listen():
            return pg.evaluate("""async()=>{
                const c=new OfflineAudioContext(1,4*24000,24000)
                const {playRain}=await import('./studio.js')
                playRain(c,document.querySelector('.studio.big canvas').dataset.window==='ajar')
                const audio=(await c.startRendering()).getChannelData(0)
                return [Math.max(...audio.subarray(0,72000)),audio.reduce((sum,x)=>sum+x*x,0)]
            }""")
        room=pg.locator(".studio.big canvas")
        expect(room).to_have_attribute("data-window","closed")
        closed=listen()
        do("home:open")
        expect(room).to_have_attribute("data-activity","open")
        expect(room).to_have_attribute("data-window","ajar",timeout=7900)
        assert state()["state"]["home"]["ajar"]
        opened=listen()
        assert 0<closed[0]<opened[0]<1 and opened[1]>closed[1]*1.5,(closed,opened)
        do("room-rain")
        shot("窗缝")
        wait_idle()
        do("home:shut")
        expect(room).to_have_attribute("data-window","closed",timeout=8200)
        wait_idle()
        assert not state()["state"]["home"]["ajar"]
        print("rain peak/energy closed",closed,"ajar",opened,flush=True)
        do("home:tea")
        expect(pg.locator(".studio.big canvas")).to_have_attribute("data-activity","tea")
        shot("泡茶")
        expect(pg.locator(".home-stats")).to_contain_text("°C",timeout=9000)
        assert state()["state"]["home"]["degrees"]>70
        pg.click("#close")
        wait_idle()
        pg.click("#day")
        shot("手机主页")
        pg.select_option("#phone-topic","夜空" if live else "雨后的气味")
        do("read-now")
        pg.click("#close")
        expect(pg.locator("#mirror .feed-item").first).to_be_visible(timeout=50000)
        shot("翻手机",620)
        expect(pg.locator("#subtitle")).to_contain_text("夜空" if live else "雨后的气味")
        assert state()["state"]["focus"].startswith("手机")
        if pg.locator("#mirror .feed-item").count()>=2:
            expect(pg.locator("#mirror .feed-item.now small")).to_contain_text("02",timeout=4300)
            shot("上滑",540)
        expect(pg.locator("#mirror .reading-page")).to_be_visible(timeout=42000)
        shot("细读",450)
        pg.click("#mirror")
        expect(pg.locator("#drawer .reading-note")).to_be_visible(timeout=20000)
        shot("阅读后")
        pg.click("#close")
        wait_idle()
        # A request can open a local decision card, never a sign-up session.
        send("你可以申请一个B站账号")
        expect(pg.locator("#subtitle")).to_contain_text("注册")
        pg.click("#day")
        expect(pg.locator(".wish")).to_contain_text("等你决定")
        expect(pg.locator(".wish a")).to_have_count(0)
        do("wish:B站:manual")
        expect(pg.locator(".wish a")).to_have_attribute("href","https://www.bilibili.com/")
        pg.click("#close")
        wait_idle()
        pg.click("#room-peek")
        do("home:music")
        expect(pg.locator(".studio.big canvas")).to_have_attribute("data-activity","music")
        pg.wait_for_timeout(5500)
        do("day:works")
        expect(pg.locator(".work")).to_be_visible()
        pg.locator("[data-do^='tune:']").first.click()
        shot("旋律")
        for width in (320,390,767,1024):
            pg.set_viewport_size({"width":width,"height":844})
            do("day:room")
            fits()
            if width==390:
                shot("画室窄屏")
            do("day:phone")
            fits()
            if width==390:
                shot("手机窄屏")
        pg.click("#close")
        pg.set_viewport_size({"width":1360,"height":856})
        send("我终于拿到录用通知了，太开心啦！")
        expect(pg.locator("#mood")).to_contain_text("欣喜")
        shot("欣喜",710)
        send("我想起以前一起工作的同事突然很难过。")
        expect(pg.locator("#mood")).to_contain_text("难过")
        shot("难过",745)
        # No personal identifiers or real chat in this test database.
        assert not errors,errors
        pg.goto("about:blank")
        browser.close()
        print("PASS studio movement, tea, screens, proposal, local music, phone layouts, emotion reversal",flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--channel",default="msedge" if sys.platform=="win32" else "chromium")
    cli.add_argument("--live",action="store_true")
    args=cli.parse_args()
    with tempfile.TemporaryDirectory() as folder, isolated_server(Path(folder)/"room.db",args.live) as url:
        check(url,args.channel,args.live)
