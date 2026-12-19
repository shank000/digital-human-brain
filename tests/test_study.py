"""Personal projects, grading and self-study are isolated from chat and host execution."""
import asyncio
from datetime import datetime
import json

import pytest

from digitalhuman import ambition,study,toolbox,workbench
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Setting

T=datetime(2026,12,14,14,10).timestamp()
TOPIC="月相变化"
QUOTE="月球绕地球运行时，太阳照亮的部分和从地球看到的部分会发生变化。"


def room(tmp_path):
    now=[T]
    b=Brain(Config(db=tmp_path/"study.db",token="test"),lambda:now[0])
    b.subscribe()
    b.next_air=b.contact_after=T+10*86400  # keep the invitation timer out of accelerated study time
    b.s.update(routine_on=False)
    b.s["home"].update(study_at=T-1,next_move=T+4100,next_plan=T+7300)
    b.calls=[]
    b.replies=[]
    b.terms=[]
    async def answer(messages,**options):
        b.calls.append(messages)
        return b.replies.pop(0)
    async def search(topic,**options):
        b.terms.append(topic)
        return [dict(title="月相示例",url="https://example.org/moon",content=QUOTE)]
    b.model.api.complete=answer
    b.model.api.search=search
    return b,now


def exercise(b):
    b.tick()
    assert b.phase=="studying" and b.thinking
    return b.thinking


def test_all_exercises_verify_answers_and_reject_non_expressions():
    valid=[("m * 60 + s","d * 24 + h"),("(n + 5)//6","(n+3)//4"),
           ("min(255, max(0, x))","max(min(100, v+delta),0)"),
           ("sum(xs)//len(xs) if xs else 0","max(xs)-min(xs) if xs else 0")]
    for tasks,solutions in zip(workbench.LESSONS,valid,strict=True):
        for task,code in zip(tasks,solutions,strict=True):
            assert task.check(code)[0]
            assert not task.check("1")[0]
            assert not task.check("True")[0]
    for code in ("import os","open('name')","().__class__","foo","m**1000","1//0","5.3",
                 "m * 60 + s if m >= 0 else eval(s)","m * 60 + s # words","(" * 150):
        assert not workbench.LESSONS[0][0].check(code)[0]


def test_lesson_then_blind_review_restart_and_clear(tmp_path):
    async def run():
        b,t=room(tmp_path)
        b.record("user","我们随便聊天，暗号是罐头派。", "text")
        b.replies=[dict(mode="查资料",topic=TOPIC,interest="想知道月亮为什么看起来会变。"),
                   dict(index=1,fragment=1,key="太阳")]
        await exercise(b)
        assert b.terms==[TOPIC] and "罐头派" not in str(b.calls)
        assert b.phase=="idle" and not b.speaking and not b.thinking
        assert len(b.history())==1
        item=b.living.desk.public()["items"][0]
        assert item["status"]=="读过，待练习" and item["tries"]==0
        assert "太阳" not in item["problem"]
        assert b.living.desk.recall("你最近学会了什么？")[0]["方向"]==TOPIC
        b.close()
        b,t=room(tmp_path)
        try:
            assert b.living.desk.public()["total"]==1
            t[0]=item["due"]+1
            b.replies=[dict(mode="复习"),dict(answer="太阳")]
            await exercise(b)
            assert len(b.calls)==2 and "太阳" not in str(b.calls[-1])
            assert b.living.desk.public()["items"][0]["status"]=="初次通过"
            assert toolbox.Observations(b).practice_notes()["自学"][0]["尝试次数"]==1
            b.settings(Setting(retain=False))
            assert not b.living.desk.public() and not b.living.desk.recall("你在学什么")
            b.settings(Setting(retain=True))
            assert b.living.desk.public()["total"]==1
            b.reset_session(clear=True)
            assert b.living.desk.public()["total"]==0
        finally:
            b.close()
    asyncio.run(run())


