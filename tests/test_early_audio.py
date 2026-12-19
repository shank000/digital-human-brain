"""Speculative TTS is one-shot and bound to an approved action, never to the raw stream."""
import asyncio
from datetime import datetime
import json
import httpx
import pytest

from digitalhuman import cloud, voice
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.cognition import Cognition
from digitalhuman.protocol import Utterance
from digitalhuman.server import Speech


@pytest.mark.parametrize("stop",["stop","length","absent","content_filter"])
def test_stream_ignores_non_speech_fields_and_rejects_incomplete_turns(stop):
    prepared=[]
    async def run():
        def send(req):
            body=json.loads(req.content)
            assert body["stream"] and body["thinking"]["type"]=="enabled" and body["reasoning_effort"]=="max"
            def packet(delta,reason=None):
                data=dict(choices=[dict(delta=delta,finish_reason=reason)])
                return "data: "+json.dumps(data,ensure_ascii=False)+"\n\n"
            frames=[": keep-alive\n\n",packet(dict(role="assistant",content=None)),
                    packet({"reasoning_content":'{"say":"FORBIDDEN"}'}),
                    packet(dict(content='{\n"say": "原来是你')),
                    packet(dict(content='说的\\"那条路\\"。",')),
                    packet(dict(content='"gesture":"pause"}'))]
            if stop!="absent":frames.append(packet({},stop))
            return httpx.Response(200,content="".join(frames)+"data: [DONE]\n\n",headers={"content-type":"text/event-stream"})
        api=cloud.DeepSeek("fake-reading-token",transport=httpx.MockTransport(send))
        try:
            task=api.complete([dict(role="user",content="说说这条路")],prepare=prepared.append)
            if stop=="stop":
                data=await task
                assert data==dict(say='原来是你说的"那条路"。',gesture="pause")
            else:
                with pytest.raises(cloud.Moderated if stop=="content_filter" else cloud.IncompleteOutput):
                    await task
            assert prepared==['原来是你说的"那条路"。']
        finally:await api.close()
    asyncio.run(run())


@pytest.fixture
def room(tmp_path):
    b=Brain(Config(db=tmp_path/"s.db",token="a-synthetic-token"),
            lambda:datetime(2026,12,15,15,30).timestamp())
    pulse=b.subscribe(screen=True)
    b.voice_clients.add(pulse)
    b.early_audio.speakers[pulse]="stella"
    yield b
    b.close()


@pytest.mark.parametrize("outcome",["normal","wrong-id","different","interrupt","beat","anonymous","other-voice","late","closed"])
def test_draft_cannot_be_played_by_another_request(room,outcome):
    b=room
    async def run():
        started=asyncio.Event()
        async def source(text,which):
            started.set()
            yield b"\0\0"*960
        b.model.api.speech=source
        text="我刚好也有点想去。"
        b.thinking=asyncio.current_task()
        if outcome=="anonymous":b.s["retain"]=False
        prepare=b.early_audio.offer()
        if outcome=="anonymous":
            assert prepare is None
            b.thinking=None
            return
        assert prepare
        if outcome=="late":
            b.generation+=1
            prepare(text)
            assert not b.early_audio.current
            b.thinking=None
            return
        prepare(text)
        await asyncio.wait_for(started.wait(),1)
        assert b.early_audio.current and not b.speaking and not b.history()
        assert not b.early_audio.claim(Speech(text=text))
        b.thinking=None
        if outcome=="interrupt":
            b.interrupt("留给用户")
            assert not b.early_audio.current
            return
        if outcome=="closed":
            b.unsubscribe(next(iter(b.voice_clients)))
            assert not b.early_audio.current
            return
        b.say(text if outcome!="different" else "我再想一想。","model")
        req=Speech(text=text,speech_action=b.speaking+int(outcome=="wrong-id"),
                   voice_id="tide" if outcome=="other-voice" else "stella",
                   beat={"cut":2,"seconds":1.} if outcome=="beat" else None)
        take=b.early_audio.claim(req)
        if outcome=="normal":
            assert take and not b.early_audio.claim(req)
            pcm=b"".join([frame async for frame in req.render(take)])
            assert pcm==b"\0\0"*960
        else:
            assert take is None
            b.early_audio.clear()
        await asyncio.sleep(0)
    asyncio.run(run())


