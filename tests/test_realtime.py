"""A real-time response has a single owner, even with parallel MAX generation."""
import asyncio
from datetime import datetime
import json

import pytest

from digitalhuman import dialogue, first_voice, rapport
from digitalhuman.agent import Brain
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt, Utterance


@pytest.fixture
def room(tmp_path):
    clock=[datetime(2026,12,15,15,40).timestamp()]
    b=Brain(Config(db=tmp_path/"test.db",token="a-unit-test-only"),lambda:clock[0])
    b.now=clock
    b.voice_clients.add(b.subscribe(screen=True))
    b.engaged=True
    try:
        yield b
    finally:
        b.close()


def decision(line):
    return Decision(say=line,look="user",gesture="nod",appraisal="neutral",next="listen")


@pytest.mark.parametrize("cut",["voice","typing","late","normal"])
def test_parallel_max_opening_and_final_never_talk_over_each_other(room,monkeypatch,cut):
    async def exercise():
        b=room
        entered=asyncio.Event()
        release=asyncio.Event()
        warm="我听着有点心酸。"
        ending="分别的那天，连门把手都多摸了两下。"
        async def model(messages,**kwargs):
            assert "say" in messages[0]["content"]
            assert "你觉得" in messages[1]["content"]
            return {"say":warm}
        async def main(history,situation,proactive=False,**kwargs):
            entered.set()
            await release.wait()
            return decision(warm+ending)
        async def ready(*args,**kwargs):
            b.harness.trace()
        monkeypatch.setattr(b.model.api,"complete",model)
        monkeypatch.setattr(b.model,"decide",main)
        monkeypatch.setattr(b.harness,"prepare",ready)
        # A mixed personal disclosure still has a separate affective opening.
        b.user(Utterance(text="我刚才有点难过，你觉得离别是什么感觉？"))
        task=b.thinking
        await asyncio.wait_for(entered.wait(),2)
        assert b.first_voice.task
        await asyncio.wait_for(b.first_voice.task,2)
        opening=b.speaking
        assert opening and b.first_voice.action==opening and b.thinking is task
        assert b.history(1)[0]["text"]==warm
        if cut=="voice":
            b.floor(True,playing=opening,played_ms=450,heard=3)
        elif cut=="typing":
            b.interrupt("用户换了话题",False)
        else:
            release.set()
            await asyncio.sleep(0)
            assert b.speaking==opening
            assert b.acknowledge(Receipt(action_id=opening,status="done"))
            assert b.phase=="thinking"
            if cut=="late":b.interrupt("停")
        release.set()
        await asyncio.gather(task,return_exceptions=True)
        spoken=[m["text"] for m in b.history() if m["role"]=="assistant"]
        if cut=="normal":
            assert spoken==[warm,ending] and b.speaking!=opening
            assert b.thinking is None
        else:
            assert spoken==[{"voice":warm[:3],"typing":"","late":warm}[cut]]
            assert not b.speaking and not b.thinking
        assert not b.acknowledge(Receipt(action_id=opening,status="done"))
    asyncio.run(exercise())


def test_uncached_vocal_is_synthesised_once_for_warmup_and_speech(room):
    async def run():
        api=room.model.api
        count=0
        async def speech(words,voice):
            nonlocal count
            count+=1
            await asyncio.sleep(0)
            yield b"pcm"
        api.speech=speech
        results=await asyncio.gather(*(api.vocal("嗯……","stella") for _ in range(3)))
        assert results==[b"pcm"]*3 and count==1
        with pytest.raises(ValueError):
            await api.vocal("随便一条对话","stella")
    asyncio.run(run())


@pytest.mark.parametrize("context",["quiet","private","busy","muted","overlap","verbatim","music","stop"])
def test_no_optional_opening_in_unsuitable_contexts(room,context):
    async def run():
        b=room
        text={"music":"你觉得要唱什么？","verbatim":"请逐字念你觉得好听的那一句。","stop":"别说了让我想想为什么。"}.get(context,"你觉得春天怎么样？")
        if context=="muted":b.voice_clients.clear()
        if context=="private":b.s["retain"]=False
        if context in ("quiet","busy"):b.s[context]=True
        scene={"当面语音":{"话音重叠":{}}} if context=="overlap" else {}
        b.first_voice.prepare(b.generation,text,[],scene)
        assert b.first_voice.status!="酝酿首句"
        b.first_voice.cancel()
    asyncio.run(run())


def test_changed_intent_does_not_restore_or_index_unspoken_text(room,monkeypatch):
    async def run():
        b=room
        b.record("user","现在几点了？","text")
        b.say("两点多，下一站是不存在的紫霞庄园。","model")
        action=b.speaking
        b.floor(True,playing=action,played_ms=610,heard=3)
        row=b.history(1)[0]
        assert row["source"]=="interrupted" and row["text"]=="两点多"
        assert "紫霞庄园" not in str(b.store.actions())+str(b.store.messages())
        assert not b.recall.spoken("match","紫霞庄园",b.s["session"]+1,b.history(),[])
        async def decide(history,situation,*args,**kwargs):
            b.captured=(history,json.loads(situation))
            return decision("日出啊，想一起看。")
        async def ready(*args,**kwargs):
            b.harness.trace()
        monkeypatch.setattr(b.model,"decide",decide)
        monkeypatch.setattr(b.harness,"prepare",ready)
        b.user(Utterance(text="等一等，我的意思是想和你一起去看日出。",modality="speech"))
        await b.thinking
        rows,scene=b.captured
        assert rows[0]["background"] and rows[1]["background"]
        assert "日出" in scene["对方更正后想谈的重点"]
        assert "紫霞庄园" not in str(scene)+str(rows)
        assert not b.last_interrupted
    asyncio.run(run())


