"""Provider contract tests. Every request in this module goes to an in-memory HTTP transport."""
import asyncio
from contextlib import contextmanager
import io
import json
from pathlib import Path
import wave

import httpx
import pytest
from fastapi.testclient import TestClient

from digitalhuman.cognition import Cognition, Decision
from digitalhuman.cloud import CloudError, DeepSeek
from digitalhuman.config import Config, ROOT
from digitalhuman.server import create_app
from digitalhuman.voice import wav

DUMMY = "private-fake-credential-for-transport-only"
VALID = {"say":"我听到了。","look":"user","gesture":"nod","appraisal":"neutral","next":"listen"}


def completion(obj,finish="stop"):
    content=json.dumps(obj,ensure_ascii=False) if not isinstance(obj,str) else obj
    return httpx.Response(200,json={"choices":[{"message":{"content":content,"reasoning_content":"private-not-dialogue"},
                                                "finish_reason":finish}]})


def model_client(handler):
    return Cognition(Config(token=DUMMY),api=DeepSeek(DUMMY,transport=httpx.MockTransport(handler)))


@contextmanager
def web(tmp_path,upstream):
    cfg=Config(db=tmp_path/"user.db",token=DUMMY)
    def proxy(req):
        if req.url.path=="/models":
            return httpx.Response(200,json={"data":[{"id":"deepseek-flash"}]})
        return upstream(req)
    with TestClient(create_app(cfg,model=model_client(proxy))) as client:
        yield client


