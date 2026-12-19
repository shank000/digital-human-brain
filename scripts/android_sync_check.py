"""Opt-in read-only AVD mirror check. Uses an ephemeral room. Doesn't persist frames or page contents."""
import argparse
import asyncio
import socket
import sys
import tempfile
import time
from pathlib import Path

import uvicorn
from playwright.async_api import async_playwright

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from android_read_check import PAGES
from digitalhuman.config import Config
from digitalhuman.server import create_app


async def check(b,url,video):
    b.android.enabled=True
    b.s.update(phone_on=True,retain=True,initiative=False)
    await b.android.refresh()
    assert b.android.public()["connected"] and "bili" in b.android.apps
    errors=[]
    frames=set()
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(args=["--disable-webgl","--disable-gpu"])
        page=await browser.new_page(viewport={"width":1270,"height":910},locale="zh-CN")
        page.on("pageerror",lambda e:errors.append(str(e)))
        await page.goto(url)
        await page.locator("#day").click()
        await page.locator('#drawer [data-do="day:phone"]').first.click()
        frame=page.locator("#drawer [data-android]")
        await frame.wait_for(state="visible",timeout=16000)
        title=page.locator("#drawer .avd-status")
        key,headline=PAGES[video]
        b.screen=dict(app="bili",stage="choose",at=b.clock(),cursor=0,cards=[{"title":headline,"snippet":""}])
        b.publish()
        proof=page.locator("#drawer .reading-proof")
        await proof.wait_for(state="visible",timeout=5000)
        assert headline in await proof.inner_text()
        b.phase="reading"
        b.reading_topic="公开页面核验"
        b.publish()
        start=time.monotonic()
        task=asyncio.create_task(b.android.visit("bili",{"url":f"https://www.bilibili.com/video/{key}/","title":headline},
                                                 b.generation,discussion=True))
        labels=[]
        finished=0
        while time.monotonic()-start<85:
            data=await page.evaluate("""async()=>{
                const img=document.querySelector('#drawer [data-android]')
                const status=document.querySelector('#drawer .avd-status')
                const ready=img && !img.hidden && img.complete && img.naturalWidth>0
                if(!ready)return [status?.textContent,0,null]
                const canvas=document.createElement("canvas")
                canvas.width=96;canvas.height=190
                canvas.getContext("2d").drawImage(img,0,0,96,190)
                const bytes=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(canvas.toDataURL()))
                return [status?.textContent,img.naturalWidth,Array.from(new Uint8Array(bytes).slice(0,8))]
            }""")
            label=" ".join((data[0] or "").split())
            if not labels or label!=labels[-1]:
                print(round(time.monotonic()-start,2),label,flush=True)
                labels.append(label)
            if data[1] and data[2]:
                frames.add(tuple(data[2]))
            if task.done():
                if not finished:
                    finished=time.monotonic()
                    b.phase="idle"
                    b.screen=None
                    b.reading_topic=""
                    b.publish()
                if time.monotonic()-finished>3:break
            await asyncio.sleep(.13)
        result=await task
        result.pop("公开留言",None)
        print(result,flush=True)
        print("distinct rendered frames",len(frames),"errors",len(errors),flush=True)
        assert not errors and len(frames)>=3 and result.get("核对到同一标题")
        assert any("哔哩哔哩" in label for label in labels)
        assert any("评论" in label for label in labels)
        b.s["phone_on"]=False
        b.android.clear()
        b.publish()
        await frame.wait_for(state="detached",timeout=5000)
        await page.goto("about:blank")
        await page.close()
        await browser.close()
        print("mirror disconnected",flush=True)


async def main(video):
    with tempfile.TemporaryDirectory() as tmp,socket.socket() as sock:
        app=create_app(Config(db=Path(tmp)/"ephemeral.db",model="",test_controls=False))
        sock.bind(("127.0.0.1",0))
        url=f"http://127.0.0.1:{sock.getsockname()[1]}"
        server=uvicorn.Server(uvicorn.Config(app,access_log=False,log_level="error",timeout_graceful_shutdown=4))
        worker=asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if worker.done():await worker
                await asyncio.sleep(.08)
            await check(app.state.brain,url,video)
        finally:
            server.should_exit=True
            await asyncio.wait_for(worker,15)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--android",action="store_true",required=True,help="在数字人专用模拟器打开一个 B 站公开视频的详情和评论标签")
    cli.add_argument("--video",type=int,choices=[0,1],default=1)
    asyncio.run(main(cli.parse_args().video))
