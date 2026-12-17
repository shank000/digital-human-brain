"""Check the whole portrait, including raster layers, in a clean browser profile."""
import argparse
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright
from browser_check import ROOT, isolated_server

# Observe only the illustration's dependencies. Resetting a canvas clears its
# drawing buffer, the condition that caused the original scalp and torso loss.
FAULTS = """(()=>{
    const sources=new Set(), draw=CanvasRenderingContext2D.prototype.drawImage
    window.discardLayers=()=>{for(const c of sources)c.width=c.width}
    CanvasRenderingContext2D.prototype.drawImage=function(src,...args){
      if(this.canvas.id==='live-face'){
        if(src instanceof HTMLCanvasElement&&!src.isConnected)sources.add(src)
        if(src.id==='character'){
          if(window.imageFault==='blank')return
          if(window.imageFault==='throw')throw new DOMException('模拟资源丢失','InvalidStateError')
        }
      }
      return draw.call(this,src,...args)
    }
})()"""

# Test pixels in the hair, brow fringe, cheek, collar and sleeve. A test
# restricted to moving facial pixels would pass with the other layers missing.
PROBE = """c=>{
    const ctx=c.getContext('2d')
    const read=(x,y)=>Array.from(ctx.getImageData(x*c.width/1152,y*c.height/1536,1,1).data)
    const [hair,bangs,face,collar,sleeve]=[[579,150],[579,226],[579,520],[580,911],[290,1080]].map(v=>read(...v))
    return {hair,bangs,face,collar,sleeve}
}"""


def check(url,channel):
    out=ROOT/"var"/"layers"
    out.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        b=pw.chromium.launch(channel=None if channel=="shell" else channel)
        p=b.new_page(viewport={"width":1878,"height":1409},locale="zh-CN")
        errors=[]
        p.on("pageerror",lambda err:errors.append(str(err)))
        p.add_init_script(FAULTS)
        p.goto(url,wait_until="networkidle")
        c=p.locator("#live-face")
        still=p.locator("#character")

        def check_layers():
            expect(c).to_be_visible()
            expect(still).to_be_hidden()
            data=c.evaluate(PROBE)
            assert all(col[3]>180 for col in data.values()),data
            assert data["bangs"][0]<145 and data["face"][0]>170,data
            return data

        check_layers()
        p.click("#fullscreen")
        p.wait_for_function("!!document.fullscreenElement")
        p.evaluate("""async()=>{
            const scene=await import('./scene.js')
            scene.amplitude(.34,.18,.17)
            scene.perform({kind:'gesture',args:{name:'tilt'}})
            window.discardLayers()
        }""")
        p.wait_for_timeout(370)
        print("fullscreen",check_layers(),flush=True)
        p.screenshot(path=out/(channel+"-fullscreen.jpg"),quality=91)
        p.evaluate("document.exitFullscreen()")
        p.wait_for_function("!document.fullscreenElement")
        p.evaluate("""async()=>{(await import('./scene.js')).amplitude(0)}""")
        # While the main surface is lost, keep the decoded original visible.
        c.evaluate("el=>{el.dispatchEvent(new Event('contextlost'));el.width=el.width}")
        p.wait_for_timeout(140)
        expect(still).to_be_visible()
        expect(c).to_be_hidden()
        c.evaluate("el=>el.dispatchEvent(new Event('contextrestored'))")
        check_layers()
        for fault in ("blank","throw"):
            p.evaluate("mode=>{window.imageFault=mode;document.dispatchEvent(new Event('visibilitychange'))}",fault)
            expect(still).to_be_visible()
            expect(c).to_be_hidden()
            p.evaluate("window.imageFault=''")
            check_layers()
        for w,h in ((390,844),(1024,768),(1680,680),(1878,1409),(1360,856)):
            p.set_viewport_size(dict(width=w,height=h))
            p.wait_for_timeout(190)
            check_layers()
            if w>900:
                assert p.evaluate("""()=>[...document.querySelectorAll('#tabs [data-tab]')].every(
                  btn=>{const r=document.createRange();r.selectNodeContents(btn)
                  return r.getClientRects().length===1&&btn.scrollWidth<=btn.clientWidth+1})"""),(w,h)
        assert not errors,errors
        b.close()
        print("PASS",channel,"全屏说话、临时图层清空、主画布丢失、空绘制、绘制异常、恢复动画及多尺寸标签")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--channel",default="msedge" if sys.platform=="win32" else "chromium")
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as d, isolated_server(Path(d)/"avatar.db") as url:
        check(url,args.channel)
