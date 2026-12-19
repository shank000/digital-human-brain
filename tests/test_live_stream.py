"""The ordinary room consumes one MAX stream, including after a playback cut."""
import asyncio
import json
from datetime import datetime

import httpx
import pytest

from digitalhuman import cognition
from digitalhuman.agent import Brain
from digitalhuman.cloud import DeepSeek, IncompleteOutput, _voice_object
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt, Utterance


LEAD="我还没想好。"
TAIL="想试试用两种蓝画一片海。"


def packet(content,finish=None,*,private=False):
    delta={"reasoning_content" if private else "content":content}
    data={"choices":[dict(delta=delta,finish_reason=finish)]}
    return ("data: "+json.dumps(data,ensure_ascii=False)+"\n\n").encode()


class Speech(httpx.AsyncByteStream):
    def __init__(self,lead=LEAD,tail=TAIL):
        self.lead=lead
        self.tail=tail
        self.waiting=asyncio.Event()
        self.release=asyncio.Event()
        self.calls=[]

    def __call__(self,request):
        self.calls.append(json.loads(request.content))
        return httpx.Response(200,stream=self)

    async def __aiter__(self):
        yield packet('{"now":{"say":"不要读出这个想法。"},"say":"秘密"}',private=True)
        first=json.dumps({"say":self.lead,"feeling":"好奇","strength":.61,"gesture":"tilt"},ensure_ascii=False)
        yield packet('{"now":'+first[:10])
        yield packet(first[10:]+',')
        self.waiting.set()
        await self.release.wait()
        if self.tail is None:
            yield packet('"say":"没有写完',"length")
            return
        fields=dict(say=self.tail,look="user",gesture="smile",appraisal="neutral",next="listen",
                    moment=dict(feeling="好奇",strength=.62,felt={"期待":.53}))
        yield packet(json.dumps(fields,ensure_ascii=False)[1:],"stop")
        yield b"data: [DONE]\n\n"


@pytest.fixture
def room(tmp_path):
    now=datetime(2026,12,15,15,40).timestamp()
    b=Brain(Config(db=tmp_path/"home.db",token="local-fixture-only"),lambda:now)
    b.voice_clients.add(b.subscribe(screen=True))
    b.engaged=b.live_call=True
    yield b
    b.close()


async def begin(b,stream,text="明天你要干什么？",**evidence):
    # Substitute HTTP only. Use the production harness, turn policy and serializer.
    b.model.api._client=httpx.AsyncClient(base_url="https://fixture.invalid",transport=httpx.MockTransport(stream))
    b.live_input(text,since=b.clock()-1.6,**evidence)
    task=b.thinking
    await asyncio.wait_for(stream.waiting.wait(),2)
    assert len(stream.calls)==1
    request=stream.calls[0]
    assert request["stream"] and request["thinking"]=={"type":"enabled"}
    assert request["reasoning_effort"]=="max"
    assert "数字人" in request["messages"][0]["content"]
    assert text in request["messages"][1]["content"]
    assert not task.done()
    return task


def lines(b):
    return [r["text"] for r in b.history() if r["role"]=="assistant"]


@pytest.mark.parametrize("case",["ok","echo","cut","truncated","only","tts-failed","early-tail"])
def test_one_max_stream_before_json_end(room,case):
    async def run():
        stream=Speech(tail={"echo":LEAD+TAIL,"truncated":None,"only":""}.get(case,TAIL))
        b=room
        task=await begin(b,stream)
        try:
            first=b.speaking
            assert first and first==b.first_voice.action and lines(b)==[LEAD]
            if case=="cut":
                b.floor(True,playing=first,played_ms=340,heard=2)
            else:
                if case=="early-tail":
                    stream.release.set()
                    await asyncio.sleep(.02)
                    assert lines(b)==[LEAD] and b.speaking==first
                status="failed" if case=="tts-failed" else "done"
                assert b.acknowledge(Receipt(action_id=first,status=status))
                assert not b.speaking and not task.done()
            stream.release.set()
            await asyncio.wait_for(asyncio.gather(task,return_exceptions=True),2)
            assert len(stream.calls)==1
            if case=="cut":
                assert lines(b)==[LEAD[:2]] and not b.speaking
            elif case in ("truncated","only"):
                assert lines(b)==[LEAD] and not b.speaking
                if case=="truncated":
                    assert b.model.error and b.last_choice=="首句已播放，后续内容未确认"
            else:
                assert lines(b)==[LEAD,TAIL] and b.speaking and b.speaking!=first
                assert b.acknowledge(Receipt(action_id=b.speaking,status="done"))
            assert not b.acknowledge(Receipt(action_id=first,status="done"))
        finally:
            stream.release.set()
            await b.model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("lead",["我已经给你发消息了。","现在面条下锅了。","大概得先想想，","<think>私下想的。</think>"])
def test_bad_lead_cannot_escape_when_the_stream_breaks(room,lead):
    async def run():
        stream=Speech(lead=lead,tail=None)
        task=await begin(room,stream)
        try:
            assert not room.speaking and not lines(room)
            stream.release.set()
            await asyncio.wait_for(task,2)
            assert not room.speaking and not lines(room)
            assert room.model.error
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


def test_held_clause_goes_through_normal_full_validation(room):
    async def run():
        stream=Speech(lead="我想试两种蓝，",tail="一深一浅。")
        task=await begin(room,stream)
        try:
            assert not room.speaking and not lines(room)
            stream.release.set()
            await asyncio.wait_for(task,2)
            assert lines(room)==["我想试两种蓝，一深一浅。"]
            assert len(stream.calls)==1
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


