"""Time the first audible sound, an independent opening and the main answer. No microphone."""
import argparse
from contextlib import nullcontext
from unittest.mock import patch
import json
import tempfile
from pathlib import Path
from datetime import datetime
import time

from browser_check import isolated_server
from playwright.sync_api import sync_playwright, expect


def run(out,line,delay=0):
    timing=nullcontext()
    if delay:
        import asyncio
        from digitalhuman.cognition import Cognition
        method=Cognition.decide
        async def postponed(self,*args,**kw):
            await asyncio.sleep(delay)
            return await method(self,*args,**kw)
        timing=patch.object(Cognition,"decide",postponed)
    base=time.time()
    def clock():return datetime(2026,12,15,16,20).timestamp()+time.time()-base
    with timing,tempfile.TemporaryDirectory() as d,isolated_server(Path(d)/"room.db",True,test_controls=False,clock=clock) as url,sync_playwright() as p:
        browser=p.chromium.launch(args=["--disable-webgl","--disable-gpu","--autoplay-policy=no-user-gesture-required"])
        page=browser.new_page(locale="zh-CN")
        errors=[]
        page.on("pageerror",lambda exc:errors.append(str(exc)))
        page.add_init_script("""window.onsets=[];window.beats=[];window.streams=[]
        const fetch0=window.fetch
        window.fetch=async (...a)=>{
          if (a[0]!=='/api/voice/stream') return fetch0(...a)
          const text=JSON.parse(a[1].body).text, s={text,req:performance.now()}
          streams.push(s)
          const result=await fetch0(...a)
          s.headers=performance.now()
          return result
        }
        const start=AudioBufferSourceNode.prototype.start
        AudioBufferSourceNode.prototype.start=function(when,...args){
          const a=this.buffer?.getChannelData(0)
          const at=a?.findIndex(x=>Math.abs(x)>.013)
          if(at>=0&&streams.length){
             const time=performance.now()+1000*(Math.max(0,(when||0)-this.context.currentTime)+at/this.buffer.sampleRate)
             onsets.push(time)
             streams.at(-1).audio??=time
          }
          return start.call(this,when,...args)
        }
        const W=WebSocket;window.WebSocket=class extends W{
         constructor(...args){super(...args);this.addEventListener('message',e=>{
            const s=JSON.parse(e.data)
            for (const a of s.actions||[]) if(!beats.some(b=>b.id===a.id))
              beats.push({id:a.id,kind:a.kind,source:a.args.source,time:performance.now()})
         })}
        }
        localStorage.setItem('digitalhuman-cloud-audio','on')""")
        page.goto(url,wait_until="networkidle")
        expect(page.locator("#connection")).to_contain_text("Flash 在线",timeout=17000)
        page.fill("#input",line)
        page.wait_for_function("fetch('/api/state').then(r=>r.json()).then(x=>x.harness.voice_ready)",timeout=5000)
        t=page.evaluate("performance.now()")
        page.press("#input","Enter")
        page.wait_for_function("beats.some(b=>b.kind==='speak'&&b.source!=='opening')",timeout=110000)
        page.wait_for_function("streams.some(s=>s.audio&&s.req>beats.find(b=>b.kind===\x27speak\x27&&b.source!==\x27opening\x27).time)",timeout=42000)
        sound,beats,streams=page.evaluate("[onsets,beats,streams]")
        state=page.request.get(url+"/api/state").json()
        report=dict(injected_delay_s=delay,events=[dict(kind=b["kind"],source=b.get("source",""),ms=round(b["time"]-t)) for b in beats if b["time"]>=t],
              audio=[dict(chars=len(s["text"]),**{k+"_ms":round(s[k]-t) for k in ("req","headers","audio") if k in s}) for s in streams],
              first_ms=round(min(a for a in sound if a>t)-t),mode=state["model"]["reasoning_effort"],
              lead=state["harness"]["first_response"],speech_overlap_ms=state["harness"]["speech_overlap_ms"],words=[m["text"] for m in state["messages"] if m["role"]=="assistant"],errors=errors)
        out.parent.mkdir(parents=True,exist_ok=True)
        out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
        print(report)
        assert not errors and report["mode"]=="max" and report["words"]
        browser.close()

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--live",action="store_true",required=True)
    cli.add_argument("--out",type=Path,required=True)
    cli.add_argument("--line",default="你觉得爱一个人是什么感觉？我想听你的想法，具体点。")
    cli.add_argument("--delay",type=float,default=0,help="在隔离测试里人工延迟模型，用于验证思考音")
    opt=cli.parse_args()
    run(opt.out,opt.line,opt.delay)
