import asyncio

import numpy as np
import pytest
from fastapi.testclient import TestClient

from digitalhuman import hearing
from digitalhuman.cloud import CloudError, NoTranscript
from digitalhuman.config import Config
from digitalhuman.server import create_app
from digitalhuman.voice import wav


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Config(db=tmp_path / "voice.db",model=""))) as c:
        yield c


def trace(level=.004, pitched=False):
    t=np.arange(14400)/16000
    sound=np.sin(2*np.pi*162*t) if pitched else np.random.default_rng(16).normal(0,1,len(t))
    return np.pad((sound*level*(1-np.exp(-t*30))*np.exp(-t*2.4)).astype("f"),(4000,12300))


def upload(c,x,mode="continuous"):
    return c.post("/api/listen?mode="+mode,files={"file":("turn.wav",wav((x*32767).astype("<i2").tobytes(),16000))})


def floor(c):
    return c.post("/api/floor?active=true").json()["turn"]


def heard(c,kind,turn=None,mode="continuous"):
    ticket=floor(c) if turn is None else turn
    return c.post("/api/hearing",json=dict(kind=kind,mode=mode,turn=ticket)).json()["accepted"]


def state(c):
    return c.get("/api/state").json()


@pytest.mark.parametrize("level",[.002,.004,.013,.026])
def test_envelope_is_only_a_hint(level):
    assert hearing.analyze(trace(level))[1]["kind"]=="breath"
    assert hearing.analyze(trace(level,True))[1]["kind"] in ("faint","unclear")


def test_soft_breath_acknowledged_without_transcript_or_asr(client):
    number=floor(client)
    result=upload(client,trace()).json()
    assert result["kind"]=="breath" and "text" not in result and not state(client)["messages"]
    assert heard(client,result["kind"],number)
    s=state(client)
    assert [m["role"] for m in s["messages"]]==["assistant"]
    assert "好像" in s["messages"][0]["text"] and not s["memories"]
    assert any(a["args"].get("name")=="tilt" for a in s["actions"])
    assert not heard(client,"breath",number)
    assert heard(client,"breath")
    assert len(state(client)["messages"])==1


def test_when_asr_has_no_words_ask_again_but_never_invent_user_text(client,monkeypatch):
    async def empty(_wave):
        raise NoTranscript("没有听清",422)
    monkeypatch.setattr(client.app.state.brain.model.api,"transcribe",empty)
    reply=upload(client,trace(.005,True))
    assert reply.status_code==200 and reply.json()["kind"]=="faint"
    assert heard(client,"faint")
    assert "再说" in state(client)["messages"][-1]["text"]
    assert heard(client,"unclear")
    assert len(state(client)["messages"])==1
    assert heard(client,"unclear",mode="review")
    assert "靠近" in state(client)["messages"][-1]["text"]
    assert all(m["role"]=="assistant" for m in state(client)["messages"])


def test_no_background_chatter_on_silence_and_no_camouflaged_network_failure(client,monkeypatch):
    assert upload(client,np.zeros(10000)).json()["kind"]=="silent"
    assert not heard(client,"silent")
    assert heard(client,"silent",mode="review")
    assert "麦克风" in state(client)["messages"][-1]["text"]
    async def failed(_wave):
        raise CloudError("服务超时",504)
    monkeypatch.setattr(client.app.state.brain.model.api,"transcribe",failed)
    assert upload(client,trace(.023,True)).status_code==504


def test_voice_cannot_preempt_holding_or_focus_or_newer_turn(client):
    client.post("/api/say",json={"text":"先听我说，等我说完再回答。"})
    assert heard(client,"breath")
    assert heard(client,"unclear")
    assert all(m["role"]=="user" for m in state(client)["messages"])
    client.post("/api/session")
    client.post("/api/observe",json={"kind":"busy","value":"on"})
    assert heard(client,"breath")
    assert not state(client)["messages"]
    old,new=floor(client),floor(client)
    assert not heard(client,"unclear",old)
    assert not client.post(f"/api/say?audio_turn={old}",json={"text":"过期"}).json()["accepted"]
    assert client.post(f"/api/floor?active=false&turn={old}").json()["listening"]
    assert heard(client,"unclear",new)


def test_transcribed_nonlexical_sounds_and_plain_text():
    class API:
        async def transcribe(self,_):
            return self.reply
    api=API()
    for api.reply,kind in [("唉……","breath"),("[噪音]","unclear"),("……","unclear"),("哎，我拿到了。","speech"),("不。","speech")]:
        assert asyncio.run(hearing.hear(api,(b"x",dict(seconds=2,kind="unclear")),"continuous"))["kind"]==kind
    assert hearing.written_sigh("（轻轻叹了口气）")
    assert not hearing.written_sigh("我说他叹气了")
    assert not hearing.written_sigh("唉，我不知道")

def test_header_only_edge_recorder_and_damaged_bytes_are_distinct(client):
    # Synthetic Edge MediaRecorder container with no segment or audio samples.
    data=bytes.fromhex("1a45dfa39f4286810142f7810142f2810442f381084282847765626d4287810442858102")+bytes(74)
    result=client.post("/api/listen",files={"file":("blank.webm",data)})
    assert result.status_code==200 and result.json()["kind"]=="silent"
    assert client.post("/api/listen",files={"file":("bad.webm",b"bad")}).status_code==422
    assert client.post("/api/asr",files={"file":("blank.webm",data)}).status_code==422
