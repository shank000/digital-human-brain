"""Social interaction across accepted turns and genuinely unsolicited speech. No network."""
import asyncio
from datetime import datetime
import json

import pytest

from digitalhuman import mind, rapport
from digitalhuman.agent import Brain
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Observation, Receipt, Setting, Utterance


def choice(line, **extra):
    return Decision(say=line,look="user",gesture="nod",next="listen",appraisal="curious",**extra)


@pytest.fixture
def actor(tmp_path):
    now=[datetime(2026,12,13,10,30).timestamp()]
    b=Brain(Config(db=tmp_path/"turns.db",token="test"),lambda:now[0])
    event=b.subscribe()
    b.s["home"].update(next_plan=now[0]+2000,next_move=now[0]+2000,study_at=now[0]+2000)
    b.s["phone_on"]=False
    b.calls=[]
    b.lines=[]
    b.screen_event=event
    async def decide(history,brief,proactive=False):
        b.calls.append((json.loads(brief),proactive))
        planned=b.lines.pop(0) if b.lines else "你听到的是哪种声音？"
        return choice(planned) if isinstance(planned,str) else planned
    b.model.decide=decide
    def advance(seconds,tick=True):
        now[0]+=seconds
        if tick:
            b.tick()
    b.advance=advance
    yield b
    b.close()


def finish(b):
    if b.speaking:
        assert b.acknowledge(Receipt(action_id=b.speaking,status="done"))


async def talk(b,text,source="text"):
    before=len(b.history())
    assert b.user(Utterance(text=text,modality=source))
    if b.thinking:
        await b.thinking
    msg=b.history()[-1]
    finish(b)
    return msg["text"] if msg["role"]=="assistant" and len(b.history())>before else ""


def test_punctuation_changes_stance_holds_boundary_and_allows_repair(actor):
    async def run():
        b=actor
        b.lines=["嗯？","又来，跟我玩猜谜呢？","不猜了，我有点烦。"]
        spoken=[]
        seen=[]
        for text in ("？？？","?","？","⁉","？"):
            b.advance(4,False)
            spoken.append(await talk(b,text))
            seen.append(mind.emotion(b.s)["name"])
        assert all(spoken[:3]) and len(set(spoken[:3]))==3 and not any(spoken[3:])
        assert seen[:3]==["困惑","不耐烦","生气"]
        assert mind.emotion(b.s)["coexisting"]==["生气","失落"]
        assert b.s["mood"]["trust"]==mind.BASE["trust"]
        assert len(b.calls)==3 and b.s["exchange"]["count"]==5
        b.advance(8)
        assert b.s["home"]["job"] and not b.thinking
        b.lines.append("是有点生气。")
        assert "生气" in await talk(b,"你生气了吗？")
        assert "问号" in str(b.calls[-1][0]["这段时间的感受"])
        await talk(b,"对不起，刚才没听懂。")
        assert "exchange" not in b.s and mind.emotion(b.s)["name"]=="亲近"
        assert b.calls[-1][0]["刚才的误会"]
        b.advance(5,False)
        await talk(b,"你为什么喜欢雨天？？？")
        assert "exchange" not in b.s
    asyncio.run(run())


def test_burst_cannot_interrupt_boundary_or_resurrect_a_stale_answer(actor):
    async def run():
        b=actor
        b.lines=["我不接这个了。"]
        first=Utterance(text="？")
        assert b.user(first) and not b.user(first)
        for _ in range(6):
            b.user(Utterance(text="？"))
        await b.thinking
        assert len(b.calls)==1 and b.s["exchange"]["count"]==7 and b.speaking
        pending=b.speaking
        b.user(Utterance(text="？"))
        assert b.speaking==pending
        await talk(b,"换个话题，我在学素描。")
        assert b.speaking is None and "exchange" not in b.s
        await talk(b,"？","speech")
        assert "exchange" not in b.s
        await talk(b,"？")
        b.advance(100,False)
        await talk(b,"？")
        assert b.s["exchange"]["count"]==1
        b.reset_session()
        assert "exchange" not in b.s
    asyncio.run(run())


def test_repeating_a_whole_sentence_including_local_answers(actor):
    async def run():
        b=actor
        b.lines=["你是问我叫什么，还是想知道我怎么想？","你怎么还在问这句呀？","这句我不想再接了。"]
        spoken=[await talk(b,t) for t in ["你是谁？","你是谁"," 你 是 谁 ！","你是谁？","你是谁？"]]
        assert len(set(spoken[:4]))==4 and not spoken[-1]
        assert sum("数字人" in x for x in spoken)==1
        assert b.s["exchange"]["kind"]=="echo"
        assert b.s["exchange"]["count"]==len(spoken)
        assert "连续信号" not in b.calls[-1][0]["这次互动"]
        b.advance(1,False)
        await talk(b,"这次真没听清，请再说一遍。")
        assert "exchange" not in b.s
    asyncio.run(run())


@pytest.mark.parametrize("text", ["我最近真的很难过","我好紧张","我很喜欢你。"])
def test_repeated_disclosures_and_affection_do_not_count_as_pressure(actor,text):
    async def run():
        for n in range(4):
            actor.lines.append("我想听你说第"+str(n)+"个细节。")
            await talk(actor,text)
        assert actor.s["exchange"]["level"]==1
        assert mind.emotion(actor.s)["name"] not in ("生气","不耐烦")
    asyncio.run(run())


def test_redraft_is_bounded_and_user_requested_repetition_is_allowed(actor):
    async def run():
        b=actor
        b.lines=["这一段有点像浪。","这一段有点像浪！","我在想它后面的停顿。"]
        first=await talk(b,"这段小曲子怎么样？")
        assert await talk(b,"那后半段呢？")=="我在想它后面的停顿。"
        assert b.calls[-1][0]["本轮措辞"]
        b.lines=[first,first,first]
        assert not await talk(b,"还有什么新发现吗？")
        assert len(b.calls)==5 and not b.speaking
        assert await talk(b,"请原样再说一遍开头。")==first
        assert len(b.calls)==6
    asyncio.run(run())


def test_first_contact_without_a_user_message_and_no_reply_spam(actor):
    async def run():
        b=actor
        b.lines=["在忙什么呢？","好奇你平时画哪一类。"]
        b.advance(49,False)
        b.s["last_activity"]=b.clock()
        b.tick()
        assert b.thinking
        await b.thinking
        assert b.history()[-1]["source"]=="contact"
        assert "聊天意愿" in b.calls[0][0] and "虚拟生活，仅按需提及" not in b.calls[0][0]
        finish(b)
        b.advance(230)
        assert not b.thinking and len(b.history())==1
        await talk(b,"在画画啊。")
        assert b.calls[-1][0]["你刚刚先搭的话"]
    asyncio.run(run())


def long_pause(b,hours=6):
    last=b.clock()-hours*3600
    line="我读到雨后泥土的气味会引来跳虫，菌为什么要把它引过来？"
    b.s.update(last_user=last-600,last_self=last,last_spoke=last,topics=2,last_topic=line)
    b.store.append(last-600,b.s["session"],"user","早啊。","text")
    b.store.append(last,b.s["session"],"assistant",line,"contact")
    b.connected_at=last-900
    b.engaged=True
    b.contact_jitter=1.
    b.s.update(routine_on=False,living_on=False)


def test_long_gap_after_unanswered_topic_creates_one_new_chance_and_survives_reconnect(actor):
    async def run():
        b=actor
        b.advance(3*3600,False)
        long_pause(b)
        b.lines=["欸，今天过得怎么样呀？"]
        b.tick()
        assert b.thinking
        await b.thinking
        scene,initiated=b.calls[-1]
        assert initiated and scene["隔了好一阵"]["距上次交流约几小时"]==6
        assert "联想到的阅读" not in scene and "近来读到" not in scene
        assert b.history()[-1]["source"]=="greeting" and b.s["topics"]==2
        finish(b)
        assert not b.followup and not b.rhythm.waiting
        assert b.store.get()["_greeted_at"]==b.clock()
        b.unsubscribe(b.screen_event)
        b.advance(5*3600,False)
        b.screen_event=b.subscribe()
        b.advance(200,False)
        assert b.s["topics"]==2 and not b._reach_out(b.clock())
        assert len(b.calls)==1
        b.lines=["这下放心啦。"]
        await talk(b,"我回来了。")
        assert b.s["topics"]==0
    asyncio.run(run())


def test_long_gap_cannot_replay_the_previous_story_and_silence_does_not_spend_the_greeting(actor):
    async def run():
        b=actor
        long_pause(b)
        b.unsubscribe(b.screen_event)
        assert not b._reach_out(b.clock())
        b.screen_event=b.subscribe()
        assert not b._reach_out(b.clock())
        b.lines=["你闻过雨后泥土的气味吗？听说会引来跳虫呢。","还在这儿吗？"]
        b.advance(31,False)
        assert b._reach_out(b.clock())
        await b.thinking
        assert not b.speaking and not b.s.get("_greeted_at") and len(b.history())==2
        b.advance(15*60,False)
        assert not b._reach_out(b.clock())
        b.advance(2*3600,False)
        assert b._reach_out(b.clock())
        await b.thinking
        assert b.speaking and b.history()[-1]["source"]=="greeting"
    asyncio.run(run())


@pytest.mark.parametrize("guard",["quiet","busy","away","off","holding","speaking","offline","private","typing","sleep","midnight","call"])
def test_long_greeting_never_overrides_unavailability(actor,guard):
    async def run():
        b=actor
        long_pause(b)
        if guard in ("quiet","busy"):b.s[guard]=True
        elif guard=="away":b.s["presence"]="away"
        elif guard=="off":b.s["initiative"]=False
        elif guard=="holding":b.attention.holding=True
        elif guard=="speaking":b.floor_until=b.clock()+10
        elif guard=="offline":b.unsubscribe(b.screen_event)
        elif guard=="private":b.s["retain"]=False
        elif guard=="typing":b.composing()
        elif guard=="sleep":b.s["life"]["mode"]="sleep"
        elif guard=="midnight":b.advance(14*3600,False)
        elif guard=="call":b.live_call=True
        assert not b._reach_out(b.clock()) and not b.thinking
    asyncio.run(run())


def test_pending_greeting_is_rechecked_on_model_return(actor):
    async def run():
        b=actor
        long_pause(b)
        assert b._reach_out(b.clock())
        b.s["busy"]=True
        await b.thinking
        assert not b.speaking and len(b.history())==2 and not b.s.get("_greeted_at")
    asyncio.run(run())


@pytest.mark.parametrize("guard",["quiet","busy","away","off","holding","speaking","offline","private","typing"])
def test_contact_respects_unavailability(actor,guard):
    async def run():
        b=actor
        b.advance(48,False)
        if guard in ("quiet","busy"):
            b.s[guard]=True
        if guard=="away":
            b.s["presence"]="away"
        if guard=="off":
            b.settings(Setting(initiative=False))
        if guard=="holding":
            b.user(Utterance(text="等我说完再回答"))
        if guard=="speaking":
            b.floor(True)
        if guard=="offline":
            b.unsubscribe(b.screen_event)
        if guard=="private":
            b.settings(Setting(retain=False))
        if guard=="typing":
            b.composing()
        b.tick()
        assert not b.thinking and not b.speaking and not b.calls
    asyncio.run(run())


def test_discussion_returns_to_a_specific_gap_after_a_pause_then_listens(actor):
    async def run():
        b=actor
        b.lines=[choice("我倒想让远近听上去有区别。",return_to="靠声音认路"),"声音被挡住的时候，玩家怎么认路？","拐角那儿也许可以留个回声。"]
        await talk(b,"我在做一个靠声音认路的游戏。")
        assert b.followup and b.calls[-1][0]["一起讨论"]
        b.advance(19)
        assert b.thinking
        await b.thinking
        assert b.history()[-1]["source"]=="followup" and "声音认路" in b.calls[-1][0]["缘由"]
        finish(b)
        b.advance(2)
        assert len(b.calls)==2 and b.rhythm.waiting and not b.followup
        await talk(b,"我打算让声音绕过拐角。")
        assert not b.followup
        assert b.calls[-1][0]["一起讨论"]
        b.composing()
        b.advance(2)
        assert not b.thinking
        await talk(b,"我先不聊了")
        assert not b.followup
    asyncio.run(run())


