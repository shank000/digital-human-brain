"""Browser acceptance with an isolated database and synthetic browser devices."""
import argparse
import asyncio
from contextlib import contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from digitalhuman.config import Config
from digitalhuman.server import create_app
from digitalhuman.cloud import DeepSeek
from digitalhuman.cognition import Cognition
import httpx


@contextmanager
def isolated_server(path,live=False,*,idle_seconds=1800,test_controls=True,clock=time.time,qwen=False,mobile_origin="",mobile_port=8767):
    import uvicorn
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        if live:
            cfg=replace(Config.from_env(),db=path, test_controls=test_controls, idle_seconds=idle_seconds,
                        mobile_origin=mobile_origin,mobile_port=mobile_port)
            if not cfg.token:
                raise RuntimeError("实测云端前请配置 DeepSeek API Key")
            app = create_app(cfg,clock=clock)
            if qwen:
                from digitalhuman import qwen_voice
                client=app.state.qwen
                client.account,client.storage=qwen_voice._load()
                client.account.check((cfg.token,))
        else:
            def upstream(req):
                if req.url.path=="/models":
                    return httpx.Response(200,json={"data":[{"id":"deepseek-flash"}]})
                if req.url.path=="/v1/tools/tts":
                    return httpx.Response(200,content=bytes(48000),headers={"Content-Type":"audio/pcm"})
                if req.url.path=="/v1/tools/asr":
                    return httpx.Response(200,json={"text":""})
                if req.url.path=="/v1/tools/search":
                    return httpx.Response(200,json={"results":[dict(title="雨后的味道 · 测试资料",
                        url="https://www.bilibili.com/video/BV1a23456xyz/",
                        summary="这是一条模拟测试简介。泥土里的气味会随雨滴溅起的小水珠散开。")]})
                if req.url.path=="/chat/completions":
                    prompt=json.loads(req.content)["messages"]
                    if "只选择想做什么，不写台词" in prompt[0]["content"]:
                        data=dict(shared="",possible="",feeling="平静",strength=.35,change="",gesture="listen",voice="")
                        return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(data)}}]})
                    # Match the reading payload, independent of the wording of the system prompt.
                    content=prompt[-1]["content"]
                    try:
                        brief=json.loads(content) if isinstance(content,str) else None
                    except json.JSONDecodeError:
                        brief=None
                    if isinstance(brief,dict) and "question" in brief and brief.get("items"):
                        item=brief["items"][0]
                        data=dict(index=item["index"],question="大雨和小雨会一样吗？")
                        if "fragments" in item:
                            data["fragment"]=next(int(k) for k,v in item["fragments"].items() if "小水珠" in v)
                        else:
                            data["quote"]="泥土里的气味会随雨滴溅起的小水珠散开。"
                            assert data["quote"] in item["text"]
                        return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(data)}}]})
                    data=({"objects":[{"name":"人脸","confidence":.91,"center":[.5,.5]}]}
                          if isinstance(prompt[-1]["content"],list)
                          else dict(say="",look="user",gesture="listen",appraisal="neutral",next="observe"))
                    return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(data)}}]})
                raise AssertionError(req.url.path)
            cfg=Config(db=path, test_controls=test_controls, idle_seconds=1800,
                       mobile_origin=mobile_origin,mobile_port=mobile_port)
            api=DeepSeek("test-only-client",transport=httpx.MockTransport(upstream))
            app=create_app(cfg,model=Cognition(cfg, api=api),clock=clock)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, timeout_graceful_shutdown=4))
        def serve():
            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop if os.name=="nt" else None) as loop:
                loop.run(server.serve(sockets=[sock]))
        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        for _ in range(150):
            if server.started:
                break
            time.sleep(.05)
        if not server.started:
            raise RuntimeError("测试服务启动失败")
        try:
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            worker.join(timeout=8)


