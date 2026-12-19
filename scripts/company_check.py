"""A temporary room and fixed public excerpt. Optional real cloud conversation, no account actions."""
import argparse
import asyncio
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from browser_check import isolated_server
from digitalhuman import phone
from digitalhuman.agent import Brain
from digitalhuman.cognition import Decision
from playwright.sync_api import expect, sync_playwright


def run(out,live=False):
    out.mkdir(exist_ok=True,parents=True)
    base=time.time()
    def clock():return datetime(2026,12,15,15,10).timestamp()+time.time()-base
    subscribe=Brain.subscribe
    async def answer(history,brief,proactive=False,**kw):
        await asyncio.sleep(.5)
        return Decision(say="泡绿茶，水温一换，香味也跟着变了。",look="user",phone_focus="抬眼",
                        gesture="smile",next="listen",appraisal="curious")
    def ready(b,*,screen=False):
        event=subscribe(b,screen=screen)
        if not screen:return event
        now=b.clock()
        b.engaged=True
        b.s.update(last_user=now,last_self=now-600)
        b.record("user","今天买了新茶叶，快递刚到。","text")
        item=dict(id="BV0000000021",url="https://www.bilibili.com/video/BV0000000021/",app="bili",
                  topic="泡茶",title="泡绿茶，水温有多重要？",quote="冲泡绿茶时水温不同，茶汤的香味也有变化。",
                  focus="水温",at=now,status="read",question="",reaction=["好奇","惊喜"],parent="")
        with b.store.db:
            phone.keep(b.s["phone"],item,now)
            b.discovery.record(item)
            b._linger(item,now)
            b.leisure.update(until=now+160,decided=True,look=0)
            b.save()
        if not live:b.model.decide=answer
        return event

    with ExitStack() as stack:
        tmp=stack.enter_context(TemporaryDirectory())
        stack.enter_context(patch.object(Brain,"subscribe",ready))
        url=stack.enter_context(isolated_server(Path(tmp)/"shared.db",live,clock=clock,test_controls=not live,qwen=live))
        p=stack.enter_context(sync_playwright())
        browser=p.chromium.launch(args=["--disable-gpu","--autoplay-policy=no-user-gesture-required"])
        pg=browser.new_page(viewport={"width":730,"height":940},locale="zh-CN")
        errors=[]
        pg.add_init_script("localStorage.setItem('digitalhuman-cloud-audio','on')")
        pg.on("pageerror",lambda e:errors.append(str(e)))
        pg.goto(url,wait_until="networkidle")
        def get():return pg.request.get(url+"/api/state").json()
        expect(pg.locator("#mirror")).to_be_visible()
        pg.wait_for_timeout(690)
        first=get()
        assert first["state"]["phone"]["held"]
        pg.screenshot(path=out/"reading.jpg",quality=91)
        pg.fill("#input","你现在看到的是什么呀？")
        pg.wait_for_timeout(315)
        assert get()["state"]["phone"]["screen"]==first["state"]["phone"]["screen"]
        def main_speech(r):
            if not r.url.endswith("/api/voice/stream"):return False
            data=r.request.post_data_json
            return bool(data.get("speech_action") and not data.get("murmur"))
        with pg.expect_response(main_speech,timeout=85000) as output:
            pg.press("#input","Enter")
        r=output.value
        assert r.ok and (not live or "Qwen Realtime" in r.headers["x-digitalhuman-voice"])
        expect(pg.locator("#caption.playing")).to_be_visible(timeout=20000)
        pg.wait_for_timeout(275)
        seen=get()
        text=seen["messages"][-1]["text"]
        assert seen["phase"]=="speaking" and seen["messages"][-1]["role"]=="assistant"
        assert text==r.request.post_data_json["text"] and "没有最近的画面" not in text
        assert any(w in text for w in ("茶","水温","香味"))
        assert seen["state"]["phone"]["together"] and seen["state"]["phone"]["screen"]==first["state"]["phone"]["screen"]
        expect(pg.locator("#mirror")).to_be_visible()
        pg.screenshot(path=out/"together.jpg",quality=92)
        expect(pg.locator("#caption.phone-state")).to_be_visible(timeout=47000)
        end=get()
        assert end["phase"]=="reading" and end["state"]["phone"]["held"]
        receipt=next(a for a in end["actions"] if a["id"]==r.request.post_data_json["speech_action"])
        assert receipt["status"]=="done" and (not live or end["qwen"]["verified"])
        pg.fill("#input","先把手机放下吧，我有点难过。")
        pg.press("#input","Enter")
        expect(pg.locator("#mirror")).to_be_hidden(timeout=3500)
        pg.wait_for_timeout(900)
        assert not get()["state"]["phone"]["screen"]
        print(dict(verified=end["qwen"]["verified"],held_during_speech=True,returned_to_page=True,
                   serious_released=True,reply=text,errors=errors))
        assert not errors
        browser.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--live",action="store_true")
    cli.add_argument("--out",type=Path,default=Path("var/company-check"))
    opt=cli.parse_args()
    run(opt.out,opt.live)