def test_withdraw_an_unsent_question_when_typing_starts(actor):
    async def run():
        b=actor
        b.lines=[choice("这里有个挺有意思的矛盾。",return_to="不能听见的玩家")]
        await talk(b,"我在试着给不能听见的玩家设计线索。")
        b.advance(19)
        old=b.thinking
        assert old
        b.composing()
        await asyncio.gather(old,return_exceptions=True)
        assert not b.speaking and b.phase=="idle" and len(b.history())==2
    asyncio.run(run())


def test_independent_sudden_sounds_increase_arousal_then_settle(actor):
    async def run():
        b=actor
        first=Observation(kind="knock",value="door")
        b.observe(first)
        assert mind.emotion(b.s)["name"]=="惊讶"
        b.advance(.5,False)
        b.observe(first)
        b.observe(Observation(kind="noise",value="loud",confidence=.25))
        assert mind.emotion(b.s)["name"]=="惊讶"
        b.observe(Observation(kind="noise",value="loud"))
        assert mind.emotion(b.s)["name"]=="慌张"
        b.advance(.6)
        await b.thinking
        assert b.calls[-1][0]["刚刚的动静"]
        finish(b)
        b.lines.append("有点慌。")
        assert "慌" in await talk(b,"你刚才慌了吗？")
        assert "响动" in str(b.calls[-1][0]["这段时间的感受"])
        b.observe(Observation(kind="noise",value="calm"))
        assert mind.emotion(b.s)["name"]=="亲近" and "alarm_at" not in b.s
    asyncio.run(run())

def test_teasing_while_eating_prompts_a_later_thought_then_real_listening(actor):
    async def run():
        b=actor
        b._begin_day_activity("meal",b.clock())
        b.lines=[choice("哟。",moment={"feeling":"好奇","interest":"玩笑"}),"你刚才逗我，想看我什么反应啊？",
                 "那可得再使点劲。"]
        await talk(b,"我刚刚就是故意逗你的。","speech")
        assert b.s["_openings"][0]["interest"]=="玩笑" and "_openings" not in b.snapshot()["state"]
        b.advance(9)
        assert not b.thinking
        b.advance(14)
        await b.thinking
        assert b.calls[-1][0]["还在惦记的事"]["你那时说过"]=="哟。"
        assert b.history()[-1]["source"]=="revisit"
        assert b.s["life"]["mode"]=="meal" and not b.s["home"]["job"]
        assert b.store.actions()[-1]["kind"] in ("gesture","look","speak")
        finish(b)
        b.advance(23)
        assert b.history(1)[0]["source"]=="revisit" and len(b.calls)==2
        assert not b.followup and not b.thinking
        b.advance(24)
        assert not b.thinking and not b.speaking and len(b.calls)==2
        assert await talk(b,"想看你会不会翻个白眼。")=="那可得再使点劲。"
        assert "你刚刚先搭的话" in b.calls[-1][0] and not b.s["_openings"]
    asyncio.run(run())


def test_reciprocity_is_not_reset_by_a_new_turn_or_a_self_initiated_chore(actor):
    async def run():
        b=actor
        b.lines=[choice("我会留着秋天。",moment={"interest":"看法"}),"那条痕迹在往下滑吧。","你呢，刚才只留一个季节那件事，你会留哪个？"]
        await talk(b,"你觉得如果只能留下一个季节，你会选哪个？")
        b.advance(4,False)
        await talk(b,"窗上有条亮晶晶的痕迹。")
        b.s["home"]["next_plan"]=b.clock()
        b.advance(20)
        await b.thinking
        assert b.history(1)[0]["source"]=="revisit"
        assert "季节" in b.calls[-1][0]["还在惦记的事"]["对方当时说"]
        assert "虚拟生活，仅按需提及" not in b.calls[-1][0]
        assert not b.s["_openings"]
    asyncio.run(run())


@pytest.mark.parametrize("reason",["withdraw","explained","private","deleted","typing","floor","sleep",
                                   "busy","quiet","absent","answered","no_user","disabled","already_asked","expired"])
def test_no_unwanted_tease_reminder(actor,reason):
    async def run():
        b=actor
        b.lines=[choice("哦，你是故意的啊。",moment={"interest":"缘由"}),choice("行。",moment={"understood":[1]})]
        await talk(b,"我刚才故意捉弄你的。")
        assert b.s["_openings"]
        if reason=="withdraw":
            await talk(b,"别再提刚才这个了。")
        if reason=="explained":
            await talk(b,"因为我想看看你会不会笑。")
            assert not b.s["_openings"]
        if reason=="private":
            b.settings(Setting(retain=False))
        if reason=="deleted":
            b.store.hide_exchange(b.s["_openings"][0]["ref"])
        if reason=="busy" or reason=="quiet":
            b.s[reason]=True
        if reason=="sleep":
            b._begin_day_activity("sleep",b.clock())
        if reason=="absent":
            b.s["presence"]="away"
        if reason=="no_user":
            b.unsubscribe(b.screen_event)
        if reason=="disabled":
            b.settings(Setting(initiative=False))
        if reason=="answered":
            await talk(b,"我刚才是想试试你会不会翻个白眼。")
        if reason=="already_asked":
            b.say("有什么好笑的，你想看我什么反应？")
            finish(b)
        if reason=="expired":
            b.s["_openings"][0]["until"]=b.clock()+10
        b.advance(25,False)
        if reason=="typing":
            b.composing()
        if reason=="floor":
            b.floor(True)
        n=len(b.calls)
        b.tick()
        assert not b.thinking and not b.speaking and len(b.calls)==n
        if reason=="withdraw":
            # She is still free to write a journal or get on with her day.
            b.last_journal_attempt=b.clock()
            b.advance(180)
            if b.thinking:
                await b.thinking
            # The earlier subject is gone. A new, unrelated thought is still possible.
            assert not b.s["_openings"] and "还在惦记的事" not in b.calls[-1][0]
    asyncio.run(run())


def test_after_a_boundary_cools_down_she_can_choose_silence_or_ask_once(actor):
    async def run():
        b=actor
        b._begin_day_activity("meal",b.clock())
        b.lines=["嗯？","我看不太懂了。",choice("有点烦了。",moment={"interest":"缘由"}),"刚才怎么突然打了那么多问号？"]
        for _ in range(5):
            await talk(b,"？")
            b.advance(3,False)
        b.advance(32)
        assert not b.thinking and b.s["_openings"][0]["interest"]=="缘由"
        b.advance(6)
        await b.thinking
        assert b.history(1)[0]["source"]=="revisit"
        finish(b)
        b.advance(4)
        assert len(b.calls)==4 and not b.thinking
    asyncio.run(run())


def test_after_reciprocal_answer_can_continue_without_full_announcement_cooldown(actor):
    async def run():
        b=actor
        b.lines=["你还在吗？",choice("我反正留雨声。",moment={"interest":"细节"}),"你自己最想把什么声音留下？"]
        b.advance(48)
        await b.thinking
        finish(b)
        b.advance(2,False)
        await talk(b,"如果只能留一个声音，你会选什么？")
        b.advance(24)
        await b.thinking
        assert b.history(1)[0]["source"]=="revisit"
        assert b.s["topics"]==1
    asyncio.run(run())


def test_open_interest_survives_service_restart_with_no_duplicated_user_material(actor):
    async def run():
        b=actor
        b.lines=[choice("我会选海。",moment={"interest":"看法"})]
        await talk(b,"你觉得如果有一扇能通到别的地方的门，会选哪里？")
        assert "一扇" not in json.dumps(b.s["_openings"],ensure_ascii=False)
        b.advance(180,False)
        other=Brain(b.cfg,b.clock)
        try:
            other.subscribe()
            called=[]
            async def decide(history,brief,proactive):
                assert not history
                called.append(json.loads(brief))
                return choice("你上次说的门，你会让它通到哪儿？")
            other.model.decide=decide
            b.advance(26,False)
            other.tick()
            await other.thinking
            assert "一扇" in called[0]["还在惦记的事"]["对方当时说"]
            assert other.history(1)[0]["source"]=="revisit"
        finally:
            other.close()
    asyncio.run(run())

@pytest.mark.parametrize("line",["你是想让我接哪一块？","让我怎么接下去？","我有点不知道回什么。","你让我接哪句啊。","我也不知道该回你什么。"])
def test_backstage_variations_are_not_conversation(line):
    assert rapport.backstage(line)
    assert not rapport.backstage("你是想让我接哪个球？","排球传球怎么练？")
    assert not rapport.backstage("我得接电话了。")


def test_repetition_cannot_be_disguised_as_the_same_pair_of_choices():
    item=dict(level=2,kind="echo")
    history=[dict(role="assistant",text="你是没听清，还是在跟我开玩笑？")]
    assert rapport.mismatch(item,history,"你是没听到，还是想换个说法？")
    assert not rapport.mismatch(item,history,"行了，我有点烦了。")

def test_a_question_about_her_reluctance_never_closes_the_subject(actor):
    async def run():
        b=actor
        old="好，我们不谈这件事了。"
        for text in ("你不想聊上大学的事？","你为什么不想聊在哪里上的大学？"):
            b.record("user",text,"text")
            b.record("assistant",old,"local")
        b.s["receptivity"]={"想找你聊聊":[1.467,5.903]}
        b.lines=["刚才我把主语听反了。大学我没上过。","我听岔了两回。","要我选的话，我想学摄影。"]
        for n,text in enumerate(("啊？我是说你为什么不想聊在哪里上的大学？","你干啥呢？怎么重复这么多遍",
                                 "我是说你为什么不想聊在哪里上的大学")):
            assert await talk(b,text)
            assert b.history()[-1]["source"]=="model" and b.history()[-1]["text"]!=old
            assert "需要重新理解的经历" in b.calls[n][0]
            assert not b.s["quiet"] and not b.concerns.muted()
            b.advance(4,False)
        assert b.s["receptivity"]["想找你聊聊"]==[1.467,5.903]
        assert sum(r["text"]==old for r in b.history())==2
    asyncio.run(run())


@pytest.mark.parametrize("text",["你不想聊考试了？","我没说我不想聊考试。","他说他不想聊考试",
                                 "你为什么不想说考试的事？","你怎么会觉得我不想聊天？",
                                 "他说我不想聊天。","我想听你讲那句『我不想聊天』的意思。"])
def test_different_speakers_are_not_opt_out_commands(actor,text):
    async def run():
        b=actor
        sentence="我明天下午有个考试。"
        assert b.concerns.track(sentence,b.record("user",sentence,"text"),b.clock())
        b.topic="考试"
        b.lines=["我没那个意思啊。"]
        assert await talk(b,text)=="我没那个意思啊。"
        assert b.concerns.pending() and not b.concerns.muted() and not b.s["quiet"]
    asyncio.run(run())


def test_explicit_opt_out_only_retires_the_named_check_in(actor):
    async def run():
        b=actor
        for sentence in ("我明天下午有个考试。","我下周要参加比赛。"):
            assert b.concerns.track(sentence,b.record("user",sentence,"text"),b.clock())
        b.lines=[choice("",moment={"feeling":"平静","understood":[]})]
        assert not await talk(b,"请你别再问考试的事了。")
        assert len(b.calls)==1 and not b.s["quiet"]
        assert list(b.concerns.muted().values())==["考试"]
        assert [p["slot"] for p in b.concerns.pending()]==["life:比赛"]
        assert not any(m["role"]=="assistant" for m in b.history())
    asyncio.run(run())