def test_temporary_resume_is_used_only_on_an_explicit_invitation(room):
    b=room
    b.say("说一半，后面是个小秘密。","model")
    b.floor(True,playing=b.speaking,played_ms=600,heard=3)
    b.model.api._token=""
    b.user(Utterance(text="你继续说",modality="speech"))
    assert b.history(1)[0]["text"]=="后面是个小秘密。"
    assert b.last_interrupted is None


def test_no_guessing_a_full_sentence_from_invalid_audio_time(room):
    b=room
    b.say("没有播出去的尾巴。","model")
    b.floor(True,playing=b.speaking,played_ms=0,heard=5)
    assert b.history(1)[0]["text"]==""
    b.s["initiative"]=False
    b.now[0]+=95
    b.tick()
    assert not b.last_interrupted


def test_remove_a_duplicate_intro_but_preserve_a_correction():
    assert first_voice.continuation("我有点怕。","我有点怕！那边好黑。")=="那边好黑。"
    assert first_voice.continuation("我真的有点喜欢这首。","我真的不喜欢这首。")=="我真的不喜欢这首。"
    assert first_voice.continuation("我有点怕。","我有点怕？")=="我有点怕？"


@pytest.mark.parametrize("phrase",["是还没想好，还是这会儿不方便说话。","你是觉得太难了还是不想说","怕他那句没回是在忙，还是不想理。"])
def test_unasked_choices_even_without_question_mark(phrase):
    assert dialogue.uninvited_options("你觉得什么是爱",phrase)
    assert not dialogue.uninvited_options("帮我选一下",phrase)


def test_detach_only_speculative_tail_without_changing_facts():
    raw="我想到“记得你怕什么”这句，忽然觉得它比前面那些都实在。不过光顾着说我了，你那边怎么一直没声？是还没想好，还是这会儿不方便说话。"
    assert rapport.wording(raw)
    assert rapport.plain_core(raw,"",dialogue.offers_alternatives)=="我想到“记得你怕什么”这句，觉得它比前面那些都实在。"
    assert not rapport.wording("他忽然头疼，今天还是没出门。")
    assert not dialogue.offers_alternatives("我还是想你。")

@pytest.mark.parametrize("text",["今天他们说，还是第一版最好。","这边还是听不清。","这次还是算了。","厨房还是昨天的样子。"])
def test_still_does_not_invite_a_forced_choice(text):
    assert not dialogue.invites_options(text)
    assert dialogue.uninvited_options(text,"那第一版当初是别人让你改的，还是你自己觉得不够好？")


def test_no_second_idle_invitation_immediately_after_a_followup(room):
    b=room
    now=b.clock()
    b.s.update(last_user=now-139,last_self=now-96,last_spoke=now-96,topics=1)
    b.connected_at=now-180
    b.contact_after=0
    assert not b._reach_out(now)


def test_room_clock_not_a_deadline_for_the_other_persons_story(room):
    from digitalhuman.cognition import context
    b=room
    story=context(b.s,b.clock(),[],[],"刚听完",False,"开会到八点半，晚饭还没吃。")
    current=context(b.s,b.clock(),[],[],"问时间",False,"你那边现在几点？")
    assert "数字人这边的时间" not in story and "数字人这边的时间" in current

def test_compound_style_edit_keeps_safe_changes_after_a_failed_rewrite(room):
    async def run():
        b=room
        text="你觉得爱是什么？"
        before="我忽然想到那句话。不是你说错了，而是我听错了。忽然觉得这也挺有意思。"
        assert not rapport.plain_core("他突然觉得胸口很疼。",text,dialogue.offers_alternatives)
        assert not rapport.plain_core("他说“忽然觉得他很笨”。",text,dialogue.offers_alternatives)
        async def edit(history,brief,proactive):
            draft=json.loads(brief)
            assert draft["待改的原句"]=="不是你说错了，而是我听错了。"
            raise TimeoutError
        b.harness.trace()["expression"]=["natural-talk"]
        b.model.decide=edit
        result=await b._spoken_form(decision(before),[],text,False,lambda s:"",b.generation)
        assert result.say=="我想到那句话。不是你说错了，而是我听错了。觉得这也挺有意思。"
    asyncio.run(run())

def test_fast_main_does_not_leave_a_phantom_opening(room):
    async def run():
        b=room
        b.thinking=asyncio.current_task()
        b.phase="thinking"
        b.first_voice.prepare(b.generation,"你觉得春天怎么样？",[],{})
        early=b.first_voice.task
        assert early
        await b.first_voice.finish(b.generation,decision("我挺喜欢春天。"))
        b.thinking=None
        await asyncio.gather(early,return_exceptions=True)
        assert early.cancelled() and not b.speaking
        assert b.first_voice.status=="主回答先就绪"
    asyncio.run(run())