def check(url, channel, use_3d,live=False):
    from playwright.sync_api import sync_playwright, expect
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=None if channel=="shell" else channel, headless=True,
            args=["--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream","--enable-unsafe-swiftshader"])
        pg = browser.new_page(viewport={"width":1366,"height":768},locale="zh-CN")
        errors = []
        pg.on("pageerror",lambda e:errors.append(str(e)))
        pg.on("console",lambda msg:errors.append(msg.text) if msg.type=="error" else None)
        pg.goto(url,wait_until="networkidle")
        expect(pg.locator("#connection")).to_contain_text("Flash 在线",timeout=14000)
        face=pg.locator("#live-face")
        expect(face).to_be_visible()
        expect(pg.locator("#room")).to_have_attribute("data-avatar","anime")
        expect(face).to_have_attribute("data-engine","ink")
        assert face.evaluate("""async c=>{
          const ctx=c.getContext('2d')
          const scale=c.width/1152
          const read=()=>ctx.getImageData(405*scale,350*scale,335*scale,285*scale).data
          const one=read()
          await new Promise(r=>setTimeout(r,390))
          const two=read()
          return one.filter((v,i)=>Math.abs(v-two[i])>10).length>1200
        }""")
        def send(text):
            pg.fill("#input",text)
            pg.press("#input","Enter")
            expect(pg.locator("#input")).to_have_value("")
        def state():
            return pg.request.get(url+"/api/state").json()
        send("轻轻点个头")
        expect(pg.locator("#subtitle")).to_have_text("点头")
        expect(face).to_be_visible()
        send("眨眨眼")
        expect(pg.locator("#subtitle")).to_have_text("眨眼")
        expect(pg.locator("#room")).to_have_attribute("data-avatar","anime")
        send("等我说完再回答")
        expect(pg.locator("#yield-turn")).to_be_visible()
        send("我准备参加一个读书会")
        expect(pg.locator("#subtitle")).to_contain_text("读书会")
        assert not any(m["role"]=="assistant" for m in state()["messages"])
        pg.click("#yield-turn")
        expect(pg.locator("#yield-turn")).not_to_be_visible()
        if live:
            expect(pg.locator("#speaker-name")).to_have_text("数字人",timeout=26000)
        send("我叫阿禾")
        expect(pg.locator("#subtitle")).to_contain_text("阿禾")
        send("以后叫我阿青")
        expect(pg.locator("#subtitle")).to_contain_text("阿青")
        pg.click("[data-tab=memory]")
        expect(pg.locator("#memories")).to_contain_text("阿青")
        expect(pg.locator("#memories")).not_to_contain_text("阿禾")
        pg.click("[data-tab=tasks]")
        send("等我回来提醒我浇花")
        expect(pg.locator("#tasks-list")).to_contain_text("浇花")
        send("我先走了")
        # She can acknowledge a departure with a nod. A room status
        # must not be inserted as dialogue or read aloud.
        expect(pg.locator("#subtitle")).to_have_text("我先走了")
        expect(pg.locator("#mood-caption")).to_contain_text("等你回来")
        away=state()
        assert away["state"]["presence"]=="away" and away["messages"][-1]["role"]=="user"
        assert not any(m["source"]=="task" for m in away["messages"])
        send("我回来了")
        expect(pg.locator("#tasks-list")).to_contain_text("已送达")
        assert sum(m["source"]=="task" for m in state()["messages"])==1
        pg.click("[data-tab=present]")
        send("台灯调暗一点")
        expect(pg.locator("#room")).to_have_attribute("data-light","dim")
        pg.wait_for_timeout(400)
        assert state()["state"]["world"]["light"]["value"]=="dim"
        send("以后下雨时，你就把台灯调亮")
        expect(pg.locator("#subtitle")).to_contain_text("下次开始下雨时")
        assert state()["state"]["world"]["light"]["value"]=="dim"
        for _ in range(2):
            pg.click(".weather")
            pg.click("[data-do=rain]")
        expect(pg.locator("#room")).to_have_attribute("data-light","bright")
        pg.wait_for_timeout(350)
        assert state()["state"]["world"]["light"]["value"]=="bright"
        pg.click("#quiet")
        expect(pg.locator("#quiet")).to_have_class("active")
        pg.click(".weather")
        pg.click("[data-do=knock]")
        expect(pg.locator("#focus")).to_have_text("门口")
        assert state()["state"]["quiet"]
        pg.click("#quiet")
        pg.locator("#image-file").set_input_files(str(ROOT/"web/assets/digitalhuman.png"))
        expect(pg.locator("#media-text")).to_contain_text("人脸",timeout=18000)
        pg.click("#dismiss-media")
        pg.click("#camera-toggle")
        pg.click("[data-do=start-camera]")
        expect(pg.locator("#camera-monitor")).to_be_visible()
        expect(pg.locator("#camera-label")).not_to_have_text("正在取景",timeout=10000)
        pg.click("#camera-stop")
        expect(pg.locator("#camera-monitor")).not_to_be_visible()
        deadline=time.monotonic()+5
        while state()["state"]["world"].get("scene") and time.monotonic()<deadline:
            pg.wait_for_timeout(60)
        assert not state()["state"]["world"].get("scene")
        if use_3d:
            pg.click("#performance")
            pg.click("[data-do=demo]")
            expect(face).to_be_visible()
            expect(pg.locator("#caption")).to_have_class("playing",timeout=18000)
            pg.click("#interrupt")
            expect(pg.locator("#caption")).not_to_have_class("playing")
            pg.click("#audio")
            pg.click("#performance")
            pg.click("[data-do=portrait]")
            expect(pg.locator('#photo-face')).to_be_visible(timeout=12000)
            pg.click("#performance")
            pg.click("[data-do=human]")
            expect(pg.locator('#avatar')).to_be_visible(timeout=20000)
            pg.click("#performance")
            pg.click("[data-do=hologram]")
            expect(pg.locator("#avatar")).to_be_visible(timeout=20000)
            expect(pg.locator("#room")).to_have_attribute("data-avatar","hologram",timeout=16000)
            send("看看窗外")
            expect(pg.locator("#focus")).to_have_text("窗外")
            pg.wait_for_timeout(700)
            assert pg.locator("#avatar").evaluate("c=>c.width>300 && c.height>300")
            pg.click("#performance")
            pg.click("[data-do=anime]")
            expect(face).to_be_visible()
        pg.reload(wait_until="networkidle")
        pg.click("[data-tab=memory]")
        expect(pg.locator("#memories")).to_contain_text("阿青")
        expect(pg.locator("#memories")).to_contain_text("下次下雨时")
        pg.locator("#memories article").filter(has_text="阿青").locator("[data-forget]").click()
        pg.click("[data-do=confirm]")
        expect(pg.locator("#memories")).not_to_contain_text("阿青")
        pg.set_viewport_size({"width":390,"height":844})
        expect(pg.locator("#panel")).not_to_be_visible()
        pg.click("#showPanel")
        expect(pg.locator("#panel")).to_be_visible()
        pg.click("[data-tab=tasks]")
        pg.click("[data-open=task]")
        pg.fill("#task-text","看书")
        pg.select_option("#task-when","free")
        pg.click("#task-form button[type=submit]")
        expect(pg.locator("#tasks-list")).to_contain_text("看书")
        pg.click("#collapse")
        send("你知道我住哪吗")
        expect(pg.locator("#subtitle")).to_contain_text("没法知道")
        if live:
            question="今天我收到了第一份录用通知，你替我开心吗？"
            send(question)
            deadline=time.monotonic()+30
            while True:
                packet=state()
                latest=packet["messages"][-2:]
                if len(latest)==2 and latest[0]["text"]==question and packet["phase"]=="idle":
                    break
                if time.monotonic()>deadline:
                    raise AssertionError((packet["phase"],latest,packet["model"]["error"]))
                pg.wait_for_timeout(110)
            last=latest[-1]
            assert last["role"]=="assistant" and last["source"]=="model" and last["text"], last
            expect(pg.locator("#subtitle")).to_have_text(last["text"])
            print("真实网页对话",pg.locator("#subtitle").inner_text())
        assert pg.evaluate("document.body.scrollWidth===innerWidth")
        assert not errors,errors
        pg.goto("about:blank")
        pg.close()
        browser.close()
        print("PASS", "真实 DeepSeek" if live else "模拟云端响应","动漫首屏与脸部像素变化、倾听、桌面与手机、WebSocket、纠正和忘记、履约、回执、专注、图片、模拟摄像头",
              "、实时 3D" if use_3d else "")