def test_appraisal_changes_delivery_without_inventing_a_shared_fact(actor):
    async def run():
        b=actor
        b.lines=[choice("你把那一张删了啊。",moment=dict(
            shared="仅为当下理解",feeling="惊讶",strength=.92,change="有点出乎意料")),
            "我还真想留下那张。"]
        trust=b.s["mood"]["trust"]
        assert await talk(b,"桌上的两张照片我只留了一张。")
        assert b.snapshot()["emotion"]["name"]=="惊讶"
        speech=next(a for a in b.store.actions() if a["kind"]=="speak")
        assert speech["args"]["delivery"]["name"]=="惊讶"
        assert b.s["mood"]["trust"]==trust
        assert not b.store.memories() and "出乎意料" not in str(b.snapshot())
        b.advance(4,False)
        await talk(b,"你猜是哪张。")
        assert "出乎意料" in str(b.calls[-1][0]) and "仅为当下理解" not in str(b.calls[-1][0])
        b.reset_session()
        assert not b.impressions
    asyncio.run(run())


def test_no_busy_loop_when_multiple_interests_fall_due_at_once(actor):
    async def run():
        b=actor
        b.lines=[choice("我会留下蓝色。",moment={"interest":"看法"}),
                 choice("一个音都没了。",moment={"interest":"缘由"}),"",""]
        await talk(b,"如果画里只剩一种颜色呢？")
        b.advance(3,False)
        await talk(b,"我把那首歌全删了。")
        assert len(b.s["_openings"])==2
        b.advance(32)
        await b.thinking
        for _ in range(6):
            b.advance(.25)
        assert len(b.calls)==3 and not b.thinking and len(b.s["_openings"])==1
        b.advance(151)
        await b.thinking
        assert len(b.calls)==4 and not b.s["_openings"]
    asyncio.run(run())


def test_silent_opportunities_can_be_reconsidered_and_do_not_count_as_spoken(actor):
    async def run():
        b=actor
        b.lines=["","","窗边那束光变了，你还在吗？"]
        for attempt in range(3):
            b.advance(max(b.contact_after-b.clock()+1,90))
            await b.thinking
            assert len(b.calls)==attempt+1
            if attempt<2:
                assert not b.speaking and b.s["topics"]==0
                b.advance(5)
                assert not b.thinking
        assert b.speaking and b.history(1)[0]["source"]=="contact" and b.s["topics"]==1
        finish(b)
        b.advance(600)
        assert len(b.calls)==3
    asyncio.run(run())

def test_explanation_cannot_requeue_the_same_curiosity_or_its_quote(actor):
    async def run():
        b=actor
        b.lines=[choice("哦，是故意的啊。",moment={"interest":"缘由"}),
                 choice("你倒是挺诚实。",moment={"interest":"缘由","understood":[1]},return_to="想看你笑")]
        await talk(b,"我刚刚在逗你玩。")
        assert b.s["_openings"]
        await talk(b,"因为我想看你笑。")
        assert not b.s["_openings"] and not b.followup
        b.advance(23)
        assert len(b.calls)==2 and b.thinking is None
    asyncio.run(run())


def test_short_turn_needs_its_own_source_even_after_the_window_expires(actor):
    from digitalhuman import dialogue, threads
    assert dialogue.question("你喜欢哪张？我想留那张模糊的。")
    assert dialogue.question("它是直着下来的，还是拐弯了？我觉得会拐弯。")
    assert dialogue.asked("我喜欢秋天。你呢？")==["你呢？"]
    assert not dialogue.question("摄影？我也喜欢。")
    assert not dialogue.question("我还真想不出什么。")
    async def run():
        b=actor
        b.lines=["你想过把照片印在纸上吗？",choice("",moment={"interest":"看法"})]
        await talk(b,"我最近总在拍照。")
        await talk(b,"你呢？")
        assert b.history()[-1]["role"]=="user" and b.unspoken
        _,detail=threads.choose(b.s,b.store,b.clock()+120,())
        assert "照片" in detail["对方这句话之前，数字人说"]
        assert not any("照片" in v for _,p in threads.material(b.s,b.store,b.clock()+120,["照片"]) for v in p.values())
        b.store.hide_exchange(b.history()[-2]["id"])
        assert not threads.material(b.s,b.store,b.clock()+120,())
        b.reset_session()
        assert not b.unspoken
    asyncio.run(run())


def test_superseded_appraisal_never_generates_audio_or_prose_even_if_io_returns_late(tmp_path):
    async def run():
        b=Brain(Config(db=tmp_path/"cancel.db",token="fake"))
        b.subscribe()
        stages=[]
        entered=asyncio.Event()
        async def slow(messages,**_):
            stages.append(1)
            entered.set()
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                return dict(feeling="生气",voice="过时的表达",interest="看法",gesture="shake")
        b.model.api.complete=slow
        try:
            b.user(Utterance(text="我留了两张照片。"))
            old=b.thinking
            await entered.wait()
            b.user(Utterance(text="请先别说话。"))
            await old
            assert stages==[1] and not b.speaking and not b.impressions and not b.unspoken
            assert not b.s.get("_openings") and all(m["role"]=="user" for m in b.history())
        finally:
            b.close()
    asyncio.run(run())

def test_throwing_a_line_is_not_throwing_a_ball():
    assert rapport.backstage("随便扔一句，看我接不接？")
    assert not rapport.backstage("我可能接不住。","我把钥匙抛给你。")


def test_answer_to_an_already_spoken_question_is_not_a_fresh_scheduled_question(actor):
    async def run():
        b=actor
        b.lines=[choice("刚才你是为什么逗我？我还真上当了。",moment={"interest":"玩笑"}),
                 choice("就为了看我笑啊。",moment={"understood":[1],"interest":"缘由"})]
        await talk(b,"我刚才是在捉弄你。")
        assert not b.s.get("_openings")
        await talk(b,"我想看看你会不会笑。")
        assert "数字人上一句已问" in str(b.calls[-1][0])
        assert not b.s.get("_openings")
        b.advance(25)
        assert not b.thinking
    asyncio.run(run())

def test_proactive_quote_is_checked_against_the_right_speaker(actor):
    async def run():
        b=actor
        b.lines=[choice("有时我反而喜欢模糊的。",moment={"interest":"缘由"}),
                 "你说「我反而喜欢模糊的」，是为什么？",
                 "你那张照片留住什么了？"]
        await talk(b,"我把两张照片里清晰的那张删了。")
        b.advance(25)
        await b.thinking
        assert "只有数字人" in b.calls[-1][0]["本轮措辞"]
        assert b.history(1)[0]["text"]=="你那张照片留住什么了？"
        assert b.history(1)[0]["source"]=="revisit"
    asyncio.run(run())


def test_her_virtual_biography_is_not_made_up_to_suit_someone_else(actor):
    async def run():
        b=actor
        b.lines=["我这边也总有一只，洗完晾着晾着就剩单的了。","它是不是躲在另一只里面？"]
        assert await talk(b,"我在找一双袜子。")=="它是不是躲在另一只里面？"
        assert "亲历" in b.calls[1][0]["本轮措辞"]
        b.lines=["我看到你在笑。","我刚看到你了。"]
        assert not await talk(b,"你猜我什么表情。")
        assert b.history(1)[0]["role"]=="user" and not b.speaking
    asyncio.run(run())

def test_spoken_question_can_lead_to_a_new_thought_after_audio_then_a_real_action(actor):
    async def run():
        b=actor
        b.lines=[choice("为什么删了清楚的那张？",moment={"feeling":"好奇","strength":1.0}),
                 "是不是糊的那张反而能看出他在跑？"]
        b.user(Utterance(text="我拍了好多张，删掉最清楚的那张了。"))
        await b.thinking
        question=b.history(1)[0]
        assert b.followup["question"]==question["id"] and "due" not in b.followup
        b.advance(14)
        assert b.speaking and len(b.calls)==1
        finish(b)
        start=b.clock()
        delay=b.followup["wait"]
        assert 4<=delay<8
        before=len(b.store.actions())
        b.advance(delay*.65)
        assert len(b.calls)==1 and len(b.history())==2
        assert any(a["kind"]=="gesture" for a in b.store.actions()[before:])
        b.advance(start+delay+.5-b.clock())
        assert b.thinking
        await b.thinking
        assert b.calls[-1][1] and b.calls[-1][0]["问完的停顿"]["数字人已经问过"]==[question["text"]]
        assert b.history(1)[0]["source"]=="pursuit"
        assert len(b.history())==3 and not b.followup and not b.s.get("_openings")
        finish(b)
        # A due chore should wait even when the question remains unanswered.
        b.s["home"]["next_move"]=b.clock()
        b.advance(32)
        assert not b.s["home"]["job"] and len(b.calls)==2
        b.advance(55)
        assert not b.thinking and not b.speaking and not b.rhythm.waiting
        assert "失落" in b.snapshot()["psyche"]["feelings"]
        b.advance(90)
        job=b.s["home"]["job"]
        assert job["origin"]=="self" and len(b.calls)==2
        # Counting thirty swings takes longer than nine seconds.
        remaining=job["until"]-b.clock()
        assert 0<remaining<45
        b.advance(remaining-.1)
        assert not b.s["home"]["episodes"]
        b.advance(.2)
        assert b.s["home"]["episodes"][0]["op"]==job["op"] and not b.speaking
        b.lines=["原来是他跑向你的那一刻啊。"]
        assert await talk(b,"对，那时他正朝我跑。")=="原来是他跑向你的那一刻啊。"
        assert b.s["topics"]==0 and "你刚刚先搭的话" in b.calls[-1][0]
    asyncio.run(run())


def test_her_actual_feeling_and_energy_affect_patience(actor):
    from digitalhuman import social, threads
    s=actor.s
    eager=threads.Moment(feeling="好奇",strength=.99)
    gentle=threads.Moment(feeling="担心",strength=.85)
    fast=social.pause(s,eager,False,1)
    slow=social.pause(s,gentle,False,1)
    assert 4<=fast<8<slow
    assert social.pause(s,eager,True,1)>fast
    s["mood"]["rest"]=.99
    assert social.pause(s,gentle,False,1)>slow


@pytest.mark.parametrize("guard",["answer","new_subject","quiet","busy","away","offline","typing",
                                   "floor","private","disabled","sleep","forgotten","expired","failed","interrupted","stop"])
def test_unanswered_question_has_no_right_to_cut_in(actor,guard):
    async def run():
        b=actor
        b.lines=["那张照片你喜欢哪里？","背景里的树？"]
        b.user(Utterance(text="我把照片留下来了。"))
        await b.thinking
        assert b.followup
        if guard in ("failed","interrupted"):
            b.acknowledge(Receipt(action_id=b.speaking,status=guard))
        elif guard=="expired":
            b.advance(b.speaking_until-b.clock()+1)
        else:
            finish(b)
        b.advance(18,False)
        if guard=="answer":
            b.lines=["嗯，跑起来的风。"]
            await talk(b,"我喜欢他跑起来的样子。")
        if guard=="new_subject":
            b.lines=["我更喜欢秋天。"]
            await talk(b,"换个话题吧，去看秋天的树。")
        if guard in ("quiet","busy"):
            b.s[guard]=True
        if guard=="away":
            b.s["presence"]="away"
        if guard=="offline":
            b.unsubscribe(b.screen_event)
        if guard=="typing":
            b.composing()
        if guard=="floor":
            b.floor(True)
        if guard=="private":
            b.settings(Setting(retain=False))
        if guard=="disabled":
            b.settings(Setting(initiative=False))
        if guard=="forgotten":
            b.store.hide_exchange(b.history(2)[0]["id"])
        if guard=="sleep":
            b._begin_day_activity("sleep",b.clock())
        if guard=="stop":
            b.stop()
        count=len(b.calls)
        b.tick()
        assert not b.thinking and not b.speaking and len(b.calls)==count
        assert not any(m["source"]=="pursuit" for m in b.history())
    asyncio.run(run())