def test_correction_can_sound_puzzled_without_making_up_a_chat_reply(room):
    async def run():
        b=room
        b.phase="thinking"
        b.thinking=asyncio.create_task(asyncio.Event().wait())
        try:
            async def model(messages,**kw):
                assert "听反" in messages[1]["content"]
                return {"now":{"say":"","feeling":"疑惑","surprise":.81,"air":"gasp","gesture":"tilt"}}
            b.model.api.complete=model
            b.first_voice.prepare(b.generation,"你是不是听反了？",[],{})
            await b.first_voice.task
            sounds=[v["args"] for v in b.store.actions() if v["kind"]=="breath"]
            assert [s["name"] for s in sounds]==["gasp"]
            assert not any(a["kind"]=="murmur" for a in b.store.actions())
            assert not b.history()
        finally:
            b.thinking.cancel()
            await asyncio.gather(b.thinking,return_exceptions=True)
            b.thinking=None
    asyncio.run(run())


def test_audible_action_keeps_word_width_and_notices_question(room):
    b=room
    line="我说的是明天再去。"
    b.say(line,"model",stress="再去")
    speech=b.store.actions()[-1]["args"]
    assert speech["text"]==line and speech["delivery"]["accent"]==6 and speech["delivery"]["accent_width"]==2
    b.interrupt("换句话")
    b.say("你怎么知道的？","model")
    voice=b.store.actions()[-1]["args"]["delivery"]
    assert voice["inquiry"]=="wh" and voice["accent"]==1


@pytest.mark.parametrize("speaker",["stella","tide"])
def test_verified_takes_are_only_for_fixed_auditions_and_interjections(room,speaker):
    from digitalhuman import voice,vocal_bank
    from digitalhuman.server import Speech
    async def scenario():
        api=room.model.api
        cache=vocal_bank.recordings()
        assert all((speaker,text) in cache for text in vocal_bank.AUDITION)
        calls=[]
        async def live(words,voice):
            calls.append((voice,words))
            yield b"live"
        api.speech=live
        async def render(line,preview=False,**opts):
            req=Speech(text=line,voice_id=speaker,preview=preview,**opts)
            return b"".join([p async for p in req.render(api)])
        a=await render("嗯？")
        b=await render("嗯？")
        assert a!=b and a==await render("嗯？")
        assert a==cache[speaker,"嗯？"][0]
        phrase="我说的是明天再去。"
        assert await render(phrase,True)==cache[speaker,phrase][0]
        assert await render(phrase,True)==await render(phrase,True)
        assert await render(phrase,True,intensity=.72,accent=4,accent_width=2)!=await render(
            phrase,True,intensity=.72,accent=6,accent_width=2)
        assert not calls
        assert await render(phrase,False,speech_action=16)==b"live"
        assert await render("普通的话不能进入固定素材。",True)==b"live"
        assert await render(phrase,True,speech_action=17)==b"live"
        assert len(calls)==3 and (speaker,phrase) not in api.take_index
        assert len(api.take_index)==1
    asyncio.run(scenario())


def test_bad_clip_index_does_not_expose_partial_audio(room,monkeypatch,tmp_path):
    from digitalhuman import voice,vocal_bank
    folder=vocal_bank.FOLDER
    (tmp_path/"intonation.flac").write_bytes((folder/"intonation.flac").read_bytes())
    index=json.loads((folder/"intonation.json").read_text("utf8"))
    index[-1]["sha256"]="0"*64
    (tmp_path/"intonation.json").write_text(json.dumps(index),"utf8")
    vocal_bank.recordings.cache_clear()
    monkeypatch.setattr(vocal_bank,"FOLDER",tmp_path)
    async def fallback():
        api=room.model.api
        async def live(words,speaker):
            yield b"fallback"
        api.speech=live
        assert not vocal_bank.recordings()
        assert [s async for s in voice.speaking(api,"嗯？","stella")]==[b"fallback"]
    try:
        asyncio.run(fallback())
    finally:
        vocal_bank.recordings.cache_clear()


@pytest.mark.parametrize("speaker",["stella","tide"])
def test_hesitation_and_a_short_question_have_different_audible_endings(room,speaker):
    import numpy as np
    import parselmouth as pm
    from digitalhuman.server import Speech
    from digitalhuman.voice import RATE
    async def check():
        api=room.model.api
        async def ending(text):
            q=text.endswith("？")
            req=Speech(text=text,voice_id=speaker,mood="困惑" if q else "平静",intensity=.72,
                       color="试探" if q else "",hold=-1 if q else 0)
            clip=b"".join([p async for p in req.render(api)])
            original=np.frombuffer(clip,"<i2").astype(float)/32768.
            assert .2<len(original)/RATE<2 and .05<abs(original).max()<.99
            f=pm.Sound(original,sampling_frequency=RATE).to_pitch(.006,80,560)
            hz=f.selected_array['frequency']
            valid=hz[hz>0]
            assert len(valid)>15
            return 12*np.log2(np.median(valid[-12:])/np.median(valid))
        for _ in range(2):
            assert await ending("嗯？")-await ending("嗯……")>3
    asyncio.run(check())


