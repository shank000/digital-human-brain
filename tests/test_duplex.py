"""Behavior of the real floor, short-lived vocal evidence and changing emotion."""
import asyncio
import json
from datetime import datetime

import numpy as np
import pytest

from digitalhuman import disposition, hearing, mind, threads, voice
from digitalhuman.agent import Brain
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Hearing, Receipt, Utterance


@pytest.fixture
def brain(tmp_path):
    now=[datetime(2026,12,13,18,0).timestamp()]
    brain=Brain(Config(db=tmp_path/"voice.db",token="test",test_controls=False),lambda:now[0])
    brain.subscribe(screen=True)
    brain.now=now
    brain.cases=[]

    async def decide(history,brief,proactive=False):
        brain.cases.append((history,json.loads(brief)))
        return Decision(say="我在想你说的那段路。",look="user",gesture="listen",appraisal="neutral",next="listen")

    brain.model.decide=decide
    try:
        yield brain
    finally:
        brain.close()


def barge(b,ms=700):
    with b.store.db:
        b.say("我刚想讲一件事，明天还会来吗？","model")
    b.followup={"wait":7}
    action=b.speaking
    b.floor(True,playing=action,played_ms=ms)
    return action


def test_cut_is_immediate_and_never_rearmed_by_a_late_audio_receipt(brain):
    b=brain
    action=barge(b)
    f=b.snapshot()
    assert f["phase"]=="idle" and f["emotion"]["name"]=="惊讶"
    assert f["messages"][-1]["source"]=="interrupted"
    assert next(a for a in f["actions"] if a["id"]==action)["status"]=="interrupted"
    assert any(a["kind"]=="stop" for a in f["actions"])
    assert f["actions"][-1]["kind"]=="expression" and f["actions"][-1]["args"]["expression"]=="surprise"
    assert not b.acknowledge(Receipt(action_id=action,status="done"))
    b.now[0]+=20
    b.tick()
    assert b.followup is None and b.speaking is None
    for mode in ("latest","match","previous"):
        assert not b.recall.spoken(mode,"明天",b.s["session"]+1,b.history(),[])


def test_turn_extension_keeps_order_and_stale_cues_cannot_leak(brain):
    async def run():
        b=brain
        barge(b)
        ticket=b.audio_turn
        b.now[0]+=6
        b.floor(True,ticket)
        assert b.audio_turn==ticket and b.floor_until>b.clock()+45
        b.acoustic(ticket-1,0,{"kind":"speech","prosody":{"bad":1}})
        for part in (1,0):
            b.acoustic(ticket,part,{"kind":"speech","prosody":{"顺序":part}})
        b.user(Utterance(text="我说的那条路，是河边那条。",modality="speech"))
        await b.thinking
        h,info=b.cases[-1]
        assert "说完" in h[-2]["reaction"] and not h[-2]["text"]
        assert "数字人上一句已问" not in str(info)
        v=info["当面语音"]
        assert v["话音重叠"]["近期第几次"]==1 and "bad" not in str(v)
        assert next(value for k,value in v.items() if k.startswith("语音片段"))==[{"顺序":0},{"顺序":1}]
        assert "顺序" not in json.dumps(b.store.get(),ensure_ascii=False)
        b.acoustic(ticket,5,{"kind":"speech","prosody":{"bad":1}})
        b.floor(False,ticket)
        b.user(Utterance(text="河边的树很多。"))
        await b.thinking
        assert "当面语音" not in b.cases[-1][1]
    asyncio.run(run())


def test_only_confirmed_interruptions_build_irritation_and_it_can_subside(brain):
    b=brain
    trust=b.s["mood"]["trust"]
    barge(b)
    b.heard(Hearing(kind="sound",mode="continuous",turn=b.audio_turn))
    assert b.recent_cuts==[]
    for expected in ["惊讶","不耐烦","生气"]:
        b.now[0]+=2
        barge(b)
        assert b.snapshot()["emotion"]["name"]==expected
        b.user(Utterance(text="等一下",modality="speech"))
        assert b.speaking is None
    assert b.s["mood"]["trust"]==pytest.approx(trust,abs=.001)
    b.now[0]+=100
    barge(b)
    assert b.snapshot()["emotion"]["name"]=="惊讶"
    b.reset_session()
    assert not b.recent_cuts and not b.audio_event and not b.voice_context


