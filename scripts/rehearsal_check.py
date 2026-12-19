"""Offline browser regression for a delayed turn and the learning dashboard.

The speech is a test signal, the primary answer is controlled by an event.
No real microphone, credentials, production database or public server is used.
"""
import argparse
import asyncio
from datetime import datetime
from pathlib import Path
import tempfile
import time
import threading
from unittest.mock import patch

import numpy as np
from playwright.sync_api import sync_playwright,expect

from browser_check import isolated_server
from digitalhuman import cloud,server,voice,study,rehearsal
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.store import compact


def seed(path,clock):
    b=Brain(Config(db=path,token="fixture"),clock)
    now=clock()
    try:
        with b.store.db:
            for i,(topic,word,quote) in enumerate([
                    ("月亮","月球","月球绕地球公转时，从地球看到的受光部分会改变。"),
                    ("音乐","泛音","不同乐器的泛音分布有差异，这也是音色各有特点的原因之一。")]):
                bv="BV"+str(i+1).zfill(10)
                article=dict(id=bv,app="bili",url="https://www.bilibili.com/video/"+bv+"/",focus=word,
                             at=now-10000,topic=topic,title=topic+" · 本地测试材料",status="read",quote=quote,question=word+"为什么这么特殊？")
                b.discovery.record(article)
                info=study.local_card(article)
                assert info
                info.update(reading=bv,app="演示",passed=True)
                if not i:
                    info,_=rehearsal.report(info,word,"compare","对象",0,now-4000)
                    info,_=rehearsal.report(info,word,"retest","对象",0,now-2000)
                else:
                    info,_=rehearsal.report(info,word,"transfer","对象",1,now-1000)
                b.living.desk.commit(dict(kind="阅读",topic=topic,field=topic,at=now-1000-500*(1-i),
                                          due=now+3000,streak=1,tries=1 if i else 3,info=compact(info)))
            b.discovery.record(dict(id="zh2458",app="zhihu",url="https://zhuanlan.zhihu.com/p/2458",
                title="乐器的发声原理",topic="音乐",status="read",at=now-1000,
                quote="一把小提琴和其他乐器的泛音强度各不相同，听起来音色也不同。"))
    finally:b.close()


def run(out):
    origin=time.monotonic()
    noon=datetime(2026,12,16,15).timestamp()
    def clock():return noon+time.monotonic()-origin
    release=threading.Event()
    calls=[]
    async def reply(self,messages,**options):
        if "唯一字段 sound" in messages[0]["content"]:
            calls.append("prelude")
            return {"sound":"海边呀……"}
        calls.append("answer")
        async with asyncio.timeout(16):
            while not release.is_set():await asyncio.sleep(.02)
        now=dict(say="我喜欢沙滩上那层薄薄的水。",feeling="欣喜",gesture="smile")
        if callback:=options.get("first_beat"):callback(now)
        return {"now":now}
    async def render(speech,api):
        if not speech.murmur:await asyncio.sleep(.28)
        hz=220 if speech.murmur else 440
        x=(np.sin(np.arange(voice.RATE)*2*np.pi*hz/voice.RATE)*7600).astype("<i2")
        n=len(speech.text)
        yield voice.TimedPCM(x.tobytes(),[(round(i*voice.RATE/n),i) for i in range(1,n+1)])
    out.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"room.db"
        seed(path,clock)
        # The shared offline HTTP fixture disables streaming by default.
        # Exercise the production harness while keeping its transport local.
        with patch.object(cloud.DeepSeek,"streaming_voice",True),patch.object(cloud.DeepSeek,"harness_enabled",True),\
             patch.object(cloud.DeepSeek,"complete",reply),patch.object(server.Speech,"render",render),\
             isolated_server(path,test_controls=False,clock=clock) as url,sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,args=["--mute-audio"])
            try:
                pg=browser.new_page(viewport=dict(width=392,height=820))
                errors=[]
                pg.on("pageerror",lambda e:errors.append(str(e)))
                pg.set_default_timeout(10500)
                pg.add_init_script("""localStorage.setItem("digitalhuman-cloud-audio","on")
                localStorage.setItem("digitalhuman-speaker","stella")
                const start=AudioBufferSourceNode.prototype.start
                window.voices=[]
                AudioBufferSourceNode.prototype.start=function(at,...rest){
                  if(at>0)window.voices.push([this.context.currentTime,at])
                  return start.call(this,at,...rest)
                }
                """)
                pg.goto(url)
                expect(pg.locator("#connection")).to_contain_text("Flash 在线")
                pg.click("#connection")
                pg.click(".extensions summary")
                for name in ("dsh-memory-evolve","dsh-world","dsh-mnemon-source-skills","continuous-learning-v2","claudeception",
                             "reme-memory","rapidfuzz","fsrs","gepa"):
                    expect(pg.locator(".extensions")).to_contain_text(name)
                assert pg.locator(".extensions").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
                pg.locator(".extensions").evaluate("e=>e.scrollIntoView({block:'start'})")
                pg.locator("#detail").screenshot(path=out/"plugins.png")
                pg.click('.extensions [data-do="day:study"]')
                expect(pg.locator(".study-methods")).to_contain_text("换题通过")
                expect(pg.locator(".study-counts strong")).to_have_text(["3","0","3","2"])
                expect(pg.locator(".study-cross")).to_contain_text("有 1 篇",timeout=15500)
                for w,h in ((320,690),(392,820),(1100,850)):
                    pg.set_viewport_size(dict(width=w,height=h))
                    pg.wait_for_timeout(180)
                    assert pg.locator(".study-progress").evaluate("x=>x.scrollWidth<=x.clientWidth+1"),w
                    pg.locator("#detail").screenshot(path=out/f"study-{w}.png")
                pg.click("#close")
                pg.click("#performance")
                pg.click('[data-do="portrait"]')
                expect(pg.locator("#photo-face")).to_be_visible()
                pg.click("#input")
                pg.wait_for_timeout(500)
                pg.fill("#input","你觉得海边最美的地方在哪儿？")
                pg.press("#input","Enter")
                try:pg.wait_for_function("voices.length===1")
                except Exception:
                    state=pg.request.get(url+"/api/state").json()
                    print("waiting",calls,errors,pg.locator("#toast").text_content(),state["phase"],
                          {k:state["harness"].get(k) for k in ["reflecting","first_response","voice_ready"]},
                          [(a["kind"],a["status"]) for a in state["actions"][-6:]],flush=True)
                    raise
                pg.wait_for_timeout(155)
                release.set()
                pg.wait_for_function("voices.length===2")
                until=time.monotonic()+7
                while True:
                    state=pg.request.get(url+"/api/state").json()
                    if state["phase"]=="idle" and any(a["kind"]=="speak" and a["status"]=="done" for a in state["actions"]):break
                    if time.monotonic()>=until:break
                    pg.wait_for_timeout(100)
                assert [m["role"] for m in state["messages"]]==["user","assistant"]
                assert state["messages"][-1]["text"]=="我喜欢沙滩上那层薄薄的水。"
                assert calls==["answer","prelude"],calls
                print("voice actions",[(a["kind"],a["status"],a.get("detail")) for a in state["actions"][-8:]],errors,pg.locator("#toast").text_content(),pg.evaluate("voices"))
                assert any(a["kind"]=="speak" and a["status"]=="done" for a in state["actions"])
                scheduled=pg.evaluate("voices")
                assert not errors,errors
                print("PASS learning and timed voice on three viewports",scheduled)
            finally:
                release.set()
                browser.close()


if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("--out",type=Path,default=Path("var/rehearsal-check"))
    run(args.parse_args().out)
