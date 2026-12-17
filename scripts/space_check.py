"""Feed moving printed cards to an actual MediaStream in an isolated browser room."""
import argparse
from pathlib import Path
import sys
import tempfile
from playwright.sync_api import sync_playwright, expect

from browser_check import isolated_server, ROOT

# No installed webcam or remote inference needed. The decoder, worker, video, event API,
# brain, on-screen actor, gaze, receipt and spoken answer all run through product code.
CAMERA = """async () => {
const c=document.createElement('canvas')
c.width=960;c.height=600
const ctx=c.getContext('2d'), cards=[]
for(const n of [14,27]){
  const i=new Image()
  i.src='./card-'+n+'.svg'
  await i.decode()
  cards.push(i)
}
window.cardsAt=(anchor,focus,size=134)=>{
  const paint=ctx.createLinearGradient(0,0,960,600)
  paint.addColorStop(0,'#608687');paint.addColorStop(1,'#cf905e')
  ctx.fillStyle=paint;ctx.fillRect(0,0,960,600)
  ctx.fillStyle='#49352c';ctx.fillRect(0,428,960,172)
  if(anchor)ctx.drawImage(cards[0],anchor-size/2,461-size/2,size,size)
  if(focus)ctx.drawImage(cards[1],focus-53,173,106,106)
}
window.cardsAt(370,90)
window.feed=c.captureStream(16)
navigator.mediaDevices.getUserMedia=async ()=>window.feed
}"""

def check(channel):
    with tempfile.TemporaryDirectory() as d, isolated_server(Path(d)/'space.db') as url,sync_playwright() as p:
        browser=p.chromium.launch(channel=None if channel=="shell" else channel,headless=True,args=['--disable-webgl'])
        pg=browser.new_page(viewport={'width':1152,'height':720},locale='zh-CN')
        errors,uploads=[],[]
        pg.on("pageerror",lambda e:errors.append(str(e)))
        pg.on("console",lambda m:errors.append(m.text) if m.type=="error" else None)
        pg.on("request",lambda r:uploads.append(r.url) if "/api/vision" in r.url else None)
        pg.on("requestfailed",lambda r:print("resource failed",r.url[:90],r.failure,flush=True))
        pg.goto(url,wait_until="networkidle")
        def snapshot():
            return pg.request.get(url+"/api/state").json()
        def ask(line):
            pg.fill("#input",line)
            pg.press("#input","Enter")
        def gaze():
            return next(a for a in reversed(snapshot()["actions"]) if a["kind"]=="gaze")
        pg.evaluate(CAMERA)
        pg.click('[data-open="world"]')
        pg.click('[data-do=space]')
        pg.click('[data-do=start-space]')
        expect(pg.locator('#room')).to_have_attribute("data-space","on")
        expect(pg.locator('#room')).to_have_attribute("data-lock","tracked",timeout=9000)
        status=pg.locator('#space-label')
        expect(status).to_contain_text("在左")
        expect(pg.locator('#focus')).to_have_text("关注卡")
        face=pg.locator('#live-face')
        pg.wait_for_timeout(350)
        old=face.bounding_box()
        assert gaze()["args"]["yaw"]<0 and "xyz" not in gaze()["args"]
        assert not snapshot()["messages"]
        ask("关注卡在画面哪边？")
        expect(pg.locator("#subtitle")).to_contain_text("左侧")
        pg.wait_for_timeout(300)
        pg.evaluate("cardsAt(556,842,101)")
        expect(status).to_contain_text("在右")
        pg.wait_for_timeout(450)
        here=face.bounding_box()
        offset=lambda b:b['x']+b['width']/2
        assert offset(here)>offset(old)+150 and here['width']<old['width']*.9, (old,here)
        a=gaze()
        assert a["args"]["yaw"]>0 and a["status"]=="done",a
        ask("关注卡距离你有多远？")
        expect(pg.locator("#subtitle")).to_contain_text("量不出")
        pg.evaluate("cardsAt(0,0)")
        expect(pg.locator('#room')).to_have_attribute("data-lock","held")
        expect(status).not_to_contain_text("在右")
        ask("关注卡在哪边？")
        expect(pg.locator("#subtitle")).to_contain_text("没定位到")
        pg.evaluate("cardsAt(438,120)")
        expect(status).to_contain_text("在左")
        pg.click("#space-stop")
        expect(pg.locator('#space-bar')).not_to_be_visible()
        assert pg.evaluate("feed.getTracks().every(t=>t.readyState==='ended')")
        pg.wait_for_timeout(280)
        assert snapshot()["state"]["world"].get("marker",{}).get("value","lost")=="lost"
        assert not uploads and not errors, (uploads,errors)
        pg.goto('about:blank')
        pg.close()
        browser.close()
        print("PASS 座位卡移动与缩放、关注卡左右转头及回执、拒绝推算距离、遮挡、找回、退出释放摄像头，未上传帧。")

if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("--channel",default="msedge" if sys.platform=="win32" else "chromium")
    check(args.parse_args().channel)
