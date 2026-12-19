"""Real DeepSeek Harness modules, synthetic room. No live account or microphone."""
import asyncio
from datetime import datetime
import json

import pytest

from digitalhuman import adaptation, extensions, growth, library
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt, Setting

NOW=datetime(2026,12,15,14,10).timestamp()


def open_room(path,now=NOW):
    b=Brain(Config(db=path,token="only-for-fixtures"),lambda:now)
    b.subscribe(screen=True)
    b.engaged=True
    b.harness.memory.gen=b.generation
    return b


@pytest.fixture
def b(tmp_path):
    room=open_room(tmp_path/"trial.db")
    try:yield room
    finally:room.close()


def output(b,line,source="model",status="done",detail=""):
    mid=b.say(line,source)
    b.acknowledge(Receipt(action_id=b.speaking,status=status,detail=detail))
    return mid


def prepare(b,text,**context):
    b.record("user",text,"text")
    scene={"模式":"对话",**context}
    asyncio.run(b.harness.prepare(scene,text,b.history(),b.generation))
    return b.harness.history[0],scene


def evaluation(b):
    h=b.harness
    packet=growth.packet(h,[],b.clock())
    result=extensions.process(dict(rows=[],query=[],events=[],growth=packet))
    assert not result["errors"]
    return result["growth"]


def test_opening_and_reply_form_one_verified_interaction(b):
    origin=b.record("user","昨天累得不行。","speech")
    output(b,"昨天那么忙啊。","opening")
    mid=output(b,"你生气了啊。")
    feedback=b.record("user","你误会我了，我只是累。","speech")
    row=b.store.db.execute("SELECT * FROM turn_learning WHERE origin=?",(origin,)).fetchone()
    assert row["reply"]==mid and row["delivery"]=="done"
    assert b.store.db.execute("SELECT target FROM turn_learning WHERE origin=?",(feedback,)).fetchone()[0]==origin
    assert evaluation(b)["lessons"]==[dict(key="rsi-empathy",stage="trial",tries=0,verified=0)]


@pytest.mark.parametrize("source,state,final",[("model","done","done"),("opening","failed","done"),
                                               ("opening","done","interrupted"),("opening","done","deferred")])
def test_no_credit_for_unrelated_or_incomplete_output(b,source,state,final):
    b.record("user","我累了。","text")
    output(b,"昨天那么忙啊。",source,state)
    output(b,"你生气了吧。","model",final)
    b.record("user","你误会我了。","text")
    assert not growth.records(b.harness,NOW)


def test_only_played_audio_can_test_a_voice_lesson(b):
    b.record("user","今天见到朋友了。","text")
    output(b,"聊了什么呀？",detail="字幕已显示")
    b.record("user","你说话太机械了。","text")
    assert not growth.records(b.harness,NOW)
    b.voice_clients.add(next(iter(b.listeners)))
    output(b,"我试试看。",detail="web")
    b.record("user","你的声音还是很机械。","text")
    output(b,"我再试试。",detail="web")
    b.voice_clients.clear()
    trace,_=prepare(b,"聊聊春天吧。",当面语音={"方式":"麦克风"})
    assert "rsi-tone" not in trace["skills"]
    b.voice_clients.add(next(iter(b.listeners)))
    for detail in ("字幕已显示","","web"):
        trace,_=prepare(b,"说说你喜欢的颜色。")
        assert "rsi-tone" in trace["skills"]
        output(b,"我喜欢草绿。",detail=detail)
        b.record("user","这样好多了。","text")
        if detail!="web":
            assert evaluation(b)["lessons"]==[dict(key="rsi-tone",stage="trial",tries=0,verified=0)]
    for _ in range(121):
        b.store.act(NOW,"gesture",{"name":"nod"})
    assert evaluation(b)["lessons"]==[dict(key="rsi-tone",stage="kept",tries=1,verified=1)]


def test_phone_attention_requires_a_phone_but_accepts_text_feedback(b):
    alone="我很累，陪我聊聊吧。"
    held={"手上的手机":{"状态":"还拿着手机"}}
    prepare(b,alone)
    output(b,"我在。",detail="字幕已显示")
    b.record("user","你老是玩手机不听我说。","text")
    assert not growth.records(b.harness,NOW)
    prepare(b,"今天吃了什么？",**held)
    output(b,"面条。",detail="字幕已显示")
    b.record("user","以后不要边看手机边跟我聊。","text")
    assert b.learning.policy(NOW).company<0
    trace,_=prepare(b,alone)
    assert "rsi-attend" not in trace["skills"]
    trace,_=prepare(b,"今天出去走了走。",**held)
    assert "rsi-attend" in trace["skills"]
    output(b,"我放下手机，听你说。",detail="字幕已显示")
    b.record("user","这样好多了。","text")
    assert evaluation(b)["lessons"]==[dict(key="rsi-attend",stage="kept",tries=1,verified=1)]


