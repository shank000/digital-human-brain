import pytest

from digitalhuman import enactment,habitat,home,inquiry,mind
from digitalhuman.agent import Brain
from digitalhuman.config import Config

NOW=1797306800.


def finish(h,op,now=NOW):
    job=home.begin(h,op,now)
    assert home.apply(h,job["until"]-.002,False,"bright") is None
    return home.apply(h,job["until"]+.1,False,"bright")


def test_ideas_only_become_observations_after_the_last_complete_traversal():
    h=home.initial(NOW)
    job=home.begin(h,"pendulum",NOW)
    assert job["swing"]["cycles"]==30 and job["swing"]["period"]==pytest.approx(.802,abs=.002)
    t=job["until"]
    assert inquiry.tell(h,t-.08)["已经数完的来回"]==29
    assert not h.get("findings") and not h["episodes"]
    h["job"]=None
    assert not home.apply(h,t+1,False,"bright") and not h["episodes"]
    first=finish(h,"pendulum",t+2)
    initial=first["test"]
    assert initial["expected"]==30 and initial["measured"]==pytest.approx(24.07,abs=.02)
    assert inquiry.next_test(h,t+60)=="longswing"
    assert not initial.get("comparison")
    longer=finish(h,"longswing",t+61)
    assert longer["test"]["measured"]/initial["measured"]==pytest.approx(1.5,abs=.002)
    assert "多用了" in longer["test"]["comparison"]
    assert not inquiry.next_test(h,t+101)
    repeat=finish(h,"pendulum",t+105)["test"]
    assert repeat["expected"]==initial["measured"] and repeat["surprise"]==0
    assert repeat["confidence"]>initial["confidence"]
    assert "短线" in home.describe(h,t+144)["桌边与窗边"]["对照结果"]


def test_hypothesis_revises_the_action_policy_without_faking_the_other_result():
    class Probe:
        def choices(self,ops,weights):
            self.table=dict(zip(ops,weights))
            return ["music"]
    rng=Probe()
    h=home.initial(NOW)
    home.choose(h,NOW,False,rng)
    baseline=rng.table["longswing"]
    finish(h,"pendulum")
    home.choose(h,NOW+44,False,rng)
    assert rng.table["longswing"]>baseline*3 and rng.table["pendulum"]==0
    assert "longswing" not in h["findings"]
    assert inquiry.next_test(h,NOW+8000)==""


def test_sand_is_time_based_and_wind_bell_uses_the_window():
    h=home.initial(NOW)
    a=finish(h,"sand")
    assert inquiry.sand_left(h,a["at"]+10)==20
    assert not finish(h,"sand",a["at"]+11)["ok"]
    assert inquiry.sand_left(h,a["at"]+31)==0
    assert not inquiry.instruments(h,NOW)["chime"]
    assert finish(h,"chime",NOW+50)["test"]["measured"]=="没响"
    e=finish(h,"open",NOW+70)
    assert "开一条缝" in e["test"]["comparison"] and inquiry.instruments(h,NOW+80)["chime"]
    assert not finish(h,"open",NOW+88)["ok"]
    assert h["findings"]["breeze"]["count"]==1
    assert finish(h,"shut",NOW+94)["test"]["measured"]=="没响"


def test_same_event_feels_different_after_learning_and_restoring(tmp_path):
    path=tmp_path/"room.db"
    t=[NOW]
    b=Brain(Config(db=path),lambda:t[0])
    def use(op):
        b.living.step(op,t[0],"voluntary")
        t[0]=b.s["home"]["job"]["until"]+.1
        b.living.effect(t[0])
        return b.s["home"]["episodes"][0]
    try:
        b.s["mood"]["trust"]=.26
        first=use("pendulum")
        assert first["response"]["feeling"]=="惊讶"
        view=mind.feelings(b.s,t[0])
        assert view["feelings"]["惊讶"]>0 and view["aims"]["探索"]>0
        value=use("longswing")
        assert value["response"]["feeling"]=="惊喜"
        assert b.s["mood"]["trust"]==.26
        recent=b.snapshot()["state"]["home"]
        assert recent["instruments"]["swing"] and "铜坠" in recent["inventory"]["stations"]["desk"]
        assert not b.speaking and not b.history()
    finally:b.close()
    b=Brain(Config(db=path),lambda:t[0])
    try:
        result=use("pendulum")
        assert result["response"]["feeling"]=="满足"
        assert result["response"]["strength"]<first["response"]["strength"]
        assert result["test"]["observations"]==2
        assert habitat.conflict("我刚翻了沙漏。",b.s,t[0])
        assert habitat.conflict("风铃还在响。",b.s,t[0])
        assert not habitat.conflict("要是开窗，风铃就会响。",b.s,t[0])
    finally:b.close()


@pytest.mark.parametrize("text,op",[("你试试短摆吧","pendulum"),("把线放长一点再试试","longswing"),
    ("把那个沙漏翻过来吧","sand"),("听听风铃","chime"),("别去翻沙漏",""),("我家有沙漏","")])
def test_activities_available_for_voluntary_offers_only(text,op):
    assert enactment.invitation(text)==op
