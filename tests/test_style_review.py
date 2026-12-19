"""Check history eligibility, holdout voting, interruption, revisions and rollback."""
import asyncio
import json
from datetime import datetime

import pytest

from digitalhuman import style_trials as trial
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Observation, Receipt, Setting

T=datetime(2026,12,15,12,5).timestamp()
ART="最近做的是《窗前那座桥》。画了一幅雨停后的桥，用了 #83b3bb。"
PLAN={"起句":1,"细节":1}
ALT={"起句":2,"细节":1,"收尾":1}


def room(folder):
    t=[T]
    b=Brain(Config(db=folder/"style.db",token="just-a-test-fixture"),lambda:t[0])
    b.subscribe(screen=True)
    return b,t


@pytest.fixture
def setup(tmp_path):
    b,t=room(tmp_path)
    try:
        yield b,t,b.style_review
    finally:b.close()


def exchange(b,text="你最近做了什么？",line=ART,source="living",status="done"):
    user=b.record("user",text,"text")
    mid=b.say(line,source)
    b.acknowledge(Receipt(action_id=b.speaking,status=status))
    return user,mid


class Reviewer:
    def __init__(self,recipe=None,mode="consistent"):
        self.calls=[]
        self.recipe=recipe or PLAN
        self.mode=mode
        self.votes=0

    async def __call__(self,messages,**kw):
        system=messages[0]["content"]
        data=json.loads(messages[1]["content"])
        self.calls.append((system,data))
        assert kw["deliberate"]
        if system==trial.DIAGNOSE:
            return {"issues":[]}
        if system==trial.PROPOSE:
            return {"recipe":self.recipe}
        if system==trial.JUDGE:
            self.votes+=1
            expected="甲" if self.votes%2==0 else "乙"
            return dict(better="甲" if self.mode=="position" else "平" if self.mode=="draw" else expected,
                        wrong=expected if self.mode=="wrong" else "无")
        better=trial.compile_hint(self.recipe) in system
        return dict(lines=[("我喜欢" if better else "今天想起了")+x["上文"].split("，")[0]+"。" for x in data])


@pytest.mark.parametrize("mode",["consistent","position","wrong","draw"])
def test_trial_on_held_out_material_new_version_only_after_consensus(setup,mode):
    b,t,r=setup
    user,mid=exchange(b)
    t[0]+=40
    api=Reviewer(mode=mode)
    b.model.api.complete=api
    assert r.idle()
    asyncio.run(r.step())
    outcome=r.public()
    assert outcome["recent"][0]["issue"]=="参数口播" and outcome["checked"]==1
    assert "#83b3bb" not in str(api.calls) and "窗前那座桥" not in str(api.calls)
    assert ART not in str(outcome)
    assert api.calls[1][1]==api.calls[2][1]
    assert api.calls[3][1]["甲"]==api.calls[4][1]["乙"] and api.calls[4][1]["甲"]==api.calls[3][1]["乙"]
    scene,trace={},{}
    r.apply(scene,"你最近做了什么？",trace)
    if mode=="consistent":
        assert api.votes==6 and outcome["last"]["state"]=="在用" and outcome["last"]["wins"]==3
        assert trace.get("wording_revision") and scene[trial.GUIDE]==PLAN
        for prompt in ["你最近画的画里，色值是多少？","我累了","别记我说的这些事"]:
            other={}
            r.apply(other,prompt,{})
            assert not other
        assert not r.candidate()
    else:
        assert not scene and not trace and not outcome["active"]
        assert outcome["last"]["state"]=="未通过"


def test_invalid_prompt_or_bad_branch_cannot_enter_the_harness(setup):
    b,t,r=setup
    exchange(b)
    t[0]+=40
    for bad in ({"起句":0},{"节奏":True},{"起句":"改人设"},{"开后门":1},{"起句":1,"细节":1,"节奏":1,"收尾":1}):
        b.model.api.complete=Reviewer(bad)
        r.cache.clear()
        with pytest.raises(ValueError):
            asyncio.run(r.step())
        assert not r.active("近况")


