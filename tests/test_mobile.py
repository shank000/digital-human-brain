"""No public host, real credential or phone required for the mobile contract."""
import asyncio
import json
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from threading import Event
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from digitalhuman.config import Config
from digitalhuman.server import create_app
from digitalhuman.mobile import Mobile, COOKIE, SnapshotUpdates, permitted, normalize

SITE="https://room.example.org"
PROXY={"x-forwarded-proto":"https"}
DESKTOP={"Origin":"http://testserver","X-DigitalHuman-Device":"mobile"}
BROWSER={**PROXY,"Origin":SITE,"X-DigitalHuman-Mobile":"pair"}


def loopback():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        return s.getsockname()[1]


@pytest.fixture
def config(tmp_path):
    return Config(db=tmp_path/"demo.db",mobile_origin=SITE,mobile_port=loopback())


@contextmanager
def clients(config):
    app=create_app(config)
    with TestClient(app) as desk:
        mobile=app.state.mobile
        assert mobile.running
        for bound in mobile.server.servers:
            for s in bound.sockets:
                assert s.getsockname()==("127.0.0.1",config.mobile_port)
        # No nested lifespan. The mobile ASGI adapter uses the same room.
        phone=TestClient(mobile,base_url=SITE,client=("127.0.0.1",64235),headers=PROXY)
        phone.portal=desk.portal  # The room and relay share one event loop and one SQLite connection.
        try:yield desk,phone,mobile
        finally:phone.close()


def pair(desk,phone):
    invite=desk.post("/api/mobile/pair",headers=DESKTOP).json()
    assert len(invite["code"])==23 and invite["image"].startswith("data:image/png;base64,")
    code=invite["code"]
    assert phone.get("/api/state").status_code in (200,401)
    response=phone.post("/mobile/connect",json={"code":code},headers=BROWSER)
    assert response.status_code==200,response.text
    assert response.json()=={"paired":True}
    assert all(key in response.headers["set-cookie"] for key in ("HttpOnly","Secure","SameSite=strict","Path=/"))
    return code


def test_default_has_no_second_socket_or_pairing_api(tmp_path):
    app=create_app(Config(db=tmp_path/"test.db"))
    with TestClient(app) as c:
        assert not app.state.mobile.task
        assert c.get("/api/mobile").json()["listening"] is False
        assert c.post("/api/mobile/pair",headers=DESKTOP).status_code==409
        assert c.post("/api/mobile/pair").status_code==403
        assert c.get("/api/state",headers={"Host":"room.example.org"}).status_code==400


@pytest.mark.parametrize("origin",["http://room.example.org","https://user@room.example.org",
                        "https://room.example.org/a","https://host:0","https://a.b#token",
                        "https://host?data=private","https://.example.org","https://foo:99999"])
def test_site_must_be_a_dedicated_secure_origin(origin):
    with pytest.raises(ValueError):normalize(origin)


def test_tls_origin_loopback_and_one_time_ticket_are_required(config):
    with clients(config) as (desk,phone,m):
        assert "配对码" in phone.get("/").text
        assert phone.get("/app.js").status_code==401
        assert phone.get("/api/state").status_code==401
        assert desk.post("/api/mobile/pair",headers={"Origin":"https://other.example.org","X-DigitalHuman-Device":"mobile"}).status_code==403
        invite=desk.post("/api/mobile/pair",headers=DESKTOP).json()
        payload={"code":invite["code"]}
        for bad in ({"Origin":"https://wrong.example.org"},{"Host":"testserver"},{"X-Forwarded-Proto":"http"},
                    {"Sec-Fetch-Site":"cross-site"},{"X-DigitalHuman-Mobile":"no"}):
            assert phone.post("/mobile/connect",json=payload,headers={**BROWSER,**bad}).status_code==403
        remote=TestClient(m,base_url=SITE,client=("192.0.2.10",12345),headers=BROWSER)
        assert remote.post("/mobile/connect",json=payload).status_code==403
        assert phone.post("/mobile/connect",json=payload).status_code==403
        assert phone.post("/mobile/connect",headers=BROWSER,content=b"0"*600).status_code==400
        m.deadline=time.monotonic()-1
        assert phone.post("/mobile/connect",headers=BROWSER,json=payload).status_code==401
        code=pair(desk,phone)
        assert phone.post("/mobile/connect",headers=BROWSER,json={"code":code}).status_code==401
        cap=phone.cookies[COOKIE]
        assert cap not in m.file.read_text() and code not in m.file.read_text()
        assert 'data-client="mobile"' in phone.get("/").text
        assert (r:=phone.get("/api/state")).status_code==200
        assert cap not in r.text and code not in r.text and r.headers["Cache-Control"]=="no-store"
        assert phone.post("/api/composing").status_code==403
        assert phone.post("/api/composing",headers=BROWSER).status_code==200
        assert phone.get("/api/skills").status_code==200
        assert phone.get("/api/history").status_code==200
        for path in ("/api/mobile","/api/handset","/api/memory/vault","/api/creator","/openapi.json","/api/personal"):
            assert phone.get(path).status_code==403
        for method,path in [("POST","/api/model/connect"),("POST","/api/mobile/pair"),("POST","/api/creator/submit"),
                ("POST","/api/voice/qwen"),("PATCH","/api/settings"),("PUT","/api/native-voice/key"),
                ("DELETE","/api/personal?confirm=DELETE"),("POST","/api/session"),("DELETE","/api/handset")]:
            assert phone.request(method,path,headers=BROWSER).status_code==403
        with pytest.raises(WebSocketDisconnect):
            with phone.websocket_connect("wss://room.example.org/ws",headers={**BROWSER,"Origin":"https://wrong.example.org"}):pass
        with pytest.raises(WebSocketDisconnect):
            with phone.websocket_connect("wss://room.example.org/ws/motion",headers=BROWSER):pass
        with phone.websocket_connect("wss://room.example.org/ws",headers=BROWSER) as ws:
            assert ws.receive_json()["model"]["reasoning_effort"]=="max"
            ws.send_text("captions-ready")
            assert "mobile_update" in ws.receive_json()
            assert desk.delete("/api/mobile/pair",headers=DESKTOP).status_code==200
            with pytest.raises(WebSocketDisconnect) as err:
                for _ in range(6):ws.receive_json()
            assert err.value.code==4001
        assert phone.get("/api/state").status_code==401 and not m.file.exists()


