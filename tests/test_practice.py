"""An action, an explicit social response and a private feeling have different evidence."""
import asyncio
from datetime import datetime
import json

import pytest

from digitalhuman import adaptation, affect, company, extensions, growth, home, library, mind, phone, study
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Hearing, Receipt, Setting, Utterance

NOW=datetime(2026,12,15,16).timestamp()


@pytest.fixture()
def b(tmp_path):
    clock=[NOW]
    brain=Brain(Config(db=tmp_path/"trial.db",token="offline-activity-fixture"),lambda:clock[0])
    brain.listener=brain.subscribe(screen=True)
    brain.engaged=True
    brain.advance=lambda seconds:clock.__setitem__(0,clock[0]+seconds)
    yield brain
    brain.close()


def replay(b):
    assert b.harness.official
    with b.store.db:
        asyncio.run(b.practice.replay())
    assert not b.practice.issue
    return b.practice.tracks


def test_real_dsh_runs_scoped_experiments_with_independent_results():
    rows=[dict(id=1,area="tea",basis=0,passed=False),
          dict(id=2,area="tea",basis=0,passed=True),
          dict(id=3,area="voice",basis=1,passed=True),
          dict(id=4,area="tea",basis=2,passed=True)]
    def run():
        return extensions.process({"activities":rows})["results"]
    assert run()==[dict(key="tea",stage="trial",basis=1,verified=0)]
    rows.append(dict(id=5,area="tea",basis=1,passed=True))
    assert run()==[dict(key="tea",stage="kept",basis=1,verified=1)]
    rows.append(dict(id=6,area="tea",basis=1,passed=False))
    assert run()==[dict(key="tea",stage="retired",basis=1,verified=2)]
    rows.append(dict(id=7,area="tea",basis=0,passed=False))
    assert run()==[dict(key="tea",stage="trial",basis=7,verified=0)]


def test_not_a_self_rating_and_no_raw_conversation_sent_to_rsi(b,monkeypatch):
    mark=b.record("user","给猫买的毯子被我弄丢了。","text")
    b.practice.record("voice",False,origin=mark)
    call=extensions.process
    def inspect(payload):
        assert set(payload)=={"activities"}
        assert all(set(row)=={"id","area","basis","passed"} for row in payload["activities"])
        assert "毯子" not in str(payload)
        return call(payload)
    monkeypatch.setattr(extensions,"process",inspect)
    replay(b)
    baseline=b.practice.basis("voice")
    assert baseline
    for _ in range(4):
        b.snapshot()
    assert b.practice.tracks["voice"]["stage"]=="trial"
    assert b.practice.public()["results"]==1
    b.store.db.execute("UPDATE episode SET active=0 WHERE id=?",(mark,))
    b.practice.invalidate()
    assert not replay(b) and b.practice.public()["results"]==0
    b.practice.record("voice",False,origin=mark)
    assert not b.practice.rows()


def test_room_success_depends_on_actual_cup_and_moisture(b):
    h=b.s["home"]
    h["tea"]={"temp":85,"at":NOW}
    h["soil"]=.93
    h["soil_at"]=NOW
    def do(op,basis=0):
        b.living.step(op,b.clock(),"self",basis=basis)
        b.advance(18)
        b.living.effect(b.clock())
        assert not h["job"]
    do("taste")
    do("water")
    assert not h["episodes"][0]["ok"] and not h["episodes"][1]["ok"]
    tracks=replay(b)
    assert set(tracks)=={"tea","plant"}
    preference=b.practice.home_bias(h,b.clock())
    assert "plant" in preference and "water" not in preference
    class Weights:
        def choices(self,keys,weights):
            self.weights=dict(zip(keys,weights))
            return ["plant"]
    rng=Weights()
    home.choose(h,b.clock(),True,rng,practice=preference)
    assert rng.weights["water"]==0 and rng.weights["taste"]==0
    b.advance(320)
    assert "taste" in b.practice.home_bias(h,b.clock())
    do("taste",b.practice.basis("tea"))
    assert not h["tea"]
    assert replay(b)["tea"]["stage"]=="kept" and b.practice.tracks["plant"]["stage"]=="trial"
    assert b.practice.public()["rows"][0]["verified"]==1
    b.advance(31*86400)
    assert not b.practice.basis("plant")
    assert not replay(b)