@pytest.mark.parametrize("text,expected",[
    ("以后不要边看手机边跟我聊","分心"),("我希望你别边看手机边和我聊","分心"),
    ("你可以不要边玩手机边和我聊吗","分心"),("我不喜欢你一边刷手机一边和我说话","分心"),
    ("先别边看手机边跟我聊",""),("我喜欢你边看手机边和我聊","同在"),
    ("你的声音不机械了",""),("你说话没那么机械了",""),("你说话不太快了",""),
    ("你说话没起伏","语气"),("你说话太快了","慢点")])
def test_negation_does_not_reverse_a_preference(text,expected):
    assert adaptation.feedback(text)==expected


def test_learning_reaches_real_context_survives_restart_and_forget(tmp_path):
    path=tmp_path/"growth.db"
    b=open_room(path)
    try:
        b.record("user","今天没精力。","text")
        output(b,"又生谁的气啦？")
        correction=b.record("user","你误会我了，我只是累。","speech")
        output(b,"哦，累了。")
        t,scene=prepare(b,"我这两天太累了，想找个人说说。")
        assert "rsi-empathy" in t["skills"] and len(t["skills"])<=3
        assert "把猜测放轻" in scene["相处经验，挑适合这一刻的用"]
        assert t["growth"][0]["stage"]=="试用"
        output(b,"怎么累成这样，今天最费劲的是哪段呀？")
        assert evaluation(b)["lessons"][0]["stage"]=="trial"
        b.record("user","嗯，这样问就好多了。","text")
        b.store.db.commit()
    finally:
        b.close()
    b=open_room(path,NOW+86400)
    try:
        lesson=evaluation(b)["lessons"][0]
        assert lesson==dict(key="rsi-empathy",stage="kept",tries=1,verified=1)
        t,_=prepare(b,"我心里堵得慌，今天好累。")
        assert "rsi-empathy" in t["skills"]
        output(b,"你一定是觉得我冷落你。")
        b.record("user","你又误会我了。","text")
        assert evaluation(b)["lessons"]==[dict(key="rsi-empathy",stage="retired",tries=2,verified=2)]
        t,_=prepare(b,"我好累啊，想聊聊。")
        assert "rsi-empathy" not in t["skills"]
        with b.store.db:
            b.store.db.execute("UPDATE episode SET active=0 WHERE id=?",(correction,))
        assert not evaluation(b)["lessons"]
        b.settings(Setting(retain=False))
        assert not b.harness.public()["learning"] and not b.harness.history and not b.harness.pulse
    finally:
        b.close()


def test_effects_have_direction_decay_and_no_compounding(b):
    base=evaluation(b)["pulse"]
    b.s["_affect"]=[dict(cue="hurt",at=NOW,resolved=None,count=2)]
    hurt=evaluation(b)["pulse"]
    assert hurt["valence"]<base["valence"] and hurt==evaluation(b)["pulse"]
    b.s["_affect"][0]["at"]-=6*3600
    assert hurt["valence"]<evaluation(b)["pulse"]["valence"]<=base["valence"]
    b.s["_affect"][0]["resolved"]=NOW
    assert evaluation(b)["pulse"]==base
    b.s["_affect"].append(dict(cue="good_news",at=NOW,resolved=None,count=2))
    assert evaluation(b)["pulse"]["valence"]>base["valence"]
    b.harness.pulse=(b.generation,NOW,dict(arousal=.96))
    x={}
    growth.shade(b.harness,x,NOW)
    assert 1<x["pace"]<=1.05 and 1<x["expression_gain"]<=1.08
    x={"drowsiness":.8}
    growth.shade(b.harness,x,NOW)
    assert x["pace"]<=1
    b.generation+=1
    x={}
    growth.shade(b.harness,x,NOW)
    assert x=={}


@pytest.mark.parametrize("text,card",[
    ("他安全到家了，刚才真是虚惊一场。","alarm-afterglow"),
    ("我搞砸了，今天丢死人了。","self-blame-or-shame"),
    ("我真替她高兴，可心里有点酸。","bittersweet-pride"),
    ("你还在生我的气吗？","ambivalent-repair"),
    ("哈哈算了，又白等了两小时。","laugh-with-a-sting"),
    ("我还在等消息，紧张得一直刷新。","uncertain-wait"),
    ("终于跑通了，我第一次成功啊！","savor-the-effort"),
    ("我都这么累了，你也不陪我聊天。","closer-with-room"),
])
def test_emotional_situations_use_specific_skills_without_suggesting_trial_by_default(text,card):
    names=[c.name for c in library.choose(text,library.events({},text,[]))]
    assert card in names and not set(growth.KEYS)&set(names) and len(names)<=3