def test_active_room_prefetch_hits_only_after_complete_decision(room,monkeypatch):
    async def run():
        b=room
        spoken="我喜欢你说的那棵树。"
        ready=asyncio.Event()
        async def source(text,which):
            assert text==spoken and which=="stella"
            ready.set()
            yield b"\0\0"*600
        async def model(messages,**options):
            prepare=options["prepare"]
            prepare(spoken)
            await asyncio.wait_for(ready.wait(),1)
            assert not b.speaking and b.history()[-1]["role"]=="user"
            return dict(say=spoken,look="user",gesture="smile",appraisal="neutral",next="listen")
        async def no_tools(*args,**kwargs):
            b.harness.trace()
        monkeypatch.setattr(b.model.api,"speech",source)
        monkeypatch.setattr(b.model.api,"complete",model)
        monkeypatch.setattr(b.harness,"prepare",no_tools)
        b.user(Utterance(text="院子里有一棵很高的树。"))
        await b.thinking
        assert b.speaking and b.early_audio.current
        req=Speech(text=spoken,speech_action=b.speaking)
        take=b.early_audio.claim(req)
        assert take and b"".join([x async for x in req.render(take)])==b"\0\0"*600
    asyncio.run(run())


def test_active_spontaneous_turn_considers_new_information_in_one_max_request():
    async def run():
        model=Cognition(Config(token="test"))
        calls=[]
        async def complete(messages,**kw):
            calls.append(messages)
            return dict(say="我有点好奇。你昨天看了什么？",look="user",gesture="tilt",
                        appraisal="curious",next="listen",echo=dict(earlier=1,repeated=[2]))
        model.api.complete=complete
        answer=await model.decide([dict(role="user",text="我昨天去看电影啦。"),
                                   dict(role="assistant",text="你昨天看了什么？")],
            json.dumps({"模式":"自主","聊天意愿":"问完又想到","问完的停顿":True}),True)
        assert answer and answer.say=="我有点好奇。" and len(calls)==1
    asyncio.run(run())


def test_only_a_sustained_valley_can_be_extended():
    import numpy as np
    samplerate=voice.RATE
    samples=np.full(samplerate,.3)
    midpoint=samplerate//2
    samples[midpoint-240:midpoint+240]=0
    out,marks=voice._phrases(samples.copy(),[(midpoint,midpoint+1500,2,.16)])
    assert len(out)==len(samples) and marks[0][0]==midpoint+1500
    samples[midpoint-840:midpoint+840]=0
    out,marks=voice._phrases(samples.copy(),[(midpoint,midpoint+1500,2,.16)])
    assert len(out)>len(samples)+1000 and marks[0][1]==2
    assert voice.marked_opening("我没答应你。","一字一顿")
    assert not voice.marked_opening("三十分钟。","一字一顿")


@pytest.mark.parametrize("broken",[False,True])
def test_complete_fast_reaction_crosses_sse_boundary_before_rest_but_never_exposes_reasoning(broken):
    async def run():
        gate=asyncio.Event()
        speech=[]
        received=asyncio.Event()
        def packet(delta,finish=None):
            return ("data: "+json.dumps({"choices":[dict(delta=delta,finish_reason=finish)]},ensure_ascii=False)+"\n\n").encode()
        class Chunks(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield packet({"reasoning_content":'{"now":{"say":"private"}}'})
                yield packet({"content":'{"now":{"say":"这可真'})
                yield packet({"content":'吓人。","feeling":"错愕"'})
                assert speech==[]
                if broken:
                    yield packet({"content":',"surprise":0.'},"length")
                    return
                yield packet({"content":',"surprise":0.7}'})
                assert speech==[]
                yield packet({"content":', "later":'})
                await gate.wait()
                yield packet({"content":'null}'},"stop")
                yield b"data: [DONE]\n\n"
        def web(req):
            data=json.loads(req.content)
            assert data["stream"] and data["reasoning_effort"]=="max" and data["thinking"]["type"]=="enabled"
            return httpx.Response(200,stream=Chunks())
        api=cloud.DeepSeek("fixture-key-only",transport=httpx.MockTransport(web))
        def commit(obj):
            speech.append(obj)
            received.set()
        task=asyncio.create_task(api.complete([dict(role="user",content="听起来挺吓人")],first_beat=commit))
        try:
            if broken:
                with pytest.raises(cloud.IncompleteOutput):await task
                assert not speech
            else:
                await asyncio.wait_for(received.wait(),1)
                assert not task.done() and speech==[dict(say="这可真吓人。",feeling="错愕",surprise=.7)]
                gate.set()
                assert await task==dict(now=speech[0],later=None)
                assert len(speech)==1
        finally:
            gate.set()
            await api.close()
    asyncio.run(run())
