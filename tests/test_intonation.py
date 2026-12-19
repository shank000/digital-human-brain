import asyncio

import numpy as np
import pytest

from digitalhuman import prosody,syllables,voice
from digitalhuman.server import Speech


def syllable_train():
    """Known, unequal vowel positions with three genuine gaps and an unvoiced initial."""
    sr=voice.RATE
    t=np.arange(sr)/sr
    peak=np.array([.107,.339,.505,.866])
    x=sum(np.exp(-((t-p)/.061)**2) for p in peak)*np.sin(t*2*np.pi*204)*.41
    x[:820]+=np.sin(t[:820]*2*np.pi*6400)*.67
    marks=t[::192]
    voiced=marks[np.abs(marks[:,None]-peak).min(1)<.081]
    return x,sr,voiced,peak


def test_nuclei_follow_voiced_energy_not_character_count_or_hiss():
    x,sr,voiced,peak=syllable_train()
    got=syllables.nuclei(x,sr,voiced,"再等会儿嘛。")
    assert "".join(v.character for v in got)=="再等会嘛"
    assert np.max(np.abs([v.at for v in got]-peak))<.028
    assert all(q.before<q.at<q.after for q in got)
    assert not syllables.nuclei(x,sr,voiced,"10号")
    assert not syllables.nuclei(x,sr,voiced[:3],"不清楚")
    assert not syllables.nuclei(np.zeros(sr),sr,voiced,"你好")


def test_deliberate_hold_targets_one_vowel_then_releases_into_a_light_syllable():
    x,sr,voiced,peak=syllable_train()
    t,ratio,gain,_=syllables.articulation(x,sr,voiced,"想你的呀",-1,1,"亲近","轻声",1)
    rates=np.interp(peak,t,ratio)
    assert rates[1]>1.52 and rates[2]<.90 and rates[3]>1.18
    assert np.interp(peak[2],t,gain)<-1
    assert ratio[0]==pytest.approx(1.,abs=.02)
    assert np.isfinite(ratio).all()


def test_one_voice_blends_expressive_channels_without_losing_the_leading_feeling():
    base=voice.Phrasing("这下没事了。","亲近",.8,False)
    layer=voice.Phrasing("这下没事了。","亲近",.8,False,blend={"担心":.67,"难过":.56},reserved=.7)
    assert voice.DELIVERY["难过"][0]<layer._delivery("亲近")[0]<base._delivery("亲近")[0]
    _,db=base._curve(1.3,"亲近",.45,"这下没事了。")
    _,quiet=layer._curve(1.3,"亲近",.45,"这下没事了。")
    assert quiet[-1]<db[-1]-1.1


def test_short_frightened_lines_keep_lexical_contour_and_change_register(monkeypatch):
    curves=[]
    def render(samples,rate,pitch,db,tempo,treble,*,speech):
        curves.append((pitch,db,tempo))
        return samples
    monkeypatch.setattr(prosody,"reshape",render)
    for level in (.18,.48,.86):
        actor=voice.Phrasing("谁在那儿？","害怕",level,False,color="颤声",
                            nuance={"alarm":level,"force":level,"control":.58})
        actor._render(bytes(2*voice.RATE),True)
    low,medium,strong=curves
    assert low[0][-1]<medium[0][-1]<strong[0][-1]
    assert np.median(strong[0])-np.median(low[0])>.8
    assert np.ptp(strong[1])>np.ptp(medium[1])>np.ptp(low[1])
    assert all(abs(p[-1]-p[-4])<.55 and .67<=rate.min()<=rate.max()<=1.41 for p,_,rate in curves)


def test_sibilant_peak_is_local_and_quiet_air_passes_unchanged():
    t=np.arange(voice.RATE)/voice.RATE
    core=.23*np.sin(2*np.pi*210*t)
    air=.025*np.sin(2*np.pi*10450*t)
    assert np.array_equal(prosody.soften_sibilants(core+air,voice.RATE),core+air)
    assert np.array_equal(prosody.soften_sibilants(air[:120],voice.RATE),air[:120])
    loud=core+air*(1+23*np.exp(-((t-.34)/.041)**4))
    out=prosody.soften_sibilants(loud,voice.RATE)
    assert out.shape==loud.shape and np.array_equal(out[t>.49],loud[t>.49])
    peak=np.abs(t-.34)<.028
    assert .25<np.std((out-core)[peak])/np.std((loud-core)[peak])<.55
    assert abs(np.dot(out-loud,core)/np.dot(core,core))<.001


def test_meaning_changes_pause_length_and_does_not_split_names_or_numbers():
    settings={"name":"亲近","intensity":.75}
    quick=voice.thought("我……我想你了。","","",settings)
    slow=voice.thought("嗯，怎么说呢……我说不好。","","",settings)
    assert quick["seconds"]+.2<slow["seconds"]
    assert voice.thought("我叫王小华","小华","",settings) is None
    assert voice.thought("下午三点十五分","十五分","",settings) is None
    assert voice.thought("我觉得……","","",settings) is None


