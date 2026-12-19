import asyncio
import json
from datetime import datetime

import pytest

from digitalhuman import routine,world
from digitalhuman.agent import Brain
from digitalhuman.cognition import Cognition,Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Hearing,Observation,Receipt,Reminder,Setting,Utterance


class Model(Cognition):
    ready=True
    async def decide(self,history,brief,proactive=False):
        self.brief=json.loads(brief)
        # The general snapshot now has the lamp state even on an unrelated knock.
        # The new stimulus, not background furniture, selects this fixture's line.
        return Decision(say="灯暗了点。" if "灯" in self.brief["缘由"] else "刚才有响声？",look="lamp",
                        gesture="tilt",next="observe",appraisal="neutral")


@pytest.fixture
def b(tmp_path):
    cfg=Config(db=tmp_path/"life.db",model="",test_controls=True)
    clock=[datetime(2026,12,13,11,47).timestamp()]
    brain=Brain(cfg,lambda:clock[0],Model(cfg))
    brain.subscribe()
    def step(sec):
        clock[0]+=sec
        brain.tick()
    brain.advance=step
    yield brain
    brain.close()


def ack(b):
    if b.speaking:
        assert b.acknowledge(Receipt(action_id=b.speaking,status="done"))


def say(b,text):
    assert b.user(Utterance(text=text))
    ack(b)
    return b.history()[-1]["text"]


def test_simulated_lunch_with_real_persistent_state_and_no_unsolicited_announcement(b):
    b.advance(1001)
    life=b.s["life"]
    assert life["mode"]=="meal" and life["meal"]=="午饭" and not b.history()
    assert life["food"] in say(b,"你在干嘛？")
    b.advance(720)
    assert life["mode"]=="awake" and life["last_meal"]==b.clock()
    assert life["food"] in say(b,"你吃饭了吗？")
    b.reset_session()
    assert life["food"] in say(b,"你吃的什么？")
    b.reset_session(True)
    assert b.s["life"]["log"]==[]


def test_sleep_unless_speaking_or_commitment(b):
    b.floor(True)
    b.advance(12*3600)
    assert b.s["life"]["mode"]=="sleep"  # Floor expired hours ago.
    b.observe(Observation(kind="motion",source="camera",value="left"))
    assert b.s["life"]["mode"]=="sleep"
    b.heard(Hearing(kind="breath"))
    assert not b.history() and not b.speaking
    b.add_task(Reminder(text="喝水",after=2))
    b.advance(3)
    assert b.s["life"]["mode"]=="awake" and "喝水" in b.history()[-1]["text"]
    ack(b)
    b.advance(1900)
    assert b.s["life"]["mode"]=="sleep"
    b.advance(7.5*3600)
    assert b.s["life"]["mode"]=="awake" and b.s["mood"]["rest"]==.1


def test_nap_and_meal_must_be_requests_not_reports_or_negations(b):
    for text in ("我去睡觉了","他吃饭了吗","我让你去吃饭了吗","我刚吃饭","别去睡觉","你去吃饭了吗","我得睡觉了"):
        assert routine.intent(text) not in ("sleep","meal")
    assert "眯" in say(b,"你先睡一会吧")
    assert b.s["life"]["mode"]=="sleep"
    assert "醒了" in say(b,"醒醒")
    assert "吃" in say(b,"你去吃饭吧")
    assert b.s["life"]["mode"]=="meal"
    b.settings(Setting(routine_on=False,initiative=False))
    assert not b.s["life"]["last_meal"]
    b.advance(1885)
    assert b.s["life"]["mode"]=="awake"


def test_always_yields_to_a_held_turn_and_follows_speech(b):
    say(b,"等我说完再回答")
    b.advance(12*3600)
    assert b.s["life"]["mode"]=="awake"
    assert b.attention.holding


