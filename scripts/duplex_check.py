"""Home microphone, echo path, small screens and cleanup. No cloud or microphone."""
import asyncio
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
from browser_check import isolated_server
from playwright.sync_api import sync_playwright,expect
from digitalhuman import live_voice,live_hearing


class Wire:
    def __init__(self,*args,**kwargs):
        self.queue=asyncio.Queue()
        self.frames=0
    async def __aenter__(self):return self
    async def __aexit__(self,*args):pass
    async def send(self,data):
        e=json.loads(data)
        if e["type"]=="session.update":
            await self.queue.put(dict(type="session.updated",session=e["session"]))
        elif e["type"]=="session.input_audio.append":
            self.frames+=1
            if self.frames==9:
                await self.queue.put(dict(type="session.output_transcript.delta",delta="unexpected reply"))
                await self.queue.put(dict(type="session.output_audio.delta",delta="AAA="))
            if self.frames==15:
                await self.queue.put(dict(type="session.input_transcript.delta",start_ms=40,end_ms=280,delta="你今天过得怎么样？"))
    async def recv(self):return json.dumps(await self.queue.get())
    def __aiter__(self):return self
    async def __anext__(self):return await self.recv()


def run():
    with tempfile.TemporaryDirectory() as folder,patch.object(live_voice,"connect",Wire),patch.object(live_hearing,"connect",Wire),\
            isolated_server(Path(folder)/"audio.db") as url,sync_playwright() as w:
        chrome=w.chromium.launch(headless=True)
        try:
            page=chrome.new_page()
            errors=[]
            page.on("pageerror",lambda e:errors.append(type(e).__name__+": "+str(e)))
            page.add_init_script("""navigator.mediaDevices.getUserMedia=async()=>{
                const ctx=new AudioContext(), out=ctx.createMediaStreamDestination()
                window.micStreamForTest=out.stream
                return out.stream
            }""")
            page.set_default_timeout(6500)
            page.goto(url)
            expect(page.locator("#connection")).to_contain_text("Flash 在线")
            for width,height in ((1440,880),(640,800),(390,844),(320,695)):
                page.set_viewport_size({"width":width,"height":height})
                page.locator("#voice-mode").click()
                expect(page.locator("#voice-panel")).to_be_visible()
                assert page.evaluate("""()=>{
                    const box=document.querySelector('#voice-panel').getBoundingClientRect()
                    return box.left>=-1&&box.right<=innerWidth+1&&box.top>=-1&&box.bottom<=innerHeight+1
                }"""),width
                page.locator("#live-fast" if width==640 else "#live-soft").click()
                page.locator("#choose-live").click()
                if page.locator("#native-voice-key").is_visible():
                    page.locator("#native-voice-key").fill("sk-not-a-real-cloud-key")
                    page.locator("#native-voice-save").click()
                    page.keyboard.press("Escape")
                expect(page.locator("#mic")).to_have_attribute("aria-label","开始全双工通话")
                page.locator("#mic").click()
                expect(page.locator("#live-strip")).to_be_visible()
                expect(page.locator("#live-visitor")).to_have_text("你今天过得怎么样？")
                page.wait_for_timeout(420)
                expect(page.locator("#live-strip")).to_contain_text("数字人")
                assert "unexpected reply" not in page.locator("body").inner_text()
                assert page.evaluate("""()=>{
                    const rect=id=>document.querySelector(id).getBoundingClientRect()
                    return rect('.live-timing').right<=rect('#live-now').left+1&&rect('#live-now').right<=rect('#voice-mode').left+1
                        &&rect('#mic').right<=innerWidth+1&&document.documentElement.scrollWidth<=innerWidth
                }"""),width
                page.locator("#audio").click()
                expect(page.locator("#live-stage")).to_have_text("扬声器静音")
                page.locator("#audio").click()
                page.locator("#mic").click()
                expect(page.locator("#live-strip")).not_to_be_visible()
                assert page.evaluate("micStreamForTest.getAudioTracks()[0].readyState==='ended'")
                page.wait_for_function("async()=>!(await (await fetch('/api/state')).json()).live.active")
            data=page.request.get(url+"/api/state").json()
            assert len([m for m in data["messages"] if m["source"]=="speech"])==4
            assert "unexpected reply" not in str(data)
            assert not errors,errors
            print("PASS four screen sizes, repeated start/stop, muted mic uplink and room delivery")
        finally:
            chrome.close()


if __name__=="__main__":
    run()