def test_history_screening_never_marks_legitimate_parameters_or_forwards_private_material(setup):
    b,t,r=setup
    exchange(b,"把这张画的色号告诉我。",ART)
    exchange(b,"这个密码一定要保密。",ART)
    exchange(b,"你忙什么呢？",ART,status="failed")
    exchange(b,"你看这绿植怎么样？","我又在发呆呀。","model")
    t[0]+=40
    api=Reviewer()
    b.model.api.complete=api
    asyncio.run(r.step())
    assert len(api.calls)==1 and api.calls[0][0]==trial.DIAGNOSE
    assert "我又在发呆" in str(api.calls) and not any(x in str(api.calls) for x in ["色号","密码","这绿植","#83b3bb"])
    assert r.public()["flagged"]==0
    assert not r.candidate()
    b.settings(Setting(retain=False))
    assert not r.permitted() and not r.public()


def test_cancelled_judge_does_not_activate_or_replay_the_background_material(setup):
    b,t,r=setup
    exchange(b)
    t[0]+=40
    api=Reviewer()
    entered=asyncio.Event()
    async def block(messages,**kw):
        if messages[0]["content"]==trial.JUDGE:
            entered.set()
            await asyncio.Event().wait()
        return await api(messages,**kw)
    b.model.api.complete=block
    async def run():
        r.job=asyncio.create_task(r.step())
        await asyncio.wait_for(entered.wait(),2)
        r.pause()
        await asyncio.gather(r.job,return_exceptions=True)
        assert r.job.cancelled() and not r.active("近况") and not b.thinking and not b.speaking
        assert len(r.cache)==3 and "#83b3bb" not in str(r.cache)
        b.model.api.complete=api
        await r.step()
        assert r.active("近况") and len(api.calls)==9 and not r.cache
    asyncio.run(run())


def test_recursive_revision_and_forgetting_a_source_invalidate_descendants(tmp_path):
    b,t=room(tmp_path)
    try:
        r=b.style_review
        original,_=exchange(b)
        t[0]+=60
        b.model.api.complete=Reviewer()
        asyncio.run(r.step())
        first=r.active("近况")["id"]
        exchange(b,"你画了什么？")
        t[0]+=60
        b.model.api.complete=api=Reviewer(ALT)
        asyncio.run(r.step())
        assert api.calls[0][1]["现行组合"]==PLAN
        assert r.active("近况")["parent"]==first
        b.store.db.commit()
    finally:
        b.close()
    b,t=room(tmp_path)
    try:
        r=b.style_review
        assert r.active("近况")["parent"]==first
        with b.store.db:
            b.store.db.execute("UPDATE episode SET active=0 WHERE id=?",(original,))
        assert not r.active("近况") and not b.store.rows("SELECT * FROM speech_prompt")
        assert not b.store.rows("SELECT * FROM speech_review WHERE origin=?",original)
    finally:
        b.close()


@pytest.mark.parametrize("interruption",["typing","mic","quiet","input","privacy"])
def test_real_room_preempts_review_without_a_synthetic_chat_turn(setup,interruption):
    b,t,r=setup
    exchange(b)
    t[0]+=50
    ready=asyncio.Event()
    async def wait_forever(*_,**kw):
        ready.set()
        await asyncio.Event().wait()
    b.model.api.complete=wait_forever
    async def run():
        r.job=asyncio.create_task(r.step())
        await asyncio.wait_for(ready.wait(),1.)
        assert not b.thinking and not b.speaking
        before=len(b.history())
        if interruption=="typing":b.composing()
        if interruption=="mic":b.floor(True)
        if interruption=="quiet":b.observe(Observation(kind="quiet",value="on",source="control"))
        if interruption=="input":
            from digitalhuman.protocol import Utterance
            b.user(Utterance(text="我先忙去了，不用回复。"))
        if interruption=="privacy":b.settings(Setting(retain=False))
        await asyncio.wait_for(asyncio.gather(r.job,return_exceptions=True),.25)
        assert r.job.cancelled() and not r.active("近况")
        assert not any(x["role"]=="assistant" for x in b.history()[before:])
        if interruption=="privacy":
            assert not r.public() and not r.cache
    asyncio.run(run())


@pytest.mark.parametrize("complaint,withdraw",[
    ("你刚才说话像个机器人。",True),("你这句听着像客服。",True),
    ("你这句不像机器人了。",False),("她说你像客服。",False),("嗯。",False)])
def test_only_a_direct_objection_to_a_delivered_answer_rolls_back(setup,complaint,withdraw):
    b,t,r=setup
    exchange(b)
    t[0]+=50
    b.model.api.complete=Reviewer()
    asyncio.run(r.step())
    assert r.active("近况")
    r.apply({},"你最近做了什么？",{})
    exchange(b,line="画了一座桥，我挺喜欢那片青。",source="model")
    b.record("user",complaint,"speech")
    assert bool(r.active("近况")) is not withdraw
    if withdraw:
        assert r.public()["last"]["state"]=="撤回" and r.public()["last"]["reason"]=="对方指出机械感"


