"""Play the same phrases from the real UI, separately from the installed room."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from browser_check import isolated_server
from playwright.sync_api import sync_playwright,expect


def check(url,out):
    out.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=["--autoplay-policy=no-user-gesture-required","--disable-gpu"])
        pg=browser.new_page(viewport={"width":925,"height":1040},locale="zh-CN")
        errors=[]
        pg.on("pageerror",lambda e:errors.append(str(e)))
        pg.add_init_script("""window.clips=[];
        const play=AudioBufferSourceNode.prototype.start;
        AudioBufferSourceNode.prototype.start=function(t,...args){
          if(this.buffer?.sampleRate===24000 && this.buffer.numberOfChannels===1){
            const sample={duration:this.buffer.duration,ended:false};
            window.clips.push(sample);
            this.addEventListener("ended",()=>sample.ended=true);
          }
          return play.call(this,t,...args)
        }""")
        pg.goto(url,wait_until="networkidle")
        def history():
            return [m["id"] for m in pg.request.get(url+"/api/state").json()["messages"]]
        before=history()
        pg.locator("#performance").click()
        pg.locator('[data-do="inflection-ask"]').scroll_into_view_if_needed()
        pg.wait_for_timeout(350)
        pg.locator("#drawer").screenshot(path=out/"voice.png")
        bodies=[]
        for name in ("tell","ask","echo","when","what"):
            loc=pg.locator(f'[data-do="inflection-{name}"]')
            expect(loc).to_be_visible()
            pg.evaluate("()=>{window.clips=[]}")
            with pg.expect_response("**/api/voice/stream",timeout=15000) as heard:
                loc.click()
            response=heard.value
            assert response.ok,(response.status,response.text()[:80])
            body=response.request.post_data_json
            assert body["accent_width"]==2 and body["timing"] and body["intensity"]>0 and body["preview"]
            bodies.append(body)
            assert response.headers["x-digitalhuman-audio"]=="speech"
            frames=[json.loads(m) for m in response.text().splitlines()]
            assert frames[-1]=={"done":True}
            pg.wait_for_function("()=>window.clips.length>0 && window.clips.every(c=>c.ended)",timeout=10000)
            pg.wait_for_timeout(160)
            seconds=pg.evaluate("()=>window.clips.reduce((s,c)=>s+c.duration,0)")
            assert seconds>.1
            print(name,round(seconds,2),body["text"],body["accent"],flush=True)
        assert bodies[-1]["text"]==bodies[-2]["text"] and bodies[-1]["accent"]!=bodies[-2]["accent"]
        assert bodies[1]["text"]==bodies[2]["text"] and bodies[1]["color"]!=bodies[2]["color"]
        assert not errors,errors
        assert history()==before
        browser.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("var/inflection-ui"))
    parser.add_argument("--live",action="store_true")
    args=parser.parse_args()
    with TemporaryDirectory() as tmp,isolated_server(Path(tmp)/"ui.db",args.live) as url:
        check(url,args.out)
