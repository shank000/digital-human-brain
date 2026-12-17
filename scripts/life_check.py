"""End-to-end browser probes with a synthetic audio stream. Never opens a real microphone."""
import argparse
import json
from pathlib import Path
import tempfile
import sys
import time
from playwright.sync_api import sync_playwright,expect
from browser_check import isolated_server,ROOT

AUDIO=r"""
async () => {
  const ctx=new AudioContext()
  const bus=ctx.createMediaStreamDestination()
  // Use a dedicated virtual stream. Sending no input tests manual empty recordings.
  navigator.mediaDevices.getUserMedia=async()=>bus.stream.clone()
  await ctx.resume()
  window.probe=async(kind)=>{
    let sample
    if(kind==='speech'){
      const response=await fetch('/api/voice',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({text:'今天我去公园看了半天的鸭子。'})})
      sample=await ctx.decodeAudioData(await response.arrayBuffer())
    }else{
      sample=ctx.createBuffer(1,ctx.sampleRate*.92,ctx.sampleRate)
      const points=sample.getChannelData(0)
      let seed=16
      for(let i=0;i<points.length;i++){
        const t=i/ctx.sampleRate
        seed=(seed*1684525+1013904223)>>>0
        const carrier=kind==='breath'?(seed/4294967296-.5)*3.4:Math.sin(2*Math.PI*201*t)
        points[i]=carrier*.005*(1-Math.exp(-32*t))*Math.exp(-2.4*t)
      }
    }
    const player=ctx.createBufferSource()
    player.buffer=sample
    player.connect(bus)
    player.start(ctx.currentTime+.34)
  }
}"""