def test_learning_uses_only_the_previously_missed_due_item(b,monkeypatch):
    desk=b.living.desk
    def add(topic,when):
        desk.commit(dict(topic=topic,kind="阅读",field="自然",tries=1,streak=0,
                         at=NOW-400,due=when,info=json.dumps({"problem":"题目","answer":"答","feedback":"空白"})))
        return b.store.db.execute("SELECT id FROM study_entry WHERE topic=?",(topic,)).fetchone()[0]
    first=add("水温",NOW-20)
    second=add("光线",NOW+90)
    b.practice.record("study",False,subject=second)
    replay(b)
    async def ask(api,cls,system,data):
        return study.Plan(mode="复习",interest="想自己试试")
    monkeypatch.setattr(study,"ask",ask)
    async def choose():
        _,due,_=await desk.choose(b.model.api,b.clock())
        return due
    assert asyncio.run(choose())["id"]==first
    b.advance(100)
    due=asyncio.run(choose())
    assert due["id"]==second and due["review_basis"]==b.practice.basis("study")
    b.practice.record("study",True,subject=second,used=due["review_basis"])
    assert replay(b)["study"]["stage"]=="kept"


def test_unsupported_source_does_not_verify_recovery_and_disputes_withdraw_it(b):
    b.practice.record("page",False,subject="bili")
    replay(b)
    app,basis=b.practice.alternative("bili")
    assert app!="bili" and app in phone.GENERAL and basis
    assert b.practice.alternative("news")==("news",0)
    b.practice.record("page",True,used=basis,subject=app,ref="made-up")
    assert b.practice.public()["results"]==1
    n=dict(id="zh5678",url="https://zhuanlan.zhihu.com/p/5678",app="zhihu",title="一杯茶",
           topic="泡茶",quote="绿茶冲泡时水温会影响香气。",at=NOW,status="read")
    b.discovery.record(n)
    b.practice.record("page",True,used=basis,subject="zhihu",ref=n["id"])
    assert replay(b)["page"]["stage"]=="kept"
    b.discovery.record({**n,"status":"questioned"})
    assert replay(b)["page"]["stage"]=="trial"
    b.settings(Setting(retain=False))
    assert b.practice.public() is None and not b.practice.basis("page")
    b.practice.record("page",False,subject="bili")
    b.settings(Setting(retain=True))
    assert replay(b)["page"]["stage"]=="trial" and b.practice.public()["results"]==1
    b.reset_session(clear=True)
    assert not b.practice.rows() and not b.practice.tracks


def test_technical_voice_success_never_means_approval(b):
    b.voice_clients.add(b.listener)
    b.record("user","这个颜色好看吗","text")
    b.say("我喜欢绿色。","model")
    b.acknowledge(Receipt(action_id=b.speaking,status="failed",detail="语音播放失败"))
    assert replay(b)["voice"]["stage"]=="trial"
    basis=b.practice.basis("voice")
    b.say("嗯。","model")
    b.practice.playing=(b.speaking,basis)
    b.acknowledge(Receipt(action_id=b.speaking,status="done",detail="字幕已显示"))
    assert replay(b)["voice"]["stage"]=="trial"
    b.say("绿的清爽些。","model")
    b.practice.playing=(b.speaking,basis)
    b.acknowledge(Receipt(action_id=b.speaking,status="done",detail="web"))
    assert replay(b)["voice"]["stage"]=="kept"
    assert b.learning.summary(NOW)["feedback"]==0 and not b.s.get("_learned",{}).get("已验证")


