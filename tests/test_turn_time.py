"""A quoted plan can matter, but is not a declaration or an obligation to reply."""
import asyncio
from datetime import datetime
import json

import pytest

from digitalhuman import home, mind, turn_time
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Observation, Receipt, Setting, Utterance
from digitalhuman.threads import Moment


START=datetime(2026,12,15,15,42,10).timestamp()
PROMPT="要是能加上，第一条准备给我发什么？"
ANSWER="准备发我爱你。"
OPENING="这么直接呀。"


def row(n,when,text,role="user",**other):
    return dict(id=n,at=when,text=text,role=role,**other)


@pytest.mark.parametrize("line,expected",[
    (ANSWER,"准备说的话"),("那我会先发一句“我爱你”。","准备说的话"),
    ("我准备给你发「我喜欢你」。","准备说的话"),
    ("准备发『我爱你』。","准备说的话"),('准备发"我爱你"。',"准备说的话"),
    ("数字人，我喜欢你。","当面表达"),("我爱你！","当面表达"),("嗯，我想你。","当面表达"),
    ("我准备发给她我爱你。",""),("电影里那句我爱你。",""),
    ("她说我爱你。",""),("你把我爱你翻译一下。",""),("我不爱你。",""),
])
def test_addressee_and_speech_act(line,expected):
    last=row(1,START,PROMPT,"assistant")
    assert turn_time.significance([last],line)==expected


def test_same_sentence_can_be_the_wording_of_a_future_message():
    line="我想说我爱你。"
    assert turn_time.significance([],line)=="当面表达"
    assert turn_time.significance([row(1,START,"第一句准备说什么？","assistant")],line)=="准备说的话"


@pytest.mark.parametrize("cause",["stale","interrupted","hidden","intervening","script","third"])
def test_proposed_message_requires_the_current_question(cause):
    prior=row(1,START,PROMPT,"assistant")
    history=[prior]
    if cause=="stale":prior["at"]-=1800
    if cause=="interrupted":prior["source"]="interrupted"
    if cause=="hidden":prior["background"]=True
    if cause=="intervening":history.append(row(2,START+1,"换个话题。"))
    if cause=="script":prior["text"]="电影的第一句台词想写什么？"
    if cause=="third":prior["text"]="给她发的第一条消息想写什么？"
    exchange=turn_time.Exchange()
    exchange.receive(history,row(3,START+3,ANSWER))
    assert not exchange.marked(3,START+4)


def test_voice_span_location_and_focus_age_ignore_upload_lag():
    state=mind.initial(START)
    state["home"]=home.initial(START)
    history=[row(1,START,"我喜欢你。")]
    exchange=turn_time.Exchange()
    exchange.receive([],history[0],dict(at=START-5.7,ended=START-2.3))
    exchange.last_output=START+2
    data=exchange.context(START+4,state,history,True)
    assert data["此刻与间隔"]["对方最后一句距今约秒"]==6.3
    assert data["仍在意的交流"]["原话距今约秒"]==6.3
    # First audio frame arrived before the transcription was committed.
    history.append(row(2,START+12,"上一句话过了多少秒，现在几点了？"))
    exchange.receive(history[:-1],history[-1],dict(at=START+8.1,ended=START+11.7))
    walk=home.move(state["home"],"sofa",START+12)
    data=exchange.context(START+12,state,history,False)
    clock=data["此刻与间隔"]
    assert clock["距对方上句结束约秒"]==10.4
    assert clock["自己上次说完后约秒"]==6.1
    assert clock["本机"]==datetime.fromtimestamp(START+12).astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
    assert clock["星期"]=="星期二" and clock["对方上句时间"].endswith("15:42:07")
    assert clock["数字人在"]=="正在走向单人沙发"
    assert exchange.context(START+12+walk,state,history,False)["此刻与间隔"]["数字人在"]=="单人沙发"
    assert "仍在意的交流" not in data
    assert "我喜欢你" not in repr(vars(exchange))


@pytest.mark.parametrize("next_text",[
    "换个话题。","别再追问了。","你喜欢吃什么水果？","为什么冬天会下雪？",
    "刚才手机上那幅图怎么画的？","我说错了。","这是假如电影里的台词。",
])
def test_unrelated_words_do_not_extend_the_old_subject(next_text):
    old=row(1,START,"我爱你。")
    exchange=turn_time.Exchange()
    exchange.receive([],old)
    exchange.receive([old],row(2,START+9,next_text))
    assert not exchange.relevant(START+9)


