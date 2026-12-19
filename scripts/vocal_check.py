"""Synthetic audio only. Verify new singing, WebAudio schedule and an interruption in a long pause."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import tempfile
import time
import numpy as np
from browser_check import ROOT,isolated_server
from digitalhuman import voice


def example():
    # Independent note source at a lower pitch. Nothing read from the user's device.
    parts=[]
    for p,ms in zip([0,50,54,55,59,57,54,0,52,57,55,54,52,50,0],
                    [145,360,280,366,628,360,720,234,490,350,332,481,440,951,212],strict=True):
        t=np.arange(round(ms*24))/24000
        f=440*2**((p-69+.142*np.sin(2*np.pi*5.33*t))/12)
        phase=2*np.pi*np.cumsum(f)/24000
        env=np.clip(np.minimum(t*22,(t[-1]-t)*17),0,1)
        parts.append(.169*env*(np.sin(phase)+.4*np.sin(2*phase)+.12*np.sin(3*phase)) if p else t*0)
    return voice.wav(np.int16(np.concatenate(parts)*32767).tobytes())


def check(url,options):
    from playwright.sync_api import sync_playwright,expect
    with sync_playwright() as p:
        browser=p.chromium.launch(channel=None if options.channel=="shell" else options.channel,headless=True,
            args=["--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream","--autoplay-policy=no-user-gesture-required"])
        page=browser.new_page(viewport=dict(width=1130,height=754),locale="zh-CN")
        report={"audio":[],"errors":[]}
        try:
            page.on("pageerror",lambda e:report["errors"].append(str(e)[:100]))
            def response(r):
                if "/api/voice/stream" in r.url:
                    report["audio"].append([r.status,r.headers.get("x-digitalhuman-audio"),r.headers.get("x-digitalhuman-voice")])
            page.on("response",response)
            page.goto(url,wait_until="domcontentloaded")
            expect(page.locator("#connection")).to_contain_text("Flash 在线",timeout=14000)
            page.locator("#audio").click()
            demo=example()
            page.locator("#document-file").set_input_files({"name":"example.wav","mimeType":"audio/wav","buffer":demo})
            expect(page.locator("#file-mode")).to_have_value("melody")
            page.locator("#input").fill("刚才哼的这首叫《纸飞船》。能跟着轻轻哼一遍给我听吗？")
            with page.expect_response("**/api/music/learn") as req:
                page.press("#input","Enter")
            assert req.value.status==200
            report["notes"]=req.value.json()["notes"]
            assert report["notes"]==12
            def state():
                return page.request.get(url+"/api/state").json()
            start=time.monotonic()
            observed=set()
            while time.monotonic()-start<35:
                s=state()
                observed.add(page.locator("#speaker-name").text_content())
                row=s["messages"][-1]
                if s["phase"]=="idle" and (row["role"]=="assistant" or s["model"]["error"]):
                    break
                page.wait_for_timeout(120)
            report.update(source=row["source"],seconds=round(time.monotonic()-start,2),
                          tool=s["actions"][-1]["kind"],captions=sorted(t for t in observed if "纸飞船" in t))
            print("lesson",report,flush=True)
            assert row["source"]=="song_done" and report["captions"] and report["audio"][-1][1]=="song"
            page.locator("#performance").click()
            expect(page.locator('[data-do="hum-demo"]')).to_be_visible()
            page.locator('[data-do="hum-demo"]').click()
            expect(page.locator("#media-text")).to_contain_text("在听你哼")
            page.wait_for_timeout(400)
            page.locator("#mic").click()
            expect(page.locator("#file-mode")).to_be_visible()
            page.locator("#dismiss-media").click()
            report['pause']=page.evaluate("""async ()=>{
             const {streamVoice}=await import('./sound.js')
             const context=new AudioContext()
             await context.resume()
             const controller=new AbortController()
             const marks=[]
             const output=context.createGain()
             output.gain.value=0
             output.connect(context.destination)
             let started,after=0
             try{
               await streamVoice(context,{text:'嗯……我有点想家。',mood:'难过',intensity:.67,cues:true,schedule_pause:true,
                    beat:{cut:3,seconds:18,resume:'平静'}},controller.signal,t=>{started=t},a=>{
                      if(a>.05&&controller.signal.aborted)after++
                    },'close',output,c=>{
                      marks.push(c.kind)
                      if(c.kind==='pause')setTimeout(()=>controller.abort(),150)
                    })
             }catch(e){if(e.name!=='AbortError')throw e}
             const elapsed=context.currentTime-started
             await context.close()
             return {elapsed,marks,after,aborted:controller.signal.aborted}
            }""")
            assert report["pause"]["aborted"] and report["pause"]["elapsed"]<5 and not report["pause"]["after"]
            assert "resume" not in report["pause"]["marks"]
            assert not report["errors"]
            print("pause",report["pause"],flush=True)
        finally:
            options.output.parent.mkdir(parents=True,exist_ok=True)
            options.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
            browser.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel",default="shell")
    parser.add_argument("--live",action="store_true",required=True)
    parser.add_argument("--output",type=Path,default=ROOT/"var"/"vocal.json")
    opts=parser.parse_args()
    with tempfile.TemporaryDirectory(dir=ROOT/"var") as folder:
        t0=time.monotonic()
        clock=lambda:datetime(2026,12,14,14,8).timestamp()+time.monotonic()-t0
        with isolated_server(Path(folder)/"s.db",True,clock=clock,test_controls=False) as url:
            check(url,opts)
