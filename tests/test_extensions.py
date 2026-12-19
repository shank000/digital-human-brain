"""Project-pinned runtime, personality, withdrawal and a genuine transition into action."""
import asyncio
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import pytest

from digitalhuman import dsh, extensions, mind, personality, phone
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt

NOW=datetime(2026,12,15,15,40).timestamp()


@pytest.fixture
def room(tmp_path):
    b=Brain(Config(db=tmp_path/"room.db",token="a-test-fixture-only"),lambda:NOW)
    b.subscribe(screen=True)
    b.engaged=True
    try:yield b
    finally:b.close()


def test_real_project_plugins_do_not_pass_plain_text_to_scratch(tmp_path,monkeypatch):
    assert dsh.installed_cli()
    assert extensions.installed()==extensions.VERSIONS
    # Verify the effective process configuration and residual files, not just a manifest.
    call=extensions.subprocess.run
    seen=[]
    def inspect(args,**kw):
        seen.append(Path(kw["cwd"]))
        assert "--permission" in args and not any(str(x).startswith("--allow-net") for x in args)
        assert not any("KEY" in k or "TOKEN" in k for k in kw["env"])
        assert "小行星" not in str(args)
        result=call(args,**kw)
        for file in seen[-1].rglob("*"):
            if file.is_file():
                assert "小行星".encode("utf8") not in file.read_bytes()
        return result
    monkeypatch.setattr(extensions.subprocess,"run",inspect)
    info=dict(rows=[dict(id="E1",pool="fact",at=NOW-120,terms=["小行星"],weight=.72),
                   dict(id="E2",pool="fact",at=NOW-110,terms=["小行星"],weight=.82,superseded=True),
                   dict(id="G3",pool="dailyCore",at=NOW-80,terms=[],weight=.8)],
              events=[dict(at=NOW,text="看小行星看得好累。",type="user",eventId="5")],query=["小行星"])
    info["growth"]=dict(now=NOW,trust=45,events=[],rules={},turns=[],notes=[])
    result=extensions.process(info)
    assert result["growth"]["pulse"] and not result["growth"]["lessons"]
    assert not result["errors"] and set(result["activity"])==set(extensions.VERSIONS)-{"dsh-memory-evolve"}
    assert result["matched"]==["E1"] and "G3" in result["ids"] and "E2" not in result["ids"]
    assert seen and not seen[0].exists() and "小行星" not in str(result)
    assert result["soul"]==personality.SOUL and result["signals"]


@pytest.mark.parametrize("restriction",["private","phone","expired","forgotten","held","normal","failed"])
def test_extension_scope_matches_room_memory(room,restriction,monkeypatch):
    b=room
    old=b.record("user","我喜欢暗蓝色。","text")
    b.record("assistant","换成浅蓝。","model")
    b.record("user","我在想蓝色的事。","speech")
    used=[]
    scene={}
    trace={}
    b.harness.memory.gen=b.generation
    b.harness.memory.refs=[old]
    if restriction=="private":b.s["retain"]=False
    if restriction=="phone":b.correspondence.on_phone=True
    if restriction=="expired":b.generation+=1
    if restriction=="held":b.attention.holding=True
    if restriction=="forgotten":b.store.db.execute("UPDATE episode SET active=0")
    def run(payload):
        used.append(payload)
        if restriction=="failed":raise RuntimeError("secret detail from worker")
        return dict(activity=["dsh-remember"],errors=[],ids=[f"E{old}","E9999"],signals={},matched=[f"E{old}"])
    monkeypatch.setattr(extensions,"process",run)
    asyncio.run(extensions.enrich(b.harness,scene,b.history(),"蓝色",b.generation,trace))
    if restriction=="normal":
        assert len(used)==1 and len(used[0]["events"])==2
        assert "浅蓝" not in str(used) and "暗蓝" in str(scene)
        assert b.harness.memory.refs==[old]
    elif restriction=="failed":
        assert "plugin_error" in trace and "secret" not in str(trace) and not scene
    else:
        assert not used and not trace and not scene


