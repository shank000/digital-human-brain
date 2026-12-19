"""A person can chat with her phone in hand. No actual private accounts or network."""
import asyncio
from datetime import datetime
import json

import pytest

from digitalhuman import company, continuity, mind, phone
from digitalhuman.agent import Brain
from digitalhuman.cloud import CloudError
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Observation, Receipt, Setting, Utterance

NOW=datetime(2026,12,15,15,10).timestamp()


def article(n=1):
    ref=f"BV{n:010d}"
    return dict(id=ref,url="https://www.bilibili.com/video/"+ref+"/",app="bili",
                title="泡茶需要多热的水",topic="泡茶",quote="冲泡绿茶时水温不同，茶汤的香味也有变化。",
                focus="水温",at=NOW-6,status="read",question="同样的茶叶怎么冲才香？",parent="")


def page(b,n=1):
    item=article(n)
    with b.store.db:
        b.discovery.record(item)
        phone.keep(b.s["phone"],item,b.clock())
    b._linger(item,b.clock())
    b.leisure.update(aside_at=b.clock()+14,until=b.clock()+100,draw=0,look=0)
    return item


@pytest.fixture
def b(tmp_path):
    t=[NOW]
    room=Brain(Config(db=tmp_path/"reading.db",token="isolated-test"),lambda:t[0])
    room.listener=room.subscribe(screen=True)
    room.engaged=True
    room.record("user","我刚把猫接回家。","text")
    room.s.update(last_user=NOW,last_spoke=NOW-8,last_self=NOW-900)
    room.s["home"].update(next_plan=NOW+3000,next_move=NOW+3000,study_at=NOW+3000)
    room.scenes=[]
    room.reply="小猫找到自己的窝了没？"
    room.look="抬眼"
    async def decide(history,brief,proactive=False,**kwargs):
        room.scenes.append((json.loads(brief),proactive))
        return Decision(say=room.reply,look="user",phone_focus=room.look,gesture="nod",appraisal="curious",next="listen")
    room.model.decide=decide
    def advance(secs):
        t[0]+=secs
        room.tick()
    room.advance=advance
    try:
        yield room
    finally:
        room.close()


def ack(b,status="done"):
    assert b.speaking and b.acknowledge(Receipt(action_id=b.speaking,status=status))


async def user(b,text,voice=False):
    if voice:
        b.floor(True)
    b.user(Utterance(text=text,modality="speech" if voice else "text"))
    if b.thinking:
        await b.thinking


def test_multi_turn_duplex_speech_while_browsing_no_report_or_relaunch(b):
    async def run():
        item=page(b)
        screen=b.screen
        b.composing()
        b.advance(2)
        assert b.screen is screen and not b.thinking
        await user(b,"小猫已经开始拆家啦。",voice=True)
        assert b.screen is screen and b.speaking and b.phase=="speaking"
        assert b.snapshot()["state"]["phone"]["together"] and b.s["target"]=="user"
        scene,_=b.scenes[-1]
        assert company.PUBLIC in scene and "联想到的阅读" not in scene and item["quote"] not in str(scene)
        ack(b)
        assert b.phase=="reading" and b.screen is screen and not b.speaking
        b.reply="它居然挑了鞋盒。"
        b.look="继续看"
        await user(b,"它钻进我的旧鞋盒里睡着了。")
        assert b.speaking and b.s["target"]=="desk" and b.screen is screen
        ack(b)
        assert b.phase=="reading" and not b.s["phone"]["attempts"]
        assert b.discovery.summary()["used"]==0
    asyncio.run(run())


@pytest.mark.parametrize("line",["把手机放下吧。","你先别刷了，认真听我说。","我今天特别难过，想跟你讲讲。","我有点累了，陪我聊聊天好吗？","能不能看着我说话？"])
def test_serious_or_explicit_attention_moves_to_the_person(b,line):
    async def run():
        page(b)
        b.reply="出什么事了？"
        await user(b,line,voice=True)
        assert not b.screen and not b.leisure
        if b.scenes:
            assert company.PUBLIC not in b.scenes[-1][0]
    asyncio.run(run())