def test_composing_or_reply_during_inference_withdraws_the_whole_unsent_thought(actor):
    async def run():
        b=actor
        b.lines=["你会选哪种声音？"]
        await talk(b,"我想收集声音。")
        ready=asyncio.Event()
        async def ignoring_cancellation(*args):
            ready.set()
            try:
                await asyncio.sleep(20)
            except asyncio.CancelledError:
                return choice("是海浪吗？",moment={"feeling":"惊讶","strength":1})
        b.model.decide=ignoring_cancellation
        b.advance(19)
        task=b.thinking
        await asyncio.wait_for(ready.wait(),1)
        b.composing()
        await task
        assert b.phase=="idle" and not b.thinking and not b.speaking and not b.followup
        assert len(b.history())==2 and not any("海浪" in r["text"] for r in b.history())
        assert mind.emotion(b.s)["name"]!="惊讶"
    asyncio.run(run())


def test_same_question_does_not_run_in_a_loop_and_later_contact_is_possible(actor):
    async def run():
        b=actor
        same="书封上那只猫在看什么？"
        b.lines=[same,same,"你这会儿还在看书吗？"]
        await talk(b,"我画了一本书，封面有只猫。")
        b.advance(19)
        await b.thinking
        assert len(b.history())==2 and not b.speaking and not b.followup and not b.s["topics"]
        b.advance(30)
        assert not b.s["home"]["job"] and not b.thinking
        b.advance(10)
        b.advance(55)
        assert not b.thinking and not b.speaking and len(b.calls)==2
        assert not b.rhythm.waiting
        assert [m["text"] for m in b.history()].count(same)==1
    asyncio.run(run())


def test_an_unanswered_greeting_is_not_a_conversation(actor):
    async def run():
        b=actor
        b.lines=["在忙什么呢？"]
        b.advance(44)
        await b.thinking
        finish(b)
        b.advance(25)
        assert not b.thinking and not b.followup
        b.advance(80)
        assert [m["source"] for m in b.history()]==["contact"]
        assert not b.rhythm.waiting and not b.rhythm.unanswered
        assert "生气" not in b.snapshot()["psyche"]["feelings"]
        b.advance(700)
        assert not b.thinking and len(b.calls)==1
    asyncio.run(run())


@pytest.mark.parametrize("source",["text","speech"])
def test_request_for_company_is_not_a_quiet_mode_command(actor,source):
    async def run():
        b=actor
        b.lines=["今天怎么会累成这样呀？","你刚刚是不是一直在等我开口？","返工六次，光听着都心疼。"]
        first=await talk(b,"我都这么累了，你也不陪我聊天",source)
        assert "累成这样" in first and b.history(1)[0]["source"]=="model"
        context=b.calls[0][0]
        assert "此刻想靠近的地方" in context and "不追问" not in context["本轮分寸"]
        assert b.followup and b.followup["care"]==b.history(1)[0]["id"]
        assert not b.rhythm.waiting
        b.advance(20)
        await b.thinking
        assert b.calls[-1][0]["还在陪他聊"]["你已经问过"]==[first]
        assert b.history(1)[0]["source"]=="care"
        finish(b)
        assert not b.followup and not b.rhythm.waiting
        await talk(b,"方案让我改了六次。")
        turns=b.calls[-1][0]["眼下还在聊"]["原话顺序"]
        assert any("这么累了" in t["说"] for t in turns)
    asyncio.run(run())


def test_support_does_not_interrupt_typing_or_a_new_turn(actor):
    async def run():
        b=actor
        b.lines=["刚才是我走神了。","连着值了两天夜班啊。"]
        await talk(b,"我好累，你也不陪我聊聊。")
        assert b.followup and 4<=b.followup["wait"]<=8
        b.advance(6,tick=False)
        b.composing()
        b.advance(2)
        assert not b.thinking and len(b.calls)==1
        await talk(b,"我连着值了两个夜班。")
        assert b.calls[-1][1] is False and not b.followup
        b.advance(24)
        assert len(b.calls)==2 and not b.s["home"]["job"]
    asyncio.run(run())


@pytest.mark.parametrize("words",["我很累，先听我说就好。","我心情不好，别问原因。","好累，我只是想让你听我说。"])
def test_explicit_listening_takes_precedence_over_care(actor,words):
    async def run():
        b=actor
        b.lines=["嗯。"]
        await talk(b,words)
        assert b.calls and "先听" in b.calls[-1][0]["对方希望的交流方式"]
        assert not b.followup
        b.advance(75)
        assert len(b.calls)==1
    asyncio.run(run())


def test_control_plus_disclosure_preserves_both_intents(actor):
    async def run():
        b=actor
        await talk(b,"我在忙")
        assert b.s["busy"]
        b.lines=["刚才出什么事了？","我有点惦记你。"]
        assert await talk(b,"我忙完了，但今天心里很难受。")=="刚才出什么事了？"
        assert not b.s["busy"] and "本轮分寸" in b.calls[-1][0]
        await talk(b,"我想静静")
        assert b.s["quiet"]
        await talk(b,"现在陪我聊聊吧。")
        assert not b.s["quiet"] and b.history(1)[0]["text"]=="我有点惦记你。"
    asyncio.run(run())


@pytest.mark.parametrize("words",[
    "我都这么累了，你也不陪我聊天","他不陪我聊，我很难过。","你为什么不想和我继续聊？",
    "你忙完了吗？","她说她已经忙完了。","我其实不想和你聊考试。","你不可以说话。",
])
def test_ambiguous_or_negative_language_does_not_enable_conversation(words):
    from digitalhuman.language import direct_mode,invitation
    assert direct_mode(words) is None
    assert not invitation(words)

def test_multiple_distinct_unanswered_exchanges_can_sting_but_never_lower_trust(actor):
    async def run():
        b=actor
        for i,(user,line) in enumerate([("我在看很久以前的老照片。","照片背后写的是谁的名字？"),
                ("我记得小时候那扇落地窗。","是在这扇窗户旁边发生的？"),
                ("我找到一本日记。","第一页写了什么呀？")]):
            b.lines=[line]+(["那张照片像是有年头了。"] if not i else [])
            await talk(b,user)
            before=b.s["mood"]["trust"]
            if not i:
                b.advance(16)
                assert b.thinking
                await b.thinking
                finish(b)
            b.advance(94)
            assert not b.speaking and not b.thinking and not b.rhythm.waiting
            assert b.s["mood"]["trust"]==before
            assert "失落" in b.snapshot()["psyche"]["feelings"]
            if i==1:
                assert "难过" in b.snapshot()["psyche"]["feelings"]
            if i==2:
                assert "生气" in b.snapshot()["psyche"]["feelings"]
            b.advance(3,False)
        assert len(b.calls)==4 and all(m["source"]!="checkin" for m in b.history())
        b.lines=["好，快去吧。"]
        await talk(b,"不好意思，刚才在忙，电话还没挂。")
        assert not b.rhythm.unanswered
        assert "数字人当时的心情" not in b.calls[-1][0].get("停过一阵又说话了",{})
    asyncio.run(run())


@pytest.mark.parametrize("spoken",["","我听着。"])
def test_a_story_can_be_left_hanging_even_after_a_gesture(actor,spoken):
    async def run():
        b=actor
        b.lines=[choice(spoken,moment={"continuation":"有下文","felt":{"期待":.68},"aims":{"了解":.75}}),
                 "你往回看，是看见谁啦？","原来是以前的同学！"]
        await talk(b,"今天下了公交我往回看，没想到……")
        assert b.followup and b.followup["gap"]=="有下文"
        assert 4<=b.followup["wait"]<13
        b.advance(3.8)
        assert len(b.calls)==1
        b.advance(11)
        assert b.thinking
        await b.thinking
        assert b.history(1)[0]["source"]=="gap"
        info=b.calls[-1][0]["没聊完的停顿"]
        assert info["沉默的原因"]=="不知道" and info["刚才数字人只做了动作"]==bool(not spoken)
        finish(b)
        b.advance(70)
        assert not b.thinking and not b.speaking and not b.rhythm.waiting
        assert len(b.calls)==2
        b.advance(6,False)
        await talk(b,"是同学。刚才是我在找照片。")
        back=b.calls[-1][0]["停过一阵又说话了"]
        assert back["停顿的感觉"]=="已经等了好一会儿" and "秒" not in str(back)
        assert b.rhythm.returned["seconds"]>=85 and "不知道" not in b.history(1)[0]["text"]
        assert not b.followup and not b.rhythm.waiting
        assert "continuation" not in str(b.store.get())
    asyncio.run(run())


@pytest.mark.parametrize("what",["在写","语音","回来","免打扰","离开","只听","清除","不记忆"])
def test_no_pursuit_outside_an_available_turn(actor,what):
    async def run():
        b=actor
        b.lines=[choice("诶，讲讲。",moment={"continuation":"有下文"}),"后来呢？"]
        await talk(b,"我刚才遇见一个人，结果……")
        assert b.followup and b.rhythm.waiting
        b.advance(14,False)
        if what=="在写":
            b.composing()
        elif what=="语音":
            b.floor(True)
        elif what=="回来":
            await talk(b,"是我小学同学。")
        elif what=="免打扰":
            b.observe(Observation(kind="quiet",value="on",source="control"))
        elif what=="离开":
            b.unsubscribe(b.screen_event)
        elif what=="只听":
            await talk(b,"先听我讲完，别打断我。")
        elif what=="清除":
            b.store.hide_exchange(b.history(2)[0]["id"])
        else:
            b.settings(Setting(retain=False))
        count=len(b.calls)
        b.tick()
        assert not b.thinking and len(b.calls)==count
    asyncio.run(run())


def test_an_exception_in_one_tick_does_not_kill_the_next(actor):
    async def run():
        b=actor
        actual=b.tick
        ready=asyncio.Event()
        seen=[]
        def fail_once():
            seen.append(b.tick_fault)
            if len(seen)==1:
                raise TypeError("invalid item in simulated check-in")
            actual()
            ready.set()
        b.tick=fail_once
        clock=asyncio.create_task(b.run())
        try:
            await asyncio.wait_for(ready.wait(),3)
            assert seen[1]==dict(kind="TypeError",count=1,delay=1)
            assert b.snapshot()["clock_fault"] is None
            assert not clock.done()
        finally:
            clock.cancel()
            with pytest.raises(asyncio.CancelledError):
                await clock
    asyncio.run(run())

def test_hesitation_is_not_a_request_for_the_solution(actor):
    async def run():
        b=actor
        b.lines=[choice("我听着。",moment={"continuation":"有下文"}),"是有点担心我会怎么想吗？"]
        await talk(b,"我有件事想跟你讲，就是不知道该怎么说。")
        assert not b.attention.stance and b.followup["gap"]=="有顾虑" and not b.rhythm.waiting
        b.advance(25)
        await b.thinking
        finish(b)
        assert b.history(1)[0]["source"]=="gap"
        await talk(b,"我要怎么跟室友商量？你帮我想一想。")
        assert b.attention.stance=="一起想办法"
    asyncio.run(run())


def test_pace_history_changes_expectation_without_learning_intent_from_silence():
    from digitalhuman.social import Rhythm
    from digitalhuman.threads import Moment
    def gap(seconds):
        rhythm=Rhythm()
        rhythm.receive(100,"我遇到了一个人。",1)
        rhythm.finish(103)
        rhythm.receive(103+seconds,"你猜怎么着？",1)
        signal=rhythm.expectation("你猜怎么着？","",Moment(continuation="吊胃口"),speech=False,jitter=1)
        rhythm.notice_gap(dict(**signal,start=110),150)
        rhythm.receive(186,"我刚在找东西。",1)
        assert rhythm.returned["seconds"]==76 and rhythm.reply_gap==seconds
        return signal["wait"]
    assert gap(4)<gap(16)

