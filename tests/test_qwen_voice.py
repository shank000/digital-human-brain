"""Tests use a local duplex transport, no microphone, real account or live room."""
import asyncio
from contextlib import aclosing
import json
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from digitalhuman import qwen_voice as q, voice
from digitalhuman.cloud import CloudError, DeepSeek
from digitalhuman.cognition import Cognition
from digitalhuman.config import Config
from digitalhuman.server import Speech, create_app

KEY="sk-sp-"+"token.unit-test.x"
BRAIN="sk-"+"brain-for-testing"
ACCOUNT=q.Account(KEY)
HEADERS={"X-DigitalHuman-Key":"qwen"}


class Socket:
    def __init__(self,*frames):
        self.frames=iter(frames)
        self.sent=[]
        self.closed=False

    async def __aenter__(self):
        return self

    async def __aexit__(self,*args):
        self.closed=True

    async def send(self,payload):
        self.sent.append(json.loads(payload))

    async def recv(self):
        frame=next(self.frames)
        if isinstance(frame,bytes):
            return frame
        event,payload=(frame,{}) if isinstance(frame,str) else frame
        header={"task_id":self.sent[0]["header"]["task_id"],"event":event}
        if event=="task-failed":
            header.update(error_code=payload["code"],error_message="secret "+KEY)
        return json.dumps({"header":header,"payload":payload})


def test_key_routing_and_distinct_credentials():
    ACCOUNT.check((BRAIN,))
    assert ACCOUNT.endpoint=="wss://token-plan.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference"
    assert KEY not in repr(ACCOUNT)
    assert "dashscope.aliyuncs.com/" in q.Account(BRAIN).endpoint
    a=q.Account(BRAIN,"ws-demo")
    a.check(())
    assert a.endpoint.startswith("wss://ws-demo.cn-beijing.maas.aliyuncs.com/")
    for account in (q.Account(),q.Account(BRAIN),q.Account(KEY,"ws-demo"),q.Account("sk-test-invalid-value","example.org/bad")):
        with pytest.raises(CloudError) as error:
            account.check((BRAIN,))
        assert error.value.status==400 and KEY not in str(error.value)


def test_speech_style_uses_only_selected_words():
    req=Speech(text="你明天走吗？",intensity=.72,mood="困惑",accent=1,accent_width=2,hold=4,
               color="试探",rhythm="先慢后快",nuance={"private":.6})
    s=q.instruction(req,req.text)
    assert "明天" in s and "吗" in s and "确认" in s and "困惑" in s and "private" not in s
    awake=q.performance_rate(req,req.mood)
    req.drowsiness=.93
    assert "困" in q.instruction(req,req.text) and q.performance_rate(req,req.mood)<awake
    assert q.performance_rate(req,"生气")>1 and "困" not in q.instruction(req,req.text,mood="生气")
    req.intensity=0
    assert "明天" not in q.instruction(req,req.text)
    req.intensity=1
    req.color=req.mood="private"
    assert "private" not in q.instruction(req,req.text)


def test_pcm_stream_arrives_before_finish_and_closes_on_interruption(monkeypatch):
    result={"output":{"type":"sentence-begin","sentence":{"index":0,"words":[
        {"text":"嗯","end_time":5},{"text":"？你","end_time":15}]}}}
    def install(sock):
        def connect(url,**kw):
            assert url==ACCOUNT.endpoint and kw["additional_headers"]=={"Authorization":"Bearer "+KEY}
            assert kw["proxy"] is None
            return sock
        monkeypatch.setattr(q,"connect",connect)

    async def exercise():
        sock=Socket("task-started",("result-generated",result),b"x"*241,b"x"*479,"task-finished")
        install(sock)
        async with aclosing(q.stream(ACCOUNT,q.DEFAULT,"疑惑","嗯？你",offset=4,pace=.92)) as audio:
            first=await anext(audio)
            assert first==b"x"*240 and first.marks==[(120,5)] and not sock.closed
            assert [msg["header"]["action"] for msg in sock.sent]==["run-task","continue-task","finish-task"]
            assert sock.sent[0]["payload"]["model"]==q.MODEL
            params=sock.sent[0]["payload"]["parameters"]
            assert params["voice"]=="longanlingxin" and params["rate"]==.92 and "speech_rate" not in params
            assert sock.sent[1]["payload"]["input"]=={"text":"嗯？你"}
            assert KEY not in str(sock.sent)
            rest=[s async for s in audio]
            assert rest==[b"x"*480] and rest[0].marks==[(240,7)]
        assert sock.closed and len(sock.sent)==3
        cancelled=Socket("task-started",b"00",b"11")
        install(cancelled)
        async with aclosing(q.stream(ACCOUNT,q.DEFAULT,"","没说完。")) as audio:
            assert await anext(audio)==b"00"
        assert cancelled.closed
        assert cancelled.sent[-1]["payload"]["input"]=={"directive":"cancel"}
    asyncio.run(exercise())