@pytest.mark.parametrize("mode",["放下","台词"])
def test_a_chosen_change_of_focus_actually_lowers_the_phone(b,mode):
    async def run():
        page(b)
        b.look=mode if mode=="放下" else "抬眼"
        b.reply="我把手机放下了，后来呢？" if mode=="台词" else "它叫什么啊？"
        await user(b,"猫还在家里跑酷呢。")
        assert b.speaking and not b.screen and not b.leisure
    asyncio.run(run())


@pytest.mark.parametrize("question",["你在看啥呀？","你现在看到的是什么呀？","你刚才刷到什么了？"])
def test_what_are_you_reading_is_about_this_page_only(b,question):
    async def run():
        item=page(b)
        b.reply="绿茶的香味跟水温还有关系呢。"
        await user(b,question)
        scene=b.scenes[-1][0]
        assert scene["联想到的阅读"]["凭据"]==item["id"] and b.screen
        assert b.discovery.summary()["used"]==0
        ack(b)
        assert b.discovery.summary()["used"]==1
    asyncio.run(run())


@pytest.mark.parametrize("result",["done","interrupted","silent"])
def test_one_fact_grounded_aside_is_optional_and_only_ack_counts(b,result):
    async def run():
        item=page(b)
        b.reply="" if result=="silent" else "我手机上这篇讲绿茶的，水温一换，香味居然也变了。"
        b.look="继续看"
        b.advance(16)
        assert b.phase=="initiating" and b.screen and b.thinking
        await b.thinking
        scene,proactive=b.scenes[-1]
        assert proactive and scene["聊天意愿"]==company.VISIT
        assert scene["联想到的阅读"]["原句"]==item["quote"]
        assert b.discovery.summary()["used"]==0
        if result!="silent":
            assert b.history(1)[0]["source"]=="beside"
            ack(b,result)
        b.advance(8)
        assert b.phase=="reading" and b.leisure and not b.thinking and not b.followup
        assert b.discovery.summary()["used"]==int(result=="done")
        b.advance(43)
        assert not b.thinking and len(b.scenes)==1
    asyncio.run(run())


@pytest.mark.parametrize("block",["typing","voice","question","waiting","angry","forgotten","stale","private","away","quiet","chance"])
def test_no_chat_storm_and_no_phantom_evidence(b,block,monkeypatch):
    async def run():
        note=page(b)
        if block=="typing":b.typing_until=NOW+30
        if block=="voice":b.floor_until=NOW+30
        if block=="question":b.record("assistant","你吃饭了吗？","model")
        if block=="waiting":b.s["topics"]=1
        if block=="angry":monkeypatch.setattr(mind,"feelings",lambda *_:{"anger":.9})
        if block=="forgotten":b.store.db.execute("UPDATE reading_archive SET active=0")
        if block=="stale":b.leisure["ref"]="no-longer-active"
        if block=="private":
            b.screen["on_device"]=True
            monkeypatch.setattr(b.android,"public",lambda:dict(connected=True,state="private"))
        if block=="away":b.unsubscribe(b.listener)
        if block=="quiet":b.observe(Observation(kind="quiet",value="on",source="control"))
        if block=="chance":b.leisure["draw"]=.99
        b.advance(16)
        assert not b.speaking and not b.thinking and not b.scenes
        assert b.discovery.summary()["used"]==0
        if block in ("quiet","private"):assert not b.screen
    asyncio.run(run())


def test_latest_user_wins_while_aside_is_still_thinking(b):
    async def run():
        page(b)
        b.advance(15)
        task=b.thinking
        assert task and b.phase=="initiating"
        b.composing()
        await asyncio.gather(task,return_exceptions=True)
        assert not b.speaking and b.screen
        await user(b,"猫刚咬破了我的拖鞋。")
        assert b.speaking and len(b.scenes)==1 and not b.scenes[0][1]
    asyncio.run(run())


