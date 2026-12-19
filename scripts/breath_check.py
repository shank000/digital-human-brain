"""Real WebAudio and real animation. No real microphone or room data in this test."""
from datetime import datetime
from pathlib import Path
import argparse,json,tempfile,time

from browser_check import isolated_server,ROOT
from playwright.sync_api import sync_playwright,expect


def check(folder,mode="enabled"):
    mute=mode in ("mute","no_body")
    initial=datetime(2026,12,14,3,51).timestamp()
    clock=[initial]
    with isolated_server(Path(folder)/"voice.db",False,clock=lambda:clock[0],test_controls=False) as url,sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=["--disable-gpu"])
        page=browser.new_page(viewport={"width":1060,"height":764},locale="zh-CN")
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)[:116]))
        page.add_init_script("""
            window.events=[]
            const start=AudioBufferSourceNode.prototype.start
            const stop=AudioBufferSourceNode.prototype.stop
            AudioBufferSourceNode.prototype.start=function(...args){
               const event={kind:'start',time:performance.now(),length:this.buffer.duration,peak:0}
               const pcm=this.buffer.getChannelData(0)
               for(const v of pcm)event.peak=Math.max(event.peak,Math.abs(v))
               events.push(event)
               return start.apply(this,args)
            }
            AudioBufferSourceNode.prototype.stop=function(...args){
               events.push({kind:'stop',time:performance.now(),length:this.buffer.duration})
               return stop.apply(this,args)
            }
        """)
        if mode in ("restored","no_body"):
            page.add_init_script("localStorage.setItem('digitalhuman-cloud-audio','on')")
        try:
            page.goto(url,wait_until="domcontentloaded")
            expect(page.locator("#connection")).to_contain_text("Flash 在线",timeout=16000)
            if mode=="no_body":
                page.click("#performance")
                page.uncheck("#s-body-sounds")
                expect(page.locator("#s-voice")).to_be_checked()
                page.click("#close")
            elif mode=="restored":
                page.click("#input")
            else:
                page.click("#audio")
                if mute:
                    page.click("#audio")
            page.wait_for_timeout(550)
            clock[0]+=23
            def latest():
                return page.request.get(url+"/api/state").json()
            t=time.monotonic()
            while not latest()["state"]["life"]["yawning"] and time.monotonic()-t<7:
                page.wait_for_timeout(110)
            assert latest()["state"]["life"]["yawning"],latest()["phase"]
            if not mute:
                page.wait_for_function("window.events.some(e=>e.kind==='start'&&e.length>3)",timeout=4200)
            page.wait_for_timeout(1500)
            if not mute:
                page.screenshot(path=str(Path(folder)/"yawn.jpg"),quality=86)
            page.fill("#input","我还醒着。")
            page.press("#input","Enter")
            page.wait_for_timeout(650)
            report=dict(mode=mode,mute=mute,yawn_after_input=latest()["state"]["life"]["yawning"],events=page.evaluate("window.events"),errors=errors)
            print(json.dumps(report,ensure_ascii=False),flush=True)
            actions=[r["kind"] for r in report["events"] if r["length"]>3.]
            assert not report["yawn_after_input"] and not errors
            assert actions==([] if mute else ["start","stop"]),actions
            if not mute:
                assert report["events"][0]["peak"]>.04
            return report
        finally:
            browser.close()