def test_delivered_promise_to_wait_prevents_late_checkin(actor):
    async def run():
        b=actor
        b.lines=["太突然了吧？怎么回事呀？","我不催你，你慢慢想。"]
        await talk(b,"我居然把照片扔掉了。")
        assert b.rhythm.waiting
        b.advance(17)
        await b.thinking
        assert b.rhythm.waiting
        finish(b)
        assert not b.rhythm.waiting
        b.advance(89)
        assert len(b.calls)==2 and not b.thinking
    asyncio.run(run())

@pytest.mark.parametrize("text",[
    "我只是想知道你听到它时会有什么感觉。","我只是想听你说自己的看法。",
    "你为什么不想聊你在哪里上的大学？","他说他不想聊天。","你只要听到下雨就会开心吗？"])
def test_a_question_about_her_does_not_disable_pursuit_for_the_next_story(actor,text):
    async def run():
        b=actor
        b.lines=["心里有点空。","嗯……","背面有什么？"]
        await talk(b,text)
        assert not b.attention.stance and not b.rhythm.departing
        b.advance(6,False)
        await talk(b,"对了，今天旧书里掉出了一张照片，然后……")
        assert b.followup and b.followup["gap"]=="有下文"
        b.advance(20)
        await b.thinking
        assert b.history(1)[0]["source"]=="gap"
    asyncio.run(run())

def test_rethinking_the_same_forced_choice_cannot_create_an_action(actor):
    async def run():
        b=actor
        b.lines=["听起来是轻的，还是重的？",
                 choice("难过是因为朋友，还是因为工作？",moment={"felt":{"心疼":.77},"aims":{"倾听":.77}}),
                 choice("最难受的是哪一下？",later="phone",moment={"felt":{"生气":1.}})]
        await talk(b,"比较一下两种声音，这段声音让我想到下雨。")
        b.advance(5,False)
        heard=await talk(b,"我刚才忽然有些难过。")
        assert heard=="最难受的是哪一下？"
        assert "本轮措辞" in b.calls[-1][0]
        assert b.s["_feelings"][0]["felt"]=={"心疼":.77}
        assert not b.s.get("_inclination",{}).get("op")
    asyncio.run(run())


def test_real_comparisons_and_games_can_keep_their_options():
    from digitalhuman import dialogue,grounding
    assert not dialogue.uninvited_options("你猜呢","坐车还是走路？")
    assert not dialogue.uninvited_options("比较一下两条路线","要走路还是坐船？")
    assert dialogue.uninvited_options("我心里其实有点空。","有点难过还是不知所措？")
    assert dialogue.uninvited_options("他们都说，还是最开始那稿好。","你是高兴还是失望？")
    assert not dialogue.uninvited_options("我想问，喝茶还是咖啡","只剩红茶还是绿茶也有？")
    assert not dialogue.invites_options("我还是觉得不舒服")
    assert not dialogue.invites_options("你还是没到吗？")
    s=mind.initial(100)
    for line in ("我这儿谱子还没写完呢。","我这边正写着东西。","我这儿第三小节卡住了。"):
        assert grounding.problem(line,s,101,"怎么啦",True)
    assert not grounding.problem("要是我在写歌，大概会先写这儿。",s,101,"如果呢",True)

def test_a_question_also_carries_what_the_speaker_left_unsaid(actor):
    async def run():
        b=actor
        b.lines=[choice("你翻到哪张啦？",moment={"continuation":"吊胃口"}),
                 "", "我还惦记着那张照片呢。","原来是你的毕业照啊。",
                 choice("你又看见谁了？",moment={"continuation":"有下文"}),"是去年的那位吗？"]
        await talk(b,"旧相册最后一页，没想到……")
        b.advance(23)
        await b.thinking
        first=b.calls[-1][0]
        assert first["问完的停顿"]["数字人已经问过"]==["你翻到哪张啦？"]
        clue=first["没聊完的停顿"]
        assert clue["当时的印象"]=="吊胃口" and not clue["最近也有话停在半途"]
        assert "秒" not in str(clue)
        b.advance(55)
        await b.thinking
        second=b.calls[-1][0]
        assert "等了一会儿" in second and "秒" not in str(second["等了一会儿"])
        assert second["没聊完的停顿"]["当时的印象"]=="吊胃口"
        finish(b)
        b.advance(4,False)
        await talk(b,"我刚去拿相册了。是我的毕业照。")
        assert b.calls[-1][0]["停过一阵又说话了"]["沉默的原因"]=="不知道"
        b.advance(4,False)
        await talk(b,"我再往旁边看，结果……")
        b.advance(24)
        await b.thinking
        clue=b.calls[-1][0]["没聊完的停顿"]
        assert clue["最近也有话停在半途"] and clue["停顿的感觉"]=="比刚才彼此接话慢了不少"
        finish(b)
        await talk(b,"好了，先别打扰我。")
        assert not b.rhythm.recent_gaps and not b.rhythm.returned
    asyncio.run(run())


@pytest.mark.parametrize("moment",[
    {"continuation":"想安静"},{"bids":{"暂不细说":.81,"求关注":.73}},{"aims":{"独处":.83}}])
def test_closing_question_is_not_consent_to_be_pursued(actor,moment):
    async def run():
        b=actor
        b.lines=[choice("有空再说，好吗？",moment=moment)]
        await talk(b,"今天过得太漫长了。")
        assert b.history()[-1]["text"].endswith("？")
        assert not b.followup and not b.rhythm.waiting
        b.advance(24)
        assert not b.thinking
    asyncio.run(run())


def test_other_topic_is_a_bid_to_keep_talking_without_pressing_for_the_reason(actor):
    async def run():
        b=actor
        b.lines=["怎么这么没精神啊？",choice("我有点好奇天上的云。",moment={"interest":"缘由"}),
                 "哎呀，后来呢？"]
        await talk(b,"我今天不太高兴。")
        await talk(b,"累死我了，不想聊这个，陪我说点别的吧。")
        situation=b.calls[-1][0]
        assert "换个话头" in situation and not b.rhythm.departing
        assert all(k not in situation for k in ("本轮分寸","此刻想靠近的地方","之前惦记的事"))
        assert not b.followup and not b.rhythm.waiting and not b.s.get("_openings")
        await talk(b,"说到这个，我跟你讲，结果……")
        assert b.followup and not b.rhythm.departing
    asyncio.run(run())


def test_promising_to_wait_for_a_delicate_story_applies_after_delivery(actor):
    async def run():
        b=actor
        b.lines=[choice("嗯，等你想好从哪儿开口了再说。",moment={"continuation":"有下文"})]
        await talk(b,"我有一件事想说，可是不知道该怎么说。")
        assert not b.followup and not b.rhythm.waiting
        b.advance(67)
        assert not b.thinking
    asyncio.run(run())

@pytest.mark.parametrize("text",[
    "门卫居然还记得我。","你猜，门卫还记得我吗？","我昨天去看他，他还记得我的名字呢。",
    "她说：“你还记得我吗？”","他居然还记得我喜欢喝什么。","我还记得我第一次来这里。",
    "我昨天遇到了几个老同学。","我不知道发生了什么。","我昨天挺累的，你还好吗？"])
def test_other_people_remembering_the_narrator_stays_a_story(actor,text):
    async def run():
        b=actor
        b.lines=[choice("后来呢？",moment={"continuation":"有下文"})]
        assert await talk(b,text)=="后来呢？"
        assert len(b.calls)==1 and b.history(1)[0]["source"]=="model"
        if text.startswith("门卫"):
            assert b.followup and b.rhythm.waiting
    asyncio.run(run())


@pytest.mark.parametrize("text",[
    "数字人，你还记得我上次带了什么吗？","还记得我在哪儿读书吗","我昨天几点入睡？",
    "我说的那条路，你还记得叫什么吗？","还记得我的生日吗？",
    "我昨天告诉你了，现在你还记得吗？","他记得我的名字，那你还记得我叫什么吗？"])
def test_a_real_request_can_still_check_firsthand_memory(text):
    from digitalhuman.language import personal_question
    assert personal_question(text)

def test_waiting_feelings_reach_face_voice_and_next_turn_without_marking_the_user(actor):
    async def run():
        b=actor
        b.lines=["你翻过来的时候看见什么了？",
                 choice("嘿，这么会吊胃口。",moment={"feeling":"好奇","felt":{"期待":.86,"好笑":.64},
                     "aims":{"了解":.72,"玩闹":.59},"agency":"对方","possible":"也许故意晾着我"}),
                 choice("哦，刚才去拿快递了。",moment={"felt":{"安心":.72}})]
        await talk(b,"我翻到最后一张，结果……")
        trust=b.s["mood"]["trust"]
        b.advance(15)
        await b.thinking
        shot=b.snapshot()
        action=next(row for row in shot["actions"] if row["id"]==b.speaking)
        assert shot["psyche"]["feelings"]["期待"]>.8 and shot["psyche"]["feelings"]["好笑"]>.6
        assert shot["emotion"]["shade"]==action["args"]["delivery"]["shade"]=="期待"
        assert action["args"]["delivery"]["color"]=="试探"
        assert b.s["mood"]["trust"]==trust and not shot["affect"].get("tension")
        assert "也许故意" not in str(shot) and not b.store.rows("SELECT id FROM affect_event WHERE cue='appraisal'")
        assert "_feelings" not in b.store.get() and b.s["_feelings"][0]["agency"]=="未知"
        assert "期待" not in mind.feelings(b.s,b.clock()+96)["feelings"]
        finish(b)
        b.advance(6,False)
        await talk(b,"我只是拿个快递，就在门口。")
        assert "期待" in b.calls[-1][0]["数字人的性格与余绪"]["交织的感受"]
        assert "期待" not in b.snapshot()["psyche"]["feelings"]
        assert "安心" in b.snapshot()["psyche"]["feelings"]
        assert len(b.store.rows("SELECT id FROM affect_event WHERE cue='appraisal'"))==1
    asyncio.run(run())


def test_second_thought_tracks_actual_pace_and_patience_not_a_single_floor():
    from digitalhuman.social import Rhythm
    r=Rhythm()
    fresh=r.wait_for_answer(4,1)
    r.reply_gap=3
    fast=r.wait_for_answer(4,1)
    reflective=r.wait_for_answer(12,1)
    r.reply_gap=19
    slow=r.wait_for_answer(12,1)
    assert fast<fresh and 30<=fast<reflective<slow<=100

def test_spoken_critique_does_not_mistake_literal_calls_for_dialogue_management():
    assert rapport.backstage("我在这边猜了半天，你倒好，一句话都不接。")
    assert rapport.backstage("你这句“必须”，我可不接哦。")
    assert not rapport.backstage("我可不接哦。","等会儿有个电话。")
    assert not rapport.backstage("你这句我不接哦。","传球的时候你要接球吗？")
    assert not rapport.backstage("我不接这个单子。")


@pytest.mark.parametrize("line",[
    "我接住你的委屈了。","我好像没接住。","别指望我又哄你。","你这词儿，我认。",
    "这个我认一半。","不是你的问题，而是我的问题。","你先给个提示，我再猜。",
    "你先说你的。我听完再告诉你。","你倒好，半天没声。","你可倒好，丢下我跑了。",
    "先说清楚，我再决定要不要认。","不过你一直没接，我就有点好奇。",
    "嘴硬这点我认，不过不是全认。","嗯，这一点我认。","行，我认一半。","一半我认，另一半不太像。",
])
def test_stiff_speech_gets_an_editing_cue(line):
    assert rapport.wording(line)