def test_character_remains_itself_under_fatigue_and_tension(room):
    b=room
    rested=personality.expression(b.s,0,{})
    drained=personality.expression(b.s,1,{"tension":{"strength":.85}})
    assert drained["健谈"]<rested["健谈"]-.4 and drained["主见"]==rested["主见"]
    assert personality.public(mind.feelings(b.s,NOW))["code"]=="ENFP"
    assert len(personality.CHARACTER["facets"])==6
    alt=deepcopy(personality.PROFILE)
    alt["preferences"]["E"]=.49
    quieter=personality.build(alt)
    assert quieter["code"]=="INFP" and .001<rested["健谈"]-personality.expression(b.s,0,{},quieter)["健谈"]<.05
    alt["preferences"]["F"]=3.
    with pytest.raises(ValueError):personality.build(alt)


def test_unanswered_exchanges_influence_feeling_without_assigning_intent(room):
    b=room
    trust=b.s["mood"]["trust"]
    view=mind.feelings(b.s,NOW)
    changes=[]
    for i in range(3):
        now=NOW+60*i
        b.rhythm.waiting=dict(start=now-32)
        changes.append(b.rhythm.withdraw(b.rhythm.waiting,now,view))
        assert not b.rhythm.waiting and b.rhythm.noticed
    assert changes[0].felt["失落"]>0 and "委屈" in changes[1].felt and changes[-1].felt["生气"]>.4
    assert changes[-1].agency=="未知" and b.s["mood"]["trust"]==trust
    later=b.rhythm.withdraw(dict(start=NOW+3000),NOW+3032,view,alone=True)
    assert "生气" not in later.felt


@pytest.mark.parametrize("delivery",["done","interrupted","failed","typing","quiet","self","silent","misreport"])
def test_departure_uses_an_existing_action_only_and_can_be_interrupted(room,delivery):
    async def run():
        b=room
        b.connected_at=NOW-240
        b.s.update(last_user=NOW-75,last_spoke=NOW-51,last_self=NOW-1000,initiative=True)
        b.rhythm.turns=3
        b.record("user","知道啦。","text")
        b.record("assistant","今天的水有点凉。","model")
        if delivery=="quiet":b.s["quiet"]=True
        if delivery=="self":b.s["last_self"]=NOW-5
        async def complete(*args,**kw):
            return dict(say={"misreport":"茶已经泡好了。","silent":""}.get(delivery,"我去泡杯茶。"))
        b.model.api.complete=complete
        launched=[]
        pending=b.departure.consider("tea",NOW,launched.append)
        if delivery in ("quiet","self"):
            assert not pending and not launched
            return
        assert pending
        if delivery=="typing":
            task=b.thinking
            b.composing()
            await asyncio.gather(task,return_exceptions=True)
            assert not launched and not b.speaking and not b.departure.resume
            return
        await b.thinking
        if delivery in ("silent","misreport"):
            assert launched==[NOW] and not b.speaking
            return
        assert not launched and b.speaking and b.history(1)[0]["source"]=="departure"
        receipt=Receipt(action_id=b.speaking,status=delivery)
        assert b.acknowledge(receipt)
        assert launched==([NOW] if delivery=="done" else [])
        assert not b.acknowledge(receipt) and len(launched)<=1
        assert not b.departure.resume
    asyncio.run(run())


@pytest.mark.parametrize("delivery",["done","interrupted","failed","disabled","limit","busy","silent"])
def test_announced_phone_visit_starts_once_after_its_own_receipt(room,monkeypatch,delivery):
    async def run():
        b=room
        b.connected_at=NOW-240
        b.s.update(last_user=NOW-146,last_spoke=NOW-126,last_self=NOW-1000,initiative=True,phone_on=True)
        b.rhythm.turns=3
        b.record("user","那好。","text")
        b.record("assistant","我还不太想睡。","model")
        async def complete(*args,**kw):
            return dict(say="" if delivery=="silent" else "困归困，先瘫着刷会儿手机。")
        b.model.api.complete=complete
        visits=[]
        async def read(*args,**kwargs):
            visits.append((args[1],args[4]))
        monkeypatch.setattr(b,"_read_page",read)
        topic="夜空"
        assert not b.start_reading(topic,app="bili")
        assert b.phase=="initiating" and not visits
        await b.thinking
        if delivery!="silent":
            assert b.speaking and b.history(1)[0]["source"]=="departure" and not b.screen
            if delivery=="disabled":b.s["phone_on"]=False
            if delivery=="busy":b.s["busy"]=True
            if delivery=="limit":b.s["phone"].update(day=phone.date(NOW),attempts=phone.LIMIT)
            status=delivery if delivery in ("interrupted","failed") else "done"
            receipt=Receipt(action_id=b.speaking,status=status)
            assert b.acknowledge(receipt)
            assert not b.acknowledge(receipt)
        if delivery in ("done","silent"):
            assert b.phase=="reading" and b.screen["stage"]=="search" and b.screen["app"]=="bili"
            assert b.s["activity"]=="翻手机" and phone.used(b.s["phone"],NOW)==1
            await b.thinking
            assert visits==[(topic,"bili")]
        else:
            assert not b.screen and not b.thinking and not visits
            assert phone.used(b.s["phone"],NOW)==(phone.LIMIT if delivery=="limit" else 0)
    asyncio.run(run())