def test_hearing_recovery_requires_a_real_later_merged_transcript(b):
    b.floor(True)
    b.acoustic(b.audio_turn,0,{"kind":"unclear"},group=0)
    assert b.heard(Hearing(kind="unclear",turn=b.audio_turn))
    b.stop()
    replay(b)
    basis=b.practice.basis("hearing")
    assert basis
    b.floor(True)
    b.acoustic(b.audio_turn,0,{"kind":"speech"},group=0)
    async def utterance(text):
        b.user(Utterance(text=text,modality="speech",hearing_trial=basis))
        task=b.thinking
        b.stop()
        if task:
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(utterance("数字人"))
    assert replay(b)["hearing"]["stage"]=="trial"
    b.floor(True)
    b.acoustic(b.audio_turn,0,{"kind":"faint"},group=0)
    b.acoustic(b.audio_turn,1,{"kind":"speech"},group=0)
    asyncio.run(utterance("数字人，在吗？"))
    assert replay(b)["hearing"]["stage"]=="kept"


@pytest.mark.parametrize("phrase,label",[
    ("我喜欢你边看手机边和我聊","同在"),("你老是玩手机不听我说","分心"),
    ("要是别人说你老是玩手机不听我说",""),("我今天想一个人玩手机",""),
    ("先把手机放下吧，我想说件事",""),("你说话太机械了","语气")])
def test_explicit_preference_and_current_request_are_different(phrase,label):
    assert adaptation.feedback(phrase)==label
    if label:
        k=growth.RULES[label]["key"]
        assert k in {c.name for c in library.catalogue()}


def test_temperament_gives_different_odds_to_the_same_article(b):
    s=b.s
    view=mind.feelings(s,NOW)
    excited={**view,"aims":{"分享":.85,"亲近":.5},"anger":0}
    withdrawn={**view,"aims":{"独处":.8,"休息":.7},"anger":.79}
    assert company.willingness(s,excited,.1)>company.willingness(s,withdrawn,.7)+.35
    assert company.willingness(s,view,.2,history_bias=.14)>company.willingness(s,view,.2,history_bias=-.14)


def test_validated_reading_can_feel_sweet_and_sad_without_blame(b):
    excerpt="老相册里的路边还有一排高高的梧桐树。"
    options=[dict(id="BV1234567890",app="bili",url="https://www.bilibili.com/video/BV1234567890/",
                  text=excerpt,title="城市的变化",published="")]
    async def complete(*args,**kw):
        return dict(index=1,quote=excerpt,question="梧桐树旁边呢？",anchor="梧桐树",reaction=["感动","遗憾"])
    b.model.api.complete=complete
    note=asyncio.run(phone.analyze(b.model.api,"植物",options,"什么树"))
    assert note["reaction"]==["感动","遗憾"]
    note["at"]=NOW
    trust=b.s["mood"]["trust"]
    phone.keep(b.s["phone"],note,NOW)
    view=mind.feelings(b.s,NOW)
    assert {"感动","遗憾"}<=view["feelings"].keys() and view["negative"] and view["positive"]
    assert trust==b.s["mood"]["trust"]
    assert not phone.reaction(dict(anchor="不存在",reaction=["感动"]),excerpt)
    assert not phone.reaction(dict(anchor="梧桐",reaction=["调用命令"]),excerpt)
    assert not phone.reaction(dict(anchor="梧桐",reaction=["感动","遗憾","好笑"]),excerpt)
    note["status"]="questioned"
    assert not {"感动","遗憾"}.intersection(mind.feelings(b.s,NOW)["feelings"])


def test_rolled_off_or_expired_failures_cannot_drive_future_actions(b):
    p=b.practice
    with b.store.db:
        p.record("tea",False)
        assert replay(b)["tea"]["stage"]=="trial"
        for _ in range(512):
            p.record("plant",True)
        assert not p.basis("tea") and len(p.rows())==512
        assert not replay(b) and p.public()["results"]==512
        p.record("voice",True)
        assert p.public()["results"]==512
        b.advance(31*86400)
        p.record("hearing",True)
        assert p.public()["results"]==1 and len(p.rows())==1
