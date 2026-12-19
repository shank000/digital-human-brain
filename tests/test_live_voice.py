import asyncio, base64, json
from types import SimpleNamespace
from datetime import datetime

import pytest
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt, Playback
from fastapi.testclient import TestClient
from digitalhuman.server import create_app
from digitalhuman import live_voice as live

def test_home_contains_integrated_control():
    client=TestClient(create_app())
    r=client.get("/")
    assert r.status_code==200
    assert 'id="voice-mode"' in r.text and 'id="mic"' in r.text and 'id="native-voice"' not in r.text
    assert 'http://127.0.0.1:8768/' not in r.text
    assert client.get("/native-voice.js").status_code==200
    assert '<span>数字人</span><time' in r.text and '知夏' not in r.text
    assert client.get("/full-duplex.html",follow_redirects=False).headers["location"]=="/"
    assert client.get("/api/full-duplex/status").status_code==404

@pytest.fixture
def room(tmp_path):
    clock=[datetime(2026,12,15,15,40).timestamp()]
    b=Brain(Config(db=tmp_path/'home.db',token="fixture",idle_seconds=900),lambda:clock[0])
    b.voice_clients.add(b.subscribe(screen=True))
    b.engaged=True
    try:
        yield b
    finally:
        b.close()


class Browser:
    client=SimpleNamespace(host="127.0.0.1")
    headers={"origin":"http://127.0.0.1:8765","host":"127.0.0.1:8765"}
    def __init__(self):
        self.incoming=asyncio.Queue()
        self.received=[]
    async def accept(self): pass
    async def close(self,**kwargs): pass
    async def receive_text(self):
        return json.dumps({"type":"start","output":"room","key":"sk-fake_only_for_offline_tests"})
    async def receive(self): return await self.incoming.get()
    async def send_json(self,msg):
        self.received.append(msg)
        if msg["type"]=="ready":
            await self.incoming.put({"type":"websocket.receive","bytes":bytes(640)})
    async def send_bytes(self,pcm): pytest.fail("Live must not speak for DigitalHuman")


class Cloud:
    def __init__(self,events):
        self.events=events
        self.queue=asyncio.Queue()
        self.sent=[]
    async def __aenter__(self): return self
    async def __aexit__(self,*args): pass
    async def send(self,raw):
        e=json.loads(raw)
        self.sent.append(e)
        if e["type"]=="session.update":
            await self.queue.put({"type":"session.updated","session":e["session"]})
        elif e["type"]=="session.input_audio.append":
            assert len(base64.b64decode(e["audio"]))==640
            for item in self.events: await self.queue.put(item)
    async def recv(self):return json.dumps(await self.queue.get())
    def __aiter__(self):return self
    async def __anext__(self):return await self.recv()


def transcript(text,start=300,end=1200):
    return dict(type="session.input_transcript.delta",delta=text,start_ms=start,end_ms=end)