def test_mid_sentence_correction_keeps_only_the_audible_part(room):
    async def run():
        room.record("user","明天想看日出。","speech")
        room.say("我想去和你一起看海边的日出。","model")
        room.floor(True,playing=room.speaking,played_ms=470,heard=4)
        stream=Speech(lead="还挺心动的。",tail="")
        task=await begin(room,stream,"哎等一下，我说错了是后天你会想一起去吗？",overlap="让话")
        try:
            prompt=stream.calls[0]["messages"][1]["content"]
            assert "我想去和" in prompt and "一起看海边" not in prompt
            assert "当面语音" in prompt and "话音重叠" in prompt and "此刻与间隔" in prompt
            assert "数字人的性格与余绪" in prompt
            assert lines(room)==["我想去和",stream.lead]
            room.acknowledge(Receipt(action_id=room.speaking,status="done"))
            stream.release.set()
            await asyncio.wait_for(task,2)
            assert not room.speaking and len(stream.calls)==1
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


def test_short_imagined_sunrise_keeps_reality_checks_and_streams(room):
    async def run():
        line="数字人，我打算明天去海边等日出，那时候的天空，你想象一下会是什么样子？"
        stream=Speech(lead="我猜海面先亮。",tail="天边倒还留着一点紫。")
        task=await begin(room,stream,line)
        try:
            system,scene=stream.calls[0]["messages"]
            assert len(system["content"])<3000
            assert "虚构" in system["content"] and "force" in system["content"]
            assert all(s in scene["content"] for s in ("现实中的房间状态不变","此刻与间隔","当前实况","想象"))
            assert room.speaking and lines(room)==[stream.lead]
            room.acknowledge(Receipt(action_id=room.speaking,status="done"))
            stream.release.set()
            await asyncio.wait_for(task,2)
            assert len(stream.calls)==1 and lines(room)==[stream.lead,stream.tail]
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("head",["",'"gesture":"tilt","strength":0.65,'])
def test_complete_short_answer_does_not_wait_for_second_copy_of_mood(room,head):
    async def run():
        class Short(Speech):
            async def __aiter__(self):
                yield packet('{"now":{"say":"秘密"}}',private=True)
                yield packet('{'+head+'"now":{"say":"明天？还没想，')
                yield packet('先睡醒再说。","feeling":"疲倦","strength":0.65}}')
                self.waiting.set()
                await self.release.wait()
                yield packet("","stop")
                yield b"data: [DONE]\n\n"
        stream=Short()
        task=await begin(room,stream)
        try:
            assert lines(room)==["明天？还没想，先睡醒再说。"]
            room.acknowledge(Receipt(action_id=room.speaking,status="done"))
            stream.release.set()
            await asyncio.wait_for(task,2)
            assert len(stream.calls)==1 and not room.model.error and not room.speaking
            assert lines(room)==["明天？还没想，先睡醒再说。"]
            assert "疲倦" in room.snapshot()["psyche"]["feelings"]
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("raw",[
    '{"note":{"now":{"say":"一段资料。"}},"say":""}',
    '{"tool":"phone","now":{"say":"错误。"}}',
    '{"now":{"say":"没有结束。"}',
    '{"gesture":"nod","now":{"say":"半句',
    '{"say":"前面的对白。","now":{"say":"字段顺序冲突。"}}',
    '{"gesture":"tilt","gesture":"nod","now":{"say":"手势不确定。"}}',
])
def test_untrusted_metadata_or_incomplete_json_never_becomes_a_beat(raw):
    assert _voice_object(raw) is None


@pytest.mark.parametrize("command",[
    dict(enact="phone",when="现在"),dict(track="no"),dict(probe=["room_view"]),
    dict(later="rest"),dict(tool_calls=[{"name":"open"}]),dict(phone_focus="放下"),dict(extra="重复的描述")])
def test_short_form_cannot_fill_missing_action_fields(room,command):
    async def run():
        calls=[]
        async def fake(messages,**kwargs):
            calls.append(messages)
            now=dict(say="有一点好奇。",feeling="好奇")
            kwargs["first_beat"](now)
            return dict(now=now,**command)
        room.model.api.complete=fake
        result=await room.model._generate([{"role":"user","content":"明天有什么打算？"}],
                      Decision,stream_beat=lambda beat:True,brief_voice=True)
        assert result is None and len(calls)==1 and room.model.blocked
    asyncio.run(run())


@pytest.mark.parametrize("fields,sentence,feeling",[
    ({"now":{"say":"我喜欢秋天。","feeling":"欣喜"}},"我喜欢秋天。","欣喜"),
    ({"now":{"say":"我喜欢秋天。","feeling":"欣喜"},"say":"风正好。"},"我喜欢秋天。风正好。","欣喜"),
    ({"now":{"say":"我喜欢秋天。","gesture":"invalid","strength":1.9},"moment":{"feeling":"亲近"}},"我喜欢秋天。","亲近"),
    ({"now":{"feeling":"疲倦"},"say":"这会儿困了。"},"这会儿困了。","疲倦"),
    ({"now":{"say":"","feeling":"疲倦"}},"","疲倦"),
    ({"now":None,"say":"我喜欢秋天。","feeling":"好奇"},"我喜欢秋天。","好奇"),
    ({"say":"我喜欢秋天。","moment":{"feeling":"欣喜"}},"我喜欢秋天。","欣喜"),
])
def test_compact_speech_keeps_selected_words_and_mood_without_rewriting(room,fields,sentence,feeling):
    async def run():
        calls=[]
        async def fake(messages,**kw):
            calls.append(messages)
            return fields
        room.model.api.complete=fake
        choice=await room.model.decide(
            [dict(role="user",source="speech",text="你为什么喜欢这个季节？")],
            json.dumps({"模式":"对话","当面语音":{},"同一条语音分段":True},ensure_ascii=False))
        assert choice and len(calls)==1 and choice.say==sentence
        assert choice.moment and choice.moment.feeling==feeling
        assert not (choice.enact or choice.probe or choice.later)
    asyncio.run(run())