def test_appraisal_does_not_reintroduce_private_or_ended_topics():
    m=Moment(surprise=.87,agency="对方",aims={"了解":.81})
    for text in ("隐私，别记我说的事。","别再问我了。","这是电影里的台词。","换个话题。"):
        exchange=turn_time.Exchange()
        event=row(1,START,text)
        exchange.receive([],event)
        exchange.appraise(event,m)
        assert not exchange.relevant(START)
    event=row(2,START+6,"我拿到了录取通知。")
    exchange.receive([],event,dict(at=START+3,ended=START+4))
    exchange.appraise(event,m)
    assert exchange.marked(2,START+12)
    assert not exchange.relevant(START+545)


@pytest.fixture
def room(tmp_path):
    """Use the real frame clock, harness, memory and actor, with no provider traffic."""
    clock=[START]
    brain=Brain(Config(db=tmp_path/"clock.db",token="fixture-time-test",idle_seconds=450),lambda:clock[0])
    pulse=brain.subscribe(screen=True)
    brain.voice_clients.add(pulse)
    brain.engaged=brain.live_call=True
    brain.s.update(phone_on=False,living_on=False,routine_on=False)
    brain.contact_jitter=1.
    brain.model.api.client=lambda:pytest.fail("This clock replay is offline")
    brain.test_clock=clock
    brain.test_scenes=[]
    brain.test_proposals=[]
    brain.test_prompt=[]
    decide=brain.model.decide
    async def observe(history,brief,*args,**kwargs):
        brain.test_scenes.append(json.loads(brief))
        return await decide(history,brief,*args,**kwargs)
    brain.model.decide=observe
    async def complete(messages,**kwargs):
        brain.test_prompt.append(messages[1]["content"])
        if not brain.test_proposals:
            pytest.fail("An additional generation started without a new reason")
        offer=brain.test_proposals.pop(0)
        fields=dict(say=offer or "",look="user",gesture="tilt",appraisal="neutral",next="listen",
                    moment=dict(feeling="害羞",strength=.65,felt={"羞怯":.71},aims={"了解":.69}))
        if offer is None:
            beat=dict(say=OPENING,feeling="羞怯",gesture="tilt",strength=.6)
            kwargs["first_beat"](beat)
            assert brain.first_voice.action and brain.speaking==brain.first_voice.action
            fields["now"]=beat
            await brain.test_tail.wait()
        return fields
    brain.model.api.complete=complete
    yield brain
    brain.close()


def receipt(b,status="done"):
    b.test_clock[0]+=1.5
    assert b.acknowledge(Receipt(action_id=b.speaking,status=status))
    return b.clock()


async def proposal(b,result="done",answer=ANSWER):
    b.record("user","如果以后能加好友呢？","text")
    b.say(PROMPT,"model")
    receipt(b)
    b.test_clock[0]+=3
    b.test_tail=asyncio.Event()
    b.test_proposals.append(None)
    b.live_input(answer,since=b.clock()-2,ended=b.clock()-.6)
    task=b.thinking
    async with asyncio.timeout(3):
        while not b.speaking and not task.done():await asyncio.sleep(.005)
        assert b.speaking and b.history(1)[0]["text"]==OPENING
        if result=="interrupted":
            b.floor(True,playing=b.speaking,played_ms=255,heard=2)
            end=b.clock()
        else:
            end=receipt(b,result)
        b.test_clock[0]+=1.25
        b.test_tail.set()
        await asyncio.gather(task,return_exceptions=True)
    return end


async def tick_at(b,now):
    b.test_clock[0]=now
    b.tick()
    if b.thinking:await asyncio.wait_for(b.thinking,3)