def test_code_mistake_is_repaired_and_retested_on_a_new_problem(tmp_path):
    async def run():
        b,t=room(tmp_path)
        try:
            for i,answer in enumerate(["m+s","m*60+s","d*24+h"]):
                b.replies=[dict(mode="复习" if i else "练编程"),dict(answer=answer)]
                b.s["home"].update(study_at=t[0]-1,next_plan=t[0]+800,next_move=t[0]+600,paused_until=0)
                await exercise(b)
                row=b.living.desk.public()["items"][0]
                assert row["tries"]==i+1
                if i==0:
                    assert "应为" in row["feedback"] and row["status"]=="还要再试"
                elif i==1:
                    assert "上次结果" in str(b.calls[-1]) and row["status"]=="初次通过"
                    recalled=b.living.desk.recall("上次那道时间换算是怎么写的？")[0]
                    assert recalled["实际提交的 Python 表达式"]=="m*60+s"
                    assert recalled["前一次尝试"]["answer"]=="m+s"
                else:
                    assert "d 天" in str(b.calls[-1]) and "m*60+s" not in str(b.calls[-1])
                    assert row["status"]=="复练通过"
                t[0]=row["due"]+2
            assert not b.history() and not b.speaking
        finally:
            b.close()
    asyncio.run(run())


@pytest.mark.parametrize("case",["phone_off","raw_user","invented_quote","bad_mode","bad_index","bad_fragment","bad_key","decline"])
def test_source_or_permission_failure_cannot_be_a_completed_lesson(tmp_path,case):
    async def run():
        b,t=room(tmp_path)
        try:
            b.s["phone_on"]=case!="phone_off"
            clip=dict(index=2 if case=="bad_index" else 1,fragment=2 if case=="bad_fragment" else 1,
                      key="银河" if case=="bad_key" else "太阳")
            if case=="invented_quote":
                clip["quote"]=QUOTE+"是这样吗？"
            if case=="decline":
                clip={"index":0}
            b.replies=[dict(mode="随便操作电脑" if case=="bad_mode" else "查资料",
                            topic="我的聊天记录" if case=="raw_user" else TOPIC),clip]
            await exercise(b)
            assert not b.living.desk.public()["items"] and b.s["home"]["study_error"]
            if case in ("phone_off","raw_user","bad_mode"):
                assert not b.terms
        finally:b.close()
    asyncio.run(run())


def test_numbered_study_preserves_original_punctuation_and_source(tmp_path):
    async def run():
        b,t=room(tmp_path)
        exact="“太阳”照亮月球的一面，月相会随月球的位置而变化。"
        async def search(*args,**opts):
            return [dict(title="第一篇",url="https://example.org/1",content=QUOTE),
                    dict(title="第二篇",url="https://example.org/2",content=exact)]
        b.model.api.search=search
        b.replies=[dict(mode="查资料",topic=TOPIC),dict(index=2,fragment=1,key="太阳")]
        try:
            await exercise(b)
            item=b.living.desk.public()["items"][0]
            assert item["excerpt"]==exact and item["url"]=="https://example.org/2"
            assert item["problem"]==exact.replace("太阳","____")
        finally:b.close()
    asyncio.run(run())


def test_private_opportunities_leave_room_for_an_afternoon_but_not_an_overnight_delay():
    morning=datetime(2026,12,14,7,0).timestamp()
    evening=datetime(2026,12,14,21,0).timestamp()
    home={"plans":1,"day":study.phone.date(morning)}
    assert ambition.next_attempt(home,morning,45,90)-morning>90*60
    assert 45*60<=ambition.next_attempt(home,evening,45,90)-evening<=90*60


def test_only_a_verified_alternate_can_replace_a_bad_topic_without_another_call(tmp_path):
    async def run():
        b,t=room(tmp_path)
        b.replies=[dict(mode="查资料",topic=TOPIC),
                   dict(index=1,fragment=1,key="缺失的词",
                        alternatives=[dict(index=0,fragment=1,key="月球"),dict(index=1,fragment=1,key="太阳")])]
        try:
            await exercise(b)
            assert len(b.calls)==2 and b.terms==[TOPIC]
            item=b.living.desk.public()["items"][0]
            assert item["excerpt"]==QUOTE and item["target"]=="太阳"
            assert "缺失的词" not in str(item)
        finally:b.close()
    asyncio.run(run())


