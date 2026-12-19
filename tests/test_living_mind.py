"""Regressions for pressure, embodied rest, skill transfer and foreground waits."""
import asyncio
import json
from datetime import datetime

import pytest

from digitalhuman import affect, first_voice, mind, personality, social_mind
from digitalhuman.agent import Brain
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt,Setting,Utterance
from digitalhuman.threads import Moment

NIGHT=datetime(2026,12,15,4,8).timestamp()


@pytest.fixture
def studio(tmp_path):
    t=[NIGHT]
    b=Brain(Config(db=tmp_path/"episode.db",token="temporary-known-fixture"),lambda:t[0])
    b.subscribe(screen=True)
    b.engaged=True
    b.s.update(last_user=t[0],routine_on=True)
    b.s["life"].update(last_wake=t[0]-18*3600,mode="awake")
    try:yield b,t
    finally:b.close()


def deliver(b,t,line,status="done",source="model"):
    t[0]+=2
    mid=b.say(line,source)
    b.acknowledge(Receipt(action_id=b.speaking,status=status))
    return mid


def insist(b,t,line):
    t[0]+=12
    ref=b.record("user",line,"text")
    result=social_mind.observe(b,line,ref,t[0])
    b.experience.conversation(b.s,t[0],line,ref,mind.signal(line))
    return result,mind.feelings(b.s,t[0])


def test_boundary_pressure_anger_is_graded_durable_repairable_and_bound_to_speech(studio):
    b,t=studio
    b.record("user","今天就弄吗？","text")
    deliver(b,t,"我现在困得睁不开眼，明天再弄行吗？")
    first,v=insist(b,t,"不行")
    assert first==0 and .18<v["anger"]<.55 and v["social"]
    deliver(b,t,"我眼睛都睁不开。")
    second,x=insist(b,t,"你现在马上打开手机")
    assert second==1 and x["anger"]>v["anger"] and "生气" in x["feelings"]
    assert "设限" in x["aims"] and "休息" in x["aims"]
    deliver(b,t,"你别再催了，我真困。")
    third,y=insist(b,t,"你直接去手机的应用市场里面安装呀")
    assert third==2 and y["anger"]>x["anger"] and y["anger"]>.8
    speech=mind.delivery(b.s,t[0])
    assert speech["name"]=="生气" and speech["color"]=="严肃"
    assert b.snapshot()["psyche"]["core"]["生气"]>.8
    later=mind.feelings(b.s,t[0]+75)
    assert .15<later["anger"]<y["anger"]
    assert "生气" in later["feelings"]
    assert not mind.feelings(b.s,t[0]+2200)["social"]
    _,repaired=insist(b,t,"对不起，刚才太急了，明天再弄。")
    assert not repaired["social"] and repaired["anger"]<.1
    assert not mind.feelings(b.s,t[0]+60)["social"]


@pytest.mark.parametrize("text",["他说明天再做，你现在马上打开手机","不行，我说的不是这个",
     "比如有人说你必须听我的","我今天累得不行","怎么没做，明明说好了","你听错了，我说的是周三","那你先睡吧。"])
def test_disagreement_is_not_always_coercion(studio,text):
    b,t=studio
    b.record("user","今天就装？","text")
    deliver(b,t,"我困得厉害，明天再装吧。")
    assert insist(b,t,text)[0] is None


def test_user_main_path_preserves_conflict_before_and_after_inference(studio):
    b,t=studio
    b.record("user","翻翻手机吧。","text")
    deliver(b,t,"我今天不想翻了。")
    t[0]+=15
    seen=[]
    async def reply(history,brief,proactive,**kw):
        seen.append(json.loads(brief))
        return Decision(say="我就想自己歇会儿。",gesture="shake",look="user",next="listen",appraisal="neutral")
    b.model.decide=reply
    async def run():
        b.user(Utterance(text="不行"))
        assert b.snapshot()["psyche"]["social"]
        await b.thinking
    asyncio.run(run())
    assert seen and "刚才在意的事" in seen[0]["数字人的性格与余绪"]
    assert b.snapshot()["psyche"]["anger"]>.2
    b.settings(Setting(retain=False))
    assert not b.snapshot()["psyche"]["social"]