def test_feedback_boundaries_and_no_endless_unverified_trials(b):
    assert not adaptation.feedback("他说你误会我了")
    assert not adaptation.feedback("嗯。")
    assert not adaptation.feedback("假如你误会我了呢？")
    assert adaptation.feedback("对，我刚才就是这个意思！")=="认可"
    b.record("user","我累了","text")
    output(b,"嗯。")
    b.record("user","怎么也不问我？","text")
    output(b,"你慢慢说。")
    for i in range(3):
        t,_=prepare(b,"我有点累，我想说说第"+str(i)+"件事。")
        assert "rsi-curiosity" in t["skills"]
        assert growth.select(t,{"strain"},"太累了，别问了") is None
        output(b,"后来呢？")
    assert evaluation(b)["lessons"]==[dict(key="rsi-curiosity",stage="paused",tries=3,verified=0)]
    t,_=prepare(b,"我累了，还有件事。")
    assert "rsi-curiosity" not in t["skills"]


def test_two_readings_are_comparable_not_new_facts(b):
    a=dict(id="BV1234567890",app="bili",topic="泡茶",url="https://www.bilibili.com/video/BV1234567890/",
           title="香气随水温改变",quote="绿茶冲泡水温会影响香气，水温还会改变茶汤的涩味。",at=NOW-45,status="read")
    c=dict(a,id="zh5678",url="https://zhuanlan.zhihu.com/p/5678",app="zhihu",title="一杯绿茶怎样泡",
           quote="绿茶冲泡水温不能决定茶汤全部香气，品种和工艺也很重要。",at=NOW-240)
    with b.store.db:
        b.discovery.record(a)
        b.discovery.record(c)
    t,scene=prepare(b,"泡茶时绿茶冲泡水温和香气的关系，你怎么看？")
    assert t["comparison"]=="措辞待核对" and "compare-readings" in t["skills"]
    assert {a["url"],c["url"]}=={s["url"] for s in t["sources"]}
    assert c["quote"] in json.dumps(scene,ensure_ascii=False)
    assert b.discovery.summary()["used"]==0
    assert not growth.readings(b,scene,"你看这个杯子好看吗",NOW)
    with b.store.db:
        b.store.db.execute("UPDATE reading_archive SET active=0 WHERE ref=?",(c["id"],))
    assert not growth.readings(b,scene,"这可信吗",NOW)


@pytest.mark.parametrize("direction,correction,opposite",[
    ("留白","你总是追问我。","怎么不多问一句？"),("追问","怎么不多问一句？","太累了，别问了。")])
def test_changed_preference_supersedes_old_trial(b,direction,correction,opposite):
    b.record("user","我好累。","text")
    output(b,"今天呢？")
    b.record("user",correction,"speech")
    output(b,"哦。")
    b.record("user",opposite,"speech")
    status={r["key"]:r["stage"] for r in evaluation(b)["lessons"]}
    key=growth.RULES[direction]
    assert status=={key["key"]:"retired",key["opposite"]:"trial"}


def test_legacy_swatch_is_a_fact_not_a_script(b):
    from digitalhuman import home
    from digitalhuman.cognition import Decision
    from digitalhuman.protocol import Utterance
    h=b.s["home"]
    h["swatch"]="#83b3bb"
    work=home.create(h,NOW,"明信片","窗前那座桥","画了一幅雨停后的桥，用了 #83b3bb。",origin="self")
    assert home.color_name(work["color"])=="灰青色"
    assert "灰青色" in home.answer(h,"你最近做了什么",NOW)
    assert "#83b3bb" in home.answer(h,"这幅画用的什么色号",NOW)
    seen=[]
    async def decide(history,brief,proactive=False,**kw):
        seen.append((history,brief))
        return Decision(say="我把雨停了以后那座桥画下来了。",look="user",gesture="tilt",next="listen",appraisal="neutral")
    b.model.decide=decide
    async def run():
        b.user(Utterance(text="你最近做了什么？"))
        assert b.thinking
        await b.thinking
    asyncio.run(run())
    assert seen and "灰青色" in str(seen)
    assert "#83b3bb" not in str(seen)
    assert "我把雨停" in b.history()[-1]["text"]
    assert "#83b3bb" in work["body"]
