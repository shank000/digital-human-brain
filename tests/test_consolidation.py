"""Source recall is separate from quizzes, model calls and factual agreement."""
import asyncio
from datetime import datetime

import pytest

from digitalhuman import ambition,consolidation,growth
from digitalhuman.agent import Brain
from digitalhuman.config import Config

T=datetime(2026,12,16,15).timestamp()


@pytest.fixture
def room(tmp_path):
    b=Brain(Config(db=tmp_path/"isolated.sqlite3",token="unused"),lambda:T)
    b.s.update(phone_on=True,routine_on=False,background=True,retain=True,initiative=True,
               quiet=False,busy=False,living_on=True,last_user=T-60,last_spoke=T-65,last_activity=T-65)
    b.s["home"].update(day="2026-12-16",plans=ambition.LIMIT,
                       next_move=T+1000,next_plan=T+1100,study_at=T-35)
    try:yield b
    finally:b.close()


def origin(idx=1):
    return dict(app="bili",id=f"BV{idx:010}",url=f"https://www.bilibili.com/video/BV{idx:010}/",
                topic="音乐",title=f"发声的原理与实验{idx}",quote="同一音高的不同乐器，泛音分布对听到的音色有明显影响。",
                question="泛音是什么？",focus="泛音",at=T-120+idx,status="read")


def peer(idx=1):
    return dict(app="zhihu",id=f"zh{7630+idx}",url=f"https://zhuanlan.zhihu.com/p/{7630+idx}",
                topic="音乐",title="音高与音色实验",quote="即使演奏同一音高，不同乐器的泛音强度也有不同，因而能区分音色。",
                at=T-80+idx,status="read")


def test_mask_retry_adoption_and_withdrawal_change_what_can_be_shown(room):
    d=room.discovery
    # Distinct exercises (different anchors), no copied title or answer in the masked clue.
    samples=[
        ("泛音","同一音高的不同乐器，泛音分布对听到的音色有明显影响。","即使演奏同一音高，不同乐器的泛音强度也有不同，因而能区分音色。"),
        ("节拍","听音乐的时候，节拍让一段旋律产生可以预测的强弱变化。","器乐练习时，同一段旋律的节拍稳定，强弱变化才容易分辨。"),
        ("和弦","吉他伴奏的和弦转换需要留意左手按弦的先后顺序。","练习吉他伴奏时，左手要根据和弦的转换提前找到指板位置。")]
    for i,(key,quote,alt) in enumerate(samples,1):
        d.record(dict(origin(i),quote=quote,question=key+"的传播范围有多大？",focus=key))
        d.record(dict(peer(i),quote=alt,title=key+"与训练"))
    for _ in samples:d.consolidate(T)
    report=d.cross_report()
    assert report==dict(checked=3,linked=3,first=1,retry=2,adapted=1,topics=["音乐"],pending=0)
    assert not room.living.desk.public()["progress"]["passed"]
    assert not d.summary()["used"]
    context={"联想到的阅读":{"凭据":origin()["id"]}}
    found=growth.readings(room,context,"这个有其他来源可以对照吗？",T)
    assert found[1]["id"]==peer()["id"]
    d.record(dict(peer(),status="questioned",at=T))
    assert not d.cross.outcomes and not d.cross_report()["linked"]
    for _ in samples:d.consolidate(T)
    assert d.cross_report()["linked"]==2 and not d.cross_report()["adapted"]
    assert not d.cross.outcomes[origin()["id"]]
    assert not any(x["id"]==peer()["id"] for x in growth.readings(room,context,"这个可信？",T))
    room.reset_session(True)
    assert not d.cross_report()["checked"] and not d.cross.outcomes


def test_similar_reprints_time_and_untrusted_questions_do_not_supply_knowledge(room):
    d=room.discovery
    a=origin()
    near=dict(peer(),quote=a["quote"].replace("明显","较明显"))
    assert consolidation.reprint(a,near)
    for x in (a,near,dict(peer(10),at=T+300),
              dict(origin(3),question="泛音和我的私人账号有什么关系？"),
              dict(origin(4),question="泛音是什么？",focus="不存在"),
              dict(origin(5),status="questioned"),
              dict(origin(6),focus="",comments=["泛音有影响。"])):
        d.record(x)
    for _ in range(8):d.consolidate(T)
    assert d.cross_report()["checked"]==1 and not d.cross_report()["linked"]


@pytest.mark.parametrize("condition",["idle","retain","initiative","phone_on","living_on","quiet","busy","typing","pending","live"])
def test_room_clock_respects_limits_and_never_uses_a_model_for_local_lookup(room,condition,monkeypatch):
    b=room
    b.discovery.record(origin())
    b.discovery.record(peer())
    if condition in ("retain","initiative","phone_on","living_on"):b.s[condition]=False
    if condition in ("quiet","busy"):b.s[condition]=True
    if condition=="typing":b.typing_until=T+11
    if condition=="pending":b.s["last_user"]=T-6
    if condition=="live":b.live_call=True
    monkeypatch.setattr(b,"_autonomous",lambda t:None)
    async def run():
        for _ in range(3):b.tick()
        assert b.discovery.cross_report()["checked"]==int(condition=="idle")
        assert b.s["home"]["plans"]==ambition.LIMIT and not b.thinking and not b.history()
        if condition=="idle":
            assert b.living.desk.progress()["跨平台回查"]["遮词查找"]==1
            assert not b.living.desk.public()["total"]
        if condition=="retain":assert not b.living.desk.public()
    try:asyncio.run(run())
    finally:b.live_call=False


def test_pooled_results_are_a_prior_only_and_local_counterexamples_win():
    c=consolidation.CrossReading()
    assert not c.choose("泡茶")
    c.scores["音乐"].update(context=2)
    assert c.choose("音乐") and not c.choose("泡茶")
    c.scores["回声"].update(context=3)
    assert c.choose("泡茶")
    assert "泡茶" not in c.public()["topics"]
    c.scores["泡茶"].update(question=2)
    assert not c.choose("泡茶") and c.choose("回声")


def test_too_short_mask_is_not_a_failed_attempt_or_a_learning_success(room):
    d=room.discovery
    d.record(dict(origin(),question="泛音？"))
    d.record(peer())
    d.consolidate(T)
    assert d.cross_report()["linked"]==1
    assert not d.cross_report()["retry"] and not d.cross_report()["adapted"]
    assert not d.cross.scores["音乐"]