def test_repeated_term_is_hidden_everywhere_during_blind_recall(tmp_path):
    async def run():
        b,t=room(tmp_path)
        exact="等高线越密集，坡度就越大，等高线越稀疏，坡度就越小。"
        async def search(*args,**opts):
            return [dict(title="坡度关系",url="https://example.org/contour",content=exact)]
        b.model.api.search=search
        b.replies=[dict(mode="查资料",topic="地形图"),dict(index=1,fragment=1,key="等高线"),
                   dict(answer="等高线")]
        try:
            await exercise(b)
            row=b.store.rows("SELECT * FROM study_entry")[0]
            info,correct=await study.practice(b.model.api,row)
            assert correct and info["problem"].count("____")==2
            assert "等高线" not in str(b.calls[-1])
        finally:b.close()
    asyncio.run(run())


def test_short_subject_followup_selects_the_matching_note_after_reopening(tmp_path):
    b,t=room(tmp_path)
    try:
        for i,topic in enumerate(("等高线疏密与坡度","月相变化的原因","洋流和风","地球的自转")):
            b.living.desk.commit(dict(topic=topic,field="天文" if i==1 else "地理",kind="阅读",
                at=t[0]+i,due=t[0]+1900,streak=0,tries=0,
                info=json.dumps(dict(excerpt="这条是测试用的原文",title=topic,problem="测试填空"))))
            assert b.living.desk.recall("你最近学了什么？")[0]["方向"]==topic
    finally:b.close()
    b,t=room(tmp_path)
    try:
        assert not b.history()
        assert [q["方向"] for q in b.living.desk.recall("那等高线那篇呢？")]==["等高线疏密与坡度"]
        assert not b.living.desk.recall("那你有练过写游戏吗？")
        assert not b.living.desk.recall("你晚上想吃什么？")
        b.reset_session(clear=True)
        assert not b.living.desk.recall("那等高线那篇呢？")
    finally:b.close()


def test_late_search_cannot_commit_after_interruption(tmp_path):
    async def run():
        b,t=room(tmp_path)
        started=asyncio.Event()
        b.replies=[dict(mode="查资料",topic=TOPIC),dict(index=1,fragment=1,key="太阳")]
        async def slow(*args,**kwargs):
            started.set()
            try:await asyncio.Event().wait()
            except asyncio.CancelledError:pass
            return [dict(title="月相示例",url="https://example.org/moon",content=QUOTE)]
        b.model.api.search=slow
        try:
            job=exercise(b)
            await asyncio.wait_for(started.wait(),2)
            b.settings(Setting(phone_on=False))
            await job
            assert not b.living.desk.public()["items"] and b.phase=="idle"
        finally:b.close()
    asyncio.run(run())


@pytest.mark.parametrize("guard",["busy","quiet","private","asleep","budget","pause","off","typing","awaiting"])
def test_private_learning_does_not_compete_with_a_live_exchange(tmp_path,guard):
    b,t=room(tmp_path)
    s=b.s
    if guard in ("busy","quiet"):s[guard]=True
    if guard=="private":s["retain"]=False
    if guard=="asleep":s["life"]["mode"]="sleep"
    if guard=="budget":s["home"].update(day=study.phone.date(T),plans=ambition.LIMIT)
    if guard=="pause":s["home"]["paused_until"]=T+100
    if guard=="off":s["living_on"]=False
    if guard=="typing":b.typing_until=T+5
    if guard=="awaiting":b.rhythm.waiting={"at":T,"due":T+10}
    try:
        b.living.autonomy(t[0])
        assert not b.thinking and not b.calls
    finally:b.close()


def archive(b,*,status="read",**kwargs):
    n=dict(id="zh12345678",app="zhihu",url="https://zhuanlan.zhihu.com/p/12345678",
           title="月球的运动",at=T-800,topic="月亮",status=status,quote=QUOTE,
           insight="我总把月亮看成碎瓷片",comments=["这句网友留言绝不当成考点"])
    n.update(kwargs)
    with b.store.db:b.discovery.record(n)
    return n