@pytest.mark.parametrize("message,line",[
    ("钥匙扔给你哦。","我怕接不住。"),("他说让你接球。","我会接住的。"),
    ("那个人手一滑呢？","我伸手接住了杯子。"),("你看的书叫什么？","《别指望》啊。"),
    ("谁先开口？","你先说，我再讲。"),("咱俩怎么分工？","你先弹，我再唱。"),
    ("我给你打了个电话。","嗯，你一直没接。"),("轮流读吧。","先讲你的，我再讲。"),
    ("你原样重复一次。","你倒好，别指望我再说。"),("这个词怎么读？","这个词我认识。"),
    ("杯子呢？","我给你倒好水了。"),("她说的是“别指望”吗？","她说的是“别指望”。"),
    ("我弄错了吗？","这一点我认为你没弄错。"),("还看得懂吗？","这几个字我认识。"),
    ("你说的那个人呢？","这点我认同。"),("谁来出这笔钱？","那笔钱我认一半。"),
    ("那你还想听么？","我还是想听，你继续呀。"),("怎么样？","你今天怎么这么烦人啊！")
])
def test_direct_feeling_literal_actions_quotes_and_cooperation_stay(message,line):
    assert not rapport.wording(line,message)
    assert not rapport.backstage(line,message)


@pytest.mark.parametrize("modality",["text","speech"])
def test_wording_is_revised_before_history_and_playback_not_the_mood(actor,modality):
    async def run():
        b=actor
        initial=choice("别指望我每回都哄你！",moment={"felt":{"生气":.8},"aims":{"拒绝":.9}},
                       stress="指望",linger="你",pause_before="每回",resume="轻",color="冷")
        b.lines=[initial,choice("我也有脾气啊！",moment={"felt":{"高兴":.8}},later="phone",when="现在",enact="phone")]
        heard=await talk(b,"你还真生气啦？",modality)
        assert heard=="我也有脾气啊！" and len(b.calls)==2
        assert b.calls[-1][0]["待改的原句"]=="别指望我每回都哄你！"
        assert "当前实况" not in b.calls[-1][0] and "相处经验，挑适合这一刻的用" not in b.calls[-1][0]
        assert b.harness.history[0]["expression"]==["natural-talk","humanizer-zh"]
        assert initial.color=="冷" and not any((initial.linger,initial.stress,initial.pause_before,initial.resume))
        assert not initial.later and not initial.enact and not initial.when
        assert b.s["_feelings"][0]["felt"]=={"生气":.8}
        assert "别指望" not in str(b.history()) and "别指望" not in str(b.store.actions())
    asyncio.run(run())


def test_contact_can_change_its_words_without_a_new_message(actor):
    async def run():
        b=actor
        b.lines=["你倒好，一声不响的。在忙吗？","在忙吗？"]
        b.advance(49,False)
        b.s["last_activity"]=b.clock()
        b.tick()
        await b.thinking
        assert [active for _,active in b.calls]==[True,True]
        assert b.history()[-1]["source"]=="contact"
        assert b.history()[-1]["text"]=="在忙吗？"
        finish(b)
    asyncio.run(run())


@pytest.mark.parametrize("wrong",["刚才那可是第4次。","刚刚我刷完半页了。","别指望我了。",""])
def test_edit_cannot_change_counts_make_claims_or_trigger_another_edit(actor,wrong):
    async def run():
        draft="第3次了，别指望我还笑得出来。"
        actor.lines=[draft,wrong]
        assert await talk(actor,"我再逗你一次。")==draft
        assert len(actor.calls)==2 and actor.harness.history[0]["edit"]=="沿用原话"
    asyncio.run(run())


def test_open_question_is_different_from_confirming_a_negation():
    from digitalhuman import dialogue,social
    assert not dialogue.offers_alternatives("你还是没吃饭吗？")
    assert social.PAUSE_REQUEST.search("我要开会了，先别找我。")
    assert not social.PAUSE_REQUEST.search("你先别找我手机了。")


def test_rare_style_example_is_not_a_memory_or_a_reply(actor,monkeypatch):
    async def run():
        b=actor
        b.s["relationship_turns"]=10
        monkeypatch.setattr("digitalhuman.trends.random",lambda:0.)
        monkeypatch.setattr("digitalhuman.harness.choice",lambda ids:ids[0])
        from digitalhuman import library
        example=library.joke_examples()[0]
        b.lines=[example[1],"那你看清楚写的什么了吗？","等你说。"]
        msg="哈哈，刚才闹了个乌龙，我把书拿反了。"
        assert await talk(b,msg)=="那你看清楚写的什么了吗？"
        assert b.calls[0][0]["玩笑示例，仅供体会"]==example
        assert "玩笑示例，仅供体会" not in b.calls[1][0]
        assert "sideways-joke" in b.harness.history[0]["skills"]
        assert not any(t in str(b.history()) or t in str(b.store.get()) for t in example)
        assert b.store.get()["phone"]["banter"]["turn"]==b.s["relationship_turns"]
        b.advance(7,False)
        await talk(b,"哈哈哈哈，刚才看了半天才反应过来。")
        assert not b.calls[-1][0].get("玩笑示例，仅供体会")
    asyncio.run(run())


def test_someone_wondering_what_to_say_is_not_requesting_a_memory(actor):
    from digitalhuman.language import personal_question
    msg="我哥说他不准备去外地了，我还没想好怎么回。"
    assert not personal_question(msg)
    assert not personal_question("我妈明天就来了，我还在想怎么跟她讲。")
    assert personal_question("你还记得我哥上次说要去哪儿吗？")
    actor.lines=["你对他留下这事怎么想？"]
    assert asyncio.run(talk(actor,msg))=="你对他留下这事怎么想？"


def test_single_sentence_edit_cannot_lose_a_concrete_follow_up(actor):
    first="我想接住你所有的委屈。"
    question="今天谁骂你了？"
    actor.lines=[first+question,"我有点心疼你。"]
    assert asyncio.run(talk(actor,"今天真的很委屈。"))=="我有点心疼你。"+question
    assert actor.calls[-1][0]["待改的原句"]==first
    assert actor.calls[-1][0]["前后句已经定了，避免重复用词，不要输出这两段"]["后面"]==question


def test_choose_the_wording_that_repeats_less_of_the_next_sentence(actor):
    from digitalhuman.cognition import Wording
    end="刚刚确实有点不好意思。"
    actor.lines=["别指望我当时就能松口。"+end,
                 Wording(say="当时我确实有点不服气，嘴上没松口。",shorter="当时我有点不服气，就没松口。")]
    assert asyncio.run(talk(actor,"你可真嘴硬。"))=="当时我有点不服气，就没松口。"+end
    assert len(actor.calls)==2


def test_both_ways_of_rewording_keep_original_question_and_intent(actor):
    from digitalhuman.cognition import Wording
    actor.lines=["只许说对？你先说完，我再决定跟不跟你争。",
                 Wording(say="你先讲，我再说。",shorter="我得听完才知道同不同意啊。")]
    assert asyncio.run(talk(actor,"只许说我对，别跟我争。"))=="只许说对？我得听完才知道同不同意啊。"
    assert len(actor.calls)==2


def test_speech_action_preserves_the_speaking_attitude_not_just_the_mood(actor):
    async def run():
        actor.lines=[choice("你可真准时啊。",color="讽刺",force=.84,stress="准时",
                      moment={"feeling":"无语","felt":{"无语":.74,"嫌弃":.43},"aims":{"玩闹":.35}})]
        await talk(actor,"我晚了半个小时，还算准时吧？","speech")
        spoken=next(a["args"]["delivery"] for a in reversed(actor.store.actions()) if a["kind"]=="speak")
        assert spoken["color"]=="反讽" and spoken["nuance"]["force"]==.84
        assert spoken["accent"]==3 and spoken["shade"]=="无语"
    asyncio.run(run())


def test_opinions_keep_the_reason_and_the_direction_of_disagreement(actor):
    from digitalhuman import style_trials,colloquial
    line="我又想了一下。我更认橘本来就垫在底下，红走了它才露出来，红变成橘，我不认。"
    assert rapport.wording(line) and style_trials.detect("冲着你来的",line)=="套话"
    proposed="橘本来就垫在底下，红一走就露出来了。说是红变成橘，我不太信。"
    actor.lines=[line,proposed]
    edited=asyncio.run(talk(actor,"冲着你来的"))
    assert edited==proposed and not rapport.wording(edited)
    assert actor.calls[-1][0]["待改的原句"]==line
    assert rapport.verdict("这个解释我不认。") and rapport.verdict("我更认第二种。")
    for literal in ("我不认识他。","我不认同这个观点。","我认真想过。","我更认可你说的那个方案。","我不认路。","这笔账我不认。","你原话是“我不认”。"):
        assert not rapport.verdict(literal)
    assert not rapport.verdict("我不认。","请你照着原话念。")
    assert all(v["total"]>100 for v in colloquial.table().values())
    examples=["我还是不太信。","我完全相信。"]
    assert colloquial.prefer("你相信吗？",examples)==examples


def test_engaged_unanswered_overture_cannot_be_renewed_by_six_minute_clock(actor):
    async def run():
        b=actor
        b.lines=["今天我倒想出去走走。","晚上想听什么？","再说得细一点，雨滴也有快慢。"]
        await talk(b,"我想去散步。")
        b.advance(250)
        assert b.thinking
        await b.thinking
        finish(b)
        assert b.s["topics"] and b.engaged
        baseline=len(b.calls)
        b.followup=b.rhythm.waiting=None
        for more in (361,377,901,1800):
            b.advance(more,False)
            assert not b._reach_out(b.clock())
            assert not b._chat_ready(b.clock(),"contact")
            assert len(b.calls)==baseline
        await talk(b,"我回来啦。")
        assert not b.s["topics"]
    asyncio.run(run())


def test_repeating_curiosity_can_be_left_as_an_expression():
    from digitalhuman import social
    hist=[dict(role="user",text="刚拿了快递，到了楼梯口，没想到……"),
          dict(role="assistant",text="你这一半话把我好奇心勾起来了。碰到什么了？")]
    assert social.unprompted_continuation(hist,"我这儿先替你想了一轮，越想越离谱，好奇心都快悬在半空了。",contact=False)
    for line in ("我好奇，快递盒上写谁的名字？","我倒想知道楼梯口那个声响。","会不会是上回那只猫？"):
        assert not social.unprompted_continuation(hist,line,contact=False)
    assert social.unprompted_continuation(hist,"再说细一点，字得合着节拍才行。")
    hist.append(dict(role="user",text="接着说啊。"))
    assert not social.unprompted_continuation(hist,"我还真挺好奇的。")


@pytest.mark.parametrize("line",[
    "你这一夸，我倒不会接了。","哎呀，都不知道该怎么接啦！","这话我接不下去了。",
    "这下我有点接不上。","你这么一说，我真不知道咋接了…","夸得我都不太会接了。",
])
def test_elliptical_chat_commentary_is_caught_in_speech_and_review(line):
    from digitalhuman import style_trials
    text="你太可爱了"
    assert rapport.backstage(line,text) and rapport.wording(line,text)
    assert style_trials.detect(text,line)=="套话"


@pytest.mark.parametrize("text,line",[
    ("她又来电话了吗？","我没接啊。"), ("你打排球吗？","这种球我不会接。"),
    ("这个插头呢？","我不敢接。"), ("你能去接他吗？","今天我没法接了。"),
    ("我们来接龙。","接不上了。"), ("你接着唱吧。","我接着唱。"),
    ("你照读一遍","我倒不会接了。"), ("她说什么？","她说“我不会接了”。"),
    ("今天的夸奖呢？","我不会接受这个条件。"),("你要去哪儿？","去接个电话。"),
])
def test_ellipsis_is_preserved_when_there_is_something_to_catch(text,line):
    assert not rapport.backstage(line,text)
    assert not rapport.wording(line,text)