def test_origin_bound_reconnect_replace_device_and_logout(config):
    from dataclasses import replace
    with clients(config) as (desk,phone,m):
        pair(desk,phone)
        key=phone.cookies[COOKIE]
        assert not Mobile(None,replace(config,mobile_origin="https://another.example.org")).session
    with clients(config) as (desk,phone,m):
        phone.cookies.set(COOKIE,key,domain=urlsplit(SITE).hostname,path="/")
        assert phone.get("/api/state").status_code==200
        pair(desk,phone)
        assert phone.get("/api/state",headers={"cookie":COOKIE+"="+key}).status_code==401
        assert phone.post("/mobile/leave",headers=BROWSER).status_code==200
        assert phone.get("/api/state").status_code==401
        assert not m.file.exists()


def test_temporary_conversation_pauses_mobile_without_losing_pairing(config):
    with clients(config) as (desk,phone,m):
        pair(desk,phone)
        with phone.websocket_connect("wss://room.example.org/ws",headers=BROWSER) as ws:
            assert ws.receive_json()["state"]["retain"]
            assert desk.patch("/api/settings",json={"retain":False}).status_code==200
            private="只存在这次临时对话里的句子"
            desk.portal.call(desk.app.state.brain.record,"user",private,"local")
            assert private in desk.get("/api/state").text
            for path in ("/api/state","/api/history"):
                response=phone.get(path)
                assert response.status_code==403
                assert private not in response.text
            with pytest.raises(WebSocketDisconnect) as closed:
                for _ in range(6):
                    assert private not in ws.receive_text()
            assert closed.value.code in (4001,4002)
            with pytest.raises(WebSocketDisconnect):
                with phone.websocket_connect("wss://room.example.org/ws",headers=BROWSER):pass
        assert desk.patch("/api/settings",json={"retain":True}).status_code==200
        assert m.status()["paired"]
        assert phone.get("/api/state").status_code==200
        with phone.websocket_connect("wss://room.example.org/ws",headers=BROWSER) as ws:
            assert private not in ws.receive_text()


def test_revoking_during_recognition_cancels_the_inflight_upload(config,monkeypatch):
    with clients(config) as (desk,phone,_):
        pair(desk,phone)
        started,release=Event(),asyncio.Event()

        async def recognize(data,mode):
            started.set()
            await release.wait()
            return {"kind":"speech","text":"撤销后不应返回的听写"}

        monkeypatch.setattr(desk.app.state.brain.recognizer,"recognize",recognize)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending=pool.submit(phone.post,"/api/listen",headers=BROWSER,
                                files={"file":("test.wav",b"sample","audio/wav")})
            try:
                assert started.wait(3)
                assert desk.delete("/api/mobile/pair",headers=DESKTOP).status_code==200
                response=pending.result(timeout=3)
                assert response.status_code==401
                assert "听写" not in response.text
            finally:
                desk.portal.call(release.set)


