"""One microphone clock and one room turn, even if ASR and Live segment it differently."""
import asyncio
from collections import deque
import time
from types import SimpleNamespace

import numpy as np
import pytest

from digitalhuman import live_hearing as asr
from digitalhuman.live_voice import LiveInput


def setup():
    sent=[]
    received=[]
    async def write(event):
        sent.append(event)
    brain=SimpleNamespace(phase="idle",speaking=None,thinking=None,live_call=False,s={"last_user":0},
        clock=time.monotonic,live_input=lambda line,**kw:received.append((line,kw["prosody"])))
    call=LiveInput(brain,SimpleNamespace(send_json=write))
    call.listener=asr.Listener(call)
    call.listener.ready=True
    return call,sent,received


async def final(c,key,start,end,text,emotion="neutral"):
    c.ms=max(c.ms,end+100)
    observe=c.listener.event
    await observe(dict(type="input_audio_buffer.speech_started",item_id=key,audio_start_ms=start))
    await observe(dict(type="input_audio_buffer.speech_stopped",item_id=key,audio_end_ms=end))
    await observe(dict(type=asr.PREFIX+"completed",item_id=key,transcript=text,emotion=emotion))


def fallback(c):
    c.ms+=600
    return c.listener.completed(c.listener.last_final+.60)


def primary(text,start,end):
    return dict(delta=text,start_ms=start,end_ms=end)


async def preview_and_finish(c,text,preview=None):
    c.ms=2200
    await c.listener.event(dict(type="input_audio_buffer.speech_started",item_id="q",audio_start_ms=360))
    await c.listener.event(dict(type=asr.PREFIX+"text",item_id="q",text=preview or text))
    await final(c,"q",360,2336,text,"surprised")
    c.ms=2660
    return c.listener.last_final


@pytest.mark.parametrize("late",["哎，你明天要干什么呀？","哎，你明天要干什么呀啊？","你明天干啥？"])
def test_confirmed_question_can_leave_early_without_replaying_late_live(late):
    async def run():
        c,_,received=setup()
        text="哎你明天要干什么呀？"
        ended=await preview_and_finish(c,text)
        assert not c.listener.completed(ended+.12)
        first=c.listener.completed(ended+.20)
        assert first and first["delta"]==text
        await c.transcript(first)
        await c.commit()
        assert received[0][1]["对方的声音，情绪仅为猜测"]["听感"]=="惊讶"
        c.ms=3370
        await c.transcript(primary(late,360,2910))
        assert not c.pending
        await c.transcript(primary(late,3420,5250))
        await c.commit()
        assert [row[0] for row in received]==[text,late]
    asyncio.run(run())


def test_live_confirmation_does_not_restart_the_merge_timer_or_swallow_new_words():
    async def run():
        c,_,received=setup()
        text="你明天打算去哪儿？"
        ended=await preview_and_finish(c,text)
        await c.transcript(c.listener.completed(ended+.21))
        assert c.due>c.last_input
        live="你明天，打算去哪儿？"
        await c.transcript(primary(live,360,2630))
        assert c.pending==live and c.due==c.last_input
        await c.commit()
        c,_,received=setup()
        ended=await preview_and_finish(c,text)
        await c.transcript(c.listener.completed(ended+.21))
        await c.commit()
        await c.transcript(primary(text+"等等，我是说后天。",360,4130))
        await c.commit()
        assert [row[0] for row in received]==[text,"等等，我是说后天。"]
    asyncio.run(run())


def test_single_stop_after_an_early_question_is_not_a_vad_padding_difference():
    async def run():
        c,sent,received=setup()
        c.brain.contact_after=0
        c.brain.cfg=SimpleNamespace(idle_seconds=60)
        text="你明天打算去哪儿？"
        ended=await preview_and_finish(c,text)
        await c.transcript(c.listener.completed(ended+.21))
        await c.commit()
        await c.transcript(primary(text+"停！",360,2750))
        assert sent[-1]["type"]=="quiet" and not c.pending and len(received)==1
    asyncio.run(run())


def test_restart_during_quick_merge_restores_only_the_normal_grace_period():
    async def run():
        c,_,_=setup()
        ended=await preview_and_finish(c,"你明天打算去哪儿？")
        await c.transcript(c.listener.completed(ended+.21))
        c.control({"type":"speech","active":True})
        assert c.listener.wait_for_final(ended+.31)
        assert not c.listener.wait_for_final(ended+.56)
    asyncio.run(run())


@pytest.mark.parametrize("case",["arithmetic","hanging","revision","talking","restart","next","overlap","short_gap"])
def test_quick_asr_never_shortens_thinking_or_handoff_protection(case):
    async def run():
        c,_,received=setup()
        text={"arithmetic":"十七乘以八是多少？","hanging":"我想想啊，就是…"}.get(case,"你明天打算去哪儿？")
        ended=await preview_and_finish(c,text,"你明年打算去哪儿？" if case=="revision" else None)
        if case=="talking":c.talking=True
        if case=="restart":c.started=2530
        if case=="next":
            await c.listener.event(dict(type="input_audio_buffer.speech_started",item_id="next",audio_start_ms=2500))
        if case=="overlap":c.inertia="让话"
        if case=="short_gap":c.ms=2510
        assert not c.listener.completed(ended+.24) and not received
        if case not in ("talking","next"):assert fallback(c)
    asyncio.run(run())