def test_private_turn_and_no_spurious_startle_before_playback(brain):
    b=brain
    b.s["retain"]=False
    barge(b,0)
    assert b.snapshot()["emotion"]["name"]!="惊讶"
    assert b.in_session[-1]["source"]=="interrupted" and not b.store.messages()
    assert all("明天" not in str(a) for a in b.store.actions())
    b.floor(False,b.audio_turn)
    b.floor(True,playing=999999,played_ms=1200)
    assert b.snapshot()["emotion"]["name"]!="惊讶"
    assert not b.audio_event.get("overlap")


@pytest.mark.parametrize("pitch",[85,105,135,175,250])
def test_falling_voiced_interjection_reaches_asr_even_on_low_notes(pitch):
    t=np.arange(7200)/16000
    carrier=sum(np.sin(2*np.pi*pitch*k*t)/k for k in (1,2,3,4,5))
    x=np.pad((.015*carrier*(1-np.exp(-50*t))*np.exp(-4*t)).astype("f"),(4000,8000))
    waveform,info=hearing.analyze(x)
    assert waveform and info["kind"]=="unclear"
    cues=info["prosody"]
    assert cues["后段相对起始分贝"]<-4 and cues["最长停顿毫秒"]==0


def test_surprise_is_a_short_first_response_then_an_independent_emotion():
    s=mind.initial(10)
    mind.contact(s,"你觉得呢？",11)
    trust=s["mood"]["trust"]
    m=threads.Moment(feeling="困惑",strength=.89,surprise=.98,possible="也许是逗人")
    threads.change(s,m,11.1,"curious")
    flash=mind.emotion(s,11.15)
    assert flash["name"]=="惊讶" and flash["intensity"]>.9
    assert mind.emotion(s,12.3)["name"]=="困惑"
    delayed=mind.delivery(s,15.,flash)
    assert delayed["name"]=="惊讶" and delayed["settle"]=="困惑"
    assert s["mood"]["trust"]==trust and "逗人" not in str(s)
    mind.appraise(s,"hurt",15.1)
    assert mind.delivery(s,15.3,flash)["name"]=="生气"
    assert set(disposition.ORIENTATION)==set(mind.EMOTION)==set(voice.DELIVERY)==set(voice.SHAPE)


def test_fear_trembles_more_than_ordinary_concern_and_keeps_silences():
    def mod(mood):
        actor=voice.Phrasing("听见了。",mood,.96,False)
        pitch,db=actor._curve(2.,mood,.43,"听见了。")
        return np.std(np.diff(pitch,n=2)),np.std(np.diff(db,n=2))
    fear,concern=mod("害怕"),mod("担心")
    assert fear[0]>concern[0]*3 and fear[1]>concern[1]*3
    p=voice.Phrasing("啊？怎么回事？","惊讶",.98,False,settle="困惑")
    raw=(np.sin(np.arange(voice.RATE)*2*np.pi*220/voice.RATE)*18000).astype("<i2").tobytes()
    p._render(raw,False)
    assert p.last=="惊讶"
    p._render(raw,True)
    assert p.last=="困惑"
    assert not any(p._pause(bytes(9600)))


def test_startle_reappraisal_belongs_to_one_overlap_only():
    from digitalhuman import mind
    s={}
    first={"at":30,"overlap":{"近期第几次":1}}
    mind.react(s,"alarm",30,.94)
    assert s["response"]["peak"]>.9
    mind.heard_correction(s,first,33)
    assert s["response"]["peak"]<.15
    mind.react(s,"limit",36,.9)
    mind.heard_correction(s,dict(first,at=36),36)
    assert s["response"]["peak"]>.85
    mind.react(s,"alarm",37,.9)
    mind.heard_correction(s,first,38)
    assert s["response"]["peak"]>.9