@pytest.mark.parametrize("resume",["平静","难过"])
def test_pause_alone_does_not_reset_the_tone(monkeypatch,resume):
    observed={}
    async def probe(stream,mood,intensity,mixed,**kwargs):
        observed[kwargs["text"]]=(kwargs["color"],kwargs["nuance"],kwargs["blend"])
        yield bytes(2000)
    monkeypatch.setattr(voice,"phrased",probe)
    async def hear():
        phrase="好啊，你可真准时。"
        spec=Speech(text=phrase,mood="平静",intensity=.8,color="反讽",nuance={"force":.86},
                    blend={"不耐烦":.52},beat={"cut":3,"resume":resume,"seconds":.27})
        packets=[chunk async for chunk in spec.render(None)]
        assert any(isinstance(p,dict) and p["kind"]=="resume" for p in packets)
        first=observed[phrase[:3]]
        assert first==("反讽",spec.nuance,spec.blend)
        assert observed[phrase[3:]]==(first if resume==spec.mood else ("",{},{}))
    asyncio.run(hear())


def test_stream_pause_resume_and_interruption_own_both_cloud_branches():
    async def run():
        source="我刚才有点生气……不对，是有点委屈。"
        spec=Speech(text=source,mood="生气",intensity=.8,hold=6,accent=14,blend={"难过":.67},
                    beat=voice.thought(source,"不对","难过",{"name":"生气","intensity":.8}))
        cut=spec.beat.cut
        calls=[]
        class API:
            async def speech(self,text,name):
                calls.append(text)
                yield bytes(2*voice.RATE)
        packets=[p async for p in spec.render(API())]
        assert set(calls)=={source[:cut],source[cut:]}
        cues=[p for p in packets if type(p) is dict]
        assert [q["kind"] for q in cues]==["pause","resume"] and cues[1]["mood"]=="难过"
        assert len(packets[packets.index(cues[0])+1])==2*round(spec.beat.seconds*voice.RATE)
        open_requests=set()
        gate=asyncio.Event()
        class Waiting:
            async def speech(self,text,name):
                open_requests.add(text)
                if len(open_requests)==2:
                    gate.set()
                try:
                    if text.startswith("不对"):
                        await asyncio.sleep(20)
                    yield bytes(4*voice.RATE)
                finally:
                    open_requests.discard(text)
        stream=spec.render(Waiting())
        await asyncio.wait_for(anext(stream),2)
        await asyncio.wait_for(gate.wait(),1)
        await stream.aclose()
        assert not open_requests
    asyncio.run(run())

def test_client_disconnect_between_packets_closes_provider_immediately():
    from digitalhuman.server import VoiceStream
    async def scenario():
        for intensity in (0.,.85):
            ended=[]
            class Provider:
                async def speech(self,text,voice_id):
                    try:
                        for _ in range(12):
                            yield bytes(2*voice.RATE)
                        await asyncio.sleep(20)
                    finally:
                        ended.append(text)
            request=Speech(text="要不我们说到这里，接着往下聊。",mood="好奇",intensity=intensity)
            stream=VoiceStream(request.render(Provider()))
            async def gone(packet):
                if packet["type"]=="http.response.body":
                    raise OSError("test socket closed")
            try:
                await asyncio.wait_for(stream.stream_response(gone),timeout=3)
            except OSError:
                pass
            assert ended==[request.text]
    asyncio.run(scenario())


@pytest.mark.parametrize("words,expected,accent",[
    ("明天就走？","echo",""),("你是认真的吗？","echo","认真"),("嗯？","call",""),
    ("你怎么还没睡？","wh","怎么"),("你刚刚在等我吗","check",""),
    ("谁说我不敢？","retort","谁"),("我真的不想去了。","plain","不想"),
    ("我说的是明天再去。","plain","明天"),("你说什么？我听到了。","plain",""),
    ("还没呢，后来又改主意了。","turn","")])
def test_phrase_marks_the_meaningful_word(words,expected,accent):
    from digitalhuman import intonation
    phrase=intonation.phrase(words)
    assert phrase.form==expected and words[phrase.start:phrase.stop]==accent


def test_same_recording_distinguishes_statements_questions_and_where_the_emphasis_is():
    from digitalhuman import intonation
    x,sr,marks,peaks=syllable_train()
    def curves(text,accent=-1,hz=None):
        plan=intonation.phrase(text,accent,1)
        return syllables.articulation(x,sr,marks,text,plan.start,-1,"疲倦","",1.,
            plan=plan,hz=hz if hz is not None else np.full_like(marks,200.))
    at,_,_,ask=curves("明天就走？")
    _,_,_,tell=curves("明天就走。")
    voiced=(at>.83)&(at<.91)
    assert (ask[voiced]-tell[voiced]).mean()>2.
    # The lexical ending can keep falling; the change shifts its register.
    assert np.ptp(ask[voiced])<.35
    _,_,_,already_high=curves("明天就走？",hz=np.where(marks>.74,295.,200.))
    assert already_high[voiced].mean()<ask[voiced].mean()-1.
    _,slow1,gain1,p1=curves("我想喝茶。",1)
    _,slow2,gain2,p2=curves("我想喝茶。",3)
    for i,direction in [(1,1),(3,-1)]:
        where=np.argmin(abs(at-peaks[i]))
        assert (gain1[where]-gain2[where])*direction>1
        assert (slow1[where]-slow2[where])*direction>.16
        assert (p1[where]-p2[where])*direction>.5


def test_accent_offsets_follow_the_actual_phrase_and_never_rewrite_the_transcript():
    text="嗯，明天再去。"
    actor=voice.Phrasing(text,"亲近",.7,False,accent=4,accent_width=2)
    first,_=actor._words(.27,False)
    assert first=="嗯，" and actor.plan.start<0
    second,_=actor._words(.91,True)
    assert second[actor.plan.start:actor.plan.stop]=="再去"
    assert first+second==text
