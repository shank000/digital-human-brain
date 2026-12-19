"""Live test of Qwen speech, stop and DeepSeek reasoning using a temporary room."""
import argparse
import json
import tempfile
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from browser_check import isolated_server
from digitalhuman import qwen_voice
from playwright.sync_api import expect, sync_playwright


def run(out):
    out.mkdir(parents=True,exist_ok=True)
    account,storage=qwen_voice._load()
    account.check(())
    original=qwen_voice.Realtime.__init__

    def voice_in_test(self,enabled=False):
        # Real voice, but no write access to the installed credential or history.
        original(self,enabled=False)
        self.account,self.storage=account,storage

    start=time.time()
    def clock():
        return datetime(2026,12,15,15,30).timestamp()+time.time()-start
    with patch.object(qwen_voice.Realtime,"__init__",voice_in_test),tempfile.TemporaryDirectory() as tmp, \
         isolated_server(Path(tmp)/"voice.db",True,test_controls=False,clock=clock) as url,sync_playwright() as p:
        browser=p.chromium.launch(args=["--disable-gpu","--autoplay-policy=no-user-gesture-required"])
        pg=browser.new_page(locale="zh-CN",viewport={"width":990,"height":1020})
        errors=[]
        pg.on("pageerror",lambda e:errors.append(str(e)))
        pg.add_init_script("""localStorage.setItem('digitalhuman-cloud-audio','on')
          localStorage.setItem('digitalhuman-speaker','stella')
          window.clips=[]; window.lines=[]
          const start=AudioBufferSourceNode.prototype.start
          AudioBufferSourceNode.prototype.start=function(t,...args){
            if (this.buffer?.sampleRate===24000 && this.buffer.numberOfChannels===1){
              const a=this.buffer.getChannelData(0).findIndex(x=>Math.abs(x)>.013)
              const clip={ended:false,l:lines.length,seconds:this.buffer.duration,
                 at:a<0?null:performance.now()+1000*(Math.max(0,(t||0)-this.context.currentTime)+a/24000)}
              clips.push(clip)
              this.addEventListener('ended',()=>{clip.ended=true})
            }
            return start.call(this,t,...args)
          }
          const orig=window.fetch
          window.fetch=async(...args)=>{
            if(args[0]!=='/api/voice/stream')return orig(...args)
            const b=JSON.parse(args[1].body)
            const part={id:b.voice_id,action:b.speech_action,chars:b.text.length,preview:b.preview,req:performance.now()}
            lines.push(part)
            const r=await orig(...args)
            part.from=r.headers.get('x-digitalhuman-voice')
            return r
          }""")
        pg.goto(url,wait_until="networkidle")
        def state():
            return pg.request.get(url+"/api/state").json()
        expect(pg.locator("#connection")).to_contain_text("Flash 在线",timeout=25000)
        before=state()
        assert before["qwen"]["configured"] and before["model"]["reasoning_effort"]=="max"
        pg.locator("#performance").click()
        expect(pg.locator(".qwen-line")).to_contain_text("使用中")
        pg.wait_for_timeout(380)
        pg.locator("#drawer").screenshot(path=out/"voice.png")
        pg.locator('[data-do="q-config"]').click()
        expect(pg.locator("#q-key")).to_have_value("")
        pg.locator('[data-do="q-back"]').click()
        with pg.expect_response("**/api/voice/stream",timeout=16000) as heard:
            pg.locator('[data-do="inflection-ask"]').click()
        reply=heard.value
        assert reply.ok and reply.headers["x-digitalhuman-audio"]=="speech"
        frames=[json.loads(s) for s in reply.text().splitlines()]
        assert frames[-1]=={"done":True},frames[-1].get("error","unclean end")
        marks=[m for f in frames for m in f.get("ends",[])]
        assert marks
        pg.wait_for_function("clips.some(c=>c.at)&&clips.every(c=>c.ended)",timeout=16000)
        preview=pg.evaluate("()=>({msec:Math.round(clips.find(c=>c.at).at-lines[0].req),source:lines[0].from})")
        print("preview",preview,"chunks",len(frames)-1,"marks",len(marks),flush=True)
        assert state()["messages"]==before["messages"]
        pg.wait_for_timeout(200)
        pg.locator("#close").click()
        pg.fill("#input","跟我讲一个关于小猫的故事吧，多讲两句。")
        pg.wait_for_function("fetch('/api/state').then(r=>r.json()).then(x=>x.harness.voice_ready)",timeout=6000)
        pg.evaluate("()=>{window.lines=[];window.clips=[];window.enter=performance.now()}")
        pg.press("#input","Enter")
        pg.wait_for_function("clips.some(c=>c.at&&lines[c.l-1]?.action&&performance.now()>c.at+570)",timeout=115000)
        pg.locator("#interrupt").click()
        pg.wait_for_function("clips.every(c=>c.ended)",timeout=2500)
        pg.wait_for_function("fetch('/api/state').then(r=>r.json()).then(x=>x.phase==='idle')",timeout=9500)
        count=pg.evaluate("clips.length")
        pg.wait_for_timeout(1050)
        assert pg.evaluate("clips.length")==count
        after=state()
        main=pg.evaluate("""()=>lines.map((l,i)=>{
          const a=clips.find(c=>c.at&&c.l===i+1)
          return {voice:l.id,source:l.from,chars:l.chars,main:!!l.action,
            first_ms:a?Math.round(a.at-enter):null,tts_ms:a?Math.round(a.at-l.req):null}
        })""")
        stored=[dict(source=m.get("source",""),chars=len(m["text"])) for m in after["messages"] if m["role"]=="assistant"]
        report=dict(preview=preview,model=after["model"]["name"],mode=after["model"]["reasoning_effort"],
                    clips=main,stored=stored,late_audio=False,errors=errors)
        (out/"result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),"utf8")
        print(report)
        assert not errors and after["qwen"]["verified"] and report["mode"]=="max"
        assert main and all(l["voice"]=="lingxin" and qwen_voice.MODEL in (l["source"] or "") for l in main)
        assert stored and stored[-1]["source"]=="interrupted"
        assert stored[-1]["chars"]<next(l["chars"] for l in main if l["main"])
        browser.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--live",action="store_true",required=True)
    cli.add_argument("--out",type=Path,default=Path("var/qwen-check"))
    run(cli.parse_args().out)
