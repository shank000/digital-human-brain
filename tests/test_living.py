"""Exercise independent decisions, observed outcomes and their limits with a virtual clock."""
import asyncio
import json
from datetime import datetime

import pytest

from digitalhuman import ambition, home, phone
from digitalhuman.agent import Brain
from digitalhuman.cloud import CloudError
from digitalhuman.cognition import context
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt, Setting, Utterance


START=datetime(2026,12,13,10,15).timestamp()
IDEA=dict(kind="四行谜语",title="叶脉里的水",purpose="我想试试用几个细节来写个谜。",steps=["plant","water"])
ART=dict(body="一根细细的线，接起泥土和天。",next_question="叶子里的水会到哪里去？")


@pytest.fixture
def brain(tmp_path):
    when=[START]
    b=Brain(Config(db=tmp_path/"home.db",token="test",test_controls=True),lambda:when[0])
    calls=[]
    async def complete(messages,**kwargs):
        calls.append((json.loads(messages[-1]["content"]),kwargs))
        return ART.copy() if "findings" in calls[-1][0] else IDEA.copy()
    b.model.api.complete=complete
    b.calls=calls
    def at(t):
        when[0]=START+t
        b.tick()
    b.at=at
    b.s["home"].update(next_move=START+240,next_plan=START+49)
    yield b
    b.close()


def ack(b):
    assert b.acknowledge(Receipt(action_id=b.speaking,status="done"))


def test_direct_observation_not_planning_changes_the_room():
    h=home.initial(START)
    def apply(op,t):
        job=home.begin(h,op,START+t)
        assert home.apply(h,job["until"]-.01,True,"bright") is None
        row=home.apply(h,job["until"],True,"bright")
        assert home.apply(h,job["until"]+1,True,"bright") is None
        return row
    before=home.position(h,START)
    home.begin(h,"tea",START)
    assert before!=home.position(h,START+.25)!=home.position(h,START+3)
    assert home.sensors(h,START+1)["degrees"] is None
    poured=apply("tea",4)
    assert poured["after"]["degrees"]==78
    hot=apply("taste",10)
    assert not hot["ok"] and 58<hot["before"]["degrees"]<78
    plan=dict(index=1,findings=[],steps=["tea","taste","write"],adjusted=False)
    ambition.advance(plan,hot,hot["at"])
    assert plan["steps"]==["tea","taste","fan","taste","write"] and plan["missed"]==[1]
    cooled=apply("fan",16)
    assert cooled["after"]["degrees"]<58
    assert apply("taste",22)["ok"] and h["tea"] is None
    assert apply("water",30)["ok"]
    wet=apply("water",41)
    assert not wet["ok"] and wet["before"]==wet["after"]
    assert home.sensors(h,START+86400)["wet"]<.36
    assert "浇水" in home.answer(h,"你在屋里学到了什么",START+50)
    mix=apply("mix",60)
    assert mix["lesson"]=="和".join(h["colors"])
    assert h["swatch"] in home.answer(h,mix["lesson"]+"调成什么颜色",START+67)
    assert home.answer(h,"你记得我做了什么吗",START+70)==""
    assert home.answer(h,"我这杯茶凉了吗",START+70)==""
    for negative in ("别浇水","昨天我喝茶","假如你泡茶","我现在去泡茶"):
        assert not home.request(negative)


def test_creates_privately_without_giving_a_report_on_return(brain):
    async def run():
        b=brain
        h=b.s["home"]
        assert not b.listeners
        b.at(51)
        assert b.phase=="planning"
        await b.thinking
        assert h["plan"]["title"]==IDEA["title"] and not h["episodes"]
        for n in (53,61,64,72,74):
            b.at(n)
        assert b.phase=="creating" and len(h["episodes"])==2
        await b.thinking
        assert all(kwargs.get("deliberate") for _,kwargs in b.calls)
        work=h["works"][0]
        assert work["kind"]=="四行谜语" and work["evidence"]==b.calls[1][0]["findings"]
        assert not h["plan"] and not h["pending"] and not b.history()
        assert ART["body"] not in context(b.s,b.clock(),[],[],"普通对话",False,"我去上班了")
        assert ART["body"] in context(b.s,b.clock(),[],[],"普通对话",False,"说说作品")
        b.subscribe()
        b.at(86)
        assert not b.history() and not b.speaking and b.s["topics"]==0
        b.user(Utterance(text="你最近做了什么？"))
        assert work["title"] in b.history()[-1]["text"] and work["body"] in b.history()[-1]["text"]
        ack(b)
        other=Brain(b.cfg,b.clock)
        try:
            assert other.s["home"]["works"][0]==work
            assert other.s["home"]["skills"]==h["skills"]
        finally:
            other.close()
    asyncio.run(run())