def captions_check(channel):
    """Only the fictional text is fixed. Exercise the real socket, UI, stop and DB."""
    from unittest.mock import patch
    from playwright.sync_api import sync_playwright, expect
    from digitalhuman.cognition import Decision

    prefix="要按我的喜好选啊，我可能偏心。"
    tail="两个颜色里，我最喜欢第二个。"
    async def decide(self,*a,**kw):
        return Decision(say=prefix+tail,gesture="listen",look="user",next="listen",appraisal="neutral")
    with (tempfile.TemporaryDirectory() as d, patch.object(Cognition,"decide",decide),
          isolated_server(Path(d)/"subtitles.db") as url, sync_playwright() as pw):
        browser=pw.chromium.launch(channel=None if channel=="shell" else channel,args=["--disable-gpu"])
        page=browser.new_page(reduced_motion="no-preference")
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.add_init_script("localStorage.setItem('digitalhuman-cloud-audio','off')")
        page.goto(url,wait_until="networkidle")
        page.evaluate("""()=>{ const el=document.getElementById('subtitle')
          window.captions=[]
          new MutationObserver(()=>captions.push(el.textContent)).observe(el,{childList:true,subtree:true})
        }""")
        def send(line):
            page.fill("#input",line)
            page.press("#input","Enter")
        send("橙色和蓝色里面，你会挑哪个？")
        expect(page.locator("#subtitle")).to_have_text(prefix+tail)
        parts=page.evaluate("window.captions")
        assert prefix in parts and parts.index(prefix)<parts.index(prefix+tail),parts
        page.wait_for_timeout(250)
        page.evaluate("""()=>{const el=document.getElementById('subtitle')
          window.captions=[]
          const cut=new MutationObserver(()=>{
            if(el.textContent==='要按我的喜好选啊，'){
              cut.disconnect()
              document.getElementById('interrupt').click()
            }
          })
          cut.observe(el,{childList:true,subtree:true})
        }""")
        # A new isolated turn avoids the repeat check from the first answer.
        page.request.post(url+"/api/session")
        expect(page.locator("#subtitle")).to_have_text("")
        send("如果换做你，第一种和第二种你挑哪种？")
        expect(page.locator("#subtitle")).to_have_text("要按我的喜好选啊，…",timeout=6000)
        shown=page.evaluate("window.captions")
        assert all("偏心" not in t for t in shown),shown
        state=page.request.get(url+"/api/state").json()
        last=state["messages"][-1]
        assert last["source"]=="interrupted" and last["text"]=="要按我的喜好选啊，",last
        assert not errors,errors
        browser.close()
        print("PASS 静音分段、打断与记录一致")


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--channel",default="msedge" if sys.platform=="win32" else "chromium")
    parser.add_argument("--skip-3d", action="store_true")
    parser.add_argument("--live", action="store_true",help="用测试肖像、浏览器模拟摄像头和测试对白调用 DeepSeek")
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as d, isolated_server(Path(d)/"accept.db",args.live) as url:
        check(url,args.channel,not args.skip_3d,args.live)
    if not args.live:captions_check(args.channel)