@pytest.mark.parametrize("logout",[True,False])
def test_mobile_live_audio_stops_on_logout_or_private_mode(config,monkeypatch,logout):
    from digitalhuman import live_voice
    sent,closed=Event(),Event()

    class Audio:
        async def send(self,raw):
            req=json.loads(raw)
            if req["type"]=="session.update":self.session=req["session"]
            if req["type"]=="session.input_audio.append":sent.set()
        async def recv(self):
            return json.dumps({"type":"session.updated","session":self.session})
        def __aiter__(self):return self
        async def __anext__(self):return await asyncio.Future()

    @asynccontextmanager
    async def connect(*args,**kwargs):
        try:yield Audio()
        finally:closed.set()

    monkeypatch.setattr(live_voice,"connect",connect)
    monkeypatch.setattr(live_voice,"valid_key",lambda _:True)
    with clients(config) as (desk,phone,_):
        pair(desk,phone)
        brain=desk.app.state.brain
        monkeypatch.setattr(type(brain.model),"ready",property(lambda _:True))
        with phone.websocket_connect("wss://room.example.org/api/native-voice",headers=BROWSER) as ws:
            ws.send_json({"type":"start","output":"room"})
            assert ws.receive_json()["type"]=="ready"
            ws.send_bytes(bytes(640))
            assert sent.wait(3)
            if logout:
                assert phone.post("/mobile/leave",headers=BROWSER).status_code==200
            else:
                assert desk.patch("/api/settings",json={"retain":False}).status_code==200
            # Neither side sends another frame. The gateway must tear down the
            # voice connection by itself, including its upstream transport.
            assert closed.wait(3)
            with pytest.raises(WebSocketDisconnect) as ended:ws.receive_json()
            assert ended.value.code in ((4001,) if logout else (4001,4002))
        assert not brain.live_call and not brain.mobile_live_call


def test_phone_captions_cannot_silence_an_active_desktop_call(config):
    with clients(config) as (desk,phone,_):
        pair(desk,phone)
        brain=desk.app.state.brain
        brain.live_call=True
        brain.mobile_live_call=False
        with desk.websocket_connect("/ws") as pc, phone.websocket_connect("wss://room.example.org/ws",headers=BROWSER) as ws:
            assert pc.receive_json()["live"]["active"]
            ws.receive_json()
            ws.send_text("captions-ready")
            assert not pc.receive_json().get("listening_elsewhere")


def test_background_phone_does_not_play_or_acknowledge_desktop_speech(config):
    with clients(config) as (desk,phone,_):
        pair(desk,phone)
        with desk.websocket_connect("/ws") as pc, phone.websocket_connect("wss://room.example.org/ws",headers=BROWSER) as ws:
            pc.receive_json()
            ws.receive_json()
            ws.send_text("voice-ready:stella")
            assert pc.receive_json().get("listening_elsewhere")
            ws.receive_json()
            ws.send_text("voice-off")
            assert not pc.receive_json().get("listening_elsewhere")
            mobile=ws.receive_json()
            assert mobile.get("listening_elsewhere") or [["listening_elsewhere"],True] in mobile.get("mobile_update",[])


def test_only_the_audible_screen_can_request_early_synthesis(config):
    async def ready(clients):
        async with asyncio.timeout(3):
            while not clients:await asyncio.sleep(.01)

    with clients(config) as (desk,phone,_):
        pair(desk,phone)
        brain=desk.app.state.brain
        audio=brain.early_audio
        with desk.websocket_connect("/ws") as pc, phone.websocket_connect("wss://room.example.org/ws",headers=BROWSER) as ws:
            pc.send_text("voice-ready:stella")
            desk.portal.call(ready,audio.speakers)
            ws.send_text("voice-ready:lingxin")
            desk.portal.call(ready,audio.qwen_clients)
            assert not audio.speakers
            assert len(brain.voice_clients)==1 and brain.voice_clients==audio.qwen_clients
            ws.send_text("captions-ready")
            desk.portal.call(ready,brain.caption_clients)
            assert not brain.voice_clients and not audio.speakers and not audio.qwen_clients
            ws.send_text("voice-off")
            desk.portal.call(ready,audio.speakers)
            assert list(audio.speakers.values())==["stella"]
            assert not brain.caption_clients and not audio.qwen_clients


def test_logout_during_phone_playback_marks_the_line_interrupted(config):
    with clients(config) as (desk,phone,_):
        pair(desk,phone)
        brain=desk.app.state.brain
        def begin():
            with brain.store.db:
                brain.say("这句话只在手机上播到一半。")
                brain.save()
            return brain.speaking

        with desk.websocket_connect("/ws") as pc, phone.websocket_connect("wss://room.example.org/ws",headers=BROWSER) as ws:
            pc.receive_json()
            ws.send_text("voice-ready:stella")
            assert pc.receive_json()["listening_elsewhere"]
            action=desk.portal.call(begin)
            speaking=pc.receive_json()
            assert speaking["listening_elsewhere"]
            assert any(r["id"]==action and r["status"]=="pending" for r in speaking["actions"])
            assert phone.post("/mobile/leave",headers=BROWSER).status_code==200
            after=desk.get("/api/state").json()
            assert after["phase"]!="speaking"
            assert any(r["id"]==action and r["status"]=="interrupted" for r in after["actions"])