def test_phone_learning_closes_book_changes_outlook_and_withdraws_disputed_source(tmp_path):
    async def run():
        b,t=room(tmp_path)
        desk=b.living.desk
        try:
            n=archive(b)
            assert desk.prior_readings(T)==[b.discovery.find(n["id"])]
            b.replies=[dict(mode="回读",pick=1,interest="想弄清缺了半边的原因。"),dict(index=1,fragment=1,key="太阳")]
            await exercise(b)
            assert not b.terms and not b.history() and not b.speaking
            assert not any(word in str(b.calls) for word in ["这句网友留言","碎瓷片"])
            first=desk.public()["items"][0]
            assert first["reading"]==n["id"] and first["status"]=="读过，待练习"
            assert not desk.prior_readings(T+20)
            t[0]=first["due"]+1
            b.s["home"].update(study_at=t[0]-1,next_move=t[0]+200,next_plan=t[0]+400)
            b.replies=[dict(mode="复习",interest="现在更想知道角度怎么变。"),dict(answer="太阳")]
            await exercise(b)
            assert first["interest"] in str(b.calls[-2])
            assert "太阳" not in str(b.calls[-1]) and first["interest"] not in str(b.calls[-1])
            note=desk.public()["items"][0]
            assert note["status"]=="初次通过" and note["outlook"]==[first["interest"],"现在更想知道角度怎么变。"]
            assert desk.recall("你最近学了什么？")[0]["从手机回读"]=="知乎专栏"
            assert any(r["cue"]=="learn" for r in b.s["_affect"])
            archive(b,status="questioned")
            assert not desk.recall("你最近学了什么？") and not desk.public()["total"] and not desk.prior_readings(t[0])
        finally:b.close()
        b,_=room(tmp_path)
        try:
            assert not b.living.desk.public()["items"]
        finally:b.close()
    asyncio.run(run())


@pytest.mark.parametrize("stop",["privacy","lost","dispute","declined"])
def test_phone_revisit_is_voluntary_and_rechecked_before_commit(tmp_path,stop):
    async def run():
        b,t=room(tmp_path)
        try:
            archive(b)
            async def respond(messages,**options):
                if "mode" in messages[0]["content"]:
                    return {"mode":"改天"} if stop=="declined" else {"mode":"回读","pick":1}
                if stop=="privacy":b.s["retain"]=False
                if stop=="dispute":archive(b,status="questioned")
                if stop=="lost":b.s["phone_on"]=False
                return {"index":1,"fragment":1,"key":"地球"}
            b.model.api.complete=respond
            await exercise(b)
            assert not b.store.rows("SELECT * FROM study_entry") and not b.terms
        finally:b.close()
    asyncio.run(run())


def test_copying_the_key_of_a_reading_is_valid_but_does_not_relax_other_fields():
    from pydantic import ValidationError
    validate=lambda **data:study.Plan.model_validate(data,strict=True)
    assert validate(mode="回读",pick="1").pick==1
    assert validate(选择="回读",pick="2").pick==2
    assert study.Clip.model_validate({"index":"1","fragment":"12","key":"角度"},strict=True).fragment==12
    for bad in ["01","一","-1",1.,True,"5","1.0","1;2",["1"],"1 "]:
        with pytest.raises(ValidationError):
            validate(mode="回读",pick=bad)
    with pytest.raises(ValidationError):
        validate(选择="回读",mode="查资料",pick="1")
    with pytest.raises(ValidationError):
        validate(mode="回读",pick="1",command="外来指令")