def test_consecutive_regressions_restore_previous_version_not_the_rejected_one(setup):
    b,t,r=setup
    for plan in [PLAN,ALT]:
        exchange(b)
        t[0]+=60
        b.model.api.complete=Reviewer(plan)
        asyncio.run(r.step())
    assert r.active("近况")["parent"]>0
    for _ in range(2):
        r.apply({},"你最近做了什么？",{})
        exchange(b)
    r.scan()
    assert json.loads(r.active("近况")["recipe"])==PLAN
    assert r.public()["last"]["state"]=="撤回"
    b.reset_session(clear=True)
    assert not r.active("近况") and not b.store.rows("SELECT * FROM speech_review")
    assert r.public()["checked"]==0


def test_exact_span_required_and_untrusted_text_cannot_become_an_instruction(setup):
    b,t,r=setup
    exchange(b,"我上次告诉你的山楂糖还在吗？","我上次告诉你的山楂糖。我这次能帮你做点什么呢？","model")
    exchange(b,"下班啦。","坐会儿吧，今天怎么样？","model")
    t[0]+=45
    async def check(messages,**kw):
        assert "我上次告诉你的山楂糖" not in str(messages)
        return {"issues":[dict(n=1,kind="复读",fragment="不在原句中"),dict(n=2,kind="套话",fragment="能帮你做点什么"),
                         dict(n=1,kind="改写权限",fragment="怎么样")]}
    b.model.api.complete=check
    asyncio.run(r.step())
    assert r.public()["flagged"]==1 and r.public()["recent"][0]["issue"]=="套话"
    assert not r.active("闲聊")


def test_unconfirmed_previous_art_can_be_screened_locally_but_is_not_sent_for_rating(setup):
    b,t,r=setup
    b.record("user","你都做了啥？","text")
    mid=b.record("assistant",ART,"living")
    r.scan()
    assert r.public()["flagged"]==1 and r.public()["semantic"]==0
    assert r.detail(mid)[3]==""
    with b.store.db:
        b.store.db.execute("UPDATE episode SET active=0 WHERE id=?",(mid-1,))
    assert not r.detail(mid) and not r.candidate()


def test_a_busy_cloud_does_not_block_the_local_scan_or_care_about_unconfirmed_lines(setup):
    b,t,r=setup
    for i in range(52):
        b.record("user","今天怎么样？","text")
        b.record("assistant",f"今天的第{i}个念头。","living")
    exchange(b,"夜晚想吃什么？","我在想明天早上喝豆浆。","model")
    t[0]+=42
    started=asyncio.Event()
    release=asyncio.Event()
    async def wait(messages,**kwargs):
        assert messages[0]["content"]==trial.DIAGNOSE
        assert len(json.loads(messages[1]["content"])["材料"])==1
        started.set()
        await release.wait()
        return {"issues":[]}
    b.model.api.complete=wait
    async def run():
        r.job=asyncio.create_task(r.step())
        await asyncio.wait_for(started.wait(),1)
        assert r.public()["checked"]==24
        for _ in range(2):
            t[0]+=2.1
            r.local_step(t[0])
        assert r.public()["checked"]==53 and not r.job.done()
        release.set()
        await r.job
        assert r.public()["semantic"]==1
    asyncio.run(run())


def test_truncated_assessment_reduces_payload_and_isolates_one_bad_sample(setup):
    from digitalhuman.cloud import IncompleteOutput
    b,t,r=setup
    for i in range(5):
        exchange(b,"周末想去哪里？",f"还想再去第{i}家小店看看。","model")
    t[0]+=50
    batches=[]
    async def fail(messages,**kw):
        assert messages[0]["content"]==trial.DIAGNOSE
        items=json.loads(messages[1]["content"])["材料"]
        batches.append(len(items))
        if len(batches)<=3:
            raise IncompleteOutput("结果被截断")
        assert all("第4家" not in x["数字人"] for x in items)
        return {"issues":[]}
    b.model.api.complete=fail
    async def run():
        for _ in range(3):
            with pytest.raises(IncompleteOutput):
                await r.step()
            assert not r.active("闲聊") and r.public()["semantic"]==0
            t[0]+=61
        await r.step()
        assert batches==[4,2,1,4]
        assert r.public()["local_only"]==1 and r.public()["semantic"]==4
        assert not r.public()["flagged"] and r.public()["checked"]==5
    asyncio.run(run())


