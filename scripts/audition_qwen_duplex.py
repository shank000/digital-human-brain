"""Isolated localhost Qwen native duplex audition. No writes of audio or key."""
import asyncio, base64, getpass, json, uuid, webbrowser, re, threading
from pathlib import Path
from fastapi import FastAPI, WebSocket
from fastapi.responses import HTMLResponse, FileResponse
import uvicorn
from probe_qwen_live import settings, FRONT
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

HOST = "127.0.0.1"
PORT = 8768
ORIGIN = f"http://{HOST}:{PORT}"
app = FastAPI(docs_url=None, openapi_url=None, redoc_url=None)
KEY = ""
busy = False

@app.get("/")
async def page():
    return HTMLResponse(
        Path(__file__).with_name("audition_qwen_duplex.html").read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-store", "Content-Security-Policy":
           "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self' ws://127.0.0.1:8768; frame-ancestors 'none'"},
    )

@app.get("/digitalhuman-voice.js")
async def digitalhuman_voice():
    return FileResponse(Path(__file__).resolve().parents[1] / "web" / "sound.js",
                        media_type="text/javascript", headers={"Cache-Control":"no-store"})

@app.websocket("/duplex")
async def duplex(browser: WebSocket):
    global busy
    if busy or not KEY or browser.headers.get("origin") != ORIGIN or browser.headers.get("host") != f"{HOST}:{PORT}":
        await browser.close(code=1008)
        return
    busy = True
    async def end(message):
        try:
            await browser.send_json({"type": "end", "message": message})
        except Exception:
            pass
    try:
        await browser.accept()
        url, cfg = settings()
        cfg["voice"] = "zhixia"  # Qwen-Audio-Live documented A/B voice; service default: yunshu.
        cfg["instructions"] = Path(__file__).with_name("audition_qwen_turn_policy.txt").read_text(encoding="utf-8").strip()
        async with asyncio.timeout(60):
            async with connect(url, additional_headers={"Authorization": "Bearer " + KEY}, open_timeout=7, close_timeout=1, max_size=1048576) as cloud:
                async def send(kind, **data):
                    await cloud.send(json.dumps({"type":kind,"event_id":uuid.uuid4().hex,**data}))
                await send("session.update", session=cfg)
                def provider_code(event):
                    return re.sub(r"[^a-zA-Z0-9_-]","",str((event.get("error") or {}).get("code","")))[:60]
                async with asyncio.timeout(8):
                    while True:
                        event = json.loads(await cloud.recv())
                        if event.get("type") == "session.updated":
                            actual = event.get("session") or {}
                            if actual.get("model") != FRONT or (actual.get("turn_detection") or {}).get("type") != "duplex":
                                await end("服务未确认 4.0 原生全双工，未发送麦克风音频。")
                                return
                            break
                        if event.get("type") in ("error","session.closed"):
                            await end("千问未建立通话：" + (provider_code(event) or "会话已关闭"))
                            return
                actual_voice = actual.get("voice")
                if actual_voice is not None and actual_voice != cfg["voice"]:
                    await end("千问未确认选定音色，本次未发送麦克风音频。")
                    return
                await browser.send_json({"type":"ready"})
                async def upload():
                    while True:
                        msg = await browser.receive()
                        if msg["type"] == "websocket.disconnect":
                            return
                        data = msg.get("bytes")
                        if data and len(data) == 640:
                            await send("session.input_audio.append", audio=base64.b64encode(data).decode("ascii"))
                async def download():
                    async for raw in cloud:
                        e=json.loads(raw)
                        kind=e.get("type")
                        if kind=="session.output_audio.delta":
                            await browser.send_bytes(base64.b64decode(e["delta"],validate=True))
                        elif kind in ("session.input_transcript.delta","session.output_transcript.delta"):
                            await browser.send_json({"type":"text","who":"你" if kind.startswith("session.input") else "千问","value":str(e.get("delta",""))[:500]})
                        elif kind=="session.delegation.created":
                            # Deliberately do not delegate to another model in this audition.
                            continue
                        elif kind in ("error","session.closed"):
                            await end("千问结束了通话：" + (provider_code(e) or "已关闭"))
                            return
                tasks = [asyncio.create_task(upload()), asyncio.create_task(download())]
                try:
                    done, _ = await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        task.result()
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks,return_exceptions=True)
                    try:
                        await asyncio.wait_for(send("session.close"), .5)
                    except Exception:
                        pass
    except TimeoutError:
        await end("测试到时，连接和麦克风已关闭。")
    except InvalidStatus as exc:
        await end(f"千问拒绝连接（HTTP {exc.response.status_code}）。")
    except Exception as exc:
        await end("测试已停止：" + type(exc).__name__)
    finally:
        busy=False
        try:
            await browser.close()
        except Exception:
            pass

if __name__=="__main__":
    KEY=getpass.getpass("千问按量付费 Key（只留在本窗口内存，输入不显示）：").strip()
    if not KEY or KEY.startswith("sk-sp-"):
        raise SystemExit("未启动：需要千问按量付费 Key。")
    print("请打开", ORIGIN, "；只在点击开始后使用麦克风。关闭此窗口可停止。")
    config=uvicorn.Config(app,host=HOST,port=PORT,access_log=False,log_level="warning",ws_max_size=8192)
    server=uvicorn.Server(config)
    async def open_when_ready():
        while not server.started:
            await asyncio.sleep(.05)
        await asyncio.to_thread(webbrowser.open,ORIGIN)
    async def serve():
        opener=asyncio.create_task(open_when_ready())
        try:
            await server.serve()
        finally:
            opener.cancel()
            await asyncio.gather(opener,return_exceptions=True)
    asyncio.run(serve())