@pytest.mark.parametrize("answer",[ANSWER,"准备发“我爱你”。"])
def test_one_opening_and_at_most_two_voluntary_followups(room,answer):
    async def run(b):
        end=await proposal(b,answer=answer)
        assert not b.speaking and len(b.test_prompt)==1
        assert b.rhythm.delivered==end==b.voice_ended
        assert b.followup["start"]==end==b.rhythm.waiting["start"]
        assert b.test_scenes[0]["仍在意的交流"]["缘由"]=="准备说的话"
        early=b.followup["due"]
        late=b.rhythm.waiting["due"]
        assert 4<=early-end<=10 and 16<=late-end<=26
        await tick_at(b,early-.1)
        assert not b.speaking and len(b.test_prompt)==1
        b.test_proposals.extend(["这三个字，你想了多久？","我倒想知道，你盼着看见什么回复？"])
        await tick_at(b,early+.1)
        assert b.speaking and b.history(1)[0]["source"]=="gap"
        receipt(b)
        await tick_at(b,late+.1)
        assert b.speaking and b.history(1)[0]["source"]=="checkin"
        receipt(b)
        assert len(b.test_prompt)==3
        assert all("准备说的话" in text and answer in text for text in b.test_prompt)
        assert b.test_scenes[-1]["等了一会儿"]["刚才已经试着聊过"]
        assert b.test_scenes[-1]["等了一会儿"]["沉默原因"]=="不知道"
        assert b.followup is None and b.rhythm.waiting is None
        for pause in (42,75,160):await tick_at(b,end+pause)
        assert len(b.test_prompt)==3 and b.s["topics"]==2
    asyncio.run(run(room))


@pytest.mark.parametrize("unrelated",["","我有点想聊聊调色。","橙色和灰色放一块儿真好看。"])
def test_even_a_salient_pause_can_be_silent(room,unrelated):
    async def run(b):
        end=await proposal(b)
        b.test_proposals.extend([unrelated,""])
        for wait in (11,31,60):
            await tick_at(b,end+wait)
            assert not b.speaking
        assert [m["text"] for m in b.history() if m["role"]=="assistant"]==[PROMPT,OPENING]
    asyncio.run(run(room))


@pytest.mark.parametrize("stop",["interrupted","failed","quiet","private","no-initiation","busy","away","typing"])
def test_failed_delivery_or_lack_of_conversational_space(room,stop):
    async def run(b):
        end=await proposal(b,stop if stop in ("interrupted","failed") else "done")
        if stop in ("interrupted","failed"):
            assert b.followup is None and b.rhythm.waiting is None
            assert b.rhythm.exchange.last_output<end
        elif stop=="private":
            b.settings(Setting(retain=False))
            assert not b.rhythm.exchange.focus
        elif stop=="no-initiation":b.settings(Setting(initiative=False))
        elif stop=="typing":b.typing_until=end+90
        else:b.observe(Observation(kind="presence" if stop=="away" else stop,
                                   value="away" if stop=="away" else "on",source="control"))
        for pause in (12,32):await tick_at(b,end+pause)
        assert not b.speaking and len(b.test_prompt)==1
    asyncio.run(run(room))


@pytest.mark.parametrize("text",["换个话题，晚饭吃什么？","别再追问了。"])
def test_new_turn_cancels_both_pending_chances(room,text):
    async def run(b):
        end=await proposal(b)
        b.test_clock[0]=end+2
        b.test_proposals.append("那就先这样。")
        b.user(Utterance(text=text))
        if b.thinking:await asyncio.wait_for(b.thinking,3)
        if b.speaking:receipt(b)
        assert not b.rhythm.exchange.relevant(b.clock())
        assert b.followup is None and b.rhythm.waiting is None
        count=len(b.test_prompt)
        for pause in (12,32):await tick_at(b,end+pause)
        assert not b.speaking and len(b.test_prompt)==count
    asyncio.run(run(room))


@pytest.mark.parametrize("line,needs_review",[
    ("这么直接呀。",False),("想接着讲你刚才的故事。",False),
    ("你这个电话怎么没接？",False),("你这么一说，我倒不会接了。",True)])
def test_literal_words_do_not_trigger_an_extra_model_turn(room,line,needs_review):
    async def run():
        calls=[]
        async def complete(messages,**kwargs):
            calls.append(messages)
            if len(calls)>1:return dict(earlier=0,repeated=[],commentary=[])
            return dict(say=line,gesture="tilt",look="user",appraisal="neutral",next="listen")
        room.model.api.complete=complete
        choice=await room.model.decide(
            [dict(role="assistant",text=PROMPT),dict(role="user",text=ANSWER)],
            json.dumps({"模式":"对话","当面语音":{},"同一条语音分段":True},ensure_ascii=False))
        assert choice and len(calls)==1+needs_review
    asyncio.run(run())
