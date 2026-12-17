"""Browser frame pacing under a repeatable local conversation. No camera, microphone or credentials."""
import argparse
import json
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from browser_check import isolated_server


INIT = """()=>{
  const times=[], busy=[], faces=[], changes={}, socket={count:0,bytes:0}
  const read=()=>performance.now()
  const tick=()=>{times.push(read());requestAnimationFrame(tick)}
  requestAnimationFrame(tick)
  new PerformanceObserver(l=>busy.push(...l.getEntries().map(e=>e.duration))).observe({type:'longtask'})
  const clear=CanvasRenderingContext2D.prototype.clearRect
  CanvasRenderingContext2D.prototype.clearRect=function(...args){
    if(this.canvas.id==='live-face')faces.push(read())
    return clear.apply(this,args)
  }
  window.WebSocket=class extends WebSocket{
    constructor(...args){
      super(...args)
      this.addEventListener('message',e=>{socket.count++;socket.bytes+=e.data.length})
    }
  }
  document.addEventListener('DOMContentLoaded',()=>{
    for(const id of ['memories','tasks-list','present','caption','room-peek']){
      changes[id]=0
      new MutationObserver(list=>changes[id]+=list.length).observe(document.getElementById(id),
          {subtree:true,childList:true,characterData:true})
    }
  })
  const gaps=a=>a.slice(1).map((v,i)=>v-a[i])
  const quant=(a,p)=>Math.round((a.toSorted((a,b)=>a-b)[Math.floor(a.length*p)]||0)*10)/10
  window.measure=async duration=>{
    const boot=Math.round(faces[0]), start=read(), lateness=[]
    const box=document.getElementById('input')
    const id=setInterval(()=>{
      const at=read()
      box.value+='雨'
      box.dispatchEvent(new InputEvent('input',{bubbles:true}))
      requestAnimationFrame(()=>lateness.push(read()-at))
    },125)
    const say=()=>fetch('/api/say',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({text:'现在几点了？',modality:'text'})})
    const chat=setInterval(say,1750)
    await say()
    await new Promise(done=>setTimeout(done,duration))
    clearInterval(chat); clearInterval(id)
    const ms=read()-start, active=a=>a.filter(x=>x>=start)
    const elapsed=gaps(active(times)), face=active(faces)
    const pixels={}
    for(const el of document.querySelectorAll('canvas'))if(el.clientWidth>0)pixels[el.id||'studio']=el.width*el.height
    return {firstAnimation:boot,ms:Math.round(ms),frames:face.length,faceFps:Math.round(10000*face.length/ms)/10,
      faceP95:quant(gaps(face),.95),rafP50:quant(elapsed,.5),rafP95:quant(elapsed,.95),
      late50:elapsed.filter(d=>d>50).length,late100:elapsed.filter(d=>d>100).length,
      longest:quant(elapsed,.9999),inputRafP95:quant(lateness,.95),inputSamples:lateness.length,
      longTasks:busy.length,mutations:changes,socket,pixels}
  }
}"""


def run(args):
    with tempfile.TemporaryDirectory() as d, isolated_server(Path(d)/"frames.db",test_controls=False) as url, sync_playwright() as pw:
        browser=pw.chromium.launch(channel=None if args.channel=="shell" else args.channel)
        results=[]
        for i in range(args.runs):
            page=browser.new_page(viewport=dict(width=1536,height=864),device_scale_factor=args.dpr,locale="zh-CN")
            errors=[]
            page.on('pageerror',lambda e:errors.append(e.stack or str(e)))
            page.on('requestfailed',lambda r:errors.append((r.url,r.failure)))
            page.add_init_script("("+INIT+")()")
            cdp=page.context.new_cdp_session(page)
            cdp.send("Performance.enable")
            def metrics():
                return {x["name"]:x["value"] for x in cdp.send("Performance.getMetrics")["metrics"]}
            page.goto(url)
            page.wait_for_selector("#live-face:visible")
            page.wait_for_timeout(650)
            if args.css:
                page.add_style_tag(content=args.css)
            before=metrics()
            r=page.evaluate("d=>measure(d)",args.ms)
            after=metrics()
            for key in ["TaskDuration","ScriptDuration","LayoutDuration","RecalcStyleDuration"]:
                r[key]=round((after[key]-before[key])*1000,1)
            assert not errors and r["frames"]>0 and r["socket"]["count"]>1,(errors,r)
            print(i+1,r,flush=True)
            results.append(r)
            page.close()
        browser.close()
    if args.output:
        args.output.write_text(json.dumps(dict(channel=args.channel,dpr=args.dpr,css=args.css,runs=results),
                              ensure_ascii=False,indent=2),encoding="utf8")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--channel",default="msedge")
    p.add_argument("--runs",type=int,default=3)
    p.add_argument("--dpr",type=float,default=1.25)
    p.add_argument("--ms",type=int,default=6000)
    p.add_argument("--css",default="")
    p.add_argument("--output",type=Path)
    run(p.parse_args())
