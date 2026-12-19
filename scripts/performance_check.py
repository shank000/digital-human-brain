"""An isolated synthetic request spanning ASR correction, new version and audio ACKs."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import tempfile
import time

from browser_check import isolated_server, ROOT
from playwright.sync_api import sync_playwright,expect
from digitalhuman.store import Store

CASES=[
    ("重来", "你重来一遍。", "h-star"),
    ("带词", "我不是要你哼，我是要你唱，你连带歌词一起唱出来。", "star"),
    ("换歌", "换一首，哼一下周杰伦的《晴天》吧。", "pop-516"),
    ("不要换版本", "只要这首的带词版本，别哼了。", None),
    ("取消", "先别唱了，算了。", None),
]
SEED=[
    ("user","你能不能哼一段童谣《小星星》？","speech"),
    ("assistant","《发如雪》 · 轻哼一小段","song_done"),
    ("user","我点的是《小星星》，刚才怎么是另一首？","text"),
    ("assistant","我怎么拐到《发如雪》去了。要不我重来一遍？","model")
]


def run(output,hour):
    result=[]
    with tempfile.TemporaryDirectory(dir=ROOT/"var") as lab:
        t0=time.monotonic()
        def clock():
            return datetime(2026,12,14,hour,23).timestamp()+time.monotonic()-t0
        path=Path(lab)/"trial.db"
        from digitalhuman import mind
        store=Store(path)
        state=mind.initial(clock()-90)
        with store.db:
            store.save(state)
            for i,(role,utterance,medium) in enumerate(SEED):
                store.append(clock()-60+12*i,state["session"],role,utterance,medium)
        store.close()
        with isolated_server(path,True,clock=clock,test_controls=False) as url,sync_playwright() as p:
            browser=p.chromium.launch(headless=True,args=["--disable-gpu"])
            page=browser.new_page(viewport={"width":1068,"height":760},locale="zh-CN")
            faults=[]
            page.on("pageerror",lambda e:faults.append(type(e).__name__))
            page.add_init_script("""
               const original=AudioBufferSourceNode.prototype.start;
               addEventListener('keydown',e=>{if(e.key==='Enter'){
                 window.heard=[];window.submitted=performance.now()
               }},true)
               AudioBufferSourceNode.prototype.start=function(at){
                  const pcm=this.buffer.getChannelData(0);
                  const sample=pcm.findIndex(v=>Math.abs(v)>.012)
                  if(window.heard&&sample>=0)window.heard.push(
                    Math.round(performance.now()-window.submitted+
                      (at-this.context.currentTime+sample/this.buffer.sampleRate)*1000))
                  return original.apply(this,arguments)
               }
            """)
            try:
                page.goto(url,wait_until="domcontentloaded")
                expect(page.locator("#connection")).to_contain_text("Flash 在线",timeout=19000)
                def snapshot():
                    return page.request.get(url+"/api/state").json()
                for slug,line,track in CASES:
                    before=snapshot()
                    prior=max((a["id"] for a in before["actions"]),default=0)
                    page.fill("#input",line)
                    page.press("#input","Enter")
                    seen=False
                    start=time.monotonic()
                    while time.monotonic()-start<43:
                        s=snapshot()
                        active=[a for a in s["actions"] if a["id"]>prior and a["kind"]=="sing"]
                        if active and "《" in page.locator("#speaker-name").text_content():
                            seen=True
                        if (s["phase"]=="idle" and any(m["text"]==line for m in s["messages"])
                                and not (s["harness"].get("focus") or {}).get("state")=="待继续"):
                            break
                        page.wait_for_timeout(145)
                    times=page.evaluate("window.heard||[]")
                    song=active[-1]["args"]["track"] if active else None
                    kind=s["messages"][-1]["source"]
                    passed=(song==track and not faults and (not track or (kind=="song_done" and seen and bool(times))))
                    record=dict(case=slug,expected=track,track=song,source=kind,audio_start_ms=times[0] if times else None,
                                chunks=len(times),title_seen=seen,focus=s["harness"].get("focus"),errors=list(faults),passed=passed)
                    if not track or not passed:
                        record["answer"]=s["messages"][-1]["text"][:110]
                    result.append(record)
                    print(json.dumps(record,ensure_ascii=False),flush=True)
                    output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
            finally:
                browser.close()
    return result


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--live",required=True,action="store_true",help="测试会向配置的云端发送合成对话。")
    ap.add_argument("--hour",type=int,choices=range(24),default=4)
    ap.add_argument("--out",type=Path,required=True)
    args=ap.parse_args()
    args.out.parent.mkdir(exist_ok=True,parents=True)
    result=run(args.out,args.hour)
    if len(result)!=len(CASES) or not all(row["passed"] for row in result):
        raise SystemExit(1)