def test_voice_preempts_unfinished_motion_and_resumes_without_fabrication(brain):
    async def run():
        b=brain
        h=b.s["home"]
        b.subscribe()
        assert not b.living.command("self")
        await b.thinking
        ack(b)
        b.at(1)
        assert h["job"]["op"]=="plant"
        b.floor(True)
        b.at(12)
        assert not h["job"] and not h["episodes"] and h["plan"]["index"]==0
        b.floor(False)
        b.at(24)
        assert h["job"]["op"]=="plant"
        b.at(30)
        assert len(h["episodes"])==1 and h["plan"]["index"]==1
        b.living.command("stop")
        b.at(36)
        assert h["plan"] is None and len(h["episodes"])==1
    asyncio.run(run())


def test_last_screen_can_stop_a_late_decision(brain):
    async def run():
        b=brain
        b.settings(Setting(background=False))
        first,second=b.subscribe(),b.subscribe()
        async def late(*a,**kw):
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                return IDEA.copy()
        b.model.api.complete=late
        b.at(52)
        task=b.thinking
        await asyncio.sleep(0)
        b.unsubscribe(first)
        assert b.phase=="planning"
        b.unsubscribe(second)
        await task
        b.at(300)
        assert b.phase=="idle" and not b.s["home"]["plan"] and not b.s["home"]["job"]
        assert not b.history()
    asyncio.run(run())


@pytest.mark.parametrize("setting",["initiative","living_on","retain","background"])
def test_limits_also_apply_without_a_screen(brain,setting):
    b=brain
    b.settings(Setting(**{setting:False}))
    b.at(180)
    assert not b.calls and not b.s["home"]["job"] and b.phase=="idle"


@pytest.mark.parametrize("fields",[
    {"steps":["water","register"]},{"steps":["read","browse"],"topic":"非公开联系方式"},
    {"steps":["mix","post"],"url":"https://example.com"},{"platform":"微信","reason":"我的验证码"},
])
def test_plan_is_not_authority_to_perform_an_external_action(brain,fields):
    async def run():
        async def invalid(*args,**kwargs):
            return {**IDEA,**fields}
        brain.model.api.complete=invalid
        brain.at(50)
        await brain.thinking
        h=brain.s["home"]
        assert h["last_error"] and not h["requests"] and not h["plan"] and not h["episodes"]
    asyncio.run(run())


@pytest.mark.parametrize("platform",list(ambition.PLATFORMS))
def test_interest_is_distinct_from_registering_or_logging_in(brain,platform):
    b=brain
    h=b.s["home"]
    b.user(Utterance(text="你有自己的"+platform+"吗"))
    assert "没有登录" in b.history()[-1]["text"] and not h["requests"]
    ack(b)
    b.user(Utterance(text="你可以申请一个"+platform+"账号"))
    assert "还没注册" in b.history()[-1]["text"]
    assert len(h["requests"])==1 and h["requests"][0]["status"]=="pending"
    assert not ambition.wish(h,platform,"想再申请",START+90)
    assert not b.calls