def reflex_check(folder,kind,delay=520,murmur=False):
    """Run spoken and two-step text paths. Only the model response and TTS latency are fixed."""
    import asyncio
    from unittest.mock import patch
    from digitalhuman.cloud import DeepSeek
    from digitalhuman.cognition import APPRAISE
    now=datetime(2026,12,14,14,20).timestamp()
    async def reaction(api,*args,**kwargs):
        moment=(dict(feeling="惊讶",strength=.97,surprise=.96) if kind=="gasp" else
                dict(feeling="亲近",strength=.92,felt={"释然":.94}))
        if murmur:
            if APPRAISE in args[0][0]["content"]:
                return dict(**moment,gesture="tilt",voice="放下心",murmur="唉")
            await asyncio.sleep(.38)
        return dict(say="真的呀？" if kind=="gasp" else "嗯，放心多了。",gesture="tilt",
                    look="user",next="listen",appraisal="neutral",moment=moment)
    with patch.object(DeepSeek,"complete",reaction),isolated_server(
            Path(folder)/"face.db",False,clock=lambda:now,test_controls=False) as url,sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=["--disable-gpu"])
        page=browser.new_page(viewport={"width":1060,"height":764},locale="zh-CN")
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)[:80]))
        page.add_init_script("""
          window.takes=[]
          const start=AudioBufferSourceNode.prototype.start,stop=AudioBufferSourceNode.prototype.stop
          AudioBufferSourceNode.prototype.start=function(...args){
            const peak=this.buffer.getChannelData(0).reduce((a,v)=>Math.max(a,Math.abs(v)),0)
            takes.push({kind:'start',at:args[0]||this.context.currentTime,peak,span:this.buffer.duration})
            return start.apply(this,args)
          }
          AudioBufferSourceNode.prototype.stop=function(...args){
            takes.push({kind:'stop',at:args[0]||this.context.currentTime,span:this.buffer.duration})
            return stop.apply(this,args)
          }
          const actual=window.fetch.bind(window)
          window.fetch=async(input,opts)=>{
            if(window.ttsWait&&String(input).endsWith('/api/voice/stream'))await new Promise(done=>setTimeout(done,window.ttsWait))
            return actual(input,opts)
          }
        """)
        try:
            page.goto(url,wait_until="domcontentloaded")
            expect(page.locator("#connection")).to_contain_text("Flash 在线",timeout=16000)
            page.click("#audio")
            page.wait_for_timeout(650)
            page.evaluate("delay=>window.ttsWait=delay",delay)
            data=page.evaluate("""async modality=>{const r=await fetch('/api/say',{method:'POST',
                headers:{'Content-Type':'application/json'},body:JSON.stringify({text:'我有件事想跟你说。',modality})})
                return {ok:r.ok}}""","text" if murmur else "speech")
            assert data["ok"]
            page.wait_for_timeout(1800)
            state=page.request.get(url+"/api/state").json()
            cues=[r for r in state["actions"] if r["kind"]=="breath"]
            takes=page.evaluate("takes")
            print(kind,[r["args"]["name"] for r in cues],[r["status"] for r in cues],len(takes),takes[:2],flush=True)
            assert not errors and len(cues)==1 and cues[0]["args"]["name"]==kind,errors
            assert len(state["messages"])==2
            starts=[t for t in takes if t["kind"]=="start"]
            assert len(starts)>=2 and starts[0]["peak"]>.01 and starts[-1]["peak"]==0
            assert starts[1]["at"]-starts[0]["at"]>.28 and cues[0]["status"]=="done"
            if murmur:
                assert not any(a["kind"]=="murmur" for a in state["actions"])
            return dict(mode=kind,murmur=murmur,wait_ms=delay,duration_s=round(starts[0]["span"],3),
                        voice_after_ms=round((starts[1]["at"]-starts[0]["at"])*1000),status=cues[0]["status"])
        finally:
            browser.close()


ECHO_INPUT=r"""
// Render the listener's real output back into its microphone 71 ms later.
// Neither the output nor the synthetic visitor ever uses a physical input.
window.events=[]
window.levels=[]
let silentCtx
navigator.mediaDevices.getUserMedia=async()=>{
  silentCtx??=new AudioContext()
  return silentCtx.createMediaStreamDestination().stream
}
window.AudioWorkletNode=class extends AudioWorkletNode{
  constructor(ctx,name,options){
    super(ctx,name,options)
    if(name!=='digitalhuman-listener')return
    const delay=ctx.createDelay(.2),gain=ctx.createGain()
    delay.delayTime.value=.071
    gain.gain.value=.19
    this.connect(delay).connect(gain).connect(this,0,0)
    this.port.addEventListener('message',({data})=>events.push({kind:data.kind,at:ctx.currentTime}))
    this.port.start()
    const meter=source=>{
      const analyser=ctx.createAnalyser()
      analyser.fftSize=512
      source.connect(analyser)
      const pcm=new Float32Array(analyser.fftSize)
      return ()=>{
        analyser.getFloatTimeDomainData(pcm)
        let peak=0
        for(const x of pcm)peak=Math.max(peak,Math.abs(x))
        return peak
      }
    }
    const source=ctx.createBufferSource(),out=meter(this),other=meter(source)
    source.connect(this,0,0)
    // The fixture's TTS is silent. Use an independent voiced onset with
    // harmonics, slowly changing pitch and a syllabic envelope instead.
    const sample=ctx.createBuffer(1,ctx.sampleRate*.8,ctx.sampleRate)
    const pcm=sample.getChannelData(0)
    for(let i=0;i<pcm.length;i++){
      const t=i/ctx.sampleRate,phase=2*Math.PI*(174*t+24*t*t)
      pcm[i]=.09*(.85-.28*Math.cos(32*t))*(Math.sin(phase)+.28*Math.sin(2*phase))
    }
    source.buffer=sample
    window.fire=()=>source.start()
    setInterval(()=>levels.push([ctx.currentTime,out(),other()]),6)
  }
}
"""


