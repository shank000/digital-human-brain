"""Counterfactuals at the same clock time, independent of the web UI."""
import copy
from datetime import datetime
import json
import random

from digitalhuman import affect, engagement, home, mind, routine
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.threads import Moment


def scene(kind,seconds=900,step=10):
    s=mind.initial(50)
    s.update(home=home.initial(50),life=routine.initial(50),routine_on=False)
    if kind=="rest":s["mood"]["rest"]=.95
    for now in range(50+step,51+seconds,step):
        engagement.advance(s,now,step,engaged=kind=="company",reading=kind in {"new","same","blocked"})
        if (now-50)%90==0 and kind in {"same","new","blocked"}:
            engagement.result(s,now,"phone",new=kind=="new",meaningful=True,
                              blocked=kind=="blocked",repeat=kind=="same")
    return s


def test_same_room_different_feedback_and_no_synthetic_social_grudge():
    a,b,c,d=map(scene,("same","new","blocked","idle"))
    same,fresh,stuck,idle=map(engagement.view,(a,b,c,d))
    assert same["seconds"]==fresh["seconds"]==900
    assert fresh["bored"]<.2<idle["bored"]<same["bored"]
    assert same["irritable"]>fresh["irritable"]+.26
    assert stuck["friction"]>.5 and stuck["irritable"]>same["irritable"]
    view=mind.feelings(a,950)
    assert view["feelings"]["无聊"]>.55 and view["feelings"]["不耐烦"]>.22
    assert "探索" in view["aims"] and "设限" not in view["aims"]
    assert view["anger"]==0 and not view["social"] and a["mood"]["trust"]==b["mood"]["trust"]
    assert "反复" in affect.guidance(view)["环境对自己的影响"]["感觉"]
    assert mind.goals(a,950)[0]["name"]=="观察环境"
    assert engagement.change_of_scene(a) and not engagement.change_of_scene(b)
    assert engagement.view(scene("company"))["bored"]<.13
    assert engagement.view(scene("rest"))["bored"]<.15


def test_habituation_changes_choices_and_respects_physical_limits():
    s=scene("idle")
    h=s["home"]
    h["place"]="desk"
    h["soil"]=.95
    h["soil_at"]=950
    def draw(weights):
        rng=random.Random(574)
        return [home.choose(h,950,False,rng,practice=weights) for _ in range(500)]
    baseline=draw({})
    pressured=draw(engagement.influence(s))
    assert sum(home.ACTIONS[x][1]!="desk" for x in pressured)>sum(home.ACTIONS[x][1]!="desk" for x in baseline)
    assert "water" not in pressured and "taste" not in pressured
    before=engagement.view(s)["bored"]
    h["place"]="window"
    engagement.advance(s,960,10)
    assert engagement.view(s)["seconds"]==10
    assert engagement.view(s)["bored"]>.6*before
    engagement.result(s,960,"window",new=True,meaningful=True)
    assert engagement.view(s)["bored"]<.65*before
    assert s["_engagement"]["returns"]["window"]>0
    engagement.result(s,961,"window",blocked=True)
    assert s["_engagement"]["returns"]["window"]<.1


def test_observed_repetition_replaces_default_success_and_learning_relaxes_it():
    s=scene("idle",seconds=0)
    responses=[]
    for t in (60,150,240,330,420):
        row=dict(op="listen",at=t,lesson="",ok=True)
        s["home"]["episodes"].insert(0,row)
        responses.append(mind.explore(s,row,t))
    assert responses[0]=="ease" and responses[-1]=="monotony"
    assert row["response"]["feeling"]=="无聊"
    bored=engagement.view(s)["bored"]
    learned=dict(op="listen",at=430,lesson="这次有新的测量",ok=True,test={"observations":1,"comparison":"有差异"})
    assert mind.explore(s,learned,430)=="compared"
    assert engagement.view(s)["bored"]<bored


def test_polling_and_missing_time_do_not_cause_emotions(tmp_path):
    s=scene("idle")
    assert abs(engagement.view(s)["bored"]-engagement.view(scene("idle",step=1))["bored"])<.02
    original=copy.deepcopy(s)
    for _ in range(30):mind.feelings(s,950)
    assert s==original
    engagement.resume(s,951)
    assert engagement.view(s)==engagement.view(original)
    s["life"]["mode"]="sleep"
    engagement.advance(s,960,9)
    s["life"]["mode"]="awake"
    assert not engagement.view(s)
    engagement.advance(original,12000,11050)
    assert not engagement.view(original)
    clock=[1850000100.]
    b=Brain(Config(db=tmp_path/"room.db",idle_seconds=600),lambda:clock[0])
    try:
        b.s.update(background=False,initiative=False,routine_on=False)
        b.s["climate"]["until"]=clock[0]+7200
        clock[0]+=3600
        b.tick()
        assert not engagement.view(b.s)
        b.subscribe(screen=True)
        for _ in range(60):
            clock[0]+=10
            b.tick()
        data=b.snapshot()
        assert "_engagement" not in data["state"]
        assert data["psyche"]["environment"]["seconds"]==600
        assert data["psyche"]["environment"]["bored"]>.3
        assert not b.speaking and not b.history(3)
        json.dumps(data["psyche"])
    finally:
        b.close()