@pytest.mark.parametrize("dispute", (False,True))
def test_voluntary_project_can_read_and_distinguish_evidence_from_its_own_text(brain,dispute):
    b=brain
    h=b.s["home"]
    evidence="水在叶片表面蒸发，蒸腾有助于水分运输。"
    lookup=[]
    async def search(q,host,*,excerpts=False):
        assert excerpts is True
        lookup.append((q,host))
        return [dict(url="https://www.kepuchina.cn/article/articleinfo?ar_id=1234&from=outside",
                     title="叶子与蒸腾",summary="我也喜欢阳台上的绿植。"+evidence)]
    async def complete(messages,**kwargs):
        data=json.loads(messages[-1]["content"])
        if "items" in data:
            return dict(index=1,quote=evidence,question="蒸腾速度怎样变化？",focus="蒸腾")
        if "findings" in data:
            b.calls.append(data)
            return ART.copy()
        assert "browse" in data["操作代码"]
        return dict(IDEA,steps=["plant","browse","water"],app="science",topic="植物",platform="知乎",reason="想留下一组原创谜语")
    async def run():
        b.model.api.complete=complete
        b.model.api.search_public=search
        b.at(50)
        await b.thinking
        assert h["requests"][0]["status"]=="pending"
        for t in (52,58,61):
            b.at(t)
        assert b.phase=="reading" and b.screen["app"]=="science"
        await b.thinking
        p=b.s["phone"]
        n=p["notes"][0]
        assert p["attempts"]==1 and not p["pending"]
        assert lookup==[(phone.TOPICS["植物"][1],"www.kepuchina.cn")]
        assert n["url"].endswith("ar_id=1234")
        if dispute:
            phone.feedback(p,n["id"],"doubt")
        for t in (63,70,73):
            b.at(t)
        await b.thinking
        assert (evidence in str(b.calls[-1])) is not dispute
        work=h["works"][0]
        assert ("reading" in work) is not dispute
        assert len(work["evidence"])==3 and work["body"]==ART["body"] and not b.history()
    asyncio.run(run())


def test_sources_are_distinct_and_canonical():
    from urllib.parse import urlsplit
    for key,path in (("bili","/video/BV1kT41187kD/"),("zhihu","/p/167805493"),
                     ("douyin","/video/7585396050211571763"),("science","/article/articleinfo?ar_id=702221")):
        host=phone.APPS[key][1]
        base="https://"+host+path
        target=urlsplit(base+"#details")
        assert phone.destination(key,target)[1]==base
        assert not phone.destination(key,urlsplit(base.replace(host,host+".example.org")))
        assert not phone.destination(key,urlsplit(base.replace("https://","http://")))
        assert not phone.destination(key,urlsplit(base.replace(host,host+"@example.org")))
        for other in set(phone.APPS)-{key}:
            assert not phone.destination(other,target)
    p=phone.initial()
    p["notes"]=[{"app":"bili"},{"app":"zhihu"}]
    assert phone.select_app(p) in ("science","douyin")

def test_only_consistent_legacy_genre_names_are_allowed(brain):
    async def run():
        async def complete(*a,**kw):
            return {"type":"谜语","steps":["plant","water"],"title":"走动的水","purpose":"想写首谜语"}
        brain.model.api.complete=complete
        assert (await ambition.plan(brain.model.api,brain.s,START))["kind"]=="谜语"
        async def conflict(*a,**kw):
            return {**IDEA,"type":"发布"}
        brain.model.api.complete=conflict
        with pytest.raises(CloudError):
            await ambition.plan(brain.model.api,brain.s,START)
    asyncio.run(run())


def test_evidence_is_separate_and_a_private_work_can_stay_unannounced(brain):
    async def run():
        b=brain
        async def complete(messages,**kwargs):
            if "findings" in messages[-1]["content"]:
                return dict(body="想象叶子在风里吹着口哨。",feeling="好奇",share="")
            return dict(IDEA,kind="观察札记")
        b.model.api.complete=complete
        b.at(51)
        await b.thinking
        for t in (53,61,64,72,74):
            b.at(t)
        await b.thinking
        work=b.s["home"]["works"][0]
        assert "口哨" in work["imagination"] and "口哨" not in work["body"]
        assert work["body"]=="\n".join(work["evidence"]) and not b.s["home"]["pending"]
        b.subscribe()
        b.at(104)
        assert not b.history() and not b.speaking
    asyncio.run(run())