def test_repair_after_barge_in_only_expresses_an_attitude_and_keeps_valid_emotion(room,monkeypatch):
    async def run():
        b=room
        calls=[]
        async def model(messages,**kwargs):
            calls.append(messages)
            return dict(say="愿意。我想听你说天亮那会儿的颜色。",gesture="smile",feeling="又惊又有点动心，还想问清楚",
                        strength=.62,felt={"惊讶":.51,"好奇":.72},stress="愿意")
        monkeypatch.setattr(b.model.api,"complete",model)
        scene={"当面语音":{"话音重叠":{"近期第几次":1,"估计播到这里，听清与否未知":"现在是三点"}},
               "未完的话":"搁下旧回答","对方更正后想谈的重点":"你愿不愿意陪我看日出？",
               "当前实况":{"画室":"窗户关闭"}}
        decision=await b.model.decide([dict(role="user",text="等一下，我想问你愿不愿意陪我看日出。")],
                                     json.dumps(scene,ensure_ascii=False))
        assert len(calls)==1 and "日出" in str(calls[0]) and "三点" not in str(calls[0]) and "窗户" not in str(calls[0])
        assert decision.say.startswith("愿意") and decision.stress=="愿意"
        assert decision.moment.feeling=="好奇" and decision.moment.strength==.72
        assert decision.moment.felt=={"好奇":.72,"惊讶":.51} and not decision.enact
    asyncio.run(run())


def test_repair_cannot_replace_a_song_action_factual_query_or_sensitive_conversation():
    from digitalhuman.cognition import conversational_repair,LiveReply
    from pydantic import ValidationError
    scene={"未完的话":"改口","当面语音":{"话音重叠":{}}}
    for text in ("你愿意陪我还钱吗？我有个密码","陪我唱歌","陪我出去买菜","陪我看日出要几点","那你给我画","你看见我了吗"):
        assert not conversational_repair(scene,text,[])
    assert not conversational_repair({**scene,"可亲自去做":{"meal":"吃饭"}},"陪我吃饭",[])
    with pytest.raises(ValidationError):
        LiveReply.model_validate(dict(say="好。",enact="phone"),strict=True)


def test_saying_yes_does_not_put_her_on_the_road(room):
    from digitalhuman import grounding
    text="你愿不愿意陪我吃晚饭？"
    def check(line):
        return grounding.problem(line,room.s,room.clock(),text,False,scene_info={"对方更正后想谈的重点":text})
    assert check("行啊，别挑太远就行，我懒得跑。")
    assert check("行，我这就出门。")
    assert not check("你吃吧，我陪你聊。")
    assert not check("我出不去，不过我想听你接着讲。")


@pytest.mark.parametrize("prior,expected,first,rest",[
    ("我其实还想陪你多聊会儿。","生气","你就这么撵我呀？","听着真有点来气。"),
    ("我其实还想陪你多聊会儿。","难过","有点舍不得。","没想到这么快。"),
    ("我想先去歇一会儿。","释然","那我放心啦。","我确实有点累。"),
    ("今天天气还不错。","困惑","我有点迷糊了。","你是跟我说的吗？"),
])
def test_same_sendoff_depends_on_last_spoken_bid_and_has_one_live_floor(room,monkeypatch,prior,expected,first,rest):
    async def run():
        b=room
        b.record("user","你现在想干嘛？","text")
        b.record("assistant",prior,"model")
        b.now[0]+=12
        slow=asyncio.Event()
        main_started=asyncio.Event()
        context=[]
        async def decide(history,scene,*a,**kw):
            context.append(json.loads(scene))
            main_started.set()
            await slow.wait()
            return decision(first+rest)
        async def start(messages,**kw):
            incoming=json.loads(messages[1]["content"])
            assert incoming["刚才的原话与时间感"][-1]==["我",prior,"刚才"]
            assert incoming["这次听到"]=="去吧去吧"
            assert first not in messages[0]["content"]
            await main_started.wait()
            return {"now":{"say":first,"feeling":expected,"strength":.88}}
        async def prepare(*a,**kw):
            b.harness.trace()
        monkeypatch.setattr(b.model.api,"complete",start)
        monkeypatch.setattr(b.model,"decide",decide)
        monkeypatch.setattr(b.harness,"prepare",prepare)
        b.user(Utterance(text="去吧去吧"))
        task=b.thinking
        await asyncio.wait_for(main_started.wait(),1)
        assert "听这句道别时" not in context[0]
        await asyncio.wait_for(b.first_voice.task,2)
        assert b.speaking and b.speaking==b.first_voice.action and b.first_voice.line==first
        assert not b.first_voice.timer and not task.done()
        assert not any(a['kind']=='murmur' for a in b.store.actions())
        slow.set()
        await asyncio.sleep(.02)
        assert b.speaking==b.first_voice.action
        b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        await task
        assert [m["text"] for m in b.history(2)]==[first,rest]
    asyncio.run(run())


@pytest.mark.parametrize("prior",[None,"interrupted","speech_cut","song_done"])
def test_cut_off_context_cannot_seed_an_accusation(room,prior):
    async def run():
        b=room
        b.phase="thinking"
        b.thinking=asyncio.current_task()
        history=[dict(role="user",text="去吧去吧",at=b.clock())]
        if prior:history.insert(0,dict(role="assistant",source=prior,text="我还想陪你",at=b.clock()-3))
        async def model(messages,**kwargs):
            data=json.loads(messages[1]["content"])
            assert not data["刚才的原话与时间感"]
            return {"now":{"say":"","gesture":"pause"}}
        b.model.api.complete=model
        try:
            b.first_voice.prepare(b.generation,"去吧去吧",history,{})
            await b.first_voice.task
            assert not b.history() and not b.speaking and not b.first_voice.timer
        finally:
            b.thinking=None
    asyncio.run(run())