def test_revisable_hypotheses_are_never_stored_or_used_as_emotions():
    async def run():
        c,sent,received=setup()
        c.ms=800
        await c.listener.event(dict(type="input_audio_buffer.speech_started",item_id="a",audio_start_ms=120))
        await c.listener.event(dict(type=asr.PREFIX+"text",item_id="a",text="",stash="是厚的",emotion="angry"))
        assert sent[-1]["type"]=="partial" and not fallback(c)
        assert not c.listener.evidence(100,2000) and not c.pending and not received
        await final(c,"a",120,1300,"是后天。","surprised")
        await c.listener.event(dict(type=asr.PREFIX+"completed",item_id="a",transcript="错词",emotion="sad"))
        await c.listener.event(dict(type=asr.PREFIX+"completed",item_id="orphan",transcript="没时间信息"))
        await c.transcript(fallback(c))
        await c.commit()
        assert len(received)==1 and received[0][0]=="是后天。"
        clue=received[0][1]["对方的声音，情绪仅为猜测"]
        assert clue["听感"]=="惊讶" and "未确认" in clue["依据"]
        assert not c.listener.evidence(1260,2050)
        assert not fallback(c)
    asyncio.run(run())


@pytest.mark.parametrize("end,pending",[(20280,False),(20430,False),(20280,True)])
def test_delayed_primary_revises_at_most_once_and_next_repetition_counts(end,pending):
    async def run():
        c,_,received=setup()
        await final(c,"name",15896,16800,"林溪。","happy")
        await final(c,"notice",16840,18360,"我刚收到通知。","happy")
        await final(c,"news",18450,19920,"我考上研究生啦。","happy")
        await c.transcript(fallback(c))
        if not pending:await c.commit()
        sentence="灵犀，我刚收到通知，我考上研究生了！"
        await c.transcript(primary(sentence,16200,end))
        if c.pending:await c.commit()
        assert len(received)==1 and received[0][0].count("考上")==1
        await c.transcript(primary(sentence,21370,25100))
        await c.commit()
        assert len(received)==2 and received[1][0]==sentence
    asyncio.run(run())


def test_late_combined_transcript_preserves_only_the_new_correction():
    async def run():
        c,_,received=setup()
        await final(c,"first",300,1670,"我们明天去看日出。")
        await c.transcript(fallback(c))
        await c.commit()
        combined=primary("我们明天去看日出，等一下，是后天。",600,3600)
        await c.transcript(combined)
        await c.transcript(combined)
        await c.commit()
        assert [text for text,_ in received]==["我们明天去看日出。","等一下，是后天。"]
    asyncio.run(run())


def test_three_asr_fragments_complete_one_early_live_prefix():
    async def run():
        c,_,received=setup()
        await final(c,"intro",5560,7232,"帮我认真算一下。")
        await c.listener.event(dict(type="input_audio_buffer.speech_started",item_id="n",audio_start_ms=7320))
        await c.transcript(primary("帮我认真算一下。",5910,7590))
        assert c.listener.wait_for_final(c.last_input+.1)
        assert not c.listener.wait_for_final(c.last_input+5)
        # An out-of-order final is sorted by audio time, never delivery order.
        await final(c,"end",9800,10848,"结果是多少？")
        assert not fallback(c)
        await final(c,"n",7320,9700,"一百三十七乘以二百四十六。")
        rest=fallback(c)
        assert rest and "帮我" not in rest["delta"]
        await c.transcript(rest)
        await c.commit()
        assert len(received)==1
        text=received[0][0]
        assert text.count("帮我")==1 and text.endswith("一百三十七乘以二百四十六结果是多少？")
        assert not fallback(c)
        live="帮我认真算一下137乘以246，结果是多少？"
        await c.transcript(primary(live,5910,11370))
        assert not c.pending
        await c.transcript(primary(live+"等一下，改成3。",5910,12730))
        await c.commit()
        assert [r[0] for r in received]==[text,"等一下，改成3。"]
    asyncio.run(run())