@pytest.mark.parametrize("frames,why",[
    ([b"x0"],"未确认"),(["task-started","task-finished"],"完整"),
    (["task-started",b"xxx","task-finished"],"完整"),
    (["task-started","task-started"],"顺序"),
    ([("task-failed",{"code":"InvalidApiKey"})],"鉴权"),
    (["task-started",("task-failed",{"code":"QuotaExceeded"})],"额度"),
    ([("task-failed",{"code":KEY})],"ServiceError")])
def test_incomplete_voice_and_failure_protection(monkeypatch,frames,why):
    sock=Socket(*frames)
    monkeypatch.setattr(q,"connect",lambda *a,**kw:sock)
    async def run():
        with pytest.raises(CloudError) as failed:
            async for _ in q.stream(ACCOUNT,q.DEFAULT,"",q.CHECK):
                pass
        assert why in str(failed.value) and KEY not in str(failed.value) and sock.closed
    asyncio.run(run())


def test_wrong_task_and_unmatched_transcript_are_not_credited():
    with pytest.raises(CloudError):
        q.decode('{"header":{"event":"task-finished","task_id":"unrelated"}}',"actual")
    timing=q.Boundaries("你去吧",0)
    timing.update(dict(type="sentence-begin",sentence={"index":0,"words":[{"text":"她","end_time":5}]}))
    assert not timing.add(bytes(2400)).marks


def test_two_beats_are_not_read_as_one_or_as_stage_directions(monkeypatch):
    chunks=[]
    async def speak(account,speaker,style,text,offset,pace):
        chunks.append((text,offset,style,pace))
        yield b"xx"
    monkeypatch.setattr(q,"stream",speak)
    client=q.Realtime()
    client.account=ACCOUNT
    req=Speech(voice_id=q.DEFAULT,text="我还以为，今天也见不到你了呢。",intensity=.83,mood="亲近",
               beat={"cut":5,"resume":"欣喜","seconds":.31},cues=True,schedule_pause=True,accent=5,accent_width=2)
    async def run():
        parts=[x async for x in client.speak(req,(BRAIN,))]
        assert parts==[b"xx",dict(kind="pause",seconds=.31,scheduled=True),dict(kind="resume",mood="欣喜"),b"xx"]
        assert chunks[0][:2]==("我还以为，",0) and "今天" not in chunks[0][2]
        assert chunks[1][:2]==("今天也见不到你了呢。",5) and "今天" in chunks[1][2] and "欣喜" in chunks[1][2]
        assert client.verified
    asyncio.run(run())