def test_pixel_motion_looks_only_then_expires(b):
    assert b.observe(Observation(kind="motion",source="camera",value="left"))
    gaze=next(a for a in b.store.actions() if a["kind"]=="gaze")
    assert gaze["args"]["yaw"]<0 and "xyz" not in gaze["args"]
    assert not b.pending_stimulus
    b.advance(3)
    assert "motion" not in b.s["world"] and not b.history()
    assert b.observe(Observation(kind="motion",source="camera",value="right"))
    b.camera_off()
    assert "motion" not in b.s["world"]


def test_camera_diff_ignores_annotation_order_and_small_jitter(b):
    b.settings(Setting(report_camera=True))
    def event(names,x):
        return Observation(kind="scene",source="camera",value="光线适中，可能有"+names,position=[x,1.3,1.65])
    first=event("茶杯、桌子",.2)
    assert b.observe(first)
    assert not b.observe(event("桌子、茶杯",.22))
    assert world.current(b.s,first,b.clock())
    assert b.observe(event("桌子、书本",.4))
    label=b.pending_stimulus[1]
    assert "多看到书本" in label and "没看清之前的茶杯" in label
    assert not world.current(b.s,first,b.clock())


def test_scene_change_can_react_earlier_than_idle_chat_but_still_waits(b):
    async def scenario():
        assert b.observe(Observation(kind="light",value="dim"))
        b.advance(.8)
        await b.thinking
        assert "灯" in b.history()[-1]["text"]
        ack(b)
        b.advance(3)
        b.observe(Observation(kind="knock",value="door"))
        assert not b.pending_stimulus
        b.advance(12)
        b.observe(Observation(kind="knock",value="door"))
        b.advance(.7)
        await b.thinking
        assert len(b.history())==2
        assert "敲门" in b.model.brief["缘由"]
        ack(b)
        b.advance(70)
        b.observe(Observation(kind="rain",value="off"))
        assert not b.pending_stimulus
    asyncio.run(scenario())

def test_personal_word_is_asked_not_imagined_then_learned_and_corrected(b):
    answer=say(b,"我们那儿有个词叫“月亮折纸日”，你知道是什么意思吗？")
    assert "拿不准" in answer and b.snapshot()["attention"]["asking"]=="月亮折纸日"
    assert not b.known_facts()
    say(b,"就是大家一起把纸船放进池塘。")
    assert b.known_facts()[0]["slot"]=="definition:月亮折纸日"
    b.reset_session()
    assert "纸船" in say(b,"还记得月亮折纸日是什么意思吗？")
    say(b,"不对，月亮折纸日指的是在河边折星星。")
    answer=say(b,"月亮折纸日是什么意思？")
    assert "折星星" in answer and "池塘" not in answer
    assert b.forget(b.known_facts()[0]["id"])
    assert not b.known_facts() and "折星星" not in str(b.snapshot())


def test_stale_question_cannot_assign_a_new_meaning_and_private_turns_are_ephemeral(b):
    say(b,"我们家有个词叫“布谷天”，你知道什么意思吗？")
    b.settings(Setting(initiative=False))
    b.advance(126)
    assert not b.snapshot()["attention"]["asking"]
    assert not b._curiosity("就是下雨天。",8,b.clock())
    b.settings(Setting(retain=False))
    say(b,"我们家有个词叫“布谷天”，你知道什么意思吗？")
    say(b,"就是下雨天。")
    assert "下雨天" in say(b,"布谷天是指什么？")
    b.reset_session()
    assert not b.known_facts()

def test_breath_preference_is_taught_corrected_forgotten_and_separate_from_repair(b):
    say(b,"以后我叹气时，陪着我就好，别追问。")
    assert b.known_facts()[0]["slot"]=="style:breath"
    b.reset_session()
    assert b.heard(Hearing(kind="breath"))
    assert not b.history() and b.last_choice=="按约定，安静陪着你"
    assert b.heard(Hearing(kind="unclear"))
    assert "再说" in b.history()[-1]["text"]
    ack(b)
    say(b,"下次可以主动问问我。")
    assert len(b.known_facts())==1 and "主动" in b.known_facts()[0]["value"]
    b.advance(63)
    assert b.heard(Hearing(kind="breath"))
    assert b.history()[-1]["source"]=="hearing"
    assert b.forget(b.known_facts()[0]["id"]) and not b.known_facts()

