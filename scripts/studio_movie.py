"""Record the unmodified web UI in an empty profile. Uses real DeepSeek calls.
No desktop, microphone, camera, production DB or third-party web page is captured.
Requires Playwright Chromium and FFmpeg. Set --scene solo to wait for a free choice.
"""
import argparse
import base64
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from datetime import datetime

from playwright.sync_api import sync_playwright,expect
from browser_check import ROOT,isolated_server

# Tee only the WebAudio destination in the isolated page. Leave playback untouched.
TAP=r"""(()=>{
  localStorage.setItem('digitalhuman-cloud-audio','on')
  const connect=AudioNode.prototype.connect
  let recorder,start,chunks=[],dest
  AudioNode.prototype.connect=function(...args){
    const result=connect.apply(this,args)
    const ctx=this.context
    if(args[0]===ctx.destination){
      if(window.virtualMic && !(this instanceof AudioWorkletNode))return result
      if(!dest){
        dest=ctx.createMediaStreamDestination()
        if(window.virtualMic){
          // Mix only the synthetic test participant into the evidence track.
          // DigitalHuman's part is tapped after the worklet's speaker gate.
          const user=ctx.createMediaStreamSource(window.virtualMic.stream)
          const volume=ctx.createGain()
          volume.gain.value=8
          connect.call(user,volume)
          connect.call(volume,dest)
        }
        const silent=ctx.createConstantSource()
        silent.offset.value=0
        connect.call(silent,dest)
        silent.start()
        recorder=new MediaRecorder(dest.stream,{mimeType:'audio/webm;codecs=opus',audioBitsPerSecond:128000})
        recorder.ondataavailable=e=>chunks.push(e.data)
        start=(performance.timeOrigin+performance.now())/1000
        recorder.start(500)
      }
      connect.call(this,dest)
    }
    return result
  }
  window.stopTap=async()=>{
    if(!recorder)return null
    await new Promise(done=>{recorder.onstop=done;recorder.stop()})
    const bytes=await new Blob(chunks).arrayBuffer()
    let text=''
    for(let k=0;k<bytes.byteLength;k+=8192)
      text+=String.fromCharCode(...new Uint8Array(bytes,k,Math.min(8192,bytes.byteLength-k)))
    return {start,encoded:btoa(text)}
  }
})()"""