def test_public_configuration_and_default_voice(tmp_path,monkeypatch):
    monkeypatch.setattr(q,"KEYFILE",tmp_path/"missing.dpapi")
    voices=[]
    async def stream(account,speaker,style,text,*args):
        voices.append((speaker,text))
        if account!=ACCOUNT:
            raise q.fault(401)
        yield voice.TimedPCM(b"\x01\x00"*6000,[(120,1)])
    monkeypatch.setattr(q,"stream",stream)
    def provider(req):
        # No TTS text, credentials or Qwen tasks can reach the cognition endpoint.
        assert req.url.path=="/models"
        return httpx.Response(200,json={"data":[{"id":"deepseek-flash"}]})
    cfg=Config(db=tmp_path/"test.db",token=BRAIN)
    api=DeepSeek(BRAIN,transport=httpx.MockTransport(provider))
    app=create_app(cfg,model=Cognition(cfg,api=api))
    with TestClient(app) as c:
        assert not c.get("/api/state").json()["qwen"]["configured"]
        assert c.post("/api/voice",json={"voice_id":q.DEFAULT,"text":"你好"}).status_code==400
        path="/api/voice/qwen"
        data={"voice":q.DEFAULT,"token":KEY}
        assert c.post(path,json=data).status_code==400
        assert c.post(path,json=data,headers={**HEADERS,"origin":"https://example.org"}).status_code==403
        for invalid in ({**data,"extra":True},{**data,"token":BRAIN},{**data,"persist":True},
                        {**data,"voice":"unknown"},{**data,"token":[KEY]}):
            response=c.post(path,json=invalid,headers=HEADERS)
            assert response.status_code==400 and KEY not in response.text and BRAIN not in response.text
        assert not voices
        success=c.post(path,json=data,headers=HEADERS)
        assert success.is_success and success.json()["verified"] and KEY not in success.text
        assert voices==[(q.DEFAULT,q.CHECK)]
        cue=c.post("/api/voice/stream",json={"voice_id":q.DEFAULT,"text":"嗯……","murmur":True})
        assert cue.headers["x-digitalhuman-voice"].startswith("Qwen sample ") and len(voices)==1
        spoken=c.post("/api/voice/stream",json={"voice_id":q.DEFAULT,"text":"嗯……","timing":True})
        assert spoken.headers["x-digitalhuman-voice"].startswith("Qwen Realtime ") and len(voices)==2
        snapshot=c.get("/api/state").json()
        assert snapshot["voices"]["lingxin"]=="龙安灵心" and "Qwen" in snapshot["voice"]
        assert snapshot["model"]["reasoning_effort"]=="max" and KEY not in str(snapshot)
        assert c.post("/api/model/connect",content=KEY,headers={"X-DigitalHuman-Key":"session"}).status_code==400
        assert c.post(path,json={**data,"token":KEY+"-wrong"},headers=HEADERS).status_code==403
        assert app.state.qwen.account==ACCOUNT
        result=c.post("/api/voice/stream",json={"text":"你好","cues":True,"timing":True})
        assert q.MODEL in result.headers["x-digitalhuman-voice"]
        frames=[json.loads(s) for s in result.text.splitlines()]
        assert frames[0]["ends"]==[[120,1]] and frames[-1]=={"done":True}
        assert c.post("/api/voice",json={"voice_id":q.DEFAULT,"text":"你好","performance":1}).status_code==409
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_text("voice-ready:lingxin")
            for _ in range(50):
                if app.state.brain.voice_clients:break
                time.sleep(.01)
            assert app.state.brain.voice_clients and not app.state.brain.early_audio.speakers
        assert c.delete(path,headers=HEADERS).json()["configured"] is False
        assert c.get("/api/state").json()["voice"]=="DeepSeek TTS"