def test_private_page_after_opening_does_not_cancel_the_main_reply(b,monkeypatch):
    async def run():
        page(b)
        b.screen["on_device"]=True
        device=dict(b.android.public(),connected=True,state="public",app="bili")
        monkeypatch.setattr(b.android,"public",lambda:device)
        b.voice_clients.add(b.listener)
        started,release=asyncio.Event(),asyncio.Event()
        decide=b.model.decide
        async def main(*args,**kwargs):
            started.set()
            await release.wait()
            return await decide(*args,**kwargs)
        async def opening(*args,**kwargs):
            return {"say":"我有点好奇了。"}
        monkeypatch.setattr(b.model.api,"complete",opening)
        monkeypatch.setattr(b.model,"decide",main)
        b.user(Utterance(text="你觉得小猫喜欢什么玩具？"))
        task=b.thinking
        await asyncio.wait_for(started.wait(),2)
        await asyncio.wait_for(b.first_voice.task,2)
        assert b.speaking==b.first_voice.action and b.screen
        ack(b)
        device["state"]="private"
        b.advance(1)
        assert not b.screen and not b.leisure
        assert b.phase=="thinking" and b.thinking is task
        release.set()
        await task
        assert b.speaking and b.history(1)[0]["text"]==b.reply
    asyncio.run(run())


@pytest.mark.parametrize("turn",["reply","mic"])
def test_failed_background_read_releases_the_phone(b,monkeypatch,turn):
    async def run():
        release=asyncio.Event()
        async def read(*args,**kwargs):
            await release.wait()
            raise CloudError("摘录未能核对")
        monkeypatch.setattr(phone,"read",read)
        b.s["last_user"]=NOW-110
        assert not b.start_reading("泡茶",app="bili")
        worker=b.thinking
        if turn=="reply":
            await user(b,"猫刚咬破了我的拖鞋。")
            ack(b)
            assert b.phase=="reading"
        else:
            b.floor(True)
        assert b.company.reader is worker
        release.set()
        await worker
        if turn=="mic":
            b.floor(False)
        state=b.snapshot()["state"]
        assert b.phase=="idle" and not state["phone"]["screen"] and not b.company.reader
        assert state["activity"]!="翻手机" and "接着看" not in state["goal"]
        assert b.s["phone"]["error"]=="摘录未能核对"
    asyncio.run(run())


@pytest.mark.parametrize("cancel",[False,True])
def test_read_finishes_during_a_real_turn_without_stealing_it(b,monkeypatch,cancel):
    async def run():
        barrier=asyncio.Event()
        ready=asyncio.Event()
        async def read(*args,**kw):
            ready.set()
            try:await barrier.wait()
            except asyncio.CancelledError:pass
            return article()
        monkeypatch.setattr(phone,"read",read)
        b.s["last_user"]=NOW-110
        assert not b.start_reading("泡茶",app="bili")
        worker=b.thinking
        await asyncio.wait_for(ready.wait(),3.)
        await user(b,"猫刚咬破了我的拖鞋。")
        response=b.speaking
        assert response and b.company.reader is worker and b.screen
        assert "联想到的阅读" not in b.scenes[-1][0]
        if cancel:b.settings(Setting(phone_on=False))
        barrier.set()
        await worker
        assert b.speaking==response and b.phase=="speaking"
        assert b.discovery.summary()["read"]==int(not cancel) and not b.company.reader
        ack(b)
        assert b.phase==("idle" if cancel else "reading")
        assert bool(b.screen)==(not cancel)
    asyncio.run(run())


def test_expressed_refusal_is_neither_a_purchase_nor_pending_work():
    assert continuity.declines_phone("不打开。我眼睛都睁不开了。")
    assert not continuity.declines_phone("你说不打开手机，是吗？")


@pytest.mark.parametrize("text,keep",[
    ("你一边刷手机一边跟我聊天吧。",True),("你先刷手机吧，我们有一搭没一搭地聊。",True),
    ("不用放下手机，继续看。",True),("别翻手机了。",False),("先别刷B站了。",False),
    ("以后不要边看手机边跟我聊。",False),("你边刷知乎边聊吧。",False),
])
def test_casual_invitation_reuses_only_matching_page(b,text,keep):
    page(b)
    assert b.company.stay(NOW,text) is keep


