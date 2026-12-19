"""Qwen's ordinary speech can move without changing the playback clock."""
import asyncio
import numpy as np
import pytest
from digitalhuman import first_voice,qwen_contour,qwen_voice,voice,vocal_bank
from digitalhuman.server import Speech


def take(mood="平静",**overrides):
    options=dict(voice_id="lingxin",text="你也来吗？",intensity=.93,mood=mood,timing=True)
    options.update(overrides)
    return Speech(**options)


def contour(req):
    return qwen_contour.Contour(req,req.text,req.mood,0)


def vowel():
    t=np.arange(voice.RATE)/voice.RATE
    x=11500*np.sin(t*2*np.pi*220)
    return voice.TimedPCM(x.astype("<i2").tobytes(),[(6000,1),(12000,2),(18000,3),(24000,5)])


def rate(contour):
    data=np.frombuffer(contour,'<i2')
    periods=np.diff(np.flatnonzero((data[1:]>=0)&(data[:-1]<0)))
    return voice.RATE/periods


def test_anchors_are_invariant_and_the_fear_is_a_local_tremor():
    samples=vowel()
    neutral=contour(take()).process(samples)
    fear=contour(take("害怕")).process(samples)
    assert samples!=fear and fear!=neutral
    for item in (fear,neutral):
        assert len(item)==len(samples) and item.marks==samples.marks
        assert 216<np.median(rate(item))<224
        assert np.max(abs(np.frombuffer(item,"<i2")))<32767
    assert rate(fear)[12:156].std()>rate(neutral)[12:156].std()*2
    assert contour(take(intensity=0)).process(samples) is samples
    assert contour(take("慌张",strength=0)).process(samples) is samples


def test_word_level_rise_and_emphasis_follow_the_correct_span():
    sound=vowel()
    question=contour(take("好奇")).process(sound)
    emphasis=contour(take("好奇",accent=1,accent_width=1)).process(sound)
    assert question[:12000]==emphasis[:12000] and question[24000:]==emphasis[24000:]
    loud=lambda p:np.mean(np.square(np.frombuffer(p[12000:24000],"<i2").astype("float64")))
    assert loud(emphasis)>1.14*loud(question)
    hz=rate(question)
    assert np.median(hz[-22:])>np.median(hz[-48:-28])+5


def test_silence_stays_silent_without_timestamps_and_shape_is_continuous_over_packets():
    req=take("慌张")
    chunk=contour(req)
    samples=bytes(vowel())
    assert contour(req).process(bytes(1000))==bytes(1000)
    combined=b"".join(chunk.process(samples[i:i+3000]) for i in range(0,len(samples),3000))
    assert combined==contour(req).process(samples)
    assert not np.any(np.frombuffer(contour(req).process(bytes(50000)),"<i2"))


@pytest.mark.parametrize("label,text",[("回忆","你还记得我们上次聊过什么吗"),
    ("斟酌","你更喜欢哪一个"),("想词","对你来说，什么是爱"),("推敲","帮我算算"),
    ("疑惑","咦，怎么会"),("牵挂","我今天上班好累")])
def test_cue_situations_are_not_tools_or_an_extra_model_turn(label,text):
    assert first_voice.listening_to(text,"平静",.2)==label
    assert first_voice.listening_to(text,"害怕",.95)=="牵挂"


def test_short_sounds_only_for_eligible_turn_and_same_voice():
    async def run():
        api=qwen_voice.Realtime()
        for line in vocal_bank.STUDIO_CUES:
            req=take(text=line,murmur=True,timing=False)
            recorded=await api.short_audio(req)
            assert 11040<=len(recorded)<=172800
            assert not await api.short_audio(req.model_copy(update={"murmur":False}))
            assert not await api.short_audio(req.model_copy(update={"voice_id":"stella"}))
    asyncio.run(run())