def run(url,channel,live):
    log={"upstream":"DeepSeek" if live else "test fixtures","audio":"合成输入，虚拟麦克风"}
    out=ROOT/"var"/("room-live" if live else "room-mock")
    out.mkdir(exist_ok=True,parents=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(channel=None if channel=="shell" else channel,headless=True,args=["--disable-webgl","--disable-gpu","--autoplay-policy=no-user-gesture-required"])
        pg=browser.new_page(viewport={"width":1344,"height":820},locale="zh-CN")
        errors=[]
        pg.on("pageerror",lambda exc:errors.append(str(exc)))
        pg.on("console",lambda m:errors.append(m.text) if m.type=="error" else None)
        pg.set_default_timeout(16000)
        pg.goto(url,wait_until="networkidle")
        expect(pg.locator("#connection")).to_contain_text("Flash 在线")
        def screen(name):
            pg.wait_for_timeout(230)
            pg.screenshot(path=out/(name+".jpg"),quality=93)
        def state():
            return pg.request.get(url+"/api/state").json()
        def settle(match,timeout=45):
            start=time.monotonic()
            while True:
                s=state()
                if match(s):
                    return s
                if time.monotonic()-start>timeout or errors:
                    raise AssertionError((s["phase"],s["choice"],s["messages"][-2:],s["state"]["phone"]["error"],errors))
                pg.wait_for_timeout(125)
        def end():
            return settle(lambda s:s["phase"]=="idle")
        def send(q):
            pg.fill("#input",q)
            pg.press("#input","Enter")
        screen("desktop")
        pg.evaluate(AUDIO)
        pg.click("#performance")
        for tone in ("air","raw","close"):
            pg.click("[data-do=tone-"+tone+"]")
            expect(pg.locator("[data-do=tone-"+tone+"]")).to_have_class("chip active")
        pg.check("#s-continuous")
        expect(pg.locator("#continuous")).to_be_visible()
        # The controls appear before the AudioWorklet processes its first block.
        # Wait for a level report before driving the separate virtual input clock.
        pg.wait_for_function("document.getElementById('continuous').style.getPropertyValue('--mic-level') !== ''")
        pg.evaluate("probe('breath')")
        check=settle(lambda s:s["messages"] and s["messages"][-1]["source"]=="hearing",11)
        log["sigh"]=check["messages"][-1]["text"]
        assert "好像" in log["sigh"] and len(check["messages"])==1
        expect(pg.locator("#subtitle")).to_contain_text("好像")
        screen("listen")
        end()
        print("气声",log["sigh"],flush=True)
        pg.evaluate("probe('speech')" if live else "probe('faint')")
        if live:
            said=settle(lambda s:any(m["source"]=="speech" for m in s["messages"]))
            log["real_asr"]=next(m["text"] for m in said["messages"] if m["source"]=="speech")
            assert "鸭" in log["real_asr"]
            end()
            print("转写",log["real_asr"],flush=True)
        else:
            missed=settle(lambda s:s["messages"][-1]["source"]=="clarify",12)
            log["unclear"]=missed["messages"][-1]["text"]
            assert "再说" in log["unclear"] and not any(m["role"]=="user" for m in missed["messages"])
            end()
        pg.click("#continuous")
        pg.click("#audio")
        calls=[]
        pg.on("response",lambda res:calls.append((res.url.split("/api/")[-1],res.status)) if "/api/" in res.url else None)
        pg.click("#mic")
        expect(pg.locator("#mic")).to_have_class("icon listening")
        pg.wait_for_timeout(700)
        pg.click("#mic")
        try:
            expect(pg.locator("#subtitle")).to_contain_text("麦克风")
        except AssertionError:
            print(calls,pg.locator("#toast").text_content(),state()["choice"],errors,flush=True)
            raise
        log["no_input"]=end()["messages"][-1]["text"]
        pg.click("#day")
        pg.select_option("#phone-topic","雨后的气味")
        pg.click("[data-do=read-now]")
        result=settle(lambda s:s["state"]["phone"]["notes"] or s["state"]["phone"]["error"],70)
        pstate=result["state"]["phone"]
        assert pstate["notes"],pstate["error"]
        end()
        expect(pg.locator(".reading-note")).to_have_count(1)
        n=pstate["notes"][0]
        log["note"]={k:n[k] for k in ["title","url","take","question"]}
        screen("phone")
        print("手机",n["title"],flush=True)
        pg.locator(".reading-note summary").click()
        assert pg.locator(".reading-note a").get_attribute("href")==n["url"]
        pg.click("#close")
        send("这个说法好像不对。")
        settle(lambda packet:packet["state"]["phone"]["notes"][0]["status"]=="questioned")
        end()
        pg.click("#day")
        pg.click('[data-do="day:phone"]')
        expect(pg.locator(".reading-note")).to_contain_text("待核实")
        pg.click("#close")
        send("你先睡一会吧")
        expect(pg.locator("#subtitle")).to_contain_text("眯")
        end()
        pg.wait_for_timeout(1100)
        screen("sleep")
        send("醒醒")
        expect(pg.locator("#subtitle")).to_contain_text("醒了")
        end()
        pg.click("#day")
        pg.click('[data-do="day:life"]')
        expect(pg.locator(".day-line").first).to_contain_text("醒来")
        screen("routine")
        pg.click("#close")
        pg.set_viewport_size({"width":390,"height":844})
        send("笑一下")
        expect(pg.locator("#subtitle")).to_contain_text("微笑")
        pg.wait_for_timeout(820)
        screen("mobile")
        for w in [320,360,390,520,768]:
            pg.set_viewport_size({"width":w,"height":844})
            assert pg.evaluate("""()=>[...document.querySelectorAll('.shortcuts button')].every(b=>{
              const r=b.getBoundingClientRect();return r.x>=0 && r.right<=innerWidth+1})"""),w
        pg.set_viewport_size({"width":360,"height":760})
        pg.click("#day")
        pg.click('[data-do="day:phone"]')
        expect(pg.locator(".reading-note")).to_be_visible()
        assert pg.evaluate("document.querySelector('#detail').scrollWidth<=document.querySelector('#detail').clientWidth+1")
        screen("mobile-phone")
        assert not errors,errors
        pg.goto("about:blank")
        browser.close()
    (out/"result.json").write_text(json.dumps(log,ensure_ascii=False,indent=2),encoding="utf8")
    print("PASS",log["upstream"],"麦克风、转写、没听清/无输入、阅读与标疑、作息、手机布局")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--live",action="store_true")
    p.add_argument("--channel",default="msedge" if sys.platform=="win32" else "chromium")
    a=p.parse_args()
    with tempfile.TemporaryDirectory() as d, isolated_server(Path(d)/"tmp.db",a.live) as url:
        run(url,a.channel,a.live)