def film(url,folder,args):
    video=[]
    events=[]
    errors=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel=None if args.channel=="shell" else args.channel,
            args=["--disable-webgl","--disable-gpu","--autoplay-policy=no-user-gesture-required"])
        page=browser.new_page(viewport={"width":1360,"height":856},locale="zh-CN",device_scale_factor=1)
        page.add_init_script(TAP)
        page.on("pageerror",lambda err:errors.append(str(err)))
        page.set_default_timeout(15500)
        page.goto(url,wait_until="networkidle")
        expect(page.locator("#connection")).to_contain_text("Flash 在线")
        def state():
            return page.request.get(url+"/api/state").json()
        def until(check,timeout=65):
            stop=time.monotonic()+timeout
            while time.monotonic()<stop:
                s=state()
                if check(s):
                    return s
                page.wait_for_timeout(180)
            raise RuntimeError((s["phase"],s["model"]["error"],s["state"]["home"]["last_error"]))
        def mark(label):
            at=page.evaluate("()=>(performance.timeOrigin+performance.now())/1000")
            events.append(dict(at=at,label=label))
            print(label,flush=True)
        def hide_pointer():
            page.mouse.move(1356,853)
        def do(action):
            page.locator('#drawer [data-do="'+action+'"]').first.click()
            hide_pointer()
        def capture(frame):
            cdp.send("Page.screencastFrameAck",{"sessionId":frame["sessionId"]})
            at=frame["metadata"]["timestamp"]
            if video and at-video[-1][0]<.034:
                return
            name=f"v{len(video):05d}.jpg"
            (folder/name).write_bytes(base64.b64decode(frame["data"]))
            video.append((at,name))
        cdp=page.context.new_cdp_session(page)
        cdp.on("Page.screencastFrame",capture)
        def start():
            cdp.send("Page.startScreencast",dict(format="jpeg",quality=91,maxWidth=1360,maxHeight=856,everyNthFrame=1))
        def idle():
            expect(page.locator("#interrupt")).to_be_hidden(timeout=92000)
            page.wait_for_timeout(580)
            now=state()
            if now["messages"]:
                mark(now["messages"][-1]["text"])
            if now["model"]["error"]:
                raise RuntimeError(now["model"]["error"])
        def submit(text):
            n=len(state()["messages"])
            page.fill("#input",text)
            page.wait_for_timeout(890)
            mark("输入 · "+text)
            page.press("#input","Enter")
            s=until(lambda s:len(s["messages"])>n and s["phase"] in ("idle","speaking"))
            if s["phase"]=="speaking":
                idle()
            else:
                mark("暂时没有说话")
            return s
        if args.scene=="night":
            # Only the local time of day is simulated. No injected gesture or reply.
            page.click("#input")
            hide_pointer()
            page.wait_for_timeout(5150)
            start()
            s=until(lambda s:bool(s["state"]["life"].get("last_yawn")),25)
            mark("数字人打哈欠")
            assert s["state"]["life"]["tired"]>.84 and not s["messages"]
            page.wait_for_timeout(1860)
            page.screenshot(path=ROOT/"var"/"night-yawn.jpg",quality=93)
            page.wait_for_timeout(3440)
            submit("数字人，夜都这么深了，你困不困呀？")
            page.wait_for_timeout(800)
        elif args.scene in ("relief","surprise"):
            # Text goes through the normal dialogue pipeline. A sound is a choice,
            # not a precondition for retaining the recording.
            page.click("#input")
            hide_pointer()
            start()
            page.wait_for_timeout(600)
            if args.scene=="relief":
                submit("我刚才发现手机里存着的毕业照全不见了。")
                page.wait_for_timeout(1100)
                submit("我在云盘翻到备份了，照片一张没少，真是虚惊一场。")
            else:
                submit("你知道我明天要见的那个网友是谁吗？竟然是我走散了十七年的亲姐姐！刚刚才对上照片的。")
            for a in state()["actions"]:
                if a["kind"]=="breath":
                    mark("播放回执 · "+a["args"]["name"]+" · "+a["status"])
            page.wait_for_timeout(680)
        elif args.scene=="care":
            page.click("#input")
            hide_pointer()
            start()
            page.wait_for_timeout(520)
            intro=submit("我都这么累了，你也不陪我聊天。")
            assert intro["messages"][-1]["source"]=="model"
            mark("感受 · "+"、".join(intro["psyche"]["feelings"]))
            page.click(".emotion")
            hide_pointer()
            expect(page.locator(".feel-pair")).to_be_visible()
            page.wait_for_timeout(1100)
            page.screenshot(path=ROOT/"dist"/"数字人-交织的感受.jpg",quality=93)
            page.wait_for_timeout(2000)
            page.click("#close")
            hide_pointer()
            submit("我的方案都改了六遍，临下班又被打回来了。")
            submit("最气人的你知道是什么吗？最后他们又挑了第一版。")
            page.click(".emotion")
            hide_pointer()
            page.wait_for_timeout(1500)
            page.click("#close")
            hide_pointer()
            assert not any(r["text"]=="嗯，我在。" for r in state()["messages"])
        elif args.scene=="duplex":
            page.evaluate("""async()=>{
                const ctx=new AudioContext()
                window.virtualMic=ctx.createMediaStreamDestination()
                navigator.mediaDevices.getUserMedia=async()=>virtualMic.stream.clone()
                const res=await fetch('/api/voice',{method:'POST',headers:{'Content-Type':'application/json'},
                    body:JSON.stringify({text:'等一下，我是想听你唱两只老虎，好不好？',voice_id:'tide'})})
                if(!res.ok)throw Error((await res.json()).detail)
                const sample=await ctx.decodeAudioData(await res.arrayBuffer())
                window.speakNow=()=>{
                    const src=ctx.createBufferSource(),gain=ctx.createGain()
                    src.buffer=sample;gain.gain.value=.113
                    src.connect(gain).connect(virtualMic)
                    src.start(ctx.currentTime+.035)
                }
            }""")
            page.click("#performance")
            start()
            page.check("#s-continuous")
            expect(page.locator("#continuous")).to_be_visible()
            hide_pointer()
            page.fill("#input","现在几点了？")
            page.wait_for_timeout(730)
            page.press("#input","Enter")
            expect(page.locator("#caption.playing")).to_be_visible(timeout=35000)
            mark("开始报时")
            page.wait_for_timeout(820)
            page.evaluate("speakNow()")
            mark("虚拟麦克风开口")
            expect(page.locator("#mood")).to_have_text("惊讶",timeout=4000)
            mark("被打断，停声")
            spoken=until(lambda s:any(m["source"]=="speech" for m in s["messages"]),30)
            mark(next(m["text"] for m in spoken["messages"] if m["source"]=="speech"))
            done=until(lambda s:s["phase"]=="idle" and s["messages"][-1]["role"]=="assistant",65)
            print([(m["source"],m["text"]) for m in done["messages"]],page.locator("#toast").text_content(),flush=True)
            assert len(done["messages"])==4 and done["messages"][1]["source"]=="interrupted"
            assert done["messages"][-1]["source"]=="song_done"
            mark("清唱完成 · "+done["messages"][-1]["text"])
            page.click("#continuous")
        elif args.scene=="song":
            page.click("#input")
            hide_pointer()
            start()
            page.wait_for_timeout(700)
            first=submit("我想听你唱《送别》，愿意唱一段吗？")
            print("结果",state()["messages"][-1],page.locator("#toast").text_content(),flush=True)
            assert state()["messages"][-1]["source"]=="song_done"
            takes=[a for a in state()["actions"] if a["kind"]=="sing"]
            assert len(takes)==1 and takes[0]["status"]=="done"
            take=takes[0]
            from digitalhuman import song
            (ROOT/"var"/"song-performance.json").write_text(json.dumps(
                dict(text=take["args"]["text"],notes=take["args"]["notes"],voice=song.TAKES[take["args"]["track"]]["engine"],status=take["status"],
                     source=state()["messages"][-1]["source"],mood=take["args"]["delivery"]["name"]),
                ensure_ascii=False,indent=2),encoding="utf-8")
            page.wait_for_timeout(450)
        elif args.scene=="repair":
            page.click("#input")
            hide_pointer()
            start()
            page.wait_for_timeout(800)
            first=submit("你是在哪里上的大学？")
            again=submit("啊？我是说你为什么不想聊在哪里上的大学？")
            third=submit("那要是可以去旁听一天，你想听什么课？")
            paused=submit("这个我们改天再聊吧。")
            replies=[m["text"] for m in paused["messages"] if m["role"]=="assistant"]
            assert len(replies)>=2 and len(set(replies))==len(replies)
            assert not any("好，我们不谈这件事了" in r for r in replies)
            assert again["messages"][-1]["role"]=="assistant"
            page.wait_for_timeout(1100)
        elif args.scene in ("gap","story"):
            # No injected receipt or clock. Let the same public client and
            # cloud service decide when to re-enter the conversation.
            page.click("#input")
            hide_pointer()
            start()
            page.wait_for_timeout(690)
            if args.scene=="story":
                from interval_check import STORY,RETURNS
                opening,reply=STORY,RETURNS["故意晾她"]
            else:
                opening=["诶，数字人，我跟你讲件事。","今天从旧书里掉出一张照片，我翻到背面，结果……"]
                reply="哈哈，故意停了一下。背面是我外公的签名，还写着送给我妈妈。"
            for i,line in enumerate(opening):
                if i:
                    page.wait_for_timeout(1220)
                exchange=submit(line)
                assert exchange["messages"][-1]["source"] not in ("local","memory")
            spoken=state()
            count=len(spoken["messages"])
            mark("停止输入")
            s=until(lambda s:len(s["messages"])>count or s["model"]["error"] or s.get("clock_fault"),72)
            assert not s.get("clock_fault") and not s["model"]["error"]
            assert sum(m["role"]=="user" for m in s["messages"])==len(opening)
            source=s["messages"][-1]["source"]
            assert source in ("gap","pursuit","checkin","care","followup","revisit"),source
            mark("等到她自己开口 · "+source)
            if args.scene=="story":
                mark("此刻的感受 · "+"、".join(s["psyche"]["feelings"]))
                mark("同时想做 · "+"、".join(s["psyche"]["aims"]))
            idle()
            page.wait_for_timeout(2100)
            submit(reply)
            page.wait_for_timeout(1000)
        elif args.scene=="pause":
            # A single user message, followed by a real gap on the same live socket.
            from digitalhuman.dialogue import question
            page.click("#input")
            hide_pointer()
            start()
            page.wait_for_timeout(840)
            before=submit("我拍了两张照片，最后却把更清楚的那张删了。")
            last=before["messages"][-1]
            assert last["role"]=="assistant" and question(last["text"]),"这一次没有当场发问"
            spoken=state()
            assert spoken["phase"]=="idle"
            count=len(spoken["messages"])
            s=until(lambda s:len(s["messages"])>count or bool(s["model"]["error"]),48)
            if s["model"]["error"]:
                raise RuntimeError(s["model"]["error"])
            last=s["messages"][-1]
            assert last["source"]=="pursuit" and last["text"]!=before["messages"][-1]["text"]
            assert sum(m["role"]=="user" for m in s["messages"])==1
            mark("没有新输入，数字人自己又开口了")
            idle()
            submit("另一张是我朋友朝我跑过来的时候，连头发都飞起来了。")
        elif args.scene=="banter":
            # Wait for her actual second turn. No re-prompt, button for an action or virtual clock.
            page.click("#input")
            hide_pointer()
            start()
            page.wait_for_timeout(750)
            before=submit("我刚才是故意逗你的，嘿嘿。")
            last=before["messages"][-1]
            from digitalhuman.dialogue import question
            if last["role"]=="assistant" and question(last["text"]):
                submit("本来想看看你会不会翻个白眼。")
                before=submit("如果能把一种声音装进罐子里，你会留住哪一种？")
                reply="我选以前放学的铃声。"
            else:
                reply="想看看你会不会翻个白眼。"
            count=len(before["messages"])
            s=until(lambda s:len(s["messages"])>count or bool(s["model"]["error"]),50)
            if s["model"]["error"]:
                raise RuntimeError(s["model"]["error"])
            assert s["messages"][-1]["source"] in ("revisit","followup","pursuit"),"这次没有自发续聊"
            mark("未再输入，数字人自己想起此事")
            idle()
            submit(reply)
        elif args.scene=="thread":
            # Use the ordinary idle clock. No user messages or synthetic observations before her bid.
            hide_pointer()
            print("Waiting for her first unprompted turn",flush=True)
            t0=state()["now"]
            first=until(lambda s:s["phase"]=="initiating",104)
            assert not first["messages"]
            start()
            mark(f"首次连接约 {first['now']-t0:.0f} 秒后 · 她先搭话")
            s=until(lambda s:s["phase"]=="speaking",24)
            assert s["messages"][-1]["source"]=="contact"
            idle()
            for prompt in ("在呀。我在设计一个没有地图的游戏。","我想用脚步声和回声引路。","不过，听不见声音的人怎么辨方向呢？"):
                submit(prompt)
            lines=[m["text"] for m in state()["messages"] if m["source"]=="model"]
            assert len(lines)>=2 and len(lines)==len(set(lines)),lines
        elif args.scene=="solo":
            # Separate the two demonstrations. Here the only control change is phone off.
            response=page.request.patch(url+"/api/settings",data={"phone_on":False},headers={"Origin":url})
            assert response.ok,response.status
            page.click("#room-peek")
            hide_pointer()
            print("Waiting for an autonomous project with no prompt",flush=True)
            until(lambda s:s["phase"]=="planning" or s["state"]["home"]["plan"],190)
            assert not state()["messages"]
            start()
            mark("自主构思")
            s=until(lambda s:s["state"]["home"]["plan"] or s["state"]["home"]["last_error"],95)
            h=s["state"]["home"]
            if h["last_error"]:
                raise RuntimeError(h["last_error"])
            plan=h["plan"]
            mark(plan["title"]+" · "+" ".join(plan["steps"]))
            page.wait_for_timeout(2100)
            do("day:room")
            s=until(lambda s:not s["state"]["home"]["plan"],175)
            h=s["state"]["home"]
            if h["last_error"]:
                raise RuntimeError(h["last_error"])
            assert h["works"][0]["title"]==plan["title"] and h["works"][0]["evidence"]
            mark("完成 "+h["works"][0]["title"])
            do("day:works")
            page.wait_for_timeout(4300)
            page.click("#close")
            hide_pointer()
            page.wait_for_timeout(4900)
            assert not state()["messages"]
            mark("独自完成，没有主动播报")
            page.fill("#input","你最近做了什么？")
            mark("输入 · 你最近做了什么？")
            page.wait_for_timeout(920)
            page.press("#input","Enter")
            until(lambda s:s["phase"]=="speaking",48)
            idle()
            assert state()["messages"][-1]["source"]=="creation"
        elif args.scene=="limits":
            page.click("#input")
            hide_pointer()
            start()
            page.wait_for_timeout(790)
            lines=[]
            def tell(prompt):
                before=len(state()["messages"])
                page.fill("#input",prompt)
                page.wait_for_timeout(740)
                mark("输入 · "+prompt)
                page.press("#input","Enter")
                return before
            for prompt,mood in zip(("？","？？","？"),("困惑","不耐烦","生气")):
                n=tell(prompt)
                expect(page.locator("#mood")).to_have_text(mood)
                page.wait_for_timeout(410)
                page.screenshot(path=ROOT/"var"/("表情-"+mood+".jpg"),quality=93)
                s=until(lambda s:len(s["messages"])>n and s["phase"] in ("speaking","idle"))
                if s["model"]["error"]:
                    raise RuntimeError(s["model"]["error"])
                if s["phase"]=="speaking":
                    spoken=s["messages"][-1]
                    assert spoken["source"]=="attitude" and spoken["text"] not in lines
                    lines.append(spoken["text"])
                    mark(mood+" · "+spoken["text"])
                    until(lambda s:s["phase"]!="speaking")
                else:
                    mark(mood+" · 没有开口")
                page.wait_for_timeout(520)
            for _ in range(2):
                n=tell("？？？")
                s=until(lambda s:len(s["messages"])>n)
                assert s["messages"][-1]["role"]=="user" and s["phase"]=="idle"
                page.wait_for_timeout(620)
            s=until(lambda s:s["state"]["home"]["job"],36)
            assert len(s["messages"])==5+len(lines)
            mark("转去做自己的事 · "+s["state"]["home"]["job"]["label"])
            page.wait_for_timeout(2200)
            submit("你生气了吗？")
            submit("刚刚是我没听懂，不好意思。")
            page.wait_for_timeout(700)
        else:
            page.click("#input")
            hide_pointer()
            start()
            page.wait_for_timeout(870)
            submit("我终于拿到天文馆的录用通知了，太开心啦！")
            page.wait_for_timeout(1450)
            submit("就是一想到要和以前的同事分开，又有点难过。")
            page.wait_for_timeout(1800)
            mark("受邀看夜空 · 仅隔离测试允许指定应用")
            page.fill("#input","要不去B站看看夜空吧，我想跟你一起看。")
            page.wait_for_timeout(1200)
            page.press("#input","Enter")
            hide_pointer()
            expect(page.locator("#mirror .feed-item").first).to_be_visible(timeout=43000)
            expect(page.locator("#mirror .reading-page")).to_be_visible(timeout=55000)
            mark("阅读摘要")
            idle()
            assert state()["state"]["phone"]["notes"]
        page.wait_for_timeout(1180)
        cdp.send("Page.stopScreencast")
        recording=page.evaluate("()=>stopTap()")
        assert recording and not errors,errors
        (folder/"audio.webm").write_bytes(base64.b64decode(recording["encoded"]))
        assert all(a["status"]!="failed" for a in state()["actions"] if a["kind"]=="speak")
        browser.close()
    metadata=dict(events=events,start=recording["start"],video=video)
    (folder/"record.json").write_text(json.dumps(metadata,ensure_ascii=False),encoding="utf-8")