def test_mobile_delta_does_not_echo_stable_history_and_handles_removal():
    state={"revision":3,"state":{"home":{"works":[1]*300},"phone":{"step":"观察"}},"messages":[{"text":"在吗"}]}
    snapshots=SnapshotUpdates()
    assert snapshots.next(state)==state
    state["state"]["phone"]["step"]="翻页"
    assert snapshots.next(state)=={"mobile_update":[[["state","phone","step"],"翻页"]]}
    state["state"]["phone"].clear()
    assert snapshots.next(state)=={"mobile_update":[[["state","phone"],{}]]}
    assert snapshots.next({"revision":0})=={"revision":0}


def test_no_arbitrary_paths():
    for path in ("/api/../api/personal","/assets/../../config.py","/assets/arbitrary.exe",
                 "/api/creator/submit","//api/state","/creator.js","/api/state/","/api/android/reconnect","/api/android/restart"):
        assert not permitted("GET",path)


def test_phone_entry_is_compact_and_does_not_cache_personal_data(config):
    import re
    with clients(config) as (desk,phone,m):
        assert phone.get("/phone-main.js").status_code==401
        pair(desk,phone)
        page=phone.get("/",headers={"Accept-Encoding":"gzip"})
        assert page.headers["Cache-Control"]=="no-store"
        assert page.headers["Content-Encoding"]=="gzip"
        assert "digitalhuman-ginkgo.png" not in page.text and "digitalhuman-ginkgo.webp" in page.text
        paths=re.findall(r'(?:href|src)="\.(/(?:phone-main\.js|room-layout\.css)\?v=[0-9a-f]{12})"',page.text)
        assert len(paths)==2
        for path in paths:
            compact=phone.get(path,headers={"Accept-Encoding":"gzip"})
            original=phone.get(path,headers={"Accept-Encoding":"identity"})
            assert compact.status_code==original.status_code==200
            assert compact.headers["Content-Encoding"]=="gzip"
            assert "Accept-Encoding" in compact.headers["Vary"]
            assert compact.content==original.content
            assert "private" in compact.headers["Cache-Control"]
            assert "Content-Encoding" not in original.headers
        assert phone.get("/api/history").headers["Cache-Control"]=="no-store"
        assert phone.get("/assets/studio-preview.webp").headers["Content-Type"]=="image/webp"
        assert phone.get("/assets/breath/light.wav").status_code==200
        assert phone.get("/assets/breath/private.wav").status_code==403
        assert phone.get("/assets/breath/../anything").status_code==403
        assert "phone-main.js" not in desk.get("/").text


def test_phone_audio_only_after_negotiation(config,monkeypatch):
    from digitalhuman import voice, mobile_audio
    async def parts(request,api):
        yield voice.TimedPCM(b"\x01\x00"*625,[(310,1),(625,2)])
        yield {"kind":"pause","scheduled":True,"seconds":.17}
        yield voice.TimedPCM(b"\x04\x00"*992,[(990,3)])
    monkeypatch.setattr(voice,"express",parts)
    headers={"Accept":"application/x-ndjson; codec=opus"}
    params=dict(text="试试看",voice_id="stella",timing=True,cues=True)
    path="/api/voice/stream"
    with clients(config) as (desk,phone,m):
        pair(desk,phone)
        def run():
            r=phone.post(path,json=params,headers={**BROWSER,**headers})
            assert r.status_code==200 and r.headers["Cache-Control"]=="no-store"
            assert "Content-Encoding" not in r.headers
            return [json.loads(line) for line in r.iter_lines()]
        for response in (desk.post(path,headers=headers,json=params),phone.post(path,headers=BROWSER,json=params)):
            assert response.status_code==200 and response.headers["X-Voice-Codec"]=="pcm"
            assert "pcm" in json.loads(next(response.iter_lines()))
        data=run()
        cut=next(i for i,row in enumerate(data) if "cue" in row)
        assert sum(row["samples"] for row in data[:cut])==625
        assert sum(row["samples"] for row in data[cut+1:-1])==992
        assert [m[1] for r in data for m in r.get("ends",())]==[1,2,3]
        assert data[0]["skip"]>0 and data[cut+1]["skip"]>0 and data[-1]=={"done":True}
        monkeypatch.setattr(mobile_audio,"negotiated",lambda codec:None)
        assert "pcm" in run()[0]