@pytest.mark.parametrize("mobile,extra",[
    (False,[]),
    (True,[dict(type="session.output_audio.delta",delta="AAA="),
     dict(type="session.output_transcript.delta",delta="我是知夏，来听我的答案"),
     dict(type="session.delegation.created",delegation_id="old",summary="无关的委派")]),
])
def test_live_uses_the_room_brain_even_without_delegation(room,monkeypatch,mobile,extra):
    async def run():
        import httpx
        from digitalhuman.cloud import DeepSeek
        b=room
        browser=Browser()
        if mobile:browser.scope={"state":{"paired_mobile":True}}
        question="你觉得这两种声音怎么放在一起比较好听？"
        answer="小提琴晚两拍进来，让雨先下起来。"
        b.record("user","我想在雨声里加一把小提琴。","text")
        cloud=Cloud([*extra,transcript(question),transcript(question)])
        calls=[]
        async def reply(req):
            body=json.loads(req.content)
            calls.append(body)
            result=dict(say=answer,look="user",gesture="nod",appraisal="neutral",next="listen",
                        feeling="欣喜",strength=.76)
            return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(result)},"finish_reason":"stop"}]})
        b.model.api=DeepSeek("a-unit-test-only",transport=httpx.MockTransport(reply))
        def connect(*args,**kwargs):
            expected="sk-fake_local_for_offline_tests" if mobile else "sk-fake_only_for_offline_tests"
            assert kwargs["additional_headers"]["Authorization"]=="Bearer "+expected
            return cloud
        monkeypatch.setattr(live,"connect",connect)
        route=live.router(lambda:b,lambda:"sk-fake_local_for_offline_tests").routes[0]
        task=asyncio.create_task(route.endpoint(browser))
        try:
            async with asyncio.timeout(3):
                while not b.speaking and not task.done() and not (len(browser.received)>2 and b.phase=='idle'):
                    await asyncio.sleep(.01)
            assert b.live_call and b.speaking,(b.last_choice,b.model.error)
            assert b.mobile_live_call is mobile
            line=b.history(1)[0]
            assert line["text"]==answer and line["source"]=="model"
            assert [m["text"] for m in b.history() if m["role"]=="user"].count(question)==1
            assert b.acknowledge(Receipt(action_id=b.speaking,status="done"))
            assert calls and all(m["model"]=="deepseek-flash" and m["thinking"]["type"]=="enabled"
                                 and m["reasoning_effort"]=="max" for m in calls)
            prompt=json.dumps(calls,ensure_ascii=False)
            assert "小提琴" in prompt and "数字人" in prompt and "知夏" not in prompt and "无关的委派" not in prompt
            assert browser.received[0]["output"]=="room" and browser.received[0]["name"]=="数字人"
            assert [e.get("who") for e in browser.received if e["type"]=="text"]==["你"]
            cfg=cloud.sent[0]["session"]
            assert cfg["model"]==live.FRONT and cfg["turn_detection"]["type"]=="duplex"
            assert cfg["modalities"]==["text"] and cfg["delegation"]["type"]=="client"
            assert "小提琴" not in str(cloud.sent) and "无关的委派" not in str(cloud.sent)
            assert not any("commentary" in e["type"] for e in cloud.sent)
        finally:
            await browser.incoming.put({"type":"websocket.disconnect"})
            await asyncio.wait_for(task,2)
            await b.model.api.close()
        assert not b.live_call and not b.mobile_live_call
        assert not live.allowed_socket(SimpleNamespace(client=Browser.client,headers={"host":"127.0.0.1:8765","origin":"https://example.com"}))
    asyncio.run(run())


def test_mobile_cannot_supply_a_temporary_key_if_desktop_has_none():
    browser=Browser()
    browser.scope={"state":{"paired_mobile":True}}
    route=live.router(lambda:pytest.fail("Mobile must not use the temporary key")).routes[0]
    asyncio.run(route.endpoint(browser))
    assert browser.received[-1]["type"]=="end" and "电脑" in browser.received[-1]["message"]


def test_pending_fragments_no_duplicate_or_lost_corrections(room,monkeypatch):
    async def run():
        called=[]
        monkeypatch.setattr(room,"live_input",lambda line,**kwargs:called.append(line))
        call=live.LiveInput(room,Browser())
        await call.transcript(transcript("我想说的是",100,600))
        await call.transcript(transcript("我想说的是后天。",100,980))
        await call.transcript(transcript("我想说的是后天。",100,980))
        await call.commit()
        await call.transcript(transcript("我想说的是后天。",100,980))
        assert not call.pending
        await call.transcript(transcript("我想说的是后天。",1300,1890))
        await call.commit()
        assert called==["我想说的是后天。"]*2
        await call.transcript(transcript("你别说了。",2000,2600))
        assert not call.pending and call.browser.received[-1]=={"type":"quiet"}
        assert len(called)==2
    asyncio.run(run())


def test_cut_records_only_played_prefix_and_no_turn_on_backchannel(room,monkeypatch):
    async def run():
        b=room
        def hold(*args,**kwargs):pass
        monkeypatch.setattr(b,"_think",hold)
        b.say("我想选秋天，因为夏天太热了。","model")
        aid=b.speaking
        pos=Playback(playing=aid,played_ms=1200,heard=5)
        b.live_input("嗯嗯。",since=b.clock()-1,playback=pos)
        assert b.speaking==aid
        b.live_input("等下，改成冬天了。",since=b.clock()-2,playback=pos)
        assert not b.speaking
        assert not any("太热了" in item["text"] for item in b.history())
        assert b.history()[0]["text"]=="我想选秋天"
        assert b.history()[-1]["source"]=="speech"
        assert b.voice_context[1]["overlap"]["开口相撞前数字人已播放毫秒"]==1200
    asyncio.run(run())