@pytest.mark.skipif(sys.platform!="win32",reason="Windows DPAPI only")
def test_dpapi_roundtrip_never_uses_installed_credentials(tmp_path,monkeypatch):
    monkeypatch.setattr(q,"KEYFILE",tmp_path/"voice.dpapi")
    monkeypatch.delenv("DIGITALHUMAN_QWEN_TOKEN_PLAN_KEY",raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY",raising=False)
    q._save(ACCOUNT)
    assert KEY.encode() not in q.KEYFILE.read_bytes()
    assert q._load()==(ACCOUNT,"本机加密")
    client=q.Realtime(enabled=True)
    assert client.public()["configured"] and KEY not in str(client.public())
    asyncio.run(client.disconnect())
    assert not q.KEYFILE.exists()


def test_only_fixed_reactions_may_use_the_pack(monkeypatch):
    from digitalhuman import vocal_bank
    async def test():
        client=q.Realtime()
        req=Speech(voice_id="lingxin",text="嗯……",murmur=True)
        a,b,c=[await client.short_audio(req) for _ in range(3)]
        assert a and b and a!=b and a==c
        req.drowsiness=.95
        sleepy=await client.short_audio(req)
        assert sleepy and sleepy not in (a,b)
        for fields in ({"text":"我想到了一件事。"},{"preview":True},{"speech_action":8},{"murmur":False},
                       {"timing":True},{"voice_id":"stella"},{"performance":9}):
            assert await client.short_audio(req.model_copy(update=fields)) is None
        monkeypatch.setattr(vocal_bank,"recordings",lambda pack:{})
        assert await client.short_audio(req) is None
    asyncio.run(test())


def test_mix_rest_emphasis_and_urgency_dont_leak_extra_content():
    req=Speech(text="我觉得今天会下雨。",mood="好奇",intensity=.78,
               rests=[3,100],blend={"担心":.48,"ignored":.8,"private":.9})
    s=q.instruction(req,req.text)
    assert "担心" in s and "好奇" in s and "我觉得" in s and "稍停" in s
    assert "private" not in s and "ignored" not in s
    assert q.performance_rate(req,"疲倦")<q.performance_rate(req,"平静")<q.performance_rate(req,"欣喜")
    req.settle="亲近"
    assert "转为亲近" in q.instruction(req,req.text)
    req.intensity=0
    req.drowsiness=.9
    assert q.performance_rate(req,"疲倦")==1


def test_speculative_qwen_opens_without_any_text_then_uses_only_approved_turn(monkeypatch):
    connections=[]
    def connect(url,**kw):
        sock=Socket("task-started",b"\1\0"*960,"task-finished")
        connections.append(sock)
        return sock
    monkeypatch.setattr(q,"connect",connect)

    async def run():
        rt=q.Realtime()
        rt.account=ACCOUNT
        rt.anticipate()
        rt.prepared.action=11
        await asyncio.sleep(0)
        assert len(connections)==1 and not connections[0].sent
        prev=Speech(text="这是一段试听。",voice_id=q.DEFAULT,preview=True)
        assert len([s async for s in rt.speak(prev,())])==1
        assert len(connections)==2 and not connections[0].sent and connections[1].closed
        approved=Speech(text="后来我去看了。",voice_id=q.DEFAULT,speech_action=11)
        assert [p async for p in rt.speak(approved,())]
        assert len(connections)==2 and connections[0].closed
        assert connections[0].sent[1]["payload"]["input"]==dict(text=approved.text)
        assert not rt.prepared
        rt.anticipate()
        await asyncio.sleep(0)
        rt.discard()
        await asyncio.sleep(0)
        assert not connections[2].sent and connections[2].closed
        rt.anticipate()
        await asyncio.sleep(0)
        rt.prepared.action=12
        rt.prepared.cancel()
        await asyncio.sleep(0)
        approved.speech_action=12
        assert [p async for p in rt.speak(approved,())]
        assert connections[3].closed and not connections[3].sent and connections[4].closed
    asyncio.run(run())


def test_interjection_variant_preserves_later_mouth_and_playback_marks():
    timing=q.Boundaries("噢，我看见了。窗边。",4)
    words=[{"text":word,"end_time":(i+1)*100} for i,word in enumerate(["喔","，我","看","见","了","窗","边。"])]
    timing.update(dict(type="sentence-begin",sentence={"index":0,"words":words}))
    marks=timing.add(bytes(2*24000)).marks
    assert [v for _,v in marks]==[5,7,8,9,10,12,14]
    assert timing._word_end(1,"她") is None
    assert q.Boundaries("噢啦",0)._word_end(0,"喔") is None
    assert timing._word_end(1,"，我看错了") is None