@pytest.mark.parametrize("issued",[True,False])
def test_a_delayed_clause_preserves_its_direction_without_reusing_it_on_the_tail(room,issued):
    async def run():
        async def fake(messages,**kw):
            head=dict(say="我喜欢秋天。",stress="秋天",linger="天",color="轻声",feeling="欣喜")
            kw["first_beat"](head)
            return dict(now=head,say="风正好。")
        room.model.api.complete=fake
        decision=await room.model._generate([{"role":"user","content":"你喜欢哪个季节？"}],Decision,
                     stream_beat=lambda beat:issued,brief_voice=True)
        assert decision.say=="我喜欢秋天。风正好。"
        assert (decision.stress,decision.linger,decision.color)==(("","","") if issued else ("秋天","天","轻声"))
    asyncio.run(run())


@pytest.mark.parametrize("head",[
    {"gesture":"tilt"},{"say":"嗯，要出门了。","execute":"something"},
    {"say":"秋天。","app":"market"},{"say":123},{"say":"<think>私下想法</think>"},
])
def test_invalid_first_beat_gives_no_speech_and_does_not_disable_the_account(room,head):
    async def run():
        calls=[]
        issued=[]
        async def fake(messages,**kw):
            calls.append(messages)
            kw["first_beat"](head)
            return {"now":head}
        room.model.api.complete=fake
        result=await room.model._generate([{"role":"user","content":"明天呢？"}],
                Decision,stream_beat=issued.append,brief_voice=True)
        assert not result and not issued and len(calls)==1
        assert room.model.error and room.model.resume_at<float("inf")
    asyncio.run(run())


def test_voice_edit_preserves_context_without_a_second_request(room,monkeypatch):
    monkeypatch.setattr(cognition,"EDIT_HEAD_START",0)
    async def run():
        calls=[]
        async def fake(messages,**kwargs):
            calls.append(messages)
            await asyncio.sleep(.01)
            return {"say":"想听你讲完，后面还有点没弄明白。"}
        room.model.api.complete=fake
        story={"待改的原句":"你先把话讲完，我再决定跟不跟你争。","本轮措辞":"直接讲自己的想法。"}
        choice=await room.model.decide(
            [dict(role="assistant",text="前面有点没听懂。"),dict(role="user",source="speech",text="你真别扭。")],
            json.dumps(story,ensure_ascii=False))
        assert choice and len(calls)==1 and "前面有点没听懂" in calls[0][-1]["content"]
    asyncio.run(run())


def test_finish_rejects_bad_stream_before_releasing_first_clause():
    async def run():
        heard=[]
        resp=packet('{"now":{"say":"这次不该开口。"}}',"length")
        api=DeepSeek("test-live-stream",transport=httpx.MockTransport(lambda req:httpx.Response(200,content=resp)))
        try:
            with pytest.raises(IncompleteOutput):
                await api.complete([dict(role="user",content="你觉得呢？")],first_beat=heard.append)
            assert not heard
        finally:await api.close()
    asyncio.run(run())


@pytest.mark.parametrize("text",["你明天想做什么？","你太可爱了。","你能把刚才那个讲讲吗？"])
def test_short_voice_prompts_keep_shared_context_and_uncertainty(room,text):
    async def run():
        captured=[]
        async def answer(messages,**kwargs):
            captured.append(messages)
            if "明天" in text:
                return dict(say="",gesture="listen",look="user",appraisal="neutral",next="listen",
                            moment=dict(feeling="好奇",strength=.6))
            return dict(say="",gesture="listen",feeling="好奇",strength=.6)
        room.model.api.complete=answer
        scene={"模式":"对话","当面语音":{"听感":"语气可能有些惊讶"},"同一条语音分段":True,
               "数字人的性格与余绪":{"环境对自己的影响":"一直看同一页有点烦"},
               "此刻与间隔":"刚隔了一小会儿","仍在意的交流":"想看看上次的明信片"}
        if "刚才" in text:scene["语音指代不清"]="定理的名字"
        reply=await room.model.decide([dict(role="user",text=text)],json.dumps(scene,ensure_ascii=False))
        assert reply and len(captured)==1 and reply.moment.feeling=="好奇"
        system,details=captured[0]
        assert "数字人" in system["content"]
        for word in (text,"一直看同一页有点烦","刚隔了一小会儿","想看看上次的明信片","语气可能有些惊讶"):
            assert word in details["content"]
    asyncio.run(run())


@pytest.mark.parametrize("fault",["dial","dial-twice","read","write","disconnect","after-lead"])
def test_redial_only_at_connection_setup(room,fault):
    async def run():
        stream=Speech()
        calls=[]
        class Disconnect(Speech):
            async def __aiter__(self):
                async for frame in super().__aiter__():
                    yield frame
                    if room.speaking:
                        raise httpx.ReadTimeout("private upstream details")
        def serve(req):
            calls.append(json.loads(req.content))
            if fault=="after-lead":
                return httpx.Response(200,stream=Disconnect())
            if fault=="dial" and len(calls)>1:return stream(req)
            exc={"read":httpx.ReadTimeout,"write":httpx.WriteTimeout,
                 "disconnect":httpx.RemoteProtocolError}.get(fault,httpx.ConnectTimeout)
            raise exc("private upstream details")
        room.model.api._client=httpx.AsyncClient(base_url="https://fixture.invalid",transport=httpx.MockTransport(serve))
        try:
            stream.release.set()
            room.live_input("雨声放在曲子哪里比较有意思？",since=room.clock()-2.2)
            task=room.thinking
            async with asyncio.timeout(2):
                while not room.speaking and not task.done():await asyncio.sleep(.01)
                if room.speaking:room.acknowledge(Receipt(action_id=room.speaking,status="done"))
                await task
            assert len(calls)==(2 if fault.startswith("dial") else 1)
            assert all(d["stream"] and d["reasoning_effort"]=="max" for d in calls)
            assert "private upstream" not in room.model.error
            if fault=="dial":
                assert calls[0]==calls[1] and room.model.retried
                assert not room.model.error and lines(room)==[LEAD,TAIL]
            else:
                assert room.model.error
                assert lines(room)==([LEAD] if fault=="after-lead" else [])
        finally:
            await room.model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("ending",["clean","delayed","broken"])