def echo_check(folder,interrupt):
    """Measure actual post-worklet samples. The returned signal is delayed by 71 ms."""
    clock=[datetime(2026,12,14,3,51).timestamp()]
    with isolated_server(Path(folder)/"echo.db",False,clock=lambda:clock[0],test_controls=False) as url,sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=["--disable-gpu"])
        page=browser.new_page(viewport={"width":1060,"height":764},locale="zh-CN")
        page.add_init_script(ECHO_INPUT)
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)[:128]))
        try:
            page.goto(url,wait_until="domcontentloaded")
            expect(page.locator("#connection")).to_contain_text("Flash 在线",timeout=16000)
            page.click("#performance")
            page.check("#s-continuous")
            expect(page.locator("#continuous")).to_be_visible()
            page.wait_for_timeout(450)
            clock[0]+=23
            page.wait_for_function("levels.some(x=>x[1]>.024)",timeout=5100)
            page.wait_for_timeout(1000)
            assert not page.evaluate("events.some(e=>e.kind==='start')")
            if interrupt:
                page.evaluate("()=>fire()")
                page.wait_for_function("events.some(e=>e.kind==='start')",timeout=2400)
                # Stop sampling before the fixture can produce a spoken answer.
                page.wait_for_timeout(275)
            else:
                page.wait_for_timeout(3120)
            frames,events=page.evaluate("[levels,events]")
            starts=[e for e in events if e["kind"]=="start"]
            voice=[t for t,out,_ in frames if out>.005]
            partner=[t for t,_,v in frames if v>.004]
            assert not errors and voice
            result=dict(mode="barge" if interrupt else "echo",output_s=round(voice[-1]-voice[0],3),
                        starts=len(starts),echo_gain=.19,echo_ms=71)
            if interrupt:
                assert len(starts)==1 and partner
                result["last_audible_ms"]=round((voice[-1]-partner[0])*1000)
                assert -100<result["last_audible_ms"]<200,result
            else:
                assert not starts and not any(e["kind"] in ("hearing","asr","say") for e in events),events[-8:]
                assert result["output_s"]>2.6
            print(result,flush=True)
            return result
        finally:
            browser.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    args.out.mkdir(exist_ok=True,parents=True)
    results=[]
    for mode in ("restored","enabled","mute","no_body"):
        with tempfile.TemporaryDirectory(dir=ROOT/"var") as lab:
            result=check(lab,mode)
            if mode=="restored":
                (args.out/"yawn.jpg").write_bytes((Path(lab)/"yawn.jpg").read_bytes())
            results.append(result)
    for kind,delay in (("gasp",520),("release",520),("gasp",0),("release",0)):
        with tempfile.TemporaryDirectory(dir=ROOT/"var") as lab:
            results.append(reflex_check(lab,kind,delay))
    with tempfile.TemporaryDirectory(dir=ROOT/"var") as lab:
        results.append(reflex_check(lab,"release",delay=0,murmur=True))
    for interrupt in (False,True):
        with tempfile.TemporaryDirectory(dir=ROOT/"var") as lab:
            results.append(echo_check(lab,interrupt))
    (args.out/"breath.json").write_text(json.dumps(results,indent=2,ensure_ascii=False),encoding="utf8")