@pytest.mark.parametrize("stamp,label",[
    ((14,0,5),"明天凌晨零点零五分"),((14,9,0),"明天早上九点"),((13,12,30),"今天中午十二点半"),
    ((15,18,45),"后天晚上六点三刻"),((16,15,15),"12月16号下午三点一刻"),((25,14,21),"12月25号下午两点二十一分")
])
def test_spoken_clock_keeps_minutes_and_day(stamp,label):
    from digitalhuman.timing import spoken_clock
    assert spoken_clock(datetime(2026,12,*stamp),datetime(2026,12,13,11,0).timestamp())==label

def test_startup_at_night_is_not_a_three_minute_silence(tmp_path):
    now=[datetime(2026,12,13,23,56).timestamp()]
    b=Brain(Config(db=tmp_path/"at-night.db",model=""),lambda:now[0])
    try:
        b.s.update(living_on=False,phone_on=False)
        b.tick()
        assert b.s["life"]["mode"]=="awake" and not b.store.actions()
        now[0]+=181
        b.tick()
        assert b.s["life"]["mode"]=="sleep"
    finally:
        b.close()

def test_sleepiness_survives_a_brief_wake_and_yawn_does_not_speak_or_take_the_floor(tmp_path):
    now=[datetime(2026,12,14,1,2).timestamp()]
    b=Brain(Config(db=tmp_path/"night.db",model=""),lambda:now[0])
    b.s.update(living_on=False,phone_on=False)
    b.subscribe(screen=True)
    try:
        life=b.s["life"]
        routine.start(life,"sleep",now[0])
        now[0]+=24
        b._wake(now[0])
        assert routine.needs(life,now[0])["tired"]>.85 and "睡意" in routine.describe(life,now[0])
        assert "疲倦" in b.snapshot()["psyche"]["feelings"]
        now[0]+=26
        b.floor(True)
        b.tick()
        assert not life.get("last_yawn")
        b.floor(False)
        b.tick()
        assert b.yawn_until>now[0] and "哈欠" in life["log"][-1]["label"]
        assert not b.speaking and not b.history()
        now[0]+=1
        b.floor(True)
        assert not b.yawn_until
        b.floor(False)
        now[0]+=27
        b.tick()
        assert sum(row["kind"]=="gesture" and row["args"]["name"]=="yawn" for row in b.store.actions())==1
        now[0]+=420
        b.tick()
        assert life["mode"]=="sleep"
        now[0]=life["until"]
        b.tick()
        assert life["mode"]=="awake" and life["rest_seconds"]>4*3600
        assert routine.needs(life,now[0])["tired"]<.3
    finally:
        b.close()

def test_audible_breath_uses_body_clock_not_speech_or_user_evidence(tmp_path):
    now=[datetime(2026,12,14,16,18).timestamp()]
    b=Brain(Config(db=tmp_path/"air.db",model=""),lambda:now[0])
    try:
        b.subscribe(screen=True)
        b.s.update(quiet=False,busy=False)
        start=(b.s["last_spoke"],b.s["last_user"],b.s["last_self"])
        def cues():
            return [r["args"]["name"] for r in b.store.actions() if r["kind"]=="breath"]
        now[0]+=100
        b.floor(True)
        b._audible_breath(now[0],"gasp")
        assert not cues()
        b.floor(False)
        b.s["busy"]=True
        b._audible_breath(now[0])
        assert not cues()
        b.s["busy"]=False
        for _ in range(2):
            b._audible_breath(now[0])
            b._audible_breath(now[0]+3,"gasp")
            now[0]+=115
        assert len(set(cues()))==len(cues())==2
        b._audible_breath(now[0],"gasp")
        assert len(cues())==3 and "gasp" in cues()
        assert (b.s["last_spoke"],b.s["last_user"],b.s["last_self"])==start
        assert not b.speaking and b.phase=="idle" and not b.history()
    finally:
        b.close()