def test_mic_and_asr_continuation_join_a_mid_thought_period_into_one_turn():
    async def run():
        c,_,received=setup()
        first="数字人，我打算明天去海边等日出，那时候的天空。"
        rest="你想象一下会是什么样子？"
        await final(c,"sky",20380,21620,"那时候的天空。")
        c.ms=22020
        c.control({"type":"speech","active":True})
        await c.transcript(primary(first,17330,21850))
        now=c.last_input
        assert not c.listener.wait_for_final(now+.72)  # mic alone is insufficient
        await c.listener.event(dict(type="input_audio_buffer.speech_started",item_id="more",audio_start_ms=21900))
        assert c.listener.wait_for_final(now+.72)
        assert not c.listener.wait_for_final(now+2.6)
        c.ms=24000
        c.control({"type":"speech","active":False})
        c.resumed=now+1.3+1.55
        await final(c,"more",21900,23890,rest,"surprised")
        assert c.listener.wait_for_final(now+1.5)
        await c.transcript(primary(rest,21930,23900))
        assert not c.listener.wait_for_final(c.last_input+.1)
        await c.commit()
        assert [text for text,_ in received]==[first+rest] and not fallback(c)
    asyncio.run(run())


def test_local_restart_does_not_lengthen_a_complete_question():
    async def run():
        c,_,received=setup()
        c.ms=2210
        c.control({"type":"speech","active":True})
        await c.listener.event(dict(type="input_audio_buffer.speech_started",item_id="more",audio_start_ms=2120))
        await c.transcript(primary("你明天想去哪儿？",230,2150))
        assert c.listener.wait_for_final(c.last_input+.45)
        assert not c.listener.wait_for_final(c.last_input+.70)
        await c.commit()
        assert len(received)==1
    asyncio.run(run())


def test_stop_discards_the_first_fragment_while_waiting_for_the_next():
    async def run():
        c,sent,received=setup()
        c.brain.contact_after=0
        c.brain.cfg=SimpleNamespace(idle_seconds=60)
        c.ms=2210
        c.control({"type":"speech","active":True})
        await c.listener.event(dict(type="input_audio_buffer.speech_started",item_id="more",audio_start_ms=2120))
        await c.transcript(primary("那时候的天空。",230,2150))
        assert c.listener.wait_for_final(c.last_input+.71)
        await c.transcript(primary("停！",2180,2710))
        assert not c.pending and not received and sent[-1]["type"]=="quiet"
    asyncio.run(run())


def test_gaps_and_local_emotion_changes_are_preserved():
    async def run():
        c,_,received=setup()
        await final(c,"one",500,1560,"先回去吧。","sad")
        await final(c,"two",2910,4100,"等等，别走！","surprised")
        await final(c,"three",4190,5220,"还挺舍不得的。","sad")
        await c.transcript(fallback(c))
        await c.commit()
        await c.transcript(fallback(c))
        await c.commit()
        assert len(received)==2 and received[0][0]=="先回去吧。"
        mixed=received[1][1]["对方的声音，情绪仅为猜测"]
        assert mixed["听感"]=="有变化" and mixed["前后"]==["惊讶","悲伤"]
    asyncio.run(run())


def test_observer_failure_does_not_gate_live_or_commit_a_draft(monkeypatch):
    def offline(*args,**kwargs):raise OSError("offline")
    async def run():
        c,sent,received=setup()
        monkeypatch.setattr(asr,"connect",offline)
        await c.listener.run("fixture")
        assert not c.listener.ready and not c.listener.running
        assert sent[-1]["type"]=="perception" and not sent[-1]["active"]
        await c.transcript(primary("今天带伞吗？",460,2070))
        assert not c.listener.wait_for_final(c.last_input+.05)
        await c.commit()
        assert received==[("今天带伞吗？",None)]
        c,_,_=setup()
        for _ in range(110):c.listener.feed(bytes(640))
        assert not c.listener.running and not c.listener.completed(time.monotonic())
    asyncio.run(run())


def test_provider_error_in_the_side_channel_reports_code_without_private_body(monkeypatch):
    class Reject:
        async def __aenter__(self):return self
        async def __aexit__(self,*_):pass
        async def send(self,_):pass
        async def recv(self):
            return '{"type":"error","error":{"code":"Unavailable","message":"request content"}}'
    async def run():
        c,sent,_=setup()
        monkeypatch.setattr(asr,"connect",lambda *args,**kw:Reject())
        await c.listener.run("fixture")
        assert "Unavailable" in sent[-1]["message"] and "request content" not in str(sent)
        assert not c.listener.ready and not c.listener.running
    asyncio.run(run())


def test_backchannels_and_short_noises_do_not_demand_the_floor():
    assert not any(asr.interject(t) for t in ("嗯嗯","唉…","好好好","我听着呢","你说你说","[噪音]"))
    assert all(asr.interject(t) for t in ("等一下","不对","我还没说完","停"))


def test_pitch_reports_changes_within_the_call_without_speaker_identity():
    baseline=deque(maxlen=7)
    assert not asr.inflection(np.zeros(16000),baseline)
    def tone(f):
        return np.sin(2*np.pi*f*np.arange(16000)/16000)*.04
    for _ in range(2):asr.inflection(tone(180),baseline)
    contour=asr.inflection(np.concatenate([tone(180),tone(240)]),baseline)
    assert 3<contour["后段音高变化半音"]<6 and contour["与本次通话前几句相比半音"]>1