def test_quick_sketches_cannot_evict_projects_or_invited_works():
    h=home.initial(START)
    for i in range(10):
        for origin in ("plan","request"):
            home.create(h,START+i, "小诗",str(i),"小诗一首",origin=origin)
    for i in range(70):
        home.create(h,START+100+i, "随笔","日常","随笔一篇",origin="self")
    assert len(h["works"])==21
    assert sum(w["origin"]=="plan" for w in h["works"])==10
    assert h["works"][0]["at"]==START+169

def test_an_interest_can_change_habits_only_after_successful_steps(brain):
    async def run():
        b=brain
        h=b.s["home"]
        async def finish(messages,**kwargs):
            return dict(ART,revisit="mix")
        b.model.api.complete=finish
        p={**IDEA,"steps":["mix","write"],"index":2,"missed":[0],"findings":["没能调色。","写下来了。"]}
        assert not (await ambition.finish(b.model.api,p))["revisit"]
        p.update(missed=[],findings=["调成了暖色。","写下来了。"])
        wanted=(await ambition.finish(b.model.api,p))["revisit"]
        assert wanted=="mix"
        h["works"]=[dict(origin="plan",revisit=wanted)]
        assert "调两种颜色" in home.answer(h,"你最近最喜欢干什么",START)
        assert home.inclinations(h)["mix"]==1
        class Check:
            def choices(self,ops,weights):
                self.w=dict(zip(ops,weights))
                return ["music"]
        probe=Check()
        home.choose(h,START,False,probe)
        assert probe.w["mix"]>3
        # No repeated watering while the plant is wet, even if it was fun.
        h["works"]=[dict(origin="plan",revisit="water")]
        h.update(soil=.94,soil_at=START)
        home.choose(h,START,False,probe)
        assert probe.w["water"]==0
        # A plan can discover either side of the same physical action.
        h["works"]=[dict(origin="plan",revisit=op) for op in ("open","shut")]
        for ajar,possible,blocked in ((False,"open","shut"),(True,"shut","open")):
            h["ajar"]=ajar
            home.choose(h,START,True,probe)
            assert probe.w[possible]>1 and probe.w[blocked]==0
    asyncio.run(run())

def question(h,name="窗边手记",when="下雨时",at=START):
    w=home.create(h,at,"观察札记",name,"在窗台上看到水珠。")
    w.update(when=when,question="推开一条缝会不会听得更清楚？")
    return w


def test_spontaneous_return_survives_interrupt_and_only_links_completed_work(brain):
    async def run():
        b=brain
        h=b.s["home"]
        first=question(h)
        received=[]
        async def complete(messages,**kwargs):
            data=json.loads(messages[-1]["content"])
            received.append(data)
            if "findings" in data:
                return dict(body="雨里飞来布谷鸟。",share="听见两只鸟一前一后在叫。",next_question="把窗关上呢？")
            return dict(kind="观察实验",title="隔着玻璃",purpose="我想试一试刚才的想法。",steps=["open","listen"],follow="继续")
        b.model.api.complete=complete
        b.at(51)
        await b.thinking
        assert received[0]["留给自己的问题"]["疑问"]==first["question"]
        assert h["plan"]["earlier"]["id"]==first["id"]
        b.at(53)
        assert h["job"]["op"]=="open" and not h["ajar"]
        b.floor(True)
        b.at(62)
        assert not h["ajar"] and "continued_by" not in first
        assert h["plan"]["index"]==0
        b.floor(False)
        for t in range(63,118):
            b.at(t)
            if b.thinking:
                await b.thinking
            if not h["plan"]:
                break
        w=h["works"][0]
        assert first["continued_by"]==w["title"]=="隔着玻璃"
        assert received[1]["从前留给自己的疑问，疑问本身不算事实"]["疑问"]==first["question"]
        assert w["earlier"]["id"]==first["id"] and h["ajar"]
        assert "清楚" in w["body"] and "鸟" not in w["body"]+w["share"]
        assert not b.history() and len(received)==2
        assert not ambition.pursuit(b.s,b.clock())["ready"]
        new=Brain(b.cfg,b.clock)
        try:
            assert new.s["home"]["works"][1]["continued_by"]==w["title"]
            assert new.s["home"]["ajar"]
            assert ambition.pursuit(new.s,b.clock()+86400)["question"]==w["question"]
        finally:
            new.close()
    asyncio.run(run())


