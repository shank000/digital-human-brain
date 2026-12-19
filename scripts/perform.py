"""Record a controlled interaction and render it with the same browser puppet.

python scripts/perform.py --capture  # Cloud calls against a fresh throw-away database
python scripts/perform.py --render   # Local playback, requires Playwright and FFmpeg
"""
import argparse
import asyncio
import base64
from contextlib import closing
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Hearing,Observation,Receipt,Utterance
from digitalhuman import hearing,voice

OUT=ROOT/"var"/"performance"
SCRIPT=["我叫小满。","数字人，看看窗外。","我分几条说，等我说完再回答。",
        "今天我收到录用通知了！","但我也有点舍不得现在的同事。",
        "我说完了，你怎么看？","你还记得我叫什么吗？"]
DAY=["一声很轻的叹息","没什么，开了四个小时的会。","你知道我们那儿的“月亮折纸日”是什么意思吗？",
     "就是把没说出口的愿望折成纸船。","雨停后，她自己翻了翻 B 站。","你先睡一会吧。","数字人，醒醒。","还记得月亮折纸日是什么意思吗？"]
FPS=30
RATE=voice.RATE


async def capture(daily=False):
    OUT.mkdir(exist_ok=True,parents=True)
    config=Config.from_env()
    now=[datetime(2026,12,13,10,15).timestamp()]
    with tempfile.TemporaryDirectory() as d,closing(Brain(replace(config,db=Path(d)/"episode.db"),
            clock=(lambda:now[0]) if daily else time.time)) as b:
        if not b.model.ready:
            raise RuntimeError("请先连接 DeepSeek")
        b.subscribe()
        rows=[]
        try:
            lines=DAY if daily else SCRIPT
            for k,line in enumerate(lines):
                reset=k==len(lines)-1
                if reset:
                    b.reset_session()
                started=time.monotonic()
                if daily and k==0:
                    t=np.arange(14400)/16000
                    samples=(np.random.default_rng(16).normal(0,.004,len(t))*(1-np.exp(-t*30))*np.exp(-t*2.4))
                    event=await hearing.hear(b.model.api,hearing.analyze(np.pad(samples,(4000,12300))),"continuous")
                    assert event["kind"]=="breath"
                    b.floor(True)
                    b.heard(Hearing(kind=event["kind"],turn=b.audio_turn))
                elif daily and k==4:
                    b.observe(Observation(kind="rain",value="off"))
                    now[0]+=690
                    b.tick()
                    assert b.phase=="reading", b.last_choice
                    await b.thinking
                    if b.s["phone"]["error"]:
                        raise RuntimeError(b.s["phone"]["error"])
                    now[0]+=27
                    b.tick()
                    assert b.speaking and b.history()[-1]["source"]=="reading"
                else:
                    b.user(Utterance(text=line))
                if b.thinking:
                    await b.thinking
                wait=time.monotonic()-started
                if b.model.error:
                    raise RuntimeError(b.model.error)
                s=b.snapshot()
                actions=[a for a in s["actions"] if a["status"]=="pending"]
                speech=next((a["args"]["text"] for a in actions if a["kind"]=="speak"),"")
                moves=[dict(kind=a["kind"],args=a["args"]) for a in actions if a["kind"] in ("gesture","gaze")]
                print(line,"→",speech or "（无发言）",s["emotion"]["name"],[m["args"].get("name") or m["args"].get("target") for m in moves],flush=True)
                row=dict(line=line,reply=speech,reset=reset,elapsed=round(wait,3),moves=moves,
                         emotion=s["emotion"],holding=s["attention"]["holding"],source=s["messages"][-1]["source"])
                if daily:
                    row.update(day=True,life=s["state"]["life"]["mode"])
                    assert speech, (line,b.last_choice)
                    if k==4:
                        note=s["state"]["phone"]["notes"][0]
                        row.update(link=note["url"],topic=note["topic"])
                    if k==5:
                        assert row["life"]=="sleep"
                    if reset:
                        assert row["source"]=="memory" and "纸船" in speech
                    now[0]+=9
                elif k in (1,2,3,4):
                    assert not speech
                if not daily and k==1:
                    assert any(m["args"].get("target")=="window" for m in moves)
                if not daily and k in (2,3,4):
                    assert row["holding"]
                if not daily and k==4:
                    assert len(row["emotion"]["coexisting"])==2
                if not daily and k==5:
                    assert speech and not row["holding"] and row["source"]=="model"
                    assert len(row["emotion"]["coexisting"])==2 and "窗外" not in speech
                if reset and not daily:
                    assert row["source"]=="memory" and "小满" in speech
                if speech:
                    pcm=b"".join([block async for block in b.model.api.speech(speech,"stella")])
                    assert len(pcm)>2000
                    (OUT/f"turn-{k}.pcm").write_bytes(pcm)
                    row["duration"]=len(pcm)/(RATE*2)
                rows.append(row)
                for a in actions:
                    b.acknowledge(Receipt(action_id=a["id"],status="done"))
            (OUT/"interaction.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
        finally:
            await b.model.api.close()


def colour(page,pcm,mood):
    """Use the production web voice graph offline, then measure the exact filtered samples."""
    data=page.evaluate("""async ([base64,pace])=>{
      const {voiceTone}=await import('./sound.js')
      const bytes=Uint8Array.from(atob(base64),c=>c.charCodeAt(0))
      const arr=new Int16Array(bytes.buffer)
      const ctx=new OfflineAudioContext(1,Math.ceil(arr.length/pace)+1200,24000)
      const input=ctx.createBuffer(1,arr.length,24000)
      const track=input.getChannelData(0)
      for(let i=0;i<arr.length;i++)track[i]=arr[i]/32768
      const src=ctx.createBufferSource()
      const tone=voiceTone(ctx,'close',ctx.destination)
      src.buffer=input
      src.playbackRate.value=pace
      src.connect(tone.input)
      src.start(0)
      const out=(await ctx.startRendering()).getChannelData(0)
      const result=Int16Array.from(out,x=>Math.max(-32767,Math.min(32767,x*32767)))
      const binary=new Uint8Array(result.buffer)
      let str=''
      for(let i=0;i<binary.length;i+=16384)str+=String.fromCharCode(...binary.subarray(i,i+16384))
      return btoa(str)
    }""",[base64.b64encode(pcm.tobytes()).decode("ascii"),voice.RATES.get(mood,1)])
    return np.frombuffer(base64.b64decode(data),dtype="<i2")
def timeline(page=None):
    rows=json.loads((OUT/"interaction.json").read_text("utf8"))
    audio=[]
    segments=[]
    n=0
    def segment(seconds,k,mode,pcm=None):
        nonlocal n
        ticks=round(seconds*FPS)
        size=ticks*RATE//FPS
        segments.append(dict(at=n,index=k,mode=mode))
        audio.append(np.zeros(size,dtype=np.int16) if pcm is None else np.pad(pcm,(0,size-len(pcm))))
        n+=ticks
    segment(.66,0,"idle")
    for k,r in enumerate(rows):
        if r["reset"]:
            segment(1.15,k,"reset")
        if r.get("topic"):
            segment(2.7,k,"reading")
        else:
            segment(max(.8,min(1.72,len(r["line"])*.07)),k,"hear")
        if r["source"]=="model":
            segment(.78,k,"think")
        if r["reply"]:
            pcm=np.fromfile(OUT/f"turn-{k}.pcm",dtype="<i2")
            if page and r.get("day"):
                pcm=colour(page,pcm,r["emotion"]["name"])
            segment(len(pcm)/RATE+.49,k,"reply",pcm)
            if r.get("life")=="sleep":
                segment(2.03,k,"sleep")
        else:
            segment(1.5 if k==1 else 1.13,k,"quiet")
    segment(.49,len(rows)-1,"end")
    samples=np.concatenate(audio)
    (OUT/"sound.wav").write_bytes(voice.wav(samples.tobytes()))
    # Offline equivalent of the live microphone-independent Web Audio meter.
    frames=samples.reshape(n,-1).astype(np.float32)/32768
    level=np.clip((np.sqrt(np.mean(frames**2,axis=1))-.004)*8.8,0,1)
    spectrum=np.abs(np.fft.rfft(frames*np.hanning(frames.shape[1]),axis=1))
    hz=np.fft.rfftfreq(frames.shape[1],d=1/RATE)
    lo,mid,hi=[spectrum[:,(hz>=l)&(hz<h)].sum(axis=1) for l,h in [(60,740),(740,1650),(1650,4000)]]
    total=lo+mid+hi+.00001
    meter=np.stack([level,np.clip((lo-.3*mid-hi)/total,0,1),np.clip(hi*1.7/total,0,1)],axis=1)
    return dict(rows=rows,segments=segments,levels=meter.round(4).tolist(),fps=FPS)


def render(channel):
    from playwright.sync_api import sync_playwright
    from browser_check import isolated_server
    with tempfile.TemporaryDirectory() as d, isolated_server(Path(d)/'replay.db') as url,sync_playwright() as p:
        browser=p.chromium.launch(channel=None if channel=="shell" else channel,headless=True,
            args=["--disable-webgl","--disable-gpu","--renderer-process-limit=1","--disable-extensions"])
        pg=browser.new_page(viewport=dict(width=1280,height=720))
        pg.goto(url+"/cards.html")
        data=timeline(pg)
        pg.evaluate((ROOT/"scripts"/"render.mjs").read_text("utf8"),data)
        target=ROOT/"dist"/("数字人-她的日常.mp4" if data["rows"][0].get("day") else "数字人-动漫互动.mp4")
        target.parent.mkdir(exist_ok=True)
        # Record an explicit motion timeline. The subtitle reading pauses do not measure API latency.
        args=["ffmpeg","-loglevel","error","-y","-threads","1","-filter_threads","1","-f","image2pipe","-vcodec","mjpeg",
              "-framerate",str(FPS),"-i","-","-i",str(OUT/"sound.wav"),"-c:v","libx264","-threads","2",
              "-preset","veryfast","-crf","16","-pix_fmt","yuv420p","-c:a","aac","-b:a","128k","-movflags","+faststart",str(OUT/"render.mp4")]
        total=len(data["levels"])
        # Render before encoding so the browser and encoder don't compete for commit.
        with tempfile.TemporaryFile(dir=OUT) as frames:
            for n in range(total):
                jpg=base64.b64decode(pg.evaluate("n=>window.render(n)",n))
                frames.write(jpg)
                if n%60==0:
                    (OUT/f"frame-{n}.jpg").write_bytes(jpg)
                    print(n,"/",total,flush=True)
            pg.close()
            browser.close()
            frames.seek(0)
            subprocess.run(args,stdin=frames,check=True)
        (OUT/"render.mp4").replace(target)
        print(target,round(total/FPS,2),"秒")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--capture",action="store_true")
    cli.add_argument("--render",action="store_true")
    cli.add_argument("--channel",default="msedge" if sys.platform=="win32" else "chromium")
    cli.add_argument("--daily",action="store_true",help="单独录制轻叹、好奇、手机、睡醒和记忆场景")
    args=cli.parse_args()
    if args.daily:
        OUT=ROOT/"var"/"daily-movie"
    if args.capture:
        asyncio.run(capture(args.daily))
    if args.render:
        render(args.channel)
    if not (args.capture or args.render):
        cli.print_help()