def test_primary_flare_coexists_without_changing_detailed_memory():
    m=Moment(feeling="生气",strength=.87,felt={"疲倦":.54,"无奈":.36})
    row=affect.frame(m,NIGHT)
    assert row["felt"]=={"疲倦":.54,"无奈":.36}
    s=mind.initial(NIGHT)
    s["_feelings"]=[row]
    assert mind.feelings(s,NIGHT)["feelings"]["生气"]==.87
    assert "生气" not in mind.feelings(s,NIGHT+120)["feelings"]


@pytest.mark.parametrize("line,status,start",[
 ("眼皮都快黏上了。我先眯一会儿，你要是想说什么就自己说。","done",True),
 ("嗯，听见了。QQ 的事明天再说，我先睡了。","done",True),
 ("明天再说，我先睡了。","done",True),
 ("如果你说那件事明天再说，我先睡了。","done",False),
 ("明天，我先睡了再说。","done",False),
 ("我真要睡了，明天再说。","done",True),("我得睡了。","done",True),
 ("我先睡了。","interrupted",False),("我先眯会儿。","failed",False),
 ("明天我先睡了再来。","done",False),("你让我先眯一会儿？","done",False),
 ("昨天我睡了六个小时。","done",False),("我有点困了。","done",False),
 ("那我先去睡了。","done",True)])
def test_rest_is_action_after_delivery_not_just_an_adjective(studio,line,status,start):
    b,t=studio
    b.record("user","嗯","text")
    b.say(line,"contact",proactive=True)
    assert b.s["life"]["mode"]=="awake"
    b.acknowledge(Receipt(action_id=b.speaking,status=status))
    assert (b.s["life"]["mode"]=="sleep")==start
    if start:
        assert not b.followup and not b.rhythm.waiting and not b.leisure
        t[0]+=130
        b.tick()
        assert b.s["life"]["mode"]=="sleep" and not b.thinking and not b.speaking


def test_personality_shifts_only_for_verified_skills_and_can_revert(studio):
    b,t=studio
    before=personality.CHARACTER.copy()
    baseline=mind.feelings(b.s,t[0])["traits"]
    item=dict(skill="rsi-assertive",title="自己的立场",stage="试用",verified=0)
    personality.update(b.s,[item])
    assert mind.feelings(b.s,t[0])["traits"]==baseline
    personality.update(b.s,[dict(item,stage="保留",verified=1)])
    trial=mind.feelings(b.s,t[0])["traits"]
    assert trial["主见"]>baseline["主见"] and trial["坦率"]>baseline["坦率"]
    assert b.snapshot()["personality"]["learning"]["已验证"]==["自己的立场"]
    b.save()
    assert "_learned" not in b.store.get()
    personality.update(b.s,[dict(item,stage="停用",verified=2)])
    assert mind.feelings(b.s,t[0])["traits"]==baseline and before==personality.CHARACTER


def test_waiting_audio_is_not_an_answer_and_never_crosses_turns(studio):
    b,t=studio
    b.voice_clients.add("web")
    async def run():
        job=asyncio.create_task(asyncio.Event().wait())
        try:
            b.phase,b.thinking="thinking",job
            async def think(messages,**kw):
                return {"now":{"say":""},"later":{"delay":3.5,"air":"exhale"}}
            b.model.api.complete=think
            b.first_voice.prepare(b.generation,"如果不用计时器你会怎么量时间？",[],{})
            await b.first_voice.task
            assert b.first_voice.timer
            b.first_voice.timer.cancel()
            t[0]+=4
            b.first_voice._afterthought(b.generation)
            sounds=[a for a in b.store.actions() if a["kind"] in ("murmur","breath")]
            assert [(a["kind"],a["args"].get("name")) for a in sounds]==[("breath","exhale")]
            assert not b.history() and not b.speaking
            old=b.generation
            b.floor(True)
            t[0]+=18
            b.first_voice._afterthought(old)
            assert len([a for a in b.store.actions() if a["kind"] in ("murmur","breath")])==1
        finally:
            job.cancel()
            await asyncio.gather(job,return_exceptions=True)
    asyncio.run(run())