def test_compliment_is_a_social_moment_and_not_an_invitation_to_lecture(actor):
    from digitalhuman import social
    assert mind.signal("你太可爱了")=="praise"
    assert mind.signal("你家的猫太可爱了")!="praise"
    assert mind.signal("我没说你太可爱了")!="praise"
    history=[dict(role="user",text="你太可爱了"),dict(role="assistant",text="可爱什么呀。")]
    lecture="我刚琢磨出一点：“念”字单唱没毛病，一进旋律就得先把咬字那股劲松掉，不然听着像念稿。"
    assert social.unprompted_continuation(history,lecture)
    assert not social.unprompted_continuation(history,"你今天怎么这么会夸人呀？")
    assert not social.unprompted_continuation(history,"刚才那一下真把我逗乐了。")
    actor.lines=["可爱什么呀。你这一夸，我倒不会接了。","啊，脸都有点热了。"]
    assert asyncio.run(talk(actor,"你太可爱了"))=="可爱什么呀。啊，脸都有点热了。"
    assert "不会接" not in str(actor.store.actions()) and "不会接" not in str(actor.history())


def test_bad_edit_drops_only_the_chat_aside(actor):
    actor.lines=["嘿嘿，有点开心。你这一夸，我倒不会接了。","我不知道怎么接。"]
    assert asyncio.run(talk(actor,"你也太可爱了吧！","speech"))=="嘿嘿，有点开心。"


def test_compliment_can_keep_her_feeling_without_announcing_acceptance(actor):
    actor.lines=["哎呀，有点不好意思了。行，这句我收下。","你这句，我认。"]
    assert asyncio.run(talk(actor,"你太可爱啦"))=="哎呀，有点不好意思了。"


@pytest.mark.parametrize("earlier,current,feeling,surprise,air",[
    ("你凶我？","你长得这么美","害羞",.93,"gasp"),
    ("你凶我？","你长得这么美","生气",.16,""),
    ("你凶我？","你长得这么美","平静",.05,""),
    ("我今天很难过。","我搞错了，居然录取了！","欣喜",.92,"gasp"),
    ("我被录取了！","可我家猫走丢了。","担心",.9,"gasp"),
    ("我今天很开心。","我在写小说，她说“我好难过”。","好奇",.12,""),
    ("怎么你也嫌我烦","我开玩笑的","委屈",.48,"nose"),
])
def test_model_driven_change_while_answer_is_pending(actor,monkeypatch,earlier,current,feeling,surprise,air):
    from digitalhuman.harness import Harness
    monkeypatch.setattr(Harness,"official",property(lambda self:True))
    async def run():
        b=actor
        b.voice_clients.add(b.screen_event)
        b.screens.add(b.screen_event)
        b.record("user",earlier,"text")
        b.advance(120,False)
        b.record("user",current,"text")
        async def infer(messages,**options):
            data=json.loads(messages[1]["content"])
            assert data["这次听到"]==current and data["刚才的原话与时间感"][-1]==["对方",earlier,"隔了几分钟"]
            assert "情绪转折" not in data
            return {"now":dict(say="",feeling=feeling,strength=.72,surprise=surprise,air=air)}
        b.model.api.complete=infer
        b.phase="thinking"
        b.thinking=asyncio.current_task()
        try:
            b.first_voice.prepare(b.generation,current,b.history(),{})
            await b.first_voice.task
            assert not b.first_voice.line and not b._murmur("嗯")
            assert (b.snapshot()["emotion"]["name"]=="惊讶")==bool(surprise>.65)
            if surprise>.65:
                assert b.s["response"]["shift"]==feeling
                assert 0 < mind.feelings(b.s,b.clock())["feelings"]["惊讶"]<=1
            b.advance(8,False)
            assert b.snapshot()["emotion"]["name"]!="惊讶"
            assert sum(a["kind"]=="breath" for a in b.store.actions())==bool(air)
            assert not any(a["kind"]=="murmur" for a in b.store.actions())
        finally:
            b.first_voice.cancel()
            b.thinking=None
    asyncio.run(run())


def test_prompt_uses_recent_speaking_habits_without_copying_input_or_unheard_lines():
    earlier=[dict(role="user",text="你有什么感觉？"),dict(role="assistant",text="嗯，我有点困了。你呢？")]*2
    hint=rapport.habits(earlier)
    assert "先垫个音" in hint and "末尾又问对方" in hint
    assert "我有点困了" not in hint and "你有什么感觉" not in hint
    for flag in [dict(source="interrupted"),dict(background=True),dict(source="song_ready")]:
        assert not rapport.habits([dict(m,**flag) for m in earlier])


def test_praise_does_not_turn_a_previous_joke_into_an_obligation(actor):
    async def run():
        b=actor
        b.lines=["哪儿好笑？",choice("这下我还真想笑了。",moment={"interest":"缘由","feeling":"害羞"})]
        await talk(b,"你今天有点好笑。")
        await talk(b,"你太可爱了。")
        scene=b.calls[-1][0]
        assert "一起讨论" not in scene and "之前惦记的事" not in scene
        assert not b.followup and not b.s.get("_openings")
    asyncio.run(run())


def test_one_question_has_one_copy_in_the_response_prompt(actor):
    async def run():
        b=actor
        # Use the actual prompt builder and a synthetic response.
        from digitalhuman.cognition import Cognition
        async def generate(messages,**kw):
            assert messages[1]["content"].count("为什么选了这张？")==1
            return dict(say="那张确实有意思。",look="user",gesture="listen",appraisal="neutral",next="listen",
                        moment={"understood":[1],"feeling":"好奇"})
        model=Cognition(Config(token="unit-test-fixture"))
        model.api.complete=generate
        prev="为什么选了这张？"
        rows=[dict(role="assistant",text=prev),dict(role="user",text="我想留着那张模糊的。")]
        scene={"模式":"对话","眼下还在聊":{"原话顺序":[{"谁":"我","说":prev}]},
               "之前惦记的事":{"1":{"数字人上一句已问":[prev]}}}
        result=await model.decide(rows,json.dumps(scene,ensure_ascii=False))
        assert result and result.say and result.moment.understood==[1]
        await model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("line",["我是真不知道该接哪个。","刚才那些话我先不接了。","你这弯拐得我措手不及。","话题转得倒快。"])
def test_return_of_mechanical_commentary_is_reviewed(line):
    assert rapport.wording(line,"你长得这么美")


def test_editor_cannot_shift_an_observation_about_the_listener_to_the_speaker(actor):
    from digitalhuman.cognition import Wording
    draft="我刚才口气确实重了，可你一个字不接。"
    option="刚才我说重了。可你一直没出声啊。"
    actor.lines=[draft,Wording(say="我刚才口气确实重了，这会儿心里挺乱的。",shorter=option)]
    assert asyncio.run(talk(actor,"你凶我？"))==option
    assert "他的沉默" in actor.calls[1][0]["本轮措辞"]


def test_edited_label_on_its_own_does_not_crowd_out_the_feeling(actor):
    assert rapport.wording("那这个别扭我认了。","嘴硬。")
    assert not rapport.wording("这个责任我认了。","到底是谁的责任？")
    actor.lines=["行，这个我认一半。我也有点不甘心。",""]
    assert asyncio.run(talk(actor,"你就是在跟我较劲。"))=="我也有点不甘心。"


def test_social_aside_keeps_the_change_of_feeling_and_only_what_has_been_spoken():
    from digitalhuman.cognition import social_aside
    history=[dict(说话人="数字人",原话="刚刚是我有点急。")]
    opening="你这是在哄我呀？"
    context={"自己的感受":"还有点生气","当面语音":{"发声跨度秒":.9},"当前实况":{"任意工具":"房里有茶水台"}}
    for turn in ("你真美啊。","你凶我？"):
        messages=social_aside(context,turn,history,"听听他的话。",opening)
        data=messages[1]["content"]
        assert "刚刚是我有点急。" in data and "生气" in data and "发声跨度" in data
        assert data.count(opening)==1 and "茶水台" not in data and data.count(turn)==1
    assert not social_aside(context,"你太可爱了，能帮我查个东西吗？",history,"","")
    for detail in ("这次的附件","可亲自去做","可选择清唱","手上的手机","本轮措辞","这次互动"):
        assert not social_aside({**context,detail:"test"},"你太可爱了",history,"","")


@pytest.mark.parametrize("word",[
    "那比“所以你”好接多了，我刚还以为有事。","这题问得可真大。","这么突然，像要考我似的。"
])
def test_commentary_about_answering_is_flagged_but_not_a_literal_action(word):
    assert rapport.wording(word,"我说的是随你。")
    assert not rapport.wording("你说得对，这种球好接多了。","刚刚接发球怎么站？")


def test_private_review_is_distinct_from_genuinely_new_information():
    from digitalhuman import social
    for line in ("刚那句说快了。","刚说完才觉出哪儿怪。","我那两句安慰现在听着有点多余。"):
        assert social.self_commentary(line)
    for line in ("那场考试的通知有消息了吗？","我还是有点担心你。","那你还想听哪段？"):
        assert not social.self_commentary(line)


@pytest.mark.parametrize("line,text,remain",[
    ("你这一夸，我倒不会接了。我还在害羞呢。","你太可爱了","我还在害羞呢。"),
    ("嘴硬啊，这词我认。刚刚确实有点不好意思。","你可真嘴硬。","刚刚确实有点不好意思。"),
    ("我还在生气呢。你这弯拐得我措手不及。","你长得这么美","我还在生气呢。")
])
def test_no_second_inference_to_remove_a_separate_aside(actor,line,text,remain):
    actor.lines=[line]
    assert asyncio.run(talk(actor,text))==remain and len(actor.calls)==1


def test_preserve_meaning_when_eliding_a_sentence_would_change_the_response():
    for intro,rest in [("这个问题问得好，明天我会提醒你。","我还在想第二件事。"),
                       ("你这一夸，我倒不会接了。","所以才有点开心。"),
                       ("嘴硬啊，这词我认。","嗯。")]:
        assert not rapport.without_aside("",intro,rest,"你太可爱了")


def test_tone_is_retained_but_a_clarified_tease_is_not_a_pending_ask(actor):
    async def run():
        b=actor
        b.lines=[choice("好笑在哪儿，我还挺好奇。",moment={"interest":"玩笑","feeling":"好奇"}),"我刚还以为你笑我呢。"]
        await talk(b,"你今天有点好笑。")
        ref=b.history()[0]["id"]
        assert any(o["ref"]==ref for o in b.s["_openings"])
        b.s["_openings"].append(dict(b.s["_openings"][0],ref=4711,interest="后续"))
        await talk(b,"你太可爱了。")
        assert "话里的关系" in b.calls[-1][0] and "眼下还在聊" not in b.calls[-1][0]
        assert [o["ref"] for o in b.s["_openings"]]==[4711]
        assert b.history()[0]["text"]=="你今天有点好笑。"
    asyncio.run(run())


def test_language_about_social_speed_does_not_hide_concrete_actions():
    assert rapport.wording("你少来，接得倒快。","你长得这么美。")
    assert not rapport.wording("这个球接得真快。","你看比赛吗？")
    assert not rapport.wording("这两段衔接得挺自然。","写得怎么样？")
    assert not rapport.TEASING.fullmatch("我觉得不太好笑。")
    assert not rapport.TEASING.fullmatch("你今天真好笑，别凶我了。")


def test_conditional_care_is_not_an_order_or_binding_emotion():
    assert rapport.perspective("你累了就先去歇一会儿。")
    assert rapport.perspective("你要是饿了，就去吃吧。")
    assert not rapport.perspective("我累了就睡。")
    assert not rapport.perspective("去吧去吧。")
    assert rapport.wording("我就按自己的意思往下接。","我是说随你。")
    assert not rapport.wording("两根线要往下接。","电线的接法呢？")


@pytest.mark.parametrize("text",["你累了就先去歇一会儿。","你累了？","数字人，你是不是也累了？","如果你累了，先去歇歇吧。"])
def test_concern_for_digitalhuman_is_not_misattributed_to_the_visitor(text):
    from digitalhuman import library
    tags=library.events({},text,[])
    assert mind.signal(text) not in ("loss","strain") and "company" not in tags
    assert "request-or-story" not in {s.name for s in library.choose(text,tags)}