def test_explicit_silence_is_not_ordinary_pause():
    assert live.explicit_silence("\u4f60\u522b\u8bf4\u4e86")
    assert live.explicit_silence("\u4e0d\u7528\u56de\u7b54")
    assert not live.explicit_silence("\u4f60\u5148\u7b49\u7b49")
    assert not live.explicit_silence("\u4ed6\u8bf4\u4f60\u522b\u8bf4\u4e86")


def test_opening_does_not_compete_with_max_clarification(room):
    from digitalhuman.first_voice import acceptable
    text="我有点没听懂那个什么定理，要说函数的那个区间，你能讲给我听吗？"
    assert not acceptable("你说的哪个定理？题发我看看。",text,[],room.s,room.clock())
    assert not acceptable("海边的日出啊……我得想想。","你觉得怎么样？",[],room.s,room.clock())
    assert acceptable("真考上了？","我刚收到研究生的录取通知！",[],room.s,room.clock())


def test_hesitation_commits_one_complete_utterance(room,monkeypatch):
    async def run():
        called=[]
        monkeypatch.setattr(room,"live_input",lambda line,**kwargs:called.append(line))
        call=live.LiveInput(room,Browser())
        await call.transcript(transcript("我在想啊，就是。",100,1650))
        call.control({"type":"speech","active":True})
        call.control({"type":"speech","active":False})
        call.due=0.
        task=asyncio.create_task(call.watch())
        try:
            await asyncio.sleep(.12)
            assert not called
            await call.transcript(transcript("要是只能挑一个季节，你选哪个？",3090,5020))
            await asyncio.sleep(.28)
            assert called==["我在想啊，就是。要是只能挑一个季节，你选哪个？"]
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


@pytest.mark.parametrize("heard,left,finish",[(5,7500,False),(5,1100,False),(9,1200,False),(10,1200,True),
                    (12,650,True),(0,1130,False),(0,425,True),(9,None,False)])
def test_real_interjection_yields_except_a_measured_short_tail(room,monkeypatch,heard,left,finish):
    async def run():
        b=room
        monkeypatch.setattr(b,"_think",lambda *args,**kw:None)
        line="我想选秋天，林子里什么颜色都有。"
        b.say(line,"model")
        aid=b.speaking
        call=live.LiveInput(b,Browser())
        pos={"playing":aid,"played_ms":3150,"heard":heard}
        call.control(dict(type="position",playback=pos,remaining=left))
        call.control(dict(type="speech",active=True))
        assert b.speaking==aid
        await call.transcript(transcript("我想说的是冬天，你再想想？"))
        assert await call.keep_speaking()
        assert await call.keep_speaking() and b.speaking==aid
        ease=[e for e in call.browser.received if e["type"]=="ease"]
        if finish:
            assert not ease
            assert b.acknowledge(Receipt(action_id=aid,status="done",detail="web"))
        else:
            assert ease==[dict(type="ease",playing=aid)]
            call.control(dict(type="cut",playback=pos))
        assert not await call.keep_speaking()
        await call.commit()
        assert not b.speaking and not call.pending
        assert b.history()[-1]["text"]=="我想说的是冬天，你再想想？"
        if finish:assert b.history()[0]["text"]==line
        else:assert b.history()[0]["text"]!=line
        assert b.voice_context[1]["inertia"]==("说完" if finish else "让话")
    asyncio.run(run())