@pytest.mark.parametrize("text",["你听我说完，别插话","别说了","先不要说话","不用回复我","晚安。","？"])
def test_stop_and_silence_mean_no_waiting_audio(studio,text):
    b,t=studio
    b.voice_clients.add("web")
    async def run():
        b.thinking=asyncio.current_task()
        b.phase="thinking"
        try:
            b.first_voice.prepare(b.generation,text,[],{})
            assert not b.first_voice.task and not b.first_voice.timer
        finally:b.thinking=None
    asyncio.run(run())


@pytest.mark.parametrize("line,status,pending",[
    ("我醒了先看手机。","done",True),("明天醒了我先看看手机。","done",True),
    ("我醒了先看手机。","interrupted",False),("我醒了先看手机。","failed",False),
    ("要是我醒了先看手机，你会笑吗？","done",False),
    ("我本来想说明天醒了我先看手机。","done",False),
    ("你说的‘我醒了先看手机’是什么意思？","done",False),
    ("我明天醒了先看手机，给你发消息。","done",False),
    ("你醒了先看手机。","done",False),("一会儿看看吧。","done",False)])
def test_intention_to_return_only_on_delivery(studio,line,status,pending):
    b,t=studio
    b.record("user","先睡去吧","text")
    b.say(line,"model")
    assert not b.s.get("_after_rest")
    b.acknowledge(Receipt(action_id=b.speaking,status=status))
    assert bool(b.s.get("_after_rest"))==pending
    assert b.harness.public()["after_rest"]==pending
    assert "_after_rest" not in b.snapshot()["state"]


def test_personal_plan_survives_sleep_and_respects_a_live_turn(studio,monkeypatch):
    from digitalhuman import inclination
    b,t=studio
    b.record("user","困了就睡","text")
    b.say("明天醒了我先看看手机。","model")
    b.acknowledge(Receipt(action_id=b.speaking,status="done"))
    assert b.store.get()["_after_rest"]["at"]==t[0]
    opened=[]
    monkeypatch.setattr(b.pocket,"start",lambda now,chosen=False:opened.append((now,chosen)) or True)
    assert not inclination.after_rest(b,t[0]+280)
    b._begin_day_activity("sleep",t[0]+1)
    t[0]=b.s["life"]["until"]
    assert not inclination.after_rest(b,t[0])
    b._wake(t[0])
    assert not inclination.after_rest(b,t[0]+15)
    t[0]+=180
    b.typing_until=t[0]+15
    assert not inclination.after_rest(b,t[0]) and not opened
    t[0]+=40
    b._autonomous(t[0])
    assert opened==[(t[0],True)]
    assert not b.store.get().get("_after_rest")
    assert not inclination.after_rest(b,t[0]+270)


@pytest.mark.parametrize("setting",["phone_on","retain","initiative","living_on","routine_on"])
def test_turning_off_daily_activities_releases_the_commitment(studio,setting):
    b,t=studio
    b.record("user","睡醒以后想干什么？","text")
    b.say("我醒了先看一下手机。","model")
    b.acknowledge(Receipt(action_id=b.speaking,status="done"))
    assert b.s.get("_after_rest")
    b.settings(Setting(**{setting:False}))
    assert not b.s.get("_after_rest")


def test_retracted_sleep_plan_cannot_launch(studio):
    b,t=studio
    b.record("user","困了就睡","text")
    b.say("我醒了先看手机。","model")
    b.acknowledge(Receipt(action_id=b.speaking,status="done"))
    assert b.s.get("_after_rest")
    b.say("那我明天不看手机了。","model")
    b.acknowledge(Receipt(action_id=b.speaking,status="done"))
    assert not b.s.get("_after_rest")