def test_accent_is_optional_but_unknown_actions_and_unverified_claims_never_speak(room):
    read=first_voice.Beat.read
    assert read({"say":"有点委屈。","strength":4,"color":"她听起来有点颤抖想哭","gesture":"idle"}).say=="有点委屈。"
    assert not read({"say":"可以。","enact":"phone"})
    assert not read({"say":False})
    for line in ["我已经打开了。","你就这么走了？我给你打电话。","嗯……","让我想想。","我倒不会接了。","我刚才搜过了。"]:
        assert not first_voice.acceptable(line,"再聊一会儿。",[],room.s,room.clock())
    assert first_voice.acceptable("嗯，有点舍不得。","我要走了。",[],room.s,room.clock())


@pytest.mark.parametrize("case",["audio","caption","interrupted","failed","malformed","empty","complete","answer","late"])
def test_stream_has_one_owner_and_only_skips_model_marked_prelude_after_success(room,monkeypatch,case):
    async def run():
        b=room
        line="我倒真有点舍不得。"
        pre="突然有点舍不得。"
        tail="书借你那几页，我还没看够。"
        user="就说到这儿吧。" if case!="answer" else "你还有什么想说的"
        history=[dict(role="user",text=user)]
        if case=="caption":
            b.caption_clients.update(b.voice_clients)
            b.voice_clients.clear()
        later=asyncio.Event()
        released=asyncio.Event()
        async def reply(messages,**kw):
            assert line not in messages[0]["content"]
            event={"say":line,"feeling":"不舍","complete":case in ("complete","answer")}
            if case=="malformed":event["enact"]="install"
            if case=="empty":event["say"]=""
            kw["first_beat"](event)
            released.set()
            await later.wait()
            return {"now":event,"later":{"air":"release","delay":2}}
        main=asyncio.create_task(asyncio.Event().wait())
        b.thinking,b.phase=main,"thinking"
        try:
            monkeypatch.setattr(b.model.api,"complete",reply)
            b.first_voice.prepare(b.generation,user,history,{})
            early=b.first_voice.task
            await asyncio.wait_for(released.wait(),1)
            assert not early.done()
            if case in ("malformed","empty"):
                assert not b.speaking and not b.first_voice.action
            else:
                assert b.speaking and b.history()[-1]["text"]==line
                if case=="interrupted":
                    b.floor(True,playing=b.speaking,played_ms=390,heard=2)
                    assert b.history()[-1]["text"]==line[:2] and not b.first_voice.action
                    return
                assert b.acknowledge(Receipt(action_id=b.speaking,status="failed" if case=="failed" else "done"))
            if case!="late":
                later.set()
                await early
                if case=="caption":assert not b.first_voice.timer
            result=decision(pre+tail)
            result.after_reaction="书借你"
            await b.first_voice.finish(b.generation,result,user)
            assert result.say==("" if case=="complete" else pre+tail if case in ("failed","empty","malformed") else tail)
            assert not b.speaking and not b.first_voice.timer
            assert len(b.history())<2
        finally:
            later.set()
            main.cancel()
            await asyncio.gather(main,early,return_exceptions=True)
            b.thinking=None
    asyncio.run(run())


def test_optional_handoff_cannot_delete_a_refusal_or_numeric_fact():
    for line in ["没答应。下次再聊吧。","周三15点。下次再聊吧。","我不愿意。下次再聊吧。"]:
        assert first_voice.continuation("听着真别扭。",line,"下次")==line


def test_live_first_beat_has_same_timing_and_attitude_signals_as_main(room):
    from digitalhuman.hearing import describe
    async def run():
        b=room
        b.phase="thinking"
        b.thinking=asyncio.current_task()
        shape={"发声跨度秒":1.2,"最长停顿毫秒":380,"后段相对起始分贝":-8.5}
        spoken=describe(dict(at=b.clock()-1.2,cues=[("speech",1,shape)]),b.clock())
        prior={"先前":"生气","原有余绪":"委屈","并存":["难过"]}
        async def decide(messages,**opts):
            seen=json.loads(messages[1]["content"])
            assert seen["口气线索，仅供参考"]==spoken
            assert seen["听到这句话之前"]==prior
            return {"now":{"say":"","gesture":"blink"}}
        b.model.api.complete=decide
        try:
            b.first_voice.prepare(b.generation,"欸，别走呀",[],{"当面语音":spoken,"听到这句话之前":prior})
            await b.first_voice.task
            assert not b.speaking and not b.first_voice.timer and not b.history()
        finally:b.thinking=None
    asyncio.run(run())


@pytest.mark.parametrize("line,blocked",[
    ("看日出啊……行，陪你去。闹钟我设三个。",True),
    ("陪你去看日出。",True),
    ("你得打电话叫我。",True),
    ("我要是能出门，也想陪你去。",False),
    ("你那边亮起来了就跟我说说。",False),
    ("我设不了闹钟。",False),
    ("我出不去，能在这儿陪你聊。",False),
    ("小时候等下课那会儿，十分钟都好长。",True),
    ("你小时候等下课那会儿，也嫌十分钟长吗？",False),
])
def test_ordinary_shared_activity_and_repair_are_both_online(room,line,blocked):
    from digitalhuman.grounding import problem
    text="你愿不愿意陪我看日出？"
    for scene in ({},{"对方更正后想谈的重点":text}):
        assert bool(problem(line,room.s,room.clock(),text,False,scene_info=scene))==blocked