def encode(folder,scene):
    data=json.loads((folder/"record.json").read_text("utf-8"))
    video=data["video"]
    count=len(video)
    assert count>100
    start=video[0][0]
    duration=video[-1][0]-start
    offset=data["start"]-start
    assert offset<duration,(offset,duration)
    align=f"adelay={round(offset*1000)}:all=1" if offset>=0 else f"atrim=start={-offset:.6f},asetpts=PTS-STARTPTS"
    print(count,"frames",round(duration,2),"s",round(count/duration,2),"fps, audio starts",round(offset,2),flush=True)
    output=ROOT/"dist"/{"relief":"数字人-松了一口气.mp4","surprise":"数字人-意外的消息.mp4","night":"数字人-夜深了.mp4","story":"数字人-老校牌.mp4","gap":"数字人-话说到一半.mp4","care":"数字人-累了一天.mp4","duplex":"数字人-打断后改唱歌.mp4","song":"数字人-唱给你听.mp4","pause":"数字人-我还没回她.mp4","repair":"数字人-大学那句话.mp4","banter":"数字人-她又想起刚才的事.mp4","thread":"数字人-她先开口.mp4","solo":"数字人-自己的生活.mp4","limits":"数字人-连发问号.mp4","talk":"数字人-表情声音和手机.mp4"}[scene]
    output.parent.mkdir(exist_ok=True)
    marks=[dict(at_s=max(0,round(e["at"]-start,2)),label=e["label"]) for e in data["events"]]
    with (folder/"sequence.ffconcat").open("w",encoding="ascii") as f:
        f.write("ffconcat version 1.0\n")
        for i,(t,file) in enumerate(video[:-1]):
            f.write(f"file '{file}'\nduration {video[i+1][0]-t:.7f}\n")
        f.write("file '"+video[-1][1]+"'\n")
    subprocess.run(["ffmpeg","-v","error","-nostdin","-y","-filter_threads","1","-threads","1",
        "-f","concat","-safe","0","-i","sequence.ffconcat","-i","audio.webm",
        "-filter:a",align+",apad","-t",str(round(duration,3)),
        "-vf","fps=25,format=yuv420p","-c:v","libx264","-preset","veryfast","-crf","17","-threads","2",
        "-c:a","aac","-b:a","160k","-movflags","+faststart","final.mp4"],cwd=folder,check=True)
    shutil.copyfile(folder/"final.mp4",output)
    log={"duration":round(duration,3),"captured_frames":count,"events":marks}
    (ROOT/"var"/("studio-"+scene+".json")).write_text(json.dumps(log,ensure_ascii=False,indent=2),encoding="utf-8")
    print(output,flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--channel",default="msedge" if sys.platform=="win32" else "chromium")
    cli.add_argument("--scene",choices=["talk","night","relief","surprise","gap","story","care","solo","limits","thread","banter","repair","pause","song","duplex"],required=True)
    args=cli.parse_args()
    (ROOT/"var").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/"var") as scratch:
        directory=Path(scratch)
        offset=(datetime.now().replace(hour=1,minute=20,second=0).timestamp()-time.time() if args.scene=="night" else 0)
        with isolated_server(directory/"movie.db",True,clock=lambda:time.time()+offset,idle_seconds=105 if args.scene in ("thread","banter","pause","gap","story") else 1800,
                             test_controls=args.scene in ("talk","solo")) as url:
            film(url,directory,args)
        encode(directory,args.scene)