@pytest.mark.parametrize("answer,result",[
    ("不去。我这儿没有那个应用市场，去了也装不了。今晚就到这里，我要睡了。","已谢绝"),
    ("不开。今晚不弄了。","已谢绝"),("我先不装了。","已谢绝"),
    ("他问我“你去不去？”","未确认"),("如果我不去，你会着急吗？","未确认"),
    ("不去？你怎么会这么想。","未确认"),("没找到入口。","未确认"),
    ("不去了。算了，我去看一眼。","未确认")])
def test_negative_choice_has_an_outcome_without_claiming_an_action(studio,answer,result):
    b,t=studio
    mid=b.record("user","去应用市场装一下 QQ。","text")
    b.continuity.record(mid,"操作手机",t[0],"在想")
    entry=Decision(say=answer,gesture="pause",look="user",appraisal="neutral",next="rest")
    b.continuity.decision(entry,{},t[0])
    assert b.continuity.visible()["state"]==result
    assert not b.continuity.pending
    from digitalhuman import navigation
    # A later refusal cannot erase a real earlier receipt.
    b.continuity.decision(entry,{"本轮外部资料":{"状态":navigation.VERIFIED,"当前应用":"腾讯手机 QQ 官网"}},t[0])
    assert b.continuity.visible()["state"]=="已看官网，未安装"


@pytest.mark.parametrize("line",["晚安。","那你接着睡吧。","睡吧，明天聊。","对不起，刚才催太急了。你先睡吧。"])
@pytest.mark.parametrize("mode",["text","speech"])
def test_an_already_sleeping_character_can_be_left_asleep(studio,line,mode):
    b,t=studio
    b.record("user","你现在就去装啊。","text")
    b.say("我不装了，我要睡了。","model")
    b.acknowledge(Receipt(action_id=b.speaking,status="done"))
    life=b.s["life"]
    start,alarm=life["since"],life["until"]
    t[0]+=18
    if mode=="speech":
        b.floor(True)
    b.user(Utterance(text=line,modality=mode))
    assert not b.speaking and not b.thinking
    assert life["mode"]=="sleep" and (life["since"],life["until"])==(start,alarm)
    assert b.history()[-1]["text"]==line
    assert b.s["last_user"]==t[0]


@pytest.mark.parametrize("line",["你先睡吧，明天提醒我早起。","你别睡。","你睡了吗？",
    "你先睡吧，但是我还有件事想问你。","醒醒，我现在有急事！","我不想睡","你先睡吧？"])
def test_a_new_need_is_not_reduced_to_a_farewell(line):
    from digitalhuman import routine
    assert not routine.GOODNIGHT.fullmatch(line)


@pytest.mark.parametrize("prompt",["跟我念一遍，我这就眯。","帮我模仿犯困的人。","请原样说一遍。"])
def test_reading_a_line_is_not_a_sleep_commitment(studio,prompt):
    b,t=studio
    b.record("user",prompt,"speech")
    deliver(b,t,"我这就眯。")
    assert not b.departure.rest_action and b.s["life"]["mode"]=="awake"


def test_after_a_short_acknowledgement_recall_real_sleep_not_an_intention(studio):
    from digitalhuman import departure
    b,t=studio
    b.record("user","困啦？","speech")
    deliver(b,t,"先让我眯一会儿。")
    t[0]+=3
    b.live_input("嗯。",since=t[0]-.25)
    assert b.s["life"]["mode"]=="sleep"
    t[0]+=11
    b._wake(t[0])
    b.record("user","你不是说要休息吗？","speech")
    facts=departure.recent_rest(b.s["life"],b.history(),t[0])
    assert facts=={"说完后开始过休息":True,"休息秒数":14,"已经醒来":True,"上一句中断":False}
    b.record("user","刚才我想起一件事。","speech")
    assert not departure.recent_rest(b.s["life"],b.history(),t[0])