@pytest.mark.parametrize("turn",["ordinary","late","deep","barge","silence"])
def test_real_writer_receives_the_committed_first_phrase_before_audio_finishes(room,turn):
    async def run():
        b=room
        release=asyncio.Event()
        arrived=asyncio.Event()
        writer=asyncio.Event()
        finish=asyncio.Event()
        user="刚才有点想家，你觉得什么是爱" if turn!="deep" else "请仔细分析，为什么人会觉得时间变快？"
        lead="我有点心虚了。"
        remaining="我最看重的可能是偏心。"
        async def stream(messages,**kw):
            if "first_beat" in kw:
                arrived.set()
                await release.wait()
                beat=dict(say="" if turn=="silence" else lead,feeling="错愕",surprise=.92)
                kw["first_beat"](beat)
                return dict(now=beat,later=None)
            if turn=="barge":raise AssertionError("An interrupted generation must not resume")
            assert (lead in messages[-1]["content"])==(turn=="ordinary")
            if turn=="ordinary":
                assert b.speaking and b.first_voice.action==b.speaking
            writer.set()
            await finish.wait()
            return dict(say=remaining,look="user",gesture="listen",appraisal="neutral",next="listen")
        async def prepare(*a,**kw):
            b.harness.trace()
            if turn=="late":b.first_voice.deadline=asyncio.get_running_loop().time()-1
        b.model.api.complete=stream
        b.harness.prepare=prepare
        b.user(Utterance(text=user))
        job=b.thinking
        await asyncio.wait_for(arrived.wait(),1)
        if turn=="barge":
            b.floor(True)
            release.set()
            await asyncio.gather(job,return_exceptions=True)
            assert not b.speaking and not writer.is_set()
            return
        if turn in ("deep","late"):
            await asyncio.wait_for(writer.wait(),1)
        else:assert not writer.is_set()
        release.set()
        await asyncio.wait_for(writer.wait(),1)
        await b.first_voice.task
        if turn=="late":
            assert not b.speaking and b.first_voice.beat.feeling=="错愕" and b.snapshot()["emotion"]["name"]=="惊讶"
        if b.speaking:b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        finish.set()
        await job
        assert [m["text"] for m in b.history() if m["role"]=="assistant"]==(
            [remaining] if turn in ("late","silence") else [lead,remaining])
    asyncio.run(run())


def test_a_single_question_does_not_prevent_an_emotional_two_part_opening(room):
    assert first_voice.acceptable("你怎么能这样说我？我讨厌你！","去吧去吧",[],room.s,room.clock())
    assert not first_voice.acceptable("怎么了？怎么不理我？","去吧去吧",[],room.s,room.clock())


def test_first_response_cannot_be_an_invented_personal_anecdote(room):
    from digitalhuman.grounding import problem
    for line in ("我画过一个人，画完了跟没画似的。","小时候一个暑假能塞进多少事啊。"):
        assert not first_voice.acceptable(line,"我们交换一个秘密吧。",[],room.s,room.clock())
        assert problem(line,room.s,room.clock(),"说件你自己的事吧。",False)
    assert not problem("你小时候一个暑假都干些什么？",room.s,room.clock(),"学校放假了。",False)


@pytest.mark.parametrize("kind,line",[
    ("breath","累着了呀？"),
    ("breath",""),
    ("faint","刚才声音有点小，能重说一次吗？"),
    ("unclear","后边没听明白，哪件事呀？"),
    ("silent","我这边一点声儿也没有。"),
])
def test_untranscribed_sounds_use_a_model_reaction_without_becoming_a_transcript(room,kind,line):
    from digitalhuman.protocol import Hearing
    async def run():
        b=room
        called=[]
        async def decide(messages,**opts):
            data=json.loads(messages[1]["content"])
            called.append(data)
            assert "听到这句话之前" not in data and "user" not in data
            return {"say":line,"gesture":"tilt","color":"试探","strength":.65}
        b.model.api.complete=decide
        assert b.heard(Hearing(kind=kind,mode="review"))
        assert not b.speaking and b.phase=="thinking"
        await b.thinking
        assert len(called)==1 and b.thinking is None
        assert [(r["role"],r["text"]) for r in b.history()]==([("assistant",line)] if line else [])
        if line:
            assert b.history()[-1]["source"]==("hearing" if kind=="breath" else "clarify")
            b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        assert b.phase=="idle" and not b.known_facts()
    asyncio.run(run())