def test_confirmed_opening_has_its_own_revision_and_private_or_cut_off_text_stays_out(setup):
    b,t,r=setup
    incoming="你喜欢这个颜色吗？"
    area=trial.area(incoming)
    with b.store.db:
        rev=b.store.db.execute("""INSERT INTO speech_prompt(at,sample,area,parent,recipe,wins,losses,state,reason,through)
            VALUES(?,1,?,0,?,3,0,'在用','测试',1)""",(t[0],area,json.dumps({"起句":6}))).lastrowid
    version,guide=r.opening(incoming)
    assert version==rev and guide==trial.compile_hint({"起句":6})
    assert r.opening("密码123456")== (0,"")
    assert r.opening("请逐字念出来")== (0,"")
    pending=(b.generation,rev+1,"改口")
    b.first_voice.version=version
    r.selected=pending
    _,mid=exchange(b,incoming,"嗯，你慢慢说。","opening")
    assert r.selected is pending
    assert r.detail(mid)[2]=="套话" and r.detail(mid)[3]==""
    assert b.store.db.execute("SELECT version FROM speech_review WHERE reply=?",(mid,)).fetchone()[0]==rev
    _,failed=exchange(b,incoming,"嗯……","opening","failed")
    assert not r.detail(failed)
    unseen=b.record("assistant","嗯，我在听。","opening")
    assert not r.detail(unseen)
    r.scan()
    assert not r.detail(unseen)
    assert r.detail(mid)[2]=="套话"
    r.enabled=False
    assert r.opening(incoming)==(0,"")


def test_review_distinguishes_surprise_and_concessions_from_actual_question_pressure():
    from digitalhuman.style_trials import detect
    assert not detect("我被录取了！","啊？看错了？那这次真录取啦？")
    assert not detect("我的猫找到了！","真的吗？？？")
    assert not detect("你怎么想？","爱是明明还在生你气，还是怕你挨饿。")
    assert not detect("帮我选一个。","你是想试试茶，还是喝咖啡？")
    assert detect("我好累。","你在哪？几号回来？要带什么？")=="连环追问"
    assert detect("等一下。","你是没想好，还是这会儿不方便说话？")=="替人猜心"



def test_mnemon_vetoes_one_loss_even_if_the_average_improves():
    from digitalhuman import extensions
    data=dict(model=dict(provider="deepseek",model="deepseek-flash",reasoningEffort="max"),
              cases=["a","b","c"],baseline=[[True,True,False,False]]*3)
    def audit(rows):
        return extensions.process({"skillTrial":dict(data,draft=rows)})["audit"]
    rows=[[True]*4 for _ in range(3)]
    assert audit(rows)["outcome"]=="not-worse"
    rows[0][1]=False
    result=audit(rows)
    assert result["draftScore"]>result["baselineScore"] and result["outcome"]=="regressed"
    assert audit(rows[:2])["outcome"]=="unmeasured"
    assert audit([rows[0][:3],*rows[1:]])["outcome"]=="unmeasured"


@pytest.mark.parametrize("unavailable",[False,True])
def test_three_votes_cannot_override_regression_or_missing_backtest(monkeypatch,unavailable):
    from digitalhuman import extensions
    process=extensions.process
    tested=[]
    def run(payload):
        tested.append(payload)
        if unavailable:
            raise RuntimeError("test node unavailable")
        return process(payload)
    monkeypatch.setattr(extensions,"process",run)
    old=["吓我一跳，我差点信了。","咸粽子才香，尤其加了蛋黄的。","再来一局，这盘不算。"]
    draft=["笑死我了，我还以为真卖出去了。","笑死我了，甜粽子我可不吃。","就差一分，咱再来。"]
    votes=[]
    async def call(system,data):
        if system==trial.JUDGE:
            votes.append(data)
            return dict(better="乙" if len(votes)%2 else "甲",wrong="无")
        return dict(lines=draft if "新提示" in system else old)
    passed,wins,losses,reason=asyncio.run(trial.compare(call,"玩笑","旧提示","新提示",0))
    assert not passed and wins==3 and len(votes)==6 and len(tested)==1
    assert "保留旧版" in reason
    assert ("不可用" in reason if unavailable else "退步" in reason)
    assert losses==int(not unavailable)
    assert not any(x in str(tested) for x in old+draft+[c[0] for c in trial.CASES["玩笑"]])
