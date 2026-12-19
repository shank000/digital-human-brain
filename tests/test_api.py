import io
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from digitalhuman.config import Config, ROOT
from digitalhuman.server import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Config(db=tmp_path / "api.db", model="",test_controls=True))) as c:
        yield c


def test_web_static_and_same_origin(client):
    assert client.get("/").status_code == 200
    assert client.get("/app.js").status_code == 200
    assert client.get("/api/state").headers["cache-control"] == "no-store"
    assert client.get("/var/digitalhuman.sqlite3").status_code == 404
    assert client.get("/api/state", headers={"origin": "https://other.invalid"}).status_code == 403
    assert client.get("/api/state", headers={"origin": "http://testserver"}).status_code == 200
    assert client.delete("/api/personal?confirm=no").status_code == 400


def test_only_local_owner_can_request_recovery_of_a_stalled_emulator(client):
    path="/api/android/restart"
    assert client.post(path).status_code==403
    headers={"Origin":"http://testserver","X-DigitalHuman-Android":"restart"}
    assert client.post(path,headers={**headers,"Sec-Fetch-Site":"cross-site"}).status_code==403
    assert client.post(path,headers=headers).status_code==409


def test_roundtrip_disconnect_and_duplicate(client):
    for i in range(5):
        with client.websocket_connect("/ws") as ws:
            initial = ws.receive_json()
            assert initial["model"]["status"] == "未启用"
            data = {"text": "我叫琳琳", "id": str(i)}
            assert client.post("/api/say", json=data).json()["accepted"]
            state = ws.receive_json()
            assert state["state"]["name"] == "琳琳"
            assert not client.post("/api/say", json=data).json()["accepted"]
            receipt = [{"action_id": state["actions"][-1]["id"], "status": "done"}]
            assert client.post("/api/ack", json=receipt).json()["accepted"]
            assert not client.post("/api/ack", json=receipt).json()["accepted"]
        assert not client.app.state.brain.listeners


def test_input_validation_and_unknown_actions(client):
    for body in ({"kind":"not_supported","value":"x"},
                 {"kind":"busy","value":"on","source":"camera"},
                 {"kind":"rain","value":"random"},
                 {"kind":"noise","value":"loud","confidence":1.3}):
        assert client.post("/api/observe", json=body).status_code == 422
    for bad in ({"text":" "}, {"text":"a"*1201}):
        assert client.post("/api/say", json=bad).status_code == 422
    assert client.post("/api/tasks",json={"text":"call"}).status_code==422
    assert client.post("/api/tasks",json={"text":"call","when":"free","after":2}).status_code==422
    assert client.delete("/api/tasks/4321").status_code==404
    assert client.post("/api/journal").status_code==409
    assert client.post("/api/vision",files={"file":("bad.jpg",b"bad")}).status_code==422
    assert client.post("/api/asr",files={"file":("bad.wav",b"bad")}).status_code==422


def test_silence_not_transcribed(client):
    buf=io.BytesIO()
    with wave.open(buf,"wb") as f:
        f.setparams((1,2,16000,0,"NONE",""))
        f.writeframes(bytes(32000))
    res=client.post("/api/asr",files={"file":("silent.wav",buf.getvalue())})
    assert res.status_code == 422 and "声音太轻" in res.json()["detail"]


def test_no_vision_fallback_without_key(client):
    image = (ROOT / "web" / "assets" / "digitalhuman.png").read_bytes()
    res = client.post("/api/vision", files={"file":("portrait.png",image,"image/png")})
    assert res.status_code==409 and "DeepSeek" in res.json()["detail"]
    assert "scene" not in client.get("/api/state").json()["state"]["world"]


def test_floor_preempts_without_claiming_delivery(client):
    before=client.get("/api/state").json()
    assert client.post("/api/floor?active=true").json()["listening"]
    assert client.app.state.brain.floor_until > before["now"]
    assert client.post("/api/floor?active=false").json()["listening"] is False
    assert not client.app.state.brain.floor_until


def test_renderer_stream_is_minimal_and_acknowledged(client):
    with client.websocket_connect("/ws/motion") as ws:
        packet = ws.receive_json()
        assert packet["actions"] == [] and "memories" not in packet
        client.post("/api/observe", json={"kind":"object","source":"mr","entity":"cup-2",
                     "value":"杯子","position":[.36,1.05,1.2]})
        packet = ws.receive_json()
        assert set(packet)=={"now","actions"}
        a=packet["actions"][0]
        assert a["kind"]=="gaze" and a["args"]["xyz"]==[.36,1.05,1.2]
        res=client.post("/api/ack",json=[{"action_id":a["id"],"status":"done"}])
        assert res.json()["accepted"]==[a["id"]]


def test_platform_proposal_is_local_report_is_not_login(client):
    def post(path,data):
        return client.post("/api/"+path,json=data)
    for platform in ("B站","微信"):
        assert post("say",{"text":"你可以申请一个"+platform+"账号"}).status_code==200
        card=client.get("/api/state").json()["state"]["home"]["requests"][0]
        assert card["origin"]=="invited" and card["status"]=="pending" and "虚拟" in card["draft"]["bio"]
        assert not any("http" in str(v) for v in card.values())
        item=dict(platform=platform,choice="reported")
        assert post("home/wish",item).status_code==404
        assert post("home/wish",dict(item,choice="register")).status_code==422
        choice="manual" if platform=="B站" else "decline"
        assert post("home/wish",dict(item,choice=choice)).json()["status"]==choice
        assert post("home/wish",item).status_code==(200 if choice=="manual" else 404)
        assert post("home/wish",item).status_code==404
    state=client.get("/api/state").json()
    assert "logged_in" not in state["state"]["home"]
    assert [r["status"] for r in state["state"]["home"]["requests"]]==["decline","reported"]
    post("say",{"text":"你有自己的B站号了吗"})
    assert "没法独立核实" in client.get("/api/state").json()["messages"][-1]["text"]


def test_explicit_login_secrets_do_not_reach_chat_or_persistent_history(client):
    for s in ("短信验证码是 123456","我的登录密码是t3st-only", "注册要用 13900012345"):
        assert client.post("/api/say",json={"text":s}).status_code==200
        state=client.get("/api/state").json()
        assert state["messages"][-1]["source"]=="privacy"
        assert s not in str(state) and s not in client.get("/api/history").text