def test_sse_end_drains_http_without_accepting_another_reply(ending):
    async def run():
        drained,heard=[],[]
        class Events(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield packet('{"now":{"say":"好奇。"},"say":""}',"stop")
                yield b"data: [DONE]\n\n"
                yield packet('{"now":{"say":"This is not part of the answer."}}')
                if ending=="delayed":await asyncio.Event().wait()
                if ending=="broken":raise httpx.ReadError("connection ended")
                drained.append(True)
        api=DeepSeek("test-live-stream",transport=httpx.MockTransport(lambda req:httpx.Response(200,stream=Events())))
        try:
            async with asyncio.timeout(2):
                answer=await api.complete([dict(role="user",content="你觉得呢？")],first_beat=heard.append)
            assert answer=={"now":{"say":"好奇。"},"say":""}
            assert heard==[answer["now"]]
            assert bool(drained)==(ending=="clean")
        finally:await api.close()
    asyncio.run(run())


@pytest.mark.parametrize("tail",[
    {},{"say":None},{"progress":"暂不做"},{"gesture":"nod","look":"user","next":"listen","appraisal":"neutral"},
    {"probe":[],"phone_focus":"","sing":[],"when":"","track":"","later":""},
])
def test_change_of_mind_ends_after_one_spoken_clause(room,tail):
    """A completed opening has no mandatory second text field."""
    async def run():
        class Withdraw(Speech):
            async def __aiter__(self):
                yield packet('{"now":{"say":"行，那就先搁着。","feeling":"平静","gesture":"nod"}'
                             + (',' if tail else '}'))
                self.waiting.set()
                await self.release.wait()
                yield packet(json.dumps(tail,ensure_ascii=False)[1:] if tail else "","stop")
                yield b"data: [DONE]\n\n"
        stream=Withdraw()
        task=await begin(room,stream,"不是，我是说就是。哎，没事，算了。")
        try:
            assert lines(room)==["行，那就先搁着。"]
            assert room.acknowledge(Receipt(action_id=room.speaking,status="done"))
            stream.release.set()
            await asyncio.wait_for(task,2)
            assert room.phase=="idle" and not room.speaking
            assert not room.model.error and not room.model.blocked
            assert len(stream.calls)==1 and lines(room)==["行，那就先搁着。"]
            assert room.last_choice=="已说出感受"
            captured=room.store.rows("SELECT delivery,reply FROM turn_learning WHERE origin=?",room.learning.active)
            assert captured==[dict(delivery="done",reply=room.history(1)[0]["id"])]
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("issued",[True,False])
@pytest.mark.parametrize("short",[True,False])
def test_now_is_a_complete_reply_in_both_voice_schemas(room,issued,short):
    async def run():
        calls=[]
        async def reply(messages,**kwargs):
            calls.append(1)
            now={"say":"还没躺下呢。","feeling":"疲倦","strength":.68}
            kwargs["first_beat"](now)
            return {"now":now,"look":"user","appraisal":"neutral","gesture":"tilt","next":"listen"}
        room.model.api.complete=reply
        result=await room.model._generate([{"role":"user","content":"咋样了？"}],Decision,
                         stream_beat=lambda beat:issued,brief_voice=short)
        assert len(calls)==1 and result.say=="还没躺下呢。" and result.moment.feeling=="疲倦"
        assert not room.model.error
    asyncio.run(run())


@pytest.mark.parametrize("text",["那你更喜欢哪个季节？","等会儿，我说错了，后天你想一起去吗？","你想象一下会是什么样子？"])
def test_impression_uses_one_max_turn_with_relationship_and_audible_history(room,text):
    async def run():
        captured=[]
        issued=[]
        async def answer(messages,**kwargs):
            captured.append(messages)
            beat=dict(say="可我怕冷呀。",feeling="犹豫",strength=.46)
            kwargs["first_beat"](beat)
            return dict(now=beat)
        room.model.api.complete=answer
        room.model.stream_beat=lambda beat:issued.append(beat) or True
        scene={"模式":"对话","同一条语音分段":True,"当面语音":{"听感":"有点惊讶"},
               "数字人的性格与余绪":{"体贴":.64},"此刻与间隔":"前一句隔了四秒",
               "你记得":["他怕晒"],"相处经验，挑适合这一刻的用":{"刚才的误会":"听改口后的说法"},
               "当前实况":{"身体":"有点困","MCP只读":["读取本地作品"],"虚拟环境背景":{
                   "小屋核对":{"位置":"窗边书桌","进度":"还在起稿","食盒可取":["面包"]}}}}
        result=await room.model.decide([dict(role="user",text="想去看海。"),dict(role="assistant",text="要不要"),
              dict(role="user",text=text)],json.dumps(scene,ensure_ascii=False))
        assert len(captured)==len(issued)==1 and result.moment.feeling=="犹豫"
        assert result.say==issued[0].say and not result.enact
        system,context=captured[0]
        assert cognition.IMMEDIATE in system["content"]
        for cue in ("体贴","他怕晒","有点惊讶","有点困","前一句隔了四秒","想去看海","要不要",text,"窗边书桌","还在起稿","听改口后的说法"):
            assert cue in context["content"]
        assert "读取本地作品" not in context["content"] and "面包" not in context["content"]
    asyncio.run(run())


@pytest.mark.parametrize("text,scene",[
    ("你想一起去吗？帮我查一下天气。",{}),("你明天打算做什么？",{"短期约定":"给他回话"}),
    ("如果你喜欢数学，证明这个定理。",{}),("你喜欢什么？给我讲讲。",{}),
    ("你喜欢我给的礼物吗？",{"这次的附件":"一张照片"}),("你更喜欢哪种？",{"可亲自去做":{"draw":"画画"}}),
    ("你喜欢哪条？",{"手上的手机":"知乎"}),("你开心吗？",{"仍在意的交流":"刚才的告白"}),
    ("你想象一下房间里有几口锅。",{}),("明天能去吗？",{}),
])
def test_action_facts_and_unresolved_topics_keep_their_full_context(text,scene):
    assert not cognition.immediate_voice(scene,text)


@pytest.mark.parametrize("issued",[True,False])
@pytest.mark.parametrize("force,expected",[(.35,.35),(0,0),(4,None),("轻",None)])
def test_vocal_force_is_a_hint_not_a_second_decision(room,force,expected,issued):
    # MAX occasionally includes a quiet delivery for an intense feeling. It
    # belongs to the first phrase, even if its final JSON has no outer say.
    async def run():
        frames=[]
        async def request(messages,**opts):
            now={"say":"秋天吧，凉快，好睡。","feeling":"困倦","strength":.65,"color":"轻","force":force}
            opts["first_beat"](now)
            return {"now":now}
        room.model.api.complete=request
        result=await room.model._generate([{"role":"user","content":"喜欢哪个季节？"}],Decision,
            stream_beat=lambda beat:frames.append(beat) or issued,brief_voice=True)
        assert len(frames)==1 and result.say==frames[0].say
        assert frames[0].vocal_force==(.65 if expected is None else expected)
        assert result.moment.strength==.65
        assert result.force==(None if issued else expected)
        assert not room.model.error and not room.model.retried
        assert cognition.Beat.read({"say":"秋天。","force":.2,"enact":"phone"}) is None
    asyncio.run(run())


@pytest.mark.parametrize("text",["你明天想做什么？","你最喜欢做什么？","你最喜欢哪个季节？","如果你想象一下，海边是什么样的？"])
def test_typed_impressions_also_use_one_max_stream_and_no_offline_script(room,text):
    async def run():
        room.live_call=False
        stream=Speech(lead="还真有点想画海了。",tail="")
        room.model.api._client=httpx.AsyncClient(base_url="https://fixture.invalid",transport=httpx.MockTransport(stream))
        try:
            room.user(Utterance(text=text))
            task=room.thinking
            assert task and not lines(room)
            await asyncio.wait_for(stream.waiting.wait(),3)
            assert len(stream.calls)==1
            req=stream.calls[0]
            assert req["stream"] and req["reasoning_effort"]=="max" and req["thinking"]=={"type":"enabled"}
            system,scene=req["messages"]
            assert cognition.IMMEDIATE in system["content"]
            assert text in scene["content"] and "当面语音" not in scene["content"]
            assert "闲下来以后可选" not in scene["content"]
            if "做什么" in text:
                assert "眼下的打算" in scene["content"]
            assert room.speaking and lines(room)==[stream.lead] and not task.done()
            room.acknowledge(Receipt(action_id=room.speaking,status="done"))
            stream.release.set()
            await asyncio.wait_for(task,3)
            assert not room.speaking and len(stream.calls)==1 and lines(room)==[stream.lead]
            assert not room.s.get("_inclination",{}).get("op")
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("line,available",[
    ("你明天想做什么？",False),("下周你打算干嘛？",False),("你后天想干点啥？",False),
    ("你现在想做什么？",True),("你忙你的。",True),("我明天要出门，你现在打算干嘛？",True)
])
def test_a_future_plan_cannot_schedule_a_near_term_activity(line,available):
    from digitalhuman import inclination
    assert inclination.immediate_options(line)==available


@pytest.mark.parametrize("line,status",[
    ("困，先让我眯一会儿。","done"),("别盯了，我这就眯。","done"),
    ("这可是你说的，我真眯了啊。","done"),
    ("那我先去睡了。","failed"),("我这就眯。","interrupted")])
def test_a_committed_rest_uses_the_full_validated_reply_and_the_playback_receipt(room,line,status):
    async def run():
        stream=Speech(lead=line,tail="")
        job=await begin(room,stream,"你累不累啊？")
        try:
            assert not room.speaking and room.s["life"]["mode"]=="awake"
            assert not room.departure.rest_action
            stream.release.set()
            await asyncio.wait_for(job,3)
            action=room.speaking
            assert action and lines(room)==[line] and room.s["life"]["mode"]=="awake"
            assert room.departure.rest_action[0]==action
            room.acknowledge(Receipt(action_id=action,status=status))
            assert (room.s["life"]["mode"]=="sleep")==(status=="done")
            assert not room.departure.rest_action
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("line",[
    "明天，我这就眯。","先让我眯一会儿？","如果我真眯了啊，你叫醒我。",
    "先让我眯一会儿，逗你的。","我这就眯起眼睛看。","我想眯一会儿。","我真眯了两分钟。",
    "你让我眯一会儿吧。","好困啊。","你说，‘我先睡了’。","等你回来了，我再眯一会儿。",
    "我睡了两个小时才醒。","让我眯一下眼睛。","我睡了没？"
])
def test_hypotheticals_and_tiredness_are_not_authority_to_sleep(line):
    from digitalhuman import departure
    assert not departure.rest_plan(line)


def test_a_spoken_plan_is_separate_from_an_actual_nap_and_a_wake_up():
    from digitalhuman import departure, routine
    life=routine.initial(1000)
    text="你说了又不去做。"
    history=[dict(role="assistant",at=1001,text="先让我眯一会儿。",source="opening"),dict(role="user",text=text)]
    status=departure.recent_rest(life,history,1014)
    assert status=={"上一句中断":False,"说完后开始过休息":False}
    assert cognition.immediate_voice({"刚才说要休息，是否做了看记录":status},text)
    routine.start(life,"sleep",1015,nap=True)
    assert not departure.recent_rest(life,history,1017)["已经醒来"]
    routine.finish(life,1019)
    assert departure.recent_rest(life,history,1020)=={"上一句中断":False,"说完后开始过休息":True,"已经醒来":True,"休息秒数":4}
    assert not departure.recent_rest(life,history,1300)


@pytest.mark.parametrize("live",[True,False])
def test_advice_uses_one_stream_for_a_grounded_step_and_optional_tail(room,live):
    async def run():
        room.live_call=live
        stream=Speech(lead="找件平常的小事聊聊吧。",tail="你们以前都聊些什么呀？")
        room.model.api._client=httpx.AsyncClient(base_url="https://fixture.invalid",transport=httpx.MockTransport(stream))
        try:
            prompt="我和老朋友最近有点疏远了，我该怎么办？"
            if live:
                room.live_input(prompt,since=room.clock()-2.3)
            else:
                room.user(Utterance(text=prompt))
            task=room.thinking
            await asyncio.wait_for(stream.waiting.wait(),3)
            assert len(stream.calls)==1
            request=stream.calls[0]
            assert request["reasoning_effort"]=="max" and request["stream"]
            system,scene=request["messages"]
            assert cognition.ADVICE in system["content"]
            assert all(x in scene["content"] for x in ("数字人的性格与余绪",prompt,"一起解决"))
            assert room.speaking and lines(room)==[stream.lead] and not task.done()
            room.acknowledge(Receipt(action_id=room.speaking,status="done"))
            stream.release.set()
            await asyncio.wait_for(task,3)
            assert len(stream.calls)==1 and lines(room)==[stream.lead,stream.tail]
            room.acknowledge(Receipt(action_id=room.speaking,status="done"))
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


def test_only_the_current_personal_topic_can_supply_an_elliptical_followup():
    ask={"对方希望的交流方式":cognition.dialogue.SOLVE_TOGETHER}
    root={"role":"user","text":"我跟好朋友闹别扭了。"}
    q={"role":"user","text":"哪件事呀？"}
    a={"role":"assistant","text":"上回一起笑的那件。"}
    turn={"role":"user","text":"那我应该怎么做呀？"}
    check=cognition.shared_advice
    assert check({},q["text"],[root,a,q])
    assert check(ask,turn["text"],[root,a,q,a,turn])
    for key in ("已核对过一次","这次的附件","手上的手机","可亲自去做","短期约定","语音指代不清"):
        assert not check({**ask,key:True},turn["text"],[root,a,turn])
    for text in ("朋友生病了怎么办？","室友要借钱，我该怎么办？","帮我分析这段代码，朋友写的。",
                 "我跟朋友在手机上装软件，怎么做？","换个话题，我和朋友出去玩怎么办？"):
        assert not check(ask,text,[dict(role="user",text=text)])
    assert not check({},q["text"],[root,a,dict(role="user",text="说说做面包。"),a,q])
    assert not check({},q["text"],[root,dict(a,source="interrupted"),q])
    assert not check({"对方希望的交流方式":cognition.dialogue.LISTEN_ONLY},q["text"],[root,a,q])


@pytest.mark.parametrize("text",["你好呀。","Hello.","你在干嘛呢？","你现在忙什么？"])
def test_greeting_and_activity_check_are_not_new_jobs(text):
    from digitalhuman import inclination
    assert cognition.immediate_voice({},text)
    assert not inclination.immediate_options(text)
    assert not cognition.immediate_voice({"手上的手机":"另有前台状态"},text)


@pytest.mark.parametrize("live,lead,aside",[
    (True,"先找个由头，轻轻碰对方一下。","看对方怎么接，再决定要不要多聊。"),
    (False,"先拿件你们以前常聊的旧事找他搭话。","看他愿不愿意接话，再决定要不要约见面。"),
])
def test_advice_keeps_the_example_without_waiting_for_an_aside(room,live,lead,aside):
    async def run():
        room.live_call=live
        example="像发一张旧照片，或者提一件你们以前一起笑过的小事。"
        stream=Speech(lead=lead,tail=example+aside)
        def server(req):
            if stream.calls:
                stream.calls.append(json.loads(req.content))
                return httpx.Response(200,json={"choices":[{"finish_reason":"stop","message":{"content":'{"say":""}'}}]})
            return stream(req)
        room.model.api._client=httpx.AsyncClient(base_url="https://fixture.invalid",transport=httpx.MockTransport(server))
        prompt="我和老朋友最近有点疏远了，我该怎么办？"
        try:
            if live:room.live_input(prompt,since=room.clock()-2.3)
            else:room.user(Utterance(text=prompt))
            task=room.thinking
            await asyncio.wait_for(stream.waiting.wait(),2)
            if room.speaking:
                assert lines(room)==[lead]
                room.acknowledge(Receipt(action_id=room.speaking,status="done"))
            stream.release.set()
            await asyncio.wait_for(task,3)
            assert "".join(lines(room))==lead+example
            assert len(stream.calls)==1
            assert room.speaking
            room.acknowledge(Receipt(action_id=room.speaking,status="done"))
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("mode",["expired","slow","ready"])
def test_optional_wording_does_not_extend_a_slow_turn_or_cut_off_max(room,monkeypatch,mode):
    from digitalhuman import agent
    monkeypatch.setattr(agent,"STYLE_WINDOW",0 if mode=="expired" else 10)
    monkeypatch.setattr(agent,"STYLE_WAIT",.075)
    async def run():
        lead="不是劝你道歉，是问问对方近况。"
        improved="我想你可以问问对方近况，不用道歉。"
        stream=Speech(lead=lead,tail="")
        edits=[]
        async def server(req):
            if not stream.calls:return stream(req)
            data=json.loads(req.content)
            assert data["reasoning_effort"]=="max" and not data["stream"]
            edits.append("start")
            if mode!="ready":
                try:await asyncio.Event().wait()
                finally:edits.append("cancel")
            return httpx.Response(200,json={"choices":[{"finish_reason":"stop","message":{
                "content":json.dumps(dict(say=improved),ensure_ascii=False)}}]})
        room.model.api._client=httpx.AsyncClient(base_url="https://fixture.invalid",transport=httpx.MockTransport(server))
        try:
            room.live_input("我和老朋友最近有点疏远了，我该怎么办？",since=room.clock()-1.6)
            task=room.thinking
            await asyncio.wait_for(stream.waiting.wait(),2)
            assert not task.done() and not room.speaking
            stream.release.set()
            await asyncio.wait_for(task,2)
            assert lines(room)==[improved if mode=="ready" else lead]
            assert edits=={"expired":[],"slow":["start","cancel"],"ready":["start"]}[mode]
            trace=room.harness.history[0]
            if mode=="slow":assert trace["edit_error"]=="口语调整超时"
            if mode=="expired":assert trace["edit_reason"]
            assert room.acknowledge(Receipt(action_id=room.speaking,status="done"))
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("extra,line",[
    (dict(enact="nap",when="现在"),"不是我想躲开你，是实在太困了。"),
    (dict(progress="待继续"),"不是不管，是还得再看看。"),
    (dict(probe=["现场"]),"不是不管，是还得再看看。"),
    ({},"不是少了3件，是少了4件。"),
    ({},"我不知道怎么接话。"),
])
def test_style_window_cannot_authorize_a_commitment_drop_facts_or_release_an_aside(room,extra,line):
    async def run():
        room.first_voice.gen=room.generation
        room.first_voice.stream_turn=("你想怎么办？",[],{},None,True)
        room.harness.trace()["expression"]=[]
        choice=Decision(say=line,gesture="listen",look="user",appraisal="neutral",next="listen",**extra)
        calls=[]
        async def edit(*args):
            calls.append(args)
            return None
        room.model.decide=edit
        result=await room._spoken_form(choice,[],"你想怎么办？",False,lambda s:"",room.generation,style_until=0)
        assert len(calls)==1
        assert not result.say if "接话" in line else result.say==line
    asyncio.run(run())


def test_sky_description_is_streamed_even_if_an_editor_would_time_out(room):
    async def run():
        stream=Speech(lead="天边先泛橘，海还是灰的。",tail="")
        try:
            task=await begin(room,stream,text="数字人，我打算明天去海边等日出，那时候的天空。你想象一下会是什么样子？")
            assert room.speaking and lines(room)==[stream.lead]
            assert room.acknowledge(Receipt(action_id=room.speaking,status="done"))
            stream.release.set()
            await asyncio.wait_for(task,2)
            assert len(stream.calls)==1 and lines(room)==[stream.lead] and not room.speaking
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("question,lead,tail",[
    ("你觉得离别是什么感觉？","我有点舍不得。","连门把手都想再摸一下。"),
    ("你觉得什么是爱？","我有点偏心。","最喜欢的那一口会想分给他。"),
    ("我想知道为什么海边日落时天空常常会变成橘红色？","斜着穿过大气的路更长。","蓝光更容易被散射出去。"),
])
def test_conversational_question_streams_one_max_decision_on_keyboard(room,question,lead,tail):
    async def run():
        room.live_call=False
        stream=Speech(lead=lead,tail=tail)
        room.model.api._client=httpx.AsyncClient(base_url="https://fixture.invalid",transport=httpx.MockTransport(stream))
        try:
            room.user(Utterance(text=question))
            task=room.thinking
            await asyncio.wait_for(stream.waiting.wait(),2)
            assert len(stream.calls)==1 and stream.calls[0]["reasoning_effort"]=="max"
            assert lines(room)==[lead] and room.speaking and not task.done()
            assert room.acknowledge(Receipt(action_id=room.speaking,status="done"))
            stream.release.set()
            await asyncio.wait_for(task,3)
            assert len(stream.calls)==1 and lines(room)==[lead,tail]
        finally:
            stream.release.set()
            await room.model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("line",["请你仔细分析为什么地球变暖","你觉得最近该买哪支股票？",
    "你觉得这药的用药方法安全吗？","你觉得上次我说过什么","为什么不帮我打开手机？"])
def test_conversation_shortcut_never_hides_a_real_request(line):
    assert not cognition.short_topic({},line)
    assert not cognition.short_topic({"本轮外部资料":[{}]},"你觉得海是什么颜色？")


@pytest.mark.parametrize("extra,keep",[
    ("喂，还在吗？",True),("快点啊。",True),("你能听到吗？",True),("明天你要干什么？",True),
    ("我说错了，是后天。",False),("明天她要干什么？",False),("别回答了。",False)])
def test_live_ping_preserves_in_flight_question_but_a_change_wins(room,extra,keep):
    async def run():
        entered=asyncio.Event()
        release=asyncio.Event()
        async def answer(history,*args,**kwargs):
            entered.set()
            await release.wait()
            return Decision(say="我想换张纸画画。",look="user",gesture="nod",appraisal="neutral",next="listen")
        room.model.decide=answer
        room.live_input("明天你要干什么？",since=room.clock()-1.6)
        task=room.thinking
        await asyncio.wait_for(entered.wait(),1)
        origin=room.learning.active
        room.live_input(extra,since=room.clock()-.9)
        try:
            if keep:
                assert room.thinking is task and not task.cancelling() and room.learning.active==origin
                assert room.history(1)[0]["text"]==extra
                release.set()
                await task
                assert len(lines(room))==1
                assert room.acknowledge(Receipt(action_id=room.speaking,status="done"))
                assert room.store.rows("SELECT delivery FROM turn_learning WHERE origin=?",origin)[0]["delivery"]=="done"
            else:
                assert room.thinking is not task
        finally:
            release.set()
            if room.thinking:room.interrupt("测试结束")
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


@pytest.mark.parametrize("case",["slow","fast","quiet","typing","privacy","user-speaking","changed","stop","silence","invent","failure"])
def test_lingering_on_a_word_is_bounded_and_never_owns_the_answer(room,monkeypatch,case):
    from digitalhuman import first_voice
    from digitalhuman.cloud import CloudError
    monkeypatch.setattr(first_voice,"HINT_AFTER",.001)
    async def run():
        hint=asyncio.Event()
        answered=asyncio.Event()
        hold=asyncio.Event()
        entered=asyncio.Event()
        async def writer(*args,**kw):
            entered.set()
            await answered.wait()
            return Decision(say="我最舍不得海边的落日。",look="user",gesture="nod",appraisal="neutral",next="listen")
        async def think(messages,**kwargs):
            assert "落日" in messages[-1]["content"]
            hint.set()
            await hold.wait()
            if case=="failure":raise CloudError("模拟超时")
            return {"sound":{"silence":"","invent":"我买了票。"}.get(case,"落日啊……")}
        room.model.api.complete=think
        room.model.decide=writer
        room.first_voice.hint_clients.update(room.voice_clients)
        room.live_input("你觉得落日和月亮哪个更美？",since=room.clock()-1.6)
        task=room.thinking
        try:
            if case=="fast":
                answered.set()
            else:
                await asyncio.wait_for(hint.wait(),2)
                optional=room.first_voice.hint_job
                if case=="quiet":room.s["quiet"]=True
                if case=="typing":room.typing_until=room.clock()+1
                if case=="privacy":room.s["retain"]=False
                if case=="user-speaking":room.live_listening_until=room.clock()+1
                if case=="changed":room.first_voice.hint_clients.clear()
                if case=="stop":room.interrupt()
                hold.set()
                await asyncio.gather(optional,return_exceptions=True)
                assert not room.speaking and not lines(room)
                cues=[a for a in room.store.actions() if a["kind"]=="murmur"]
                assert [a["args"]["text"] for a in cues]==(["落日啊……"] if case=="slow" else [])
                if case=="stop":return
                answered.set()
            await asyncio.wait_for(task,2)
            assert room.first_voice.hint_job is None
            if case in ("fast","slow","silence","failure","invent"):
                assert len(lines(room))==1
                if case=="fast":assert not any(a["kind"]=="murmur" for a in room.store.actions())
        finally:
            answered.set();hold.set()
            room.interrupt()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


def test_only_a_literal_non_private_focal_sound_is_accepted():
    from digitalhuman.first_voice import focus_sound
    for data in [{"sound":"钟表啊……","next":"act"},{"sound":"我想想"},{"sound":"明天。"},{},
                 {"sound":"没想到呢"},{"sound":"你啊……"},{"sound":"秘密……"},{"sound":"想起来了"}]:
        assert not focus_sound(data,"你今天想起来了什么秘密，钟表呢？")
    assert focus_sound({"sound":"钟表啊……"},"说到钟表你会想到什么？")=="钟表啊……"


def test_factual_explanation_keeps_conditions_and_personal_views_remain_personal():
    assert cognition.short_topic({},"为什么天上会出现云？")=="explain"
    assert cognition.short_topic({},"为什么雨停了以后，能闻到一股泥土味。")=="explain"
    assert not cognition.short_topic({},"为什么雨停了，顺便记下这个问题。")
    assert not cognition.short_topic({},"为什么雨停了，你也不想说话了？")
    assert not cognition.short_topic({"自己学习的证据":{}},"为什么老是学不会？")
    assert not cognition.short_topic({"阅读转场":"换话题"},"为什么有风？")
    assert cognition.short_topic({},"你觉得为什么彩虹常常呈弧形？")=="explain"
    assert cognition.short_topic({},"你觉得彩虹好看吗？")=="view"


def test_short_causes_keep_source_mood_and_history_not_unrelated_debate():
    from digitalhuman import library
    assert not cognition.short_topic({},"你觉得我为什么不想说话？")
    assert not cognition.short_topic({},"为什么打雷，打开手机。")
    raw={"当面语音":{"对方开口距今秒":1.8},"数字人的性格与余绪":{"主见":.6},"你记得":["以前的问题"],
         "联想到的阅读":{"原句":"来源原句"},"虚拟生活，仅按需提及":"未完成的画","一起讨论":"举反例"}
    data=json.loads(cognition.immediate_context(json.dumps(raw),explain=True))
    assert all(data[k]==raw[k] for k in ("当面语音","数字人的性格与余绪","你记得","联想到的阅读"))
    assert "一起讨论" not in data and "虚拟生活，仅按需提及" not in data
    tags={"speech","discussion","short-explanation"}
    selected=library.choose("为什么会这样？",tags)
    assert not {x.name for x in selected}&{"speech-repair","go-deeper"}
    assert "speak-in-mandarin" in {x.name for x in selected}
    assert "speech-repair" in {x.name for x in library.choose("你听错了",tags)}