@pytest.mark.parametrize("text,tag",[
    ("我好累，想和你聊聊。","strain"),
    ("你让我太累了。","strain"),
    ("我累了，你也歇会儿。","strain"),
    ("我真累了就去躺着。","strain"),
    ("你累了就休息，我今天面试失败了。","loss"),
    ("我好难过，你累了就先去歇一会。","loss"),
])
def test_care_does_not_hide_the_visitors_own_feelings(text,tag):
    assert mind.signal(text)==tag


def test_an_answer_between_two_asides_keeps_its_own_words_and_question(actor):
    middle="上回你说怕黑。我一直想问，后来你换了灯吗？"
    actor.lines=["这问题问得挺大。"+middle+"怎么突然问这个？"]
    assert asyncio.run(talk(actor,"聊点别的吧。"))==middle
    assert len(actor.calls)==1


@pytest.mark.parametrize("mode",["fast","slower","invalid","failed","moderated","cancel"])
def test_slow_social_edit_keeps_one_answer_and_does_not_repeat_the_history(mode,monkeypatch):
    from digitalhuman import cognition
    from digitalhuman.cloud import CloudError, Moderated
    monkeypatch.setattr(cognition,"EDIT_HEAD_START",.009)
    async def run():
        model=cognition.Cognition(Config(token="unit-test-fixture"))
        history=[dict(role="assistant",text="这条上文只交给主改写。"),dict(role="user",text="你真别扭。")]
        original="你先把话讲完，我再决定跟不跟你争。"
        notes={"待改的原句":original,"本轮措辞":rapport.wording(original),"此刻感受":"不服"}
        cue=json.dumps({**notes,"行动意愿":""},ensure_ascii=False)
        main_phrase="我还没想好要不要争，等你讲完吧。"
        alt_phrase="听你讲完，我才知道想不想争。"
        calls=[]
        stopped=[]
        allow_main,alternate=asyncio.Event(),asyncio.Event()
        async def generate(messages,**kw):
            n=len(calls)
            calls.append(messages)
            try:
                if n==0:
                    assert "只交给主改写" in messages[-1]["content"]
                    if mode!="fast":await allow_main.wait()
                    return dict(say=main_phrase)
                alternate.set()
                assert json.loads(messages[-1]["content"])==notes
                if mode=="cancel":await asyncio.Event().wait()
                if mode=="moderated":raise Moderated("stop")
                if mode in ("invalid","failed"):
                    asyncio.get_running_loop().call_later(.01,allow_main.set)
                    if mode=="failed":raise CloudError("offline")
                    return dict(say=alt_phrase,enact="phone")
                return dict(say=alt_phrase)
            except asyncio.CancelledError:
                stopped.append(n)
                raise
        model.api.complete=generate
        try:
            async with asyncio.timeout(1):
                task=asyncio.create_task(model.decide(history,cue))
                if mode=="cancel":
                    await alternate.wait()
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):await task
                    assert sorted(stopped)==[0,1]
                elif mode=="moderated":
                    with pytest.raises(Moderated):await task
                    assert stopped==[0]
                else:
                    result=await task
                    assert result.say==(alt_phrase if mode=="slower" else main_phrase)
                    assert stopped==([0] if mode=="slower" else [])
                assert len(calls)==(1 if mode=="fast" else 2)
        finally:
            await model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("scope",["action","world","number","title","quote","spontaneous","unmarked"])
def test_editor_does_not_start_a_second_reading_outside_short_social_edits(scope,monkeypatch):
    from digitalhuman import cognition
    monkeypatch.setattr(cognition,"EDIT_HEAD_START",0)
    async def run():
        model=cognition.Cognition(Config(token="unit-test-fixture"))
        calls=[]
        line="你先把话讲完，我再决定跟不跟你争。"
        line+=dict(number="大约15分钟。",title="《花海》",quote="他说“没事”。").get(scope,"")
        if scope=="unmarked":line="我还想听你讲讲。"
        async def generate(messages,**kw):
            calls.append(messages)
            await asyncio.sleep(.005)
            return {"say":line}
        model.api.complete=generate
        story={"待改的原句":line,"本轮措辞":rapport.wording(line)}
        if scope=="action":story["行动意愿"]="after"
        if scope=="world":story["小屋"]={}
        try:
            await model.decide([dict(role="user",text="你真别扭。")],json.dumps(story),scope=="spontaneous")
            assert len(calls)==1
        finally:
            await model.api.close()
    asyncio.run(run())


@pytest.mark.parametrize("line",[
    "明明已经很晚了，还是舍不得挂。","爱是明明在生气，还是怕他吃不饱。",
    "明知道他有很多毛病却还是喜欢他。","再心烦也还是会给他留盏灯。",
    "就算我还在气你，我也还是想知道你到家没。","那会儿还是少年。"
])
def test_concessions_survive_without_an_editor_or_a_silent_turn(actor,line):
    from digitalhuman import dialogue
    assert not dialogue.offers_alternatives(line)
    actor.lines=[line]
    assert asyncio.run(talk(actor,"你觉得什么是爱？"))==line
    assert len(actor.calls)==1


def test_a_concession_does_not_hide_a_trailing_poll_or_invite_another_one():
    from digitalhuman import dialogue
    claim="明明我还在气他，还是怕他吃不饱。"
    both=claim+"你是怕我说重了，还是想听别的？"
    assert dialogue.uninvited_options(claim,both)
    assert rapport.plain_core(both,"",dialogue.offers_alternatives)==claim
    assert dialogue.uninvited_options("我有点心烦。","你是明明生气了不想说，还是怕他听见？")


def test_assent_without_a_label_does_not_lose_its_reason(actor):
    actor.lines=["灯光确实会骗眼睛，这我认。","对，灯一换，颜色看着也变了。"]
    assert asyncio.run(talk(actor,"也许是灯光的缘故，你觉得呢？"))=="对，灯一换，颜色看着也变了。"
    assert "赞成" in actor.calls[-1][0]["本轮措辞"]
    for line in ("这我认识。","那我认错了。","这我认了，赔偿算我的。","他说“这我认”。"):
        assert not rapport.wording(line)
    assert not rapport.wording("这我认。","这是谁的责任？")
    assert rapport.wording("我认的爱挺碎的。")
    assert not rapport.wording("张阿姨是我认的干妈。")


def test_compliment_leaves_an_interval_for_both_people_to_move_on(actor):
    from digitalhuman import social
    async def run():
        b=actor
        b.lines=["哪儿好笑？","噗，害我也跟着笑。","你还想和我说什么？"]
        await talk(b,"你今天有点好笑。")
        await talk(b,"你太可爱了。")
        assert b.s["last_cue"]=="praise"
        assert social.contact_delay(b.s,b.cfg.idle_seconds,False,.85)>=b.cfg.idle_seconds
        b.advance(b.cfg.idle_seconds*.76)
        assert not b.thinking and not b.speaking and len(b.calls)==2
        assert await talk(b,"猜猜我带回来什么？")
    asyncio.run(run())


def test_idle_context_never_includes_a_model_check_in_script(actor,monkeypatch):
    from digitalhuman import social
    monkeypatch.setattr(social.experience,"profile",lambda *args:{"tension":True})
    assert "现在方便说话吗" not in social.invitation(actor.s,actor.clock(),False)
    for line in ("我刚才问得太轻巧了，对不起。","怎么问着问着像在查你似的。","我这一通说下来，倒忘了问你。"):
        assert social.self_commentary(line)
    assert not social.self_commentary("我刚才忘了问你，车票改签了吗？")


@pytest.mark.parametrize("timeout",[False,True])
def test_private_comparison_remains_part_of_the_answer_on_an_edit_timeout(actor,timeout):
    from digitalhuman import dialogue
    thought="得看是绕开走，还是专往那儿戳。"
    pre="记着怕什么也可能是捏着把柄。"
    rephrased="躲着痛处和故意往上戳，差得可远了。"
    assert not dialogue.uninvited_options("我觉得爱是记得你怕什么。",thought)
    assert rapport.wording(thought)
    decide=actor.model.decide
    async def edit(history,brief,proactive=False,**kw):
        if timeout and "待改的原句" in json.loads(brief):raise TimeoutError
        return await decide(history,brief,proactive)
    actor.model.decide=edit
    actor.lines=[pre+thought,rephrased]
    assert asyncio.run(talk(actor,"我觉得爱是记得你怕什么。"))==pre+(thought if timeout else rephrased)


def test_substantive_answer_survives_both_asides_and_optional_edit_timeout(actor):
    middle="爱不是嘴甜，是一边生气还一边惦记他。"
    actor.lines=["你这弯转得有点大。"+middle+"怎么突然问这个？"]
    decide=actor.model.decide
    async def edit(history,brief,proactive=False,**kw):
        if "待改的原句" in json.loads(brief):raise TimeoutError
        return await decide(history,brief,proactive)
    actor.model.decide=edit
    assert asyncio.run(talk(actor,"你觉得什么是爱？"))==middle


def test_style_timeout_on_a_comparison_does_not_drop_a_real_answer(actor):
    comparison="我其实也拿不准是心疼还是舍不得。"
    reply="那次我还是给她留了一盏灯。"
    actor.lines=[comparison+reply]
    decide=actor.model.decide
    async def edit(history,brief,proactive=False,**kw):
        if "待改的原句" in json.loads(brief):raise TimeoutError
        return await decide(history,brief,proactive)
    actor.model.decide=edit
    line=asyncio.run(talk(actor,"你会怎么想？"))
    assert reply in line and actor.harness.history[0]["edit"]=="沿用原话"


def test_commentary_mixed_with_a_disclosure_is_not_a_disposable_preface():
    assert not rapport.without_aside("","你这个问题问得好，我很喜欢你。","到现在也没有变过。","你觉得呢？")
    assert rapport.wording("问得跟最后一道大题似的。")
    assert rapport.wording("又问一遍？怕我敷衍你啊。")
    from digitalhuman import social
    assert social.self_commentary("刚说完那半句，我自己倒有点卡住了。")
    assert social.self_commentary("刚才那话我只说了一半。")
    assert not social.self_commentary("刚才那条路是沿河的。")


@pytest.mark.parametrize("sample",[
    "挑张旧合照，发的时候只说“突然想起你了，最近怎么样？”，不用提疏远的事。",
    "你可以问一句：“突然想起那家店，还在吗？”",
    "给她发一句「突然想起以前的事，想约你喝个茶」。",
])
def test_a_suggested_message_is_not_the_speakers_own_aside(sample):
    prompt="我和朋友疏远了，怎么做？"
    assert not rapport.wording(sample,prompt)
    aside="忽然觉得有点不好意思。"
    assert rapport.wording(sample+aside,prompt)
    assert rapport.editing_span(sample+aside,prompt)==(sample,aside,"")
    assert rapport.editing_span(aside+sample,prompt)==("",aside,sample)


def test_an_unmarked_quote_does_not_hide_the_speakers_own_habit():
    line="“突然想起你了，最近怎么样？”我还是想这么说。"
    assert rapport.wording(line,"你在想什么？")
    assert rapport.editing_span(line+"天已经黑了。","你在想什么？")==("",line,"天已经黑了。")


@pytest.mark.parametrize("tail",[
    "等他接话再解释，别催。","看他怎么接，再决定要不要说那件事。","他刚刚说“接话”？",
    "看他怎么接，再决定要不要约见面。下午3点前记得确认。",
    "看他愿不愿意接话，再决定要不要约见面。还有，尊重他的选择。",
    "看对方怎么接，再决定要不要多聊？",
])
def test_advice_keeps_conditions_explicit_questions_and_facts(tail):
    line="找件小事聊聊吧。"
    assert not rapport.advice_step(line+tail,"跟朋友吵架了怎么办？")
    assert not rapport.advice_step(line+"看他怎么接，再决定要不要约见面。","那要不要跟朋友见面？")
