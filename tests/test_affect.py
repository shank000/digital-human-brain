"""Behavioral targets for this character, not estimates for people."""
import asyncio
import numpy as np
import pytest

from digitalhuman import affect, mind, voice
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.threads import Moment


def test_sigh_depends_on_her_recent_concern_and_a_new_sense_of_relief():
    s=mind.initial(0)
    quiet=Moment(feeling="释然",strength=.6)
    worried=Moment(feeling="心疼",strength=.65)
    safe=Moment(feeling="平静",felt={"疲倦":.7,"安心":.6})
    assert not affect.breath_cue(s,quiet,42)
    assert not affect.breath_cue(s,safe,42)
    assert not affect.breath_cue(s,Moment(feeling="安心",strength=.92),42)
    s["_feelings"]=[affect.frame(worried,2)]
    assert not affect.breath_cue(s,Moment(feeling="好奇",strength=.9),42)
    assert affect.breath_cue(s,quiet,42)==("release",.6)
    assert affect.breath_cue(s,safe,42)==("release",.6)
    assert not affect.breath_cue(s,quiet,300)
    strong=Moment(feeling="欣喜",felt={"释然":.7,"欣喜":.52})
    assert affect.breath_cue(s,strong,300)==("release",.7)
    s["_feelings"].insert(0,affect.frame(strong,300))
    assert not affect.breath_cue(s,strong,322)


def test_startle_precedes_release_and_does_not_depend_on_duplicate_emotion_fields():
    assert affect.breath_cue({},Moment(feeling="惊讶",strength=.9),42)[0]=="gasp"
    assert affect.breath_cue({},Moment(feeling="释然",strength=.82,surprise=.9),42)[0]=="gasp"
    assert affect.breath_cue({},Moment(feeling="困惑",felt={"无奈":.8}),42)[0]=="release"
    assert not affect.breath_cue({},Moment(feeling="好奇",surprise=.3),42)


def test_new_appraisal_can_flip_a_persistent_mood_in_less_than_one_frame():
    s=mind.initial(0)
    for i in range(9):
        mind.contact(s,"好消息，考过了！",i)
    assert s["mood"]["pleasure"]>.8
    trust=s["mood"]["trust"]
    mind.contact(s,"突然很难过。",8.01)
    face=mind.emotion(s,8.01)
    assert face["name"]=="难过" and face["background"]=="欣喜" and face["intensity"]>.93
    assert mind.emotion(s,8.23)["pulse"]["seq"]==face["pulse"]["seq"]
    assert s["mood"]["trust"]>=trust
    mind.contact(s,"我没事了",8.03)
    assert mind.emotion(s)["name"]=="亲近"
    assert s["relationship_turns"]==11
    assert "pulse" not in mind.emotion(s,45)


def test_familiar_cue_softens_while_surprise_recedes_before_sadness():
    s=mind.initial(0)
    mind.appraise(s,"alarm",1)
    first=mind.emotion(s)
    mind.appraise(s,"alarm",2)
    again=mind.emotion(s)
    assert 0<again["intensity"]<first["intensity"]
    assert "pulse" not in mind.emotion(s,8)
    mind.appraise(s,"loss",10)
    assert mind.emotion(s,16)["name"]=="难过"
    mind.settle(s,2000)
    assert abs(s["mood"]["pleasure"]-mind.BASE["pleasure"])<.01
    assert s["mood"]["trust"]>mind.BASE["trust"]+.02


def test_dialogue_delivery_keeps_its_expression_across_network_delay(tmp_path):
    b=Brain(Config(db=tmp_path/"speech.db",model=""),lambda:1.)
    try:
        mind.contact(b.s,"考过了，但也有点舍不得。",1.)
        with b.store.db:
            b.say("其实，两种感觉都在。")
        speak=next(a for a in b.snapshot()["actions"] if a["kind"]=="speak")
        delivery=speak["args"]["delivery"]
        assert delivery["name"]=="难过" and delivery["coexisting"]==["欣喜","难过"]
        mind.appraise(b.s,"good_news",2.)
        assert mind.emotion(b.s)["name"]=="欣喜"
        assert b.store.actions()[-1]["args"]["delivery"]==delivery
    finally:
        b.close()


def tone(mood,amplitude=.47,seconds=1.75,block=1024,intensity=1,mixed=False):
    x=np.arange(round(voice.RATE*seconds))/voice.RATE
    src=(amplitude*32767*np.sin(np.pi*2*215*x)).astype("<i2").tobytes()
    async def packets():
        for i in range(0,len(src),block):
            yield src[i:i+block]
    async def convert():
        return b"".join([data async for data in voice.phrased(packets(),mood,intensity,mixed)])
    return np.frombuffer(asyncio.run(convert()),dtype="<i2").astype(float)


def hz(data,start,finish):
    section=data[round(voice.RATE*start):round(voice.RATE*finish)]
    return np.count_nonzero(np.diff(np.signbit(section)))/(2*(finish-start))


def test_speech_temporal_pitch_and_dynamics_vary_independently():
    base=tone("平静")
    joy=tone("欣喜")
    sad=tone("难过")
    surprise=tone("惊讶")
    assert len(joy)<.97*len(base)<1.07*len(base)<len(sad)
    assert hz(joy,.08,.52)>hz(base,.08,.52)>hz(sad,.08,.52)
    assert hz(surprise,.08,.45)>hz(surprise,.61,.95)+10
    assert np.std(sad)<np.std(base)<np.std(joy)
    assert np.array_equal(base,tone("难过",intensity=0))
    assert hz(tone("难过",mixed=True),.08,.52)>hz(sad,.08,.52)+6


@pytest.mark.parametrize("mood", sorted(set(voice.DELIVERY)-{"平静"}))
def test_arbitrary_pcm_packet_sizes_and_hot_signals_do_not_clip(mood):
    y=tone(mood,amplitude=.99,seconds=.65,block=686)
    assert .5*voice.RATE<len(y)<.81*voice.RATE
    assert 16000<max(abs(y))<.992*32767
    assert max(abs(np.diff(y)))<5100

def test_short_performance_has_longer_emotional_memory():
    s=mind.initial(90)
    mind.contact(s,"被录取了，但又舍不得同事。",91)
    assert mind.emotion(s,93)["coexisting"]==["欣喜","难过"]
    mind.settle(s,111)
    assert not mind.emotion(s)["coexisting"]
    assert "舍不得" in mind.mood_report(s)
    mind.settle(s,300)
    assert "舍不得" not in mind.mood_report(s)