@pytest.mark.parametrize("front,state,expected",[
    ("bili","public","bili"),("zhihulite","discussion","zhihu"),("douyin","preview","douyin"),
    ("bili","private",""),("clock","public",""),("bili","home",""),("reader","public",""),
])
def test_verified_app_not_a_claim_of_reading(b,front,state,expected,monkeypatch):
    device=dict(connected=True,state=state,app=front)
    monkeypatch.setattr(b.android,"public",lambda:device)
    scene={}
    b.company.after_public_action(scene,NOW,device=True)
    if not expected:
        assert b.leisure is None and b.screen is None and not scene
        return
    assert b.screen["app"]==expected and b.screen["cards"]==[] and b.screen["on_device"]
    assert "当前凭据" not in scene[company.PUBLIC] and b.company.note(NOW) is None
    assert b.leisure["manual"] and not b.leisure["look"] and not b.company.opportunity(NOW+20)
    b.company.resume(NOW)
    assert b.phase=="reading"
    device["app"]="clock"
    b.advance(1)
    assert b.screen is None and not b.leisure


def test_verified_requested_article_can_be_held_without_promising_a_report(b):
    a=article()
    with b.store.db:
        b.discovery.record(a)
        phone.keep(b.s["phone"],a,NOW)
    scene={}
    b.company.after_public_action(scene,NOW,ref=a["id"])
    assert b.company.note(NOW)["id"]==a["id"] and not b.leisure["look"]
    assert b.leisure["manual"] and not b.company.opportunity(NOW+20)
    b.company.resume(NOW)
    b.contact_after=b.leisure["until"]+120
    b.advance(b.leisure["until"]-NOW+1)
    assert not b.leisure and not b.screen and not b.thinking


def test_switch_to_another_android_surface_invalidates_a_verified_title(b,monkeypatch):
    state=dict(connected=True,state="public",app="bili")
    monkeypatch.setattr(b.android,"public",lambda:state)
    a=article()
    a["device"]={"核对到同一标题":True,"应用":"哔哩哔哩"}
    b.discovery.record(a)
    b._linger(a,NOW)
    assert b.screen["on_device"] and b.company.note(NOW)
    state["app"]="reader"
    assert b.company.note(NOW) is None and not b.company.stay(NOW,"刚才看什么？")
    b._linger(a,NOW)
    assert not b.screen["on_device"]


def test_light_disclosure_preserves_the_order_and_ownership_of_feelings(b):
    async def run():
        page(b)
        b.reply="你买的是哪种茶？"
        await user(b,"在看什么？")
        ack(b)
        b.advance(2)
        draft="放下了。正巧我也难过着，刚才问茶叶，也是想把话岔开。"
        b.reply=draft
        line="先把手机放下吧，我有点难过。"
        await user(b,line)
        first=b.scenes[1][0]
        assert "听到这句话之前" in first and first["听到这句话之前"]["先前"]!="难过"
        view=mind.feelings(b.s,b.clock())
        assert view["feelings"]["心疼"]>0 and view["aims"]["倾听"]>0
        assert view["degrees"]["难过"]["level"]<5
        assert not b.screen and all(draft not in row["text"] for row in b.history())
        assert not b._draft_issue([{"role":"user","text":line}],first,None,"听你这么说，我也有点难过。")
        first["听到这句话之前"]["原有余绪"]="难过"
        assert not b._draft_issue([{"role":"user","text":line}],first,None,"我刚才也难过着呢。")
    asyncio.run(run())


def test_empathy_tracks_intensity_without_replacing_a_prior_hurt():
    levels=[]
    for line in ("我有点难过","我很难过","我特别难过"):
        s=mind.initial(NOW)
        mind.contact(s,line,NOW)
        levels.append(s["response"]["peak"])
    assert 0<levels[0]<levels[1]<levels[2]
    s=mind.initial(NOW)
    mind.contact(s,"你真讨厌",NOW)
    mind.contact(s,"我有点难过",NOW+1)
    assert s["response"]["heard"]["先前"]=="生气"
    mind.contact(s,"故事里他说我很难过",NOW+2)
    assert "heard" not in s["response"]


def test_unrelated_tea_fact_requires_a_bridge_before_changing_subject(b):
    async def run():
        page(b)
        b.reply="同一种绿茶，水温一换，香味居然也变了。"
        b.look="继续看"
        b.advance(16)
        await b.thinking
        assert "阅读转场" in b.scenes[0][0]
        assert not b.speaking and b.history(1)[0]["role"]=="user"
        assert b.discovery.summary()["used"]==0
    asyncio.run(run())