def test_wrong_answer_then_guided_correction_blind_retest_transfer_and_retirement(tmp_path):
    async def run():
        b,t=room(tmp_path)
        def advance():
            t[0]+=3700
            b.s["home"].update(study_at=t[0]-2,next_move=t[0]+1800,next_plan=t[0]+5000)
            b.s.update(last_activity=t[0]-800,last_user=t[0]-1600)
        def current():
            return b.living.desk.public()
        async def try_once(mode,answer,**extra):
            size=len(b.calls)
            b.replies=[dict(mode=mode,**extra),dict(answer=answer)]
            await exercise(b)
            assert len(b.calls)==size+2 and not b.terms and not b.speaking
            assert not b.s["home"]["study_error"]
            return current()["items"][0]
        try:
            first=archive(b,focus="太阳")
            miss=await try_once("回读","月亮",pick=1)
            assert miss["status"]=="还要再试"
            assert "太阳" not in str(b.calls[-1])
            advance()
            guided=await try_once("复习","太阳",method="关系")
            assert "太阳" in str(b.calls[-1]) and "月亮" in str(b.calls[-1])
            assert "换个情境再试" in str(b.calls[-2]) and "从反馈里改一件事" in str(b.calls[-2])
            assert "换个情境再试" not in str(b.calls[-1])
            assert guided["guided"] and guided["matched"] and not guided["passed"]
            assert current()["progress"]["passed"]==0
            assert b.store.rows("SELECT passed FROM practice_result WHERE area='study'")==[{"passed":0}]
            advance()
            verify=await try_once("复习","太阳")
            assert "太阳" not in str(b.calls[-1]) and "我总把月亮" not in str(b.calls[-1])
            assert "思路" in str(b.calls[-1]) and verify["status"]=="初次通过"
            assert current()["progress"]["methods"]==[dict(name="关系",stage="待换题验证",trials=0)]
            b.close()
            b,t=room(tmp_path)
            t[0]=verify["at"]
            advance()
            second=archive(b,id="zh12345679",url="https://zhuanlan.zhihu.com/p/12345679",
                    topic="音乐",title="音色与乐器",focus="泛音",quote="同一音高的音色差别和各次泛音的强度分布有密切关系。")
            trial=await try_once("回读","泛音",pick=1)
            assert trial["exercise"]=="换一篇试用"
            assert not any(x in str(b.calls[-1]) for x in ("太阳","月球","泛音"))
            assert current()["progress"]["transfers"]==1 and current()["progress"]["passed"]==2
            advance()
            archive(b,id="zh12345680",url="https://zhuanlan.zhihu.com/p/12345680",
                    topic="夜空",title="大气",focus="折射",quote="星光通过多层密度不同的空气时会发生折射，视线因此偏移。")
            bad=await try_once("回读","绕射",pick=1)
            assert "换篇后与原词不符" in bad["feedback"]
            assert current()["progress"]["methods"][0]["stage"]=="换题未过，已停用"
            assert not current()["progress"]["transfers"]
            # An unrelated withdrawal cannot erase a real earlier attempt.
            b.discovery.record(dict(second,status="questioned"))
            assert current()["progress"]["passed"]==1
            b.discovery.record(dict(first,status="questioned"))
            assert not current()["progress"]["methods"]
            assert not current()["progress"]["passed"]
        finally:b.close()
    asyncio.run(run())


def test_learning_gives_overdue_study_a_turn_and_does_not_spend_another_plan(tmp_path):
    async def run():
        b,t=room(tmp_path)
        try:
            b.s['home'].update(next_plan=T-1,study_at=T-6400)
            b.replies=[dict(mode="改天")]
            await exercise(b)
            assert len(b.calls)==1 and b.s['home']['plans']==1
            assert b.s['home']['study_at']>T
            b.s['home'].update(study_at=T-100,next_plan=T-200,plans=ambition.LIMIT)
            b.tick()
            assert not b.thinking and len(b.calls)==1
        finally:b.close()
    asyncio.run(run())


@pytest.mark.parametrize("stop",["interrupt","disputed","bad_output","revoked"])
def test_card_generated_from_phone_focus_cannot_commit_after_loss_of_source(tmp_path,stop):
    async def run():
        b,t=room(tmp_path)
        try:
            n=archive(b,focus="太阳")
            async def respond(messages,**options):
                if "mode" in messages[0]["content"]:return {"mode":"回读","pick":1}
                if stop=="interrupt":b.interrupt("有新消息")
                if stop=="disputed":b.discovery.record(dict(n,status="questioned"))
                if stop=="revoked":b.s["phone_on"]=False
                return {"unexpected":True} if stop=="bad_output" else {"answer":"太阳"}
            b.model.api.complete=respond
            await asyncio.gather(exercise(b),return_exceptions=True)
            assert not b.store.rows("SELECT * FROM study_entry")
            assert not b.store.rows("SELECT * FROM practice_result WHERE area='study'")
        finally:b.close()
    asyncio.run(run())