def test_pride_and_reticence_are_not_scripted_together():
    s=scene("idle",0)
    def feel(felt,aims,agency="自己"):
        moment=Moment(feeling="平静",felt=felt,aims=aims,agency=agency)
        s["_feelings"]=[affect.frame(moment,100)]
        return mind.feelings(s,100)["presentation"]
    private=feel({"骄傲":.88},{"保留":.81})
    assert private["骄傲"]>.7 and private["自夸"]==0
    show=feel({"骄傲":.88},{"分享":.86,"玩闹":.78})
    assert show["自夸"]>.35 and mind.outward(s,100)["pride"]>.55
    hesitant=feel({"胆怯":.78,"难堪":.59},{"坦白":.76,"保留":.83})
    assert min(held:=hesitant["有顾虑"],hesitant["想表达"],hesitant["别扭"],hesitant["胆怯"])>.45
    assert mind.delivery(s,100)["hesitation"]>.45
    assert feel({"不耐烦":.92},{"争辩":.84})["反讽"]==0
    assert feel({"得意":.6},{"反讽":.79})["反讽"]>.65
    assert mind.feelings(s,11000)["presentation"]["有顾虑"]<held


def test_same_motion_distinguishes_a_different_page_and_a_new_colour():
    rng=random.Random(574)
    for op,count,expected in (("read",len(home.PAGES),"noticed"),("mix",5,"learn")):
        s=scene("idle",0)
        h=s["home"]
        for i in range(count+1):
            job=home.begin(h,op,60+i*17)
            now=job["until"]+.05
            event=home.apply(h,now,True,"bright",rng)
            cue=mind.explore(s,event,now)
            if i==count and op=="read":
                assert event["effect"]==h["episodes"][-1]["effect"]
                assert cue=="monotony"
            else:
                assert cue==expected and event["response"]["feeling"]=="好奇"
                assert engagement.view(s)["repetition"]==0


def test_setbacks_are_not_visitor_pressure_and_both_causes_can_coexist():
    s=scene("idle",0)
    for t in (60,80):
        job=home.begin(s["home"],"taste",t)
        now=job["until"]+.1
        event=home.apply(s["home"],now,True,"bright")
        assert not event["ok"] and mind.explore(s,event,now)=="setback"
    view=mind.feelings(s,now)
    assert view["feelings"]["不耐烦"]>.38 and view["pressure"]==0
    assert "设限" not in view["aims"] and "争辩" not in view["aims"]
    assert "想自己决定" not in affect.willingness(view,0,"一块儿玩点什么？")
    assert "最近有结果的活动" in affect.guidance(view)["环境对自己的影响"]
    mind.react(s,"impatient",now+.1,.64,external=True)
    assert mind.feelings(s,now+.1)["pressure"]==0
    mind.react(s,"impatient",now+1,.84)
    mixed=mind.feelings(s,now+1)
    assert mixed["environment"]["friction"]>.5 and mixed["pressure"]>.35
    assert "设限" in mixed["aims"]


def test_resuming_after_suspended_background_does_not_restore_old_boredom():
    s=scene("same")
    assert engagement.view(s)["irritable"]>.35
    # The app still ticks once a second while its private activities are off.
    engagement.advance(s,950+7200,1)
    assert engagement.view(s)["seconds"]==1 and not engagement.view(s)["bored"]
    assert not engagement.change_of_scene(s)
    home.begin(s["home"],"mix",8150)
    engagement.advance(s,8151,1)
    assert engagement.view(s)["seconds"]==2
    home.move(s["home"],"window",8151)
    engagement.advance(s,8151.1,.1)
    assert home.walking(s["home"],8151.1) and not engagement.view(s)["seconds"]


def test_current_boredom_does_not_reopen_a_past_disagreement(tmp_path):
    now=1850000100.
    b=Brain(Config(db=tmp_path/"recent.db"),lambda:now)
    try:
        for offset,cue,text in ((600,"hurt","你真讨厌。"),(590,"soothe","对不起。")):
            origin=b.store.append(now-offset,b.s["session"],"user",text,"text")
            b.experience.conversation(b.s,now-offset,text,origin,cue)
        for t in range(int(now)-890,int(now)+1,10):
            engagement.advance(b.s,t,10,reading=True)
            if (now-t)%90==0:
                engagement.result(b.s,t,"phone",repeat=True)
        for prompt in ("你现在为什么烦躁？","你为什么无聊？","你为什么不耐烦？"):
            assert mind.asks_about_mood(prompt)
            facts,links=b.experience.recollect(b.s,now,prompt,())
            assert not links and "当时的来源" not in facts
            assert facts["最近留意的活动"]=="看手机"
        explicit,links=b.experience.recollect(b.s,now,"还记得上次哪句话惹你生气吗？",())
        assert links and explicit["当时的来源"]["后来已缓和"]
        assert "真讨厌" in explicit["当时的来源"]["对方原话"]
    finally:b.close()


def test_new_evidence_recovers_interest_and_late_night_favours_rest():
    assert mind.asks_about_mood("你一个人在房间里不觉得闷吗？")
    assert not mind.asks_about_mood("我今天好无聊呀。")
    def sample(hour,progress=False):
        start=int(datetime(2026,12,15,hour,10).timestamp())
        s=mind.initial(start)
        s.update(home=home.initial(start),life=routine.initial(start),routine_on=True,activity="翻手机")
        for now in range(start+1,start+901):
            mind.settle(s,now)
            engagement.advance(s,now,1,reading=True)
            if (now-start)%90==0:
                fresh=progress and now-start>=720
                engagement.result(s,now,"phone",new=fresh,repeat=not fresh,meaningful=fresh)
        return s
    repeated,renewed,night=sample(14),sample(14,True),sample(2)
    assert engagement.change_of_scene(repeated) and not engagement.change_of_scene(renewed)
    assert engagement.view(renewed)["irritable"]<.2*engagement.view(repeated)["irritable"]
    assert engagement.view(night)["explore"]<.55*engagement.view(repeated)["explore"]
    assert mind.feelings(night,night["updated"])["feelings"]["疲倦"]>.5