def test_explicit_stop_cancels_live_handoff(room,monkeypatch):
    async def run():
        release=asyncio.Event()
        async def outdated(*args,**kwargs):
            await release.wait()
            return {"say":"接着讲啊。"}
        monkeypatch.setattr(room.model.api,"complete",outdated)
        room.live_call=True
        room.say("我觉得可以把雨声放在最后，等钢琴停了再让雨慢慢小下来。","model")
        call=live.LiveInput(room,Browser())
        pos={"playing":room.speaking,"played_ms":1140,"heard":4}
        call.control(dict(type="position",playback=pos))
        call.control(dict(type="speech",active=True))
        await call.consider_yield("我刚刚想说",220,partial=True)
        call.control(dict(type="cut",playback=pos))
        old=call.handoff
        await asyncio.sleep(0)
        await call.transcript(transcript("你别说了。",1900,2640))
        release.set()
        await asyncio.gather(old,return_exceptions=True)
        assert old.cancelled() and not room.speaking
        assert not any(e["type"]=="handover" for e in call.browser.received)
        assert call.browser.received[-1]["type"]=="quiet"
        assert room.history()[-1]["text"]=="我觉得可"
    asyncio.run(run())


def test_reverse_overlap_backchannel_and_model_chosen_handover(room,monkeypatch):
    async def run():
        async def short(messages,**kwargs):
            assert "心情" in messages[-1]["content"]
            return {"say":"你讲，我听。"}
        monkeypatch.setattr(room.model.api,"complete",short)
        room.live_call=True
        call=live.LiveInput(room,Browser())
        call.control(dict(type="speech",active=True))
        call.ms=2100
        room.say("可我更喜欢日出之前那几分钟。","model")
        pos={"playing":room.speaking,"played_ms":620,"heard":3}
        call.control(dict(type="position",playback=pos))
        await call.consider_yield("我还在说同一件事",80,partial=True)
        await call.consider_yield("嗯嗯。",1800)
        assert not call.browser.received
        await call.consider_yield("我刚刚想说",1800,partial=True)
        assert call.browser.received[-1]["type"]=="ease"
        assert not call.handoff
        call.control(dict(type="cut",playback=pos))
        await call.handoff
        assert call.browser.received[-1]["value"]=="你讲，我听。"
        assert not any("我听" in m["text"] for m in room.history())
    asyncio.run(run())


def test_only_unresolved_referent_asks_for_missing_piece():
    from digitalhuman import hearing
    line="我没听懂那个什么定理，你能讲一讲吗？"
    assert hearing.missing_reference(line,[])=="定理"
    assert not hearing.missing_reference(line,[{"text":"中值定理是干什么的"}])
    assert not hearing.missing_reference("帮我猜猜那个什么定理叫什么",[])
    assert not hearing.missing_reference("这个公式我已经看懂啦",[])


def test_sustained_speech_warms_only_a_blank_connection_before_commit(room,monkeypatch):
    from digitalhuman import qwen_voice
    from contextlib import asynccontextmanager
    opened=[]
    closed=[]
    @asynccontextmanager
    async def channel(account):
        empty=object()  # No send method. Neither a draft nor a TTS task may be sent here.
        opened.append(empty)
        try:yield empty
        finally:closed.append(empty)
    monkeypatch.setattr(qwen_voice,"socket",channel)
    calls=[]
    monkeypatch.setattr(room,"_think",lambda *a,**kw:calls.append(True))
    async def run():
        call=live.LiveInput(room,Browser())
        room.live_call=True
        room.early_audio.qwen_clients.add("room")
        provider=room.early_audio.qwen=qwen_voice.Realtime()
        provider.account=qwen_voice.Account("sk-not-a-real-key")
        async def after(ms):
            call.control(dict(type="speech",active=True))
            call.ms+=ms
            call.control(dict(type="speech",active=False))
            await asyncio.sleep(0)
        await after(150)
        assert not opened
        await after(900)
        await after(580)
        assert len(opened)==1 and not calls and not room.history()
        pending=provider.prepared
        await call.transcript(transcript("你喜欢什么季节？",160,1600))
        assert not calls and not room.history()
        await call.commit()
        assert calls==[True] and provider.prepared is pending and not closed
        room.early_audio.bind_opening(41)
        room.early_audio.clear(keep_handshake=True)
        await asyncio.sleep(0)
        assert not provider.prepared and closed==opened
        await after(980)
        assert len(opened)==2
        room.interrupt()
        await asyncio.sleep(0)
        assert closed==opened
    asyncio.run(run())