def test_exclusive_cloud_model_and_secret(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY",DUMMY)
    monkeypatch.setenv("DIGITALHUMAN_MODEL","unused")
    monkeypatch.setenv("DIGITALHUMAN_URL","http://localhost:11434/v1")
    monkeypatch.setenv("DIGITALHUMAN_TOKEN","other")
    cfg=Config.from_env()
    assert cfg.model=="deepseek-flash" and cfg.token==DUMMY and DUMMY not in repr(cfg)
    received=[]
    def provider(req):
        assert req.url.host=="api.deepseek.com" and req.url.scheme=="https"
        assert req.headers["authorization"]=="Bearer "+DUMMY
        assert DUMMY not in req.content.decode()
        if req.url.path=="/models":
            return httpx.Response(200,json={"data":[{"id":"deepseek-flash"}]})
        received.append(json.loads(req.content))
        return completion(VALID)
    async def run():
        model=model_client(provider)
        assert await model.check()
        out=await model.decide([{"role":"user","text":"你好"}],"{}")
        assert out.say==VALID["say"]
        assert isinstance(out,Decision) and DUMMY not in str(model.info())
        assert not model.info()["local"]
        await model.api.close()
    asyncio.run(run())
    data=received[0]
    assert data["model"]=="deepseek-flash" and data["response_format"]=={"type":"json_object"}
    assert data["thinking"]=={"type":"enabled"} and data["reasoning_effort"]=="max"
    assert "temperature" not in data and data["max_tokens"]>=12288
    assert "seed" not in data and "chat_template_kwargs" not in data
    assert "JSON" in data["messages"][0]["content"]


def test_json_whitespace_recovery_is_bounded_and_visible():
    for recover in (False,True):
        attempts=[]
        def provider(req):
            attempts.append(json.loads(req.content))
            return completion(VALID if recover and len(attempts)>1 else "   ")
        async def run():
            model=model_client(provider)
            out=await model.decide([{"role":"user","text":"忙完了。"}],"{}")
            assert bool(out)==recover and bool(model.error)!=recover
            assert model.info()["retried"]
            assert len(attempts)==2 and attempts[1]["reasoning_effort"]=="max" and "temperature" not in attempts[1]
            await model.api.close()
        asyncio.run(run())


@pytest.mark.parametrize("case",["401","402","429","503","timeout","redirect","truncated","invalid","network","none"])
def test_failure_never_retries_or_switches_to_local_inference(case):
    attempts=[]
    def provider(req):
        attempts.append(req.url)
        if case=="network":
            raise httpx.ConnectError(DUMMY)
        if case=="timeout":
            raise httpx.ReadTimeout(DUMMY)
        if case=="redirect":
            return httpx.Response(307,headers={"Location":"https://wrong.invalid/other"})
        if case=="truncated":
            return completion(VALID,"length")
        if case=="invalid":
            return completion({**VALID,"gesture":"write","other":"field"})
        return httpx.Response(int(case),json={"error":{"message":DUMMY}})
    async def run():
        model=model_client(provider) if case!="none" else Cognition(Config())
        assert not await model.decide([{"role":"user","text":"可以随便说点什么吗"}],"{}")
        assert len(attempts)==(0 if case=="none" else 1)
        assert DUMMY not in str(model.info())
        if case.isnumeric():
            assert case in model.error
        if case in ("timeout","network","429","503"):
            assert model.blocked and "两分钟" in model.error
            assert model.resume_at<float("inf")
            model.resume_at=0
            assert not model.blocked and len(attempts)==1
        elif case=="truncated":
            assert model.blocked and model.resume_at<float("inf") and "输出上限" in model.error
        elif case in ("401","402"):
            assert model.blocked and model.resume_at==float("inf")
        await model.api.close()
    asyncio.run(run())


def test_api_validation_never_echoes_credentials(tmp_path):
    with web(tmp_path,lambda req:completion(VALID)) as c:
        req=c.post("/api/model/connect",content=DUMMY+" "+DUMMY,headers={"x-digitalhuman-key":"session"})
        assert req.status_code==400 and DUMMY not in req.text
        assert c.post("/api/model/connect",content=DUMMY).status_code==400
        assert c.post("/api/model/connect",content=DUMMY,headers={"origin":"https://elsewhere.invalid"}).status_code==403
        state=c.get("/api/state")
        assert DUMMY not in state.text and "private-not-dialogue" not in state.text
        assert c.get("/var/deepseek.dpapi").status_code==404
        assert c.get("/openapi.json").text.find(DUMMY)<0


class Pieces(httpx.AsyncByteStream):
    def __init__(self,content):
        self.content=content
    async def __aiter__(self):
        yield self.content[:11]
        yield self.content[11:101]
        yield self.content[101:]


def test_stream_audio_alignment_speech_and_visual_evidence(tmp_path):
    pcm=b"\x10\x08"*8100
    def provider(req):
        if req.url.path=="/v1/tools/tts":
            assert json.loads(req.content)=={"text":"你好","voice_id":"tide","format":"pcm","filter_markdown":True}
            return httpx.Response(200,headers={"Content-Type":"audio/pcm; rate=24000"},stream=Pieces(pcm))
        if req.url.path=="/v1/tools/asr":
            assert b'name="file"' in req.content and b"RIFF" in req.content and b"voice.wav" in req.content
            return httpx.Response(200,json={"text":"你好","duration_ms":337})
        data=json.loads(req.content)
        assert data["model"]=="deepseek-flash" and data["reasoning_effort"]=="max" and "temperature" not in data
        assert data["messages"][-1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        return completion({"objects":[{"name":"茶杯","center":[.25,.64],"confidence":.9}]})
    with web(tmp_path,provider) as c:
        import base64
        body={"voice_id":"tide","text":"你好","mood":"难过"}
        reply=c.post("/api/voice/stream",json=body)
        frames=[json.loads(l) for l in reply.iter_lines()]
        assert frames[-1]=={"done":True} and float(reply.headers["x-voice-rate"])<1
        pieces=[base64.b64decode(f["pcm"]) for f in frames[:-1]]
        assert not any(len(p)%2 for p in pieces) and b"".join(pieces)==pcm
        result=c.post("/api/voice",json=body)
        with wave.open(io.BytesIO(result.content)) as sound:
            assert sound.getframerate()==24000 and sound.readframes(10000)==pcm
        assert c.post("/api/voice",json={"text":"ok","voice_id":"unknown"}).status_code==422
        r=c.post("/api/asr",files={"file":("test.wav",wav(pcm))})
        assert r.status_code==200 and r.json()["text"]=="你好"
        r=c.post("/api/vision?camera=true",files={"file":("scene.png",(ROOT/"web/assets/digitalhuman.png").read_bytes())})
        assert r.status_code==200
        s=c.get("/api/state")
        assert "茶杯" in s.json()["state"]["world"]["scene"]["value"] and "base64" not in s.text
        assert c.delete("/api/vision/camera").status_code==200
        assert "scene" not in c.get("/api/state").json()["state"]["world"]


def test_truncated_pcm_is_not_a_success(tmp_path):
    def bad(req):
        return httpx.Response(200,headers={"Content-Type":"audio/pcm"},stream=Pieces(bytes(999)))
    with web(tmp_path,bad) as c:
        frames=[json.loads(l) for l in c.post("/api/voice/stream",json={"text":"测试"}).iter_lines()]
        assert frames[-1].get("error") and not any(item.get("done") for item in frames)


def test_no_key_does_not_act_as_a_chat_model(tmp_path):
    with TestClient(create_app(Config(db=tmp_path/"no.db"))) as c:
        assert c.post("/api/say",json={"text":"你最近在想什么呢"}).status_code==200
        state=c.get("/api/state").json()
        assert state["model"]["status"]=="等待密钥" and state["model"]["name"]=="deepseek-flash"
        assert state["messages"][-1]["role"]=="user"
        assert not any(a["kind"]=="speak" for a in state["actions"])
        assert c.post("/api/voice",json={"text":"你好"}).status_code==409

def test_max_effort_is_always_on_and_never_speaks_hidden_material():
    sent=[]
    def provider(req):
        sent.append(json.loads(req.content))
        return completion(VALID)
    async def run():
        model=model_client(provider)
        for question in ("请认真推理一下这道题","别认真推理了，陪我聊聊吧","你好"):
            answer=await model.decide([dict(role="user",text=question)],"{}")
            assert answer.say==VALID["say"] and "private-not-dialogue" not in str(answer)
        await model.api.close()
    asyncio.run(run())
    assert len(sent)==3
    assert all(d["thinking"]["type"]=="enabled" and d["reasoning_effort"]=="max"
               and "temperature" not in d for d in sent)

@pytest.mark.parametrize("ok",[False,True])
def test_only_a_wrong_enumeration_gets_one_schema_correction(ok):
    attempts=[]
    def provider(req):
        attempts.append(json.loads(req.content))
        if len(attempts)==2 and ok:
            return completion(VALID)
        return completion(dict(VALID,gesture="frown"))
    async def run():
        model=model_client(provider)
        out=await model.decide([{"role":"user","text":"嗯？"}],"{}")
        assert bool(out)==ok
        assert len(attempts)==2 and "gesture" in attempts[1]["messages"][-1]["content"]
        assert "gesture" in model.info()["retry_reason"]
        if not ok:
            assert model.blocked and "gesture" in model.error and "frown" not in model.error
            model.resume_at=0
            assert not model.blocked and model.error
        await model.api.close()
    asyncio.run(run())


def test_valid_silence_is_not_transport_failure():
    called=[]
    def provider(req):
        called.append(1)
        return completion(dict(VALID,say="",gesture="pause"))
    async def run():
        model=model_client(provider)
        out=await model.decide([{"role":"user","text":"我坐会儿。"}],"{}")
        assert len(called)==1 and out.say=="" and not model.error and not model.retried
        await model.api.close()
    asyncio.run(run())

@pytest.mark.parametrize("recover",[True,False])
def test_only_completed_message_with_broken_json_gets_one_new_sample(recover):
    calls=[]
    def provider(req):
        calls.append(json.loads(req.content))
        return completion(VALID if recover and len(calls)==2 else '{"say":"'+DUMMY)
    async def run():
        model=model_client(provider)
        result=await model.decide([dict(role="user",text="我想试试。")],"{}")
        assert bool(result)==recover and len(calls)==2 and model.retried
        assert "JSON" in model.retry_reason and DUMMY not in str(calls)+str(model.info())
        assert model.blocked!=recover
        await model.api.close()
    asyncio.run(run())


def test_malformed_provider_envelope_is_not_a_decision_retry():
    calls=[]
    def provider(req):
        calls.append(1)
        return httpx.Response(200,text="not-json")
    async def run():
        model=model_client(provider)
        assert not await model.decide([dict(role="user",text="我想试试。")],"{}")
        assert len(calls)==1 and not model.retried and "格式异常" in model.error
        await model.api.close()
    asyncio.run(run())

def test_body_is_complete_and_does_not_create_fake_speech_or_an_extra_model_call():
    sent=[]
    def provider(req):
        sent.append(json.loads(req.content))
        return completion(dict(type="json_object",shared="彼此明白",voice="",feeling="平静",
                               gesture="nod",interest="",understood=["1"]))
    async def run():
        model=model_client(provider)
        result=await model.decide([dict(role="user",text="这件事还是改天再聊。")],'{"模式":"对话"}')
        assert result.say=="" and result.gesture=="nod" and result.moment.understood==[1]
        assert len(sent)==1 and not model.error and not model.retried
        await model.api.close()
    asyncio.run(run())


def test_previously_asked_question_and_gesture_are_context_not_fake_messages():
    calls=[]
    def provider(req):
        msg=json.loads(req.content)["messages"]
        calls.append(msg)
        assert len(msg)==2
        if len(calls)==1:
            return completion(dict(voice="回忆春天",feeling="亲近",change="轻松了一点",gesture="smile"))
        if len(calls)==3:
            data=json.loads(msg[-1]["content"])
            assert "轻松了一点" not in str(data) and data["数字人此前"]["1"]=="你喜欢哪个季节？"
            return completion(dict(earlier=0,repeated=[],commentary=[]))
        assert "轻松了一点" in msg[-1]["content"]
        return completion(dict(VALID,say="我喜欢春天刚开始的味道。"))
    async def run():
        model=model_client(provider)
        history=[dict(role="assistant",text="你喜欢哪个季节？"),
                 dict(role="user",text="春天。",reaction="点头，看向你"),
                 dict(role="user",text="你呢？")]
        result=await model.decide(history,'{"模式":"对话"}')
        assert len(calls)==3 and all("点头，看向你" in m[1]["content"] and
            m[1]["content"].count("你喜欢哪个季节？")==1 for m in calls[:2])
        assert result.say=="我喜欢春天刚开始的味道。" and result.moment.feeling=="亲近"
        assert "轻松了一点" not in result.say
        await model.api.close()
    asyncio.run(run())


def test_bad_reaction_does_not_turn_into_voluntary_silence_or_execute_an_action():
    for unsafe in (True,False):
        calls=[]
        def provider(req):
            calls.append(req)
            if unsafe:
                return completion(dict(voice="唱歌",execute="other"))
            return completion(dict(voice="",feeling={"name":"惊讶"}))
        async def run():
            model=model_client(provider)
            result=await model.decide([dict(role="user",text="昨天下雨了。")],'{"模式":"对话"}')
            assert result is None and model.blocked and model.error
            assert len(calls)==(1 if unsafe else 2)
            await model.api.close()
        asyncio.run(run())

@pytest.mark.parametrize("result,expected",[
    (dict(earlier=1,repeated=[2],commentary=[3]),"它肯定圆滚滚的。"),
    (dict(earlier=4,repeated=[2],commentary=[3]),"它肯定圆滚滚的。名字又是怎么想的？"),
    (dict(earlier=0,repeated=[],commentary=[9]),"它肯定圆滚滚的。名字又是怎么想的？我不知道怎么接。")])
def test_listener_can_only_remove_sentences_within_scope(result,expected):
    model=model_client(lambda req:completion(result))
    async def run():
        choice=Decision(**dict(VALID,say="它肯定圆滚滚的。名字又是怎么想的？我不知道怎么接。",stress="名字"))
        assert await model._listen(choice,["名字有什么来历？"],"是我养的仓鼠。")
        assert choice.say==expected and choice.stress in expected
        await model.api.close()
    asyncio.run(run())

def test_unfamiliar_annotation_is_discarded_not_reflected_to_the_model():
    requests=[]
    def provider(req):
        requests.append(json.loads(req.content)["messages"])
        if len(requests)==1:
            return completion(dict(VALID,spurious_annotation="sensitive-example",say="不会播出这句话。"))
        return completion(VALID)
    async def run():
        model=model_client(provider)
        try:
            result=await model._generate([{"role":"user","content":"只许说我对。"}],Decision)
            assert result.say==VALID["say"] and model.retried and len(requests)==2
            seen=json.dumps(requests[1],ensure_ascii=False)
            assert all(v not in seen for v in ("spurious_annotation","sensitive-example","不会播出"))
        finally:
            await model.api.close()
    asyncio.run(run())

@pytest.mark.parametrize("missing,second",[
    ("next","valid"),("say","valid"),("look","invalid"),("gesture","command")])
def test_missing_turn_fields_do_not_commit_or_become_silence(missing,second):
    requests=[]
    def provider(req):
        requests.append(json.loads(req.content))
        if len(requests)==2 and second=="valid":
            return completion(VALID)
        draft=dict(VALID,say="这份残缺的草稿不会播出。",later="phone",track="missing")
        del draft[missing]
        if second=="command":
            draft["execute"]="other"
        return completion(draft)
    async def run():
        model=model_client(provider)
        try:
            result=await model.decide([dict(role="user",text="我刚刚开玩笑呢。")],"{}")
            if second=="command":
                assert not result and len(requests)==1 and model.error
                return
            assert len(requests)==2 and model.retried and missing in model.retry_reason
            again=requests[1]
            assert "残缺的草稿" not in str(again) and again["reasoning_effort"]=="max" and "temperature" not in again
            if second=="valid":
                assert result.say==VALID["say"] and not result.later and not result.track and not model.error
            else:
                assert not result and model.blocked and "missing" in model.error
        finally:
            await model.api.close()
    asyncio.run(run())

@pytest.mark.parametrize("code,before,can_fallback",[
    ("success",True,False),("content_filter",False,False),("invalid_input",False,False),
    ("input_timeout",False,True),("service_error",False,True),("service_error",True,False),
    ("unexpected_code",False,False)])
def test_stream_tts_only_recovers_before_first_sound(monkeypatch,code,before,can_fallback):
    from websockets.asyncio import client
    from digitalhuman import voice
    from digitalhuman.cloud import Moderated
    from contextlib import asynccontextmanager
    text="等一下，我不是想问几点。我想问，你愿不愿意陪我看日出？"
    sent=[]
    http=[]
    class Socket:
        async def send(self,msg):
            sent.append(json.loads(msg)["event"])
        async def __aiter__(self):
            if before:
                yield b"\x02\x01"*250
            yield json.dumps(dict(event="finish",code=code,message=DUMMY))
    @asynccontextmanager
    async def connect(*args,**kwargs):
        yield Socket()
    monkeypatch.setattr(client,"connect",connect)
    api=DeepSeek(DUMMY)
    async def speak(what,speaker):
        http.append((what,speaker))
        yield b"\x04\x01"*250
    api.speech=speak
    async def run():
        pcm=[]
        try:
            async for part in voice.speaking(api,text,"tide"):
                pcm.append(part)
        except CloudError as exc:
            assert code!="success" and not can_fallback
            assert DUMMY not in str(exc)
            if code=="content_filter":
                assert isinstance(exc,Moderated)
            else:
                assert code in str(exc)
        else:
            assert code=="success" or can_fallback
        assert len(pcm)==int(before or can_fallback)
        assert http==([(voice.spoken_form(text),"tide")] if can_fallback else [])
        assert sent[-1]=="finish_text"
    asyncio.run(run())


@pytest.mark.parametrize("formula",["(n + 5) // 6","（n+5）//6","max(xs)-min(xs)","sum(xs)//len(xs)"])
def test_stage_directions_do_not_take_a_calculation_with_them(formula):
    async def run():
        model=model_client(lambda req:completion(dict(VALID,say="（想了想）我写的是"+formula+"。(sigh)")))
        try:
            result=await model.decide([dict(role="user",text="你写的表达式呢？")],json.dumps({"当面语音":{}}),False)
            assert result.say=="我写的是"+formula+"。"
        finally:await model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("scene,proactive",[
    ({},False),({"当面语音":{"心情":"平静"}},False),({"模式":"自主"},True)
])
def test_native_talk_card_reaches_the_speech_generator(scene,proactive):
    from digitalhuman import library, personality
    sent=[]
    def provider(req):
        sent.append(json.loads(req.content)["messages"])
        return completion(VALID)
    async def run():
        model=model_client(provider)
        try:
            await model.decide([dict(role="user",text="今天好开心。")],json.dumps(scene),proactive)
            assert sent[0][0]["content"].count(personality.SOUL)==1
            assert personality.SOUL not in sent[0][1]["content"]
            assert library.expression(library.TALK).guidance() in sent[0][0]["content"]
            assert library.expression(library.EDIT).guidance() not in sent[0][0]["content"]
        finally:
            await model.api.close()
    asyncio.run(run())


def test_waiting_is_no_evidence_and_the_listener_cannot_supply_a_reply():
    def provider(req):
        data=json.loads(json.loads(req.content)["messages"][-1]["content"])
        assert data["未回答"]=="你那边亮灯了吗？"
        return completion(dict(assumed=["1"],earlier=0,repeated=[],commentary=[]))
    async def run():
        model=model_client(provider)
        try:
            line=Decision(**dict(VALID,say="灯亮着就好。我有点担心你。",pause_before="亮着",resume="轻",stress="担心"))
            assert await model._listen(line,["你那边亮灯了吗？"],"刚到家。",conversation="等了好一会儿",waiting_for="你那边亮灯了吗？")
            assert line.say=="我有点担心你。" and not line.pause_before and not line.resume and line.stress=="担心"
        finally:
            await model.api.close()
    asyncio.run(run())


def test_style_request_is_small_and_anchored_to_the_original_decision():
    from digitalhuman import library
    def provider(req):
        messages=json.loads(req.content)["messages"]
        assert library.expression(library.EDIT).guidance() in messages[0]["content"]
        body=json.loads(messages[-1]["content"])
        assert "不该出现的旧话" not in str(messages)
        assert body["必须逐字保留，别弄反它们的关系"]==["3","《夏天》"]
        assert len(body["刚才"])==3
        return completion({"say":"我听了3遍《夏天》，还是不喜欢。"})
    async def run():
        model=model_client(provider)
        try:
            history=[dict(role="assistant",text="不该出现的旧话。")]
            history.extend(dict(role="user",text="听到哪儿啦？") for _ in range(4))
            history.append(dict(role="assistant",text="不该出现的旧话。",background=True))
            history.append(dict(role="user",text="喜欢吗？"))
            draft={"待改的原句":"别指望我听3遍《夏天》就喜欢。","本轮措辞":"讲明自己的偏好"}
            result=await model.decide(history,json.dumps(draft))
            assert result.model_dump(exclude_defaults=True)=={"say":"我听了3遍《夏天》，还是不喜欢。"}
        finally:
            await model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("line,mark,wanted",[
    ("我要去。","我","我"),("就明天。","明天","明天"),
    ("我呀，我猜的。","我",""),("今天？","？",""),("我去。","昨天","")])
def test_emphasis_is_an_exact_unique_spoken_word(line,mark,wanted):
    async def run():
        client=model_client(lambda req:completion(dict(VALID,say=line,stress=mark)))
        try:
            result=await client._generate([{"role":"user","content":"怎么说？"}],Decision)
            assert result.say==line and result.stress==wanted
        finally:
            await client.api.close()
    asyncio.run(run())