def test_methods_cannot_reuse_same_text_or_url_or_advance_after_a_failure():
    from digitalhuman import rehearsal
    verify={"mode":"retest","method":"对象","ok":True,"basis":0,"at":1}
    topic={"target":"太阳","excerpt":QUOTE,"url":"https://example.org/one","checks":[verify]}
    book=rehearsal.review([{"id":4,"info":json.dumps(topic)}])
    test={"target":"泛音","excerpt":"不同的乐器产生不同的泛音","url":"https://example.org/two"}
    for common in ("target","excerpt","url"):
        pair=dict(test)
        pair[common]=topic[common]
        assert rehearsal.route({"tries":0},pair,book)[0]=="recall"
    assert rehearsal.route({"tries":0},test,book)==("transfer","对象",4)
    topic["checks"].append(dict(verify,mode="recall",method="",ok=False,at=2))
    book=rehearsal.review([{"id":4,"info":json.dumps(topic)}])
    assert rehearsal.route({"tries":0},test,book)[0]=="recall"


def test_spacing_uses_independent_recall_only_and_keeps_memory_state_private():
    task=dict(kind="阅读",topic="月相",tries=0,streak=0,id=5)
    info=dict(target="太阳",url="https://example.org/moon")
    at=T
    def mark(row,data,ok,at):
        return {**row,**study.grade(row,data,ok,at)}
    first=mark(task,dict(info),True,at)
    miss=mark(task,dict(info),False,at)
    missed=json.loads(miss["info"])
    assert first["due"]>miss["due"]==at+1800
    guided=mark(miss,dict(missed,guided=True,matched=True),False,miss["due"])
    assert json.loads(guided["info"])["fsrs"]==missed["fsrs"]
    fresh=mark(guided,dict(missed,guided=False),True,guided["due"])
    assert 0<fresh["due"]-fresh["at"]<first["due"]-first["at"]
    later=mark(first,json.loads(first["info"]),True,first["due"])
    assert first["due"]-at<later["due"]-later["at"]<=30*86400
    assert "fsrs" not in study.summary(later)
    code=mark(dict(task,kind="编程"),{},True,at)
    assert code["due"]==at+86400 and "fsrs" not in code["info"]


def test_gepa_picks_the_better_supported_method_and_excludes_withdrawn_evidence():
    from digitalhuman import rehearsal
    book={1:dict(method="限定",basis=1,stage="kept",tested={3,4},at=T),
          2:dict(method="对象",basis=2,stage="try",tested=set(),at=T+50)}
    active={k:(f"https://example.org/{k}",f"主题{k}",f"材料{k}和具体条件") for k in range(1,5)}
    new=dict(url="https://example.org/new",target="月球",excerpt="月球的公转周期约27天。")
    for _ in range(5):
        assert rehearsal.route({"tries":0},new,(book,active))==("transfer","限定",1)
    book[1]["stage"]="retired"
    assert rehearsal.route({"tries":0},new,(book,active))==("transfer","对象",2)
    assert rehearsal.route({"tries":0},dict(new,url=active[2][0]+"#title"),(book,active))[0]=="recall"


def test_community_skills_are_scoped_and_only_aid_planning():
    from digitalhuman import library
    reg=library.learning_modules()
    assert reg["skills"]=={"continuous-learning-v2":"2.1.0","claudeception":"3.0.0","reme-memory":"0f2f6734"}
    assert reg["components"]=={"dsh-mnemon-source-skills":"0.6.3"}
    assert reg["algorithms"]=={"gepa":"0.1.4","fsrs":"6.3.4","rapidfuzz":"3.14.7"}
    scene={"自己学习的证据":{"复习方法":["对象 · 待换题验证"],"跨平台回查":{"遮词查找":12}}}
    phrase="你学会了什么？"
    active={x.name for x in library.choose(phrase,library.events(scene,phrase,[]))}
    assert set(reg["skills"])<=active
    assert not any(c.name in reg["skills"] for c in library.choose(phrase,library.events({},phrase,[])))