@pytest.mark.parametrize("kind",["timeout","superseded","invalid","sound"])
def test_unheard_and_late_reactions_never_speak_a_script(room,kind):
    from digitalhuman.protocol import Hearing
    async def run():
        b=room
        started=asyncio.Event()
        async def decide(*a,**kw):
            started.set()
            if kind=="timeout":raise TimeoutError
            if kind=="invalid":return {"say":"我已经装好了。","enact":"install"}
            try:await asyncio.Event().wait()
            except asyncio.CancelledError:return {"say":"我没听到。"}
        b.model.api.complete=decide
        b.heard(Hearing(kind="sound" if kind=="sound" else "unclear"))
        job=b.thinking
        if kind=="sound":
            assert not job and not started.is_set()
            return
        await asyncio.wait_for(started.wait(),1)
        if kind=="superseded":b.floor(True)
        await job
        assert not b.thinking and not b.history() and not b.speaking
        assert not any(a["kind"] in ("speak","murmur") for a in b.store.actions())
    asyncio.run(run())


@pytest.mark.parametrize("route",["stop","floor","typed","ack"])
def test_caption_only_prefix_is_not_an_audio_interruption(room,route):
    from digitalhuman.protocol import Playback
    b=room
    b.voice_clients.clear()
    b.caption_clients.add(next(iter(b.listeners)))
    first="晚一点也行，"
    b.say(first+"我就是舍不得走。","model")
    action=b.speaking
    pos=dict(playing=action,displayed=len(first))
    if route=="stop":b.stop(**pos)
    elif route=="floor":
        b.floor(True,**pos)
        assert "overlap" not in b.audio_event and not b.recent_cuts
    elif route=="typed":
        b.model.api._token=""
        b.user(Utterance(text="停一下。",playback=Playback(**pos)))
    else:b.acknowledge(Receipt(action_id=action,status="interrupted",playback=Playback(**pos)))
    assistant=next(m for m in b.history() if m["role"]=="assistant")
    assert assistant["source"]=="interrupted" and assistant["text"]==first
    assert not any("舍不得走" in m["text"] for m in b.history())


def test_an_opening_can_be_a_whole_reaction_without_discarding_the_users_memory(room):
    async def run():
        b=room
        initial="我刚收到通知，面试过了。"
        lead="啊，真替你开心！"
        ready=asyncio.Event()
        late=asyncio.Event()
        began=asyncio.Event()
        calls=[]
        async def prepare(*a,**kw):
            b.harness.trace()
            b.first_voice.deadline=asyncio.get_running_loop().time()-1
        async def stream(messages,**kw):
            if cb:=kw.get("first_beat"):
                await began.wait()
                beat=dict(say=lead,feeling="惊喜",surprise=.8,complete=True)
                cb(beat)
                ready.set()
                return dict(now=beat,later=None)
            began.set()
            await late.wait()
            return dict(say="这下真好。",look="user",gesture="smile",appraisal="good_news",next="listen",
                        recall={"quote":"我刚收到通知，面试过了","keys":["面试","通知"]})
        b.model.api.complete=stream
        b.harness.prepare=prepare
        original=b.recall.index
        def index(*args):
            calls.append(args)
            return original(*args)
        b.recall.index=index
        b.user(Utterance(text=initial))
        job=b.thinking
        await asyncio.wait_for(ready.wait(),1)
        assert b.first_voice.action and b.speaking==b.first_voice.action
        b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        late.set()
        await job
        assert not b.speaking and b.last_choice=="已说出感受"
        assert [m["text"] for m in b.history()]==[initial,lead]
        assert len(calls)==1 and calls[0][1]==initial and b.attention.anchor in initial
    asyncio.run(run())


@pytest.mark.parametrize('line',['给我讲一个故事','你想说什么','说说你喜欢的颜色','推导一下这道题'])
def test_a_feeling_cannot_discharge_a_request_for_substance(line):
    assert not first_voice.self_contained(line)


@pytest.mark.parametrize("case",["complete","failed","more","barge"])
def test_a_confirmed_social_beat_can_finish_without_a_second_answer(room,case):
    async def run():
        b=room
        dispatched=asyncio.Event()
        primary=[]
        async def decide(messages,**opts):
            if send:=opts.get("first_beat"):
                data=dict(say="嘿，我有点想笑。",complete=case!="more",feeling="害羞",
                          strength=.68,surprise=.85,gesture="blink")
                send(data)
                dispatched.set()
                return dict(now=data)
            primary.append(messages)
            return dict(say="这下耳朵都热了。",feeling="害羞",gesture="blink")
        async def prepare(*a,**kw):
            b.harness.trace()
        b.harness.prepare=prepare
        b.model.api.complete=decide
        b.user(Utterance(text="你太可爱了。"))
        job=b.thinking
        await asyncio.wait_for(dispatched.wait(),1)
        await asyncio.sleep(.01)
        assert b.speaking and b.speaking==b.first_voice.action
        if case=="barge":
            b.floor(True,playing=b.speaking,heard=1,played_ms=130)
            await asyncio.gather(job,return_exceptions=True)
            assert not primary and not b.speaking and b.history()[-1]["text"]=="嘿"
            return
        if case!="more":assert not primary
        b.acknowledge(Receipt(action_id=b.speaking,status="failed" if case=="failed" else "done"))
        await asyncio.wait_for(job,1)
        assert len(primary)==(case!="complete")
        if case=="complete":
            assert not b.speaking and b.phase=="idle" and b.last_choice=="已说出感受"
            assert [m["text"] for m in b.history() if m["role"]=="assistant"]==["嘿，我有点想笑。"]
        else:assert b.history()[-1]["text"]=="这下耳朵都热了。"
    asyncio.run(run())