@pytest.mark.parametrize("when,delay,weather",[
    ("明天",86400,"on"),("傍晚",7*3600,"on"),("雨停后",0,"off"),("下雨时",0,"on")
])
def test_waiting_concern_cannot_block_unrelated_project(brain,when,delay,weather):
    b=brain
    h=b.s["home"]
    original=question(h,when=when)
    b.s["world"]["rain"]["value"]="off" if weather=="on" else "on"
    assert not ambition.pursuit(b.s,START)["ready"]
    current=question(h,"茶水台",when="下次空闲",at=START+1)
    current["question"]="茶凉了吗？"
    assert ambition.pursuit(b.s,START+2)["id"]==current["id"]
    b.s["world"]["rain"]["value"]=weather
    chosen=ambition.pursuit(b.s,START+delay+3)
    assert chosen["id"]==original["id"] and chosen["ready"]
    ambition.choose_pursuit(h,{"candidate":chosen,"follow":"放下"},START+delay+3)
    assert original["dropped"] and "continued_by" not in original
    assert ambition.pursuit(b.s,START+delay+4)["id"]==current["id"]


def test_delaying_a_question_is_reversible_and_disputed_sources_are_excluded(brain):
    b=brain
    w=question(b.s["home"])
    plan=dict(candidate=ambition.pursuit(b.s,START),follow="改天")
    ambition.choose_pursuit(b.s["home"],plan,START)
    assert not plan and not ambition.pursuit(b.s,START+3)["ready"]
    assert ambition.pursuit(b.s,START+86400)["ready"]
    b.user(Utterance(text="你还有什么惦记的事？"))
    assert w["question"] in b.history()[-1]["text"]
    w["reading"]="no-longer-available"
    assert not ambition.pursuit(b.s,START+86400)


def test_room_window_changes_only_on_action_and_dry_weather_makes_no_sound_claim():
    h=home.initial(START)
    for n,(action,text,ok) in enumerate([("open","你把窗户打开",True),("open","开一条缝",False),
                                         ("shut","关上窗户",True)]):
        at=START+n*10
        assert home.request(text)==action
        assert not home.answer(h,text,at)
        before=h["ajar"]
        job=home.begin(h,action,at)
        assert not home.apply(h,at,False,"bright") and before==h["ajar"]
        e=home.apply(h,job["until"],False,"bright")
        assert e["ok"] is ok and e["after"]["ajar"]==(action=="open")
        if ok:
            assert "听不出" in e["effect"] and not e["lesson"]
    assert "合着" in home.answer(h,"你那边的窗户开着吗",at)
    assert not home.request("关掉我家卧室的窗户")
    assert not home.request("不要开窗")


def test_no_imagined_observations_in_the_report():
    plant=dict(kind="观察日记",steps=["plant","water","plant","mix"],findings=["有些干","浇水","不用浇","调色"])
    assert "不用浇" in ambition.sharing({"share":"盆土慢慢变成了栗色。"},plant)
    assert not ambition.sharing({"share":""},plant)
    failed=dict(kind="小实验",steps=["open","listen"],findings=["原本就开着","没有变化"],missed=[0])
    assert not ambition.sharing({"share":"一开窗，雨声就变了！"},failed)


def test_restores_previous_room_question_without_changing_older_work(brain):
    h=brain.s["home"]
    first=home.create(h,START,"短诗","月光","一痕薄薄的银")
    home.create(h,START+2,"随笔","窗","半杯茶",origin="self")
    h["question"]="光线可以画下来吗？"
    brain.living.restore()
    brain.living.restore()
    assert ambition.pursuit(brain.s,START+5)["id"]==first["id"]
    assert first["body"]=="一痕薄薄的银" and "question" not in h["works"][0]