def test_reading_has_duration_and_a_mic_opening_differs_from_stopping(room,monkeypatch):
    b=room
    monkeypatch.setattr(phone.random,"uniform",lambda *args:1.)
    note=dict(id="note-1",app="bili",title="天文科普",topic="科学",quote="夜色里的星光"*12,
              device={"核对到同一标题":True},comments=["新发现","月相"])
    monkeypatch.setattr(b.android,"public",lambda:dict(connected=True,state="public",app="bili"))
    normal=phone.reading_span(b.s,note,.1)
    assert 55<=normal<=162 and phone.reading_span(b.s,note,.96)<normal
    b._linger(note,NOW)
    assert b.phase=="reading" and b.leisure["until"]>NOW+45 and b.screen["on_device"]
    b.floor(True)
    assert b.phase=="idle" and b.screen and b.leisure and b.snapshot()["state"]["phone"]["together"]
    b.stop()
    assert b.phase=="idle" and b.screen is None and b.leisure is None


def test_shortcuts_and_private_practice_use_the_same_character_file():
    from digitalhuman import ambition, cognition, community, pocket, style_trials
    soul=(dsh.DEPLOY/"SOUL.md").read_text("utf8").strip()
    quick=cognition.conversational_repair({"未完的话":"改口","当面语音":{"话音重叠":{}}},"你愿不愿意陪我看日出？",[])
    assert quick
    for prompt in (quick[0]["content"],cognition.SYSTEM,cognition.CHOOSE_SONG,
                   style_trials.writer(""),ambition.DECIDE,ambition.MAKE,pocket.PLAN,community.PUBLISH):
        assert prompt.count(soul)==1


def test_evolve_replays_unique_scoped_corrections_without_promoting_or_resurrecting_them():
    from digitalhuman import growth
    turns=[dict(id=i,signal=s,card="") for i,s in (
        (1,"误读"),(1,"误读"),(2,"误读"),(3,"太冲"),(4,"太冲"),(5,"过平"),(6,"留白"))]
    result=extensions.process(dict(rows=[],query=[],events=[],growth=dict(now=NOW,trust=45,
        events=[],rules=growth.RULES,turns=turns,notes=[])))
    assert not result["errors"] and "dsh-memory-evolve" in result["activity"]
    data=result["growth"]
    assert data["corrections"]=={"rsi-empathy":2,"rsi-vivid":1,"rsi-space":1}
    assert all(x["stage"]!="kept" for x in data["lessons"])
    trace={"growth":[dict(skill=k,stage="试用") for k in ("rsi-empathy","rsi-space")],
           "corrections":data["corrections"]}
    assert growth.select(trace,{"hurt"},"我很难过")=="rsi-empathy"
    trace["growth"][0]["stage"]="停用"
    assert growth.select(trace,{"hurt"},"我很难过")=="rsi-space"
    assert not growth.select(trace,{"agency"},"去看看")


def test_world_ranks_the_more_specific_admitted_reference_first():
    terms=["大气","星光","折射"]
    rows=[dict(id="E"+str(i),pool="fact",at=NOW-i*60,weight=.8,terms=keys)
          for i,keys in enumerate([["星光"],terms,terms[:2]],1)]
    data=extensions.process(dict(rows=rows,events=[],query=terms))
    assert not data["errors"] and "dsh-world" in data["activity"]
    assert data["matched"][0]=="E2" and set(data["matched"])<=set(data["ids"])
    assert not any(term in str(data["matched"]) for term in terms)