def test_a_reported_wish_is_not_a_request_for_digitalhuman_to_act(room):
    text="他说让我别去送他。"
    assert not first_voice.acceptable("行，不去送。",text,[],room.s,room.clock())
    assert not first_voice.self_contained(text)
    assert not first_voice.self_contained("我好累，你也不陪我聊天。")


def test_good_news_can_finish_on_a_genuine_complete_response_without_forgetting_it(room):
    from digitalhuman.mind import signal
    for t in ("他被录取了","你知道我被录取了吗","我被录取了，给我讲个故事。","如果我被录取了","我刚通过了考试，明天提醒我。"):
        assert not dialogue.shared_news(t,signal(t))
    async def run():
        b=room
        msg="等下，看错了！我被录取了！"
        assert dialogue.shared_news(msg,signal(msg))
        dispatched=asyncio.Event()
        async def decide(messages,**opts):
            beat=dict(say="哇，吓我一跳！",feeling="惊喜",surprise=.91,complete=True)
            opts["first_beat"](beat)
            dispatched.set()
            return dict(now=beat)
        async def prepare(*a,**kw):b.harness.trace()
        b.harness.prepare=prepare
        b.model.api.complete=decide
        b.user(Utterance(text=msg))
        task=b.thinking
        await asyncio.wait_for(dispatched.wait(),1)
        assert b.speaking
        b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        await asyncio.wait_for(task,1)
        assert b.phase=="idle" and b.last_choice=="已说出感受"
        assert b.attention.anchor==msg
    asyncio.run(run())


@pytest.mark.parametrize("reaction,allowed",[
    ("还挺浪漫的。",True),("好啊，我陪你。",False),("我想想……",False)
])
def test_finished_correction_uses_new_invitation_in_both_generations(room,reaction,allowed):
    async def run():
        b=room
        b.record("user","现在几点了？","text")
        b.say("这会儿是三点整。","model")
        b.now[0]+=.9
        b.floor(True,playing=b.speaking,played_ms=830,heard=6)
        b.acoustic(b.audio_turn,0,{"kind":"speech","prosody":{"发声跨度秒":4.3}})
        b.now[0]+=6
        main=asyncio.Event()
        also=asyncio.Event()
        resume=asyncio.Event()
        async def model(messages,**kw):
            facts=json.loads(messages[-1]["content"])
            assert "几点" not in str(facts) and "三点" not in str(facts)
            if send:=kw.get("first_beat"):
                assert facts["这次听到"]=="你愿不愿意陪我看日出？"
                await main.wait()
                beat=dict(say=reaction,feeling="惊喜",surprise=.88,complete=True)
                send(beat)
                also.set()
                return dict(now=beat)
            assert facts["对方刚刚说"]=="你愿不愿意陪我看日出？"
            main.set()
            await resume.wait()
            return dict(say="愿意，我在这儿陪你等。",feeling="期待",gesture="smile")
        async def prepare(*a,**kw):b.harness.trace()
        b.harness.prepare=prepare
        b.model.api.complete=model
        b.user(Utterance(text="等一下，我不是想问几点，我想问你愿不愿意陪我看日出？",modality="speech"))
        job=b.thinking
        await asyncio.wait_for(also.wait(),1)
        assert not b.rhythm.departing and bool(b.speaking)==allowed
        if b.speaking:b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        resume.set()
        await asyncio.wait_for(job,1)
        lines=[r["text"] for r in b.history() if r["role"]=="assistant" and r["source"]!="interrupted"]
        assert lines==([reaction] if allowed else [])+["愿意，我在这儿陪你等。"]
    asyncio.run(run())


def test_interjection_does_not_override_a_real_request_to_wait(room):
    for msg in ("等一下","等我一下。","等一下，我不是想问几点，我想问另一件事。你先别问，等我一下。"):
        room.rhythm.receive(room.clock(),msg,1.)
        assert room.rhythm.departing
    room.rhythm.receive(room.clock(),"等一下，我不是问几点，我想问你想去哪儿。",1.)
    assert not room.rhythm.departing


@pytest.mark.parametrize("line",[
    "天边先泛橘，海还是灰的。","那片海还是灰蓝色的。","太阳出来了，风还是凉的。",
    "天色还是暗的。","夜空还是蓝的。","杯里的茶还是温的。","路灯还是亮着。","你看，外面还是很黑。","你的手还是冷的吗？",
    "天是淡粉的，海还是灰蓝。","门外还是原来的样子。","路上还是没什么人。",
    "云彩还是淡淡的灰色。","远处的海还是一片深蓝。","海面还是一整块暗沉的灰蓝。",
])
def test_describing_a_continuing_state_does_not_prompt_a_choice(line):
    assert not dialogue.offers_alternatives(line)
    assert not dialogue.invites_options(line)


@pytest.mark.parametrize("line",[
    "你喜欢蓝色还是灰色的？","穿红还是白的？","海是蓝的还是灰的","热的还是凉的？","天是要亮了，还是还要再等一会儿。",
    "你是想看海还是想爬山","海还是山？","选亮着的还是暗的？","红还是蓝的？",
    "天边先泛橘，海还是灰的。你想等还是现在就走？",
])
def test_descriptions_do_not_hide_a_real_choice(line):
    assert dialogue.offers_alternatives(line)
    assert dialogue.uninvited_options("日出会是什么样？",line)
