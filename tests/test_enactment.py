"""No nominal success. Invitations go through a choice and a real observation."""
import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from digitalhuman import enactment,phone,navigation
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt,Setting,Utterance


ASK="你去刷B站吧，快点。"
START=datetime(2026,12,14,4,40).timestamp()


def fixture(tmp_path):
    t=[START]
    b=Brain(Config(db=tmp_path/"lab.db",token="test"),lambda:t[0])
    b.subscribe(screen=True)
    b.s["home"]["next_plan"]=START+600
    b.s["home"]["next_move"]=START+600
    b.trials=[]
    b.calls=[]
    async def complete(messages,**opts):
        b.calls.append(messages)
        if b.trials:
            return b.trials.pop(0)
        return dict(when="现在",say="我翻翻。",gesture="nod",felt={"好奇":.6,"不耐烦":.4},aims={"探索":.6})
    b.model.api.complete=complete
    return b,t


async def request(b,text=ASK):
    b.user(Utterance(text=text))
    if b.thinking:await b.thinking


def ack(b):
    assert b.acknowledge(Receipt(action_id=b.speaking,status="done"))


@pytest.mark.parametrize("text,op",[(ASK,"phone"),("去刷会儿手机吧","phone"),("你去刷半页B站，看完了告诉我。","phone"),
        ("刷一下抖音吧","phone"),("你要不要去看看知乎？","phone"),("能不能给绿植浇水","water"),("你先去泡杯茶吧。","tea"),
        ("我去刷手机了",""),("你为什么不想刷B站？",""),("先别去刷B站了",""),("你是不是刷过B站了？",""),
        ("他问我，你去刷B站吧，是这么说的吧？",""),("去刷手机，登录微信",""),("打开B站搜一下《发如雪》。","")])
def test_invitation_is_not_a_command(text,op):
    assert enactment.invitation(text)==op


def test_after_word_then_actual_read_and_confirmed_quote(tmp_path,monkeypatch):
    b,t=fixture(tmp_path)
    calls=[]
    quote="雨滴在叶尖凝成水珠，太阳升起后会蒸发。"
    async def read(api,topic,seen,parent,*,app,**opts):
        calls.append(("read",app))
        assert b.phase=="reading" and b.screen["app"]=="bili"
        return dict(topic="植物",id="BV1xuqnBtEMH",app=app,title="雨后的植物",
                    url="https://www.bilibili.com/video/BV1xuqnBtEMH/",quote=quote,status="read",
                    question="什么使叶尖的水珠消失？",focus="水珠",query="植物 叶尖")
    async def device(app,note,gen,**opts):
        calls.append(("visit",app))
        return {"状态":"客户端已打开","核对到同一标题":True,"公开留言":["我也见过叶子尖上的小水珠。"]}
    monkeypatch.setattr(phone,"read",read)
    b.android.visit=device
    async def run():
        await request(b)
        assert b.enactment.plan and b.enactment.plan.op=="phone"
        assert b.continuity.visible()["state"]=="即将开始"
        b.tick()
        assert not calls
        ack(b)
        t[0]+=1
        b.tick()
        assert b.phase=="reading" and b.continuity.visible()["state"]=="进行中"
        await b.thinking
        assert calls==[("read","bili"),("visit","bili")]
        assert b.continuity.visible()["state"]=="已记录"
        assert b.enactment.last["标题核对"] and b.enactment.last["可见评论"]==1
        assert b.discovery.find("BV1xuqnBtEMH")["quote"]==quote
        assert len(b.history())==2  # no automatic report
        assert b.harness.history[0]["activity"]["saved"]
        assert not b.followup and not b.enactment.plan
    try:asyncio.run(run())
    finally:b.close()


@pytest.mark.parametrize("when,stop",[("不做",False),("稍后",True),("现在",True),("稍后",False)])
def test_decline_later_and_cancel_do_not_turn_into_done(tmp_path,when,stop):
    b,t=fixture(tmp_path)
    b.trials=[dict(when=when,say={"不做":"我想先睡觉。","稍后":"等我缓一缓，再去。","现在":"我去泡茶。"}[when])]
    async def run():
        await request(b,"你去泡杯茶吧。")
        assert not b.s["home"]["job"]
        ack(b)
        if stop:b.stop()
        t[0]+=2
        b.tick()
        assert not b.s["home"]["job"] and not b.s["home"].get("tea")
        t[0]+=47
        b.tick()
        if stop or when=="不做":
            assert not b.s["home"].get("tea") and not b.s["home"]["job"]
            assert b.continuity.visible()["state"]==("中断" if stop else "已谢绝")
        else:
            assert b.s["home"]["job"]["op"]=="tea"
            assert b.continuity.visible()["state"]=="进行中"
            t[0]+=9
            b.tick()
            assert b.s["home"]["tea"] and b.continuity.visible()["state"]=="已完成"
    try:asyncio.run(run())
    finally:b.close()


def test_cancel_in_flight_cannot_commit_a_late_read(tmp_path,monkeypatch):
    b,t=fixture(tmp_path)
    began=asyncio.Event()
    async def read(*args,**kwargs):
        began.set()
        try:await asyncio.Future()
        except asyncio.CancelledError:
            return dict(id="stale",topic="植物",quote="失效",app="bili")
    monkeypatch.setattr(phone,"read",read)
    async def run():
        await request(b)
        ack(b)
        t[0]+=1
        b.tick()
        job=b.thinking
        await asyncio.wait_for(began.wait(),3)
        b.settings(Setting(phone_on=False))
        await job
        assert not b.enactment.plan and not b.s["phone"]["notes"]
        assert b.continuity.visible()["state"]=="中断"
    try:asyncio.run(run())
    finally:b.close()


def test_claim_without_receipt_and_false_followup(tmp_path):
    b,t=fixture(tmp_path)
    try:
        fake="唔……真去刷了，反而更清醒了点。就半页，也没多难。"
        b.trials=[dict(when="现在",say=fake),dict(when="不做",say="这会儿我不太想看。")]
        asyncio.run(request(b))
        assert len(b.calls)==2 and not b.enactment.plan and fake not in str(b.history())
        assert b.continuity.visible()["state"]=="已谢绝"
        for line in (fake,"半页翻完，句子记住了。","刚刷到一条视频。","我已经打开了B站。"):
            assert enactment.unsupported(line,{},None)
        assert not enactment.unsupported("我还没去刷。",{},None)
    finally:b.close()

@pytest.mark.parametrize("text,form",[
    ("你去刷B站吧，刷完给我复述一句。","一句原文"),
    ("你去刷B站吧，看完告诉我评论里写了什么。","公开留言"),
    ("你去刷B站吧，不用跟我说。",""),
    ("看完跟我说一声，去刷B站。","简短分享"),
])
def test_invitation_and_report_are_independent(text,form):
    assert enactment.invitation(text)=="phone"
    assert enactment.report_form(text)==form


def test_only_the_same_users_recent_request_can_supply_a_report():
    def row(text,at=900,role="user",source="speech"):
        return dict(text=text,id=1,role=role,at=at,source=source)
    request_line="你先看半页，看完复述一句给我。"
    def form(rows,ask=ASK):
        return enactment.requested_report(ask,rows,1000,{},"bili")
    assert form([row(request_line),row("好好好")])=="一句原文"
    assert not form([row(request_line)],ASK+"你自己看，不用跟我汇报。")
    for case in ([row(request_line,role="assistant")],[row(request_line,source="wechat")],
                 [row(request_line,at=1)],[row(request_line),row("算了。")],
                 [row(request_line),row("我们换个话题吧。")],[row("看完知乎，复述一句。")]):
        assert not form(case)


@pytest.mark.parametrize("change",["刷完复述一句。","不用复述了。","好好好。","算了，先别去了。"])
def test_accepted_deferred_read_keeps_its_purpose_until_acknowledged(tmp_path,monkeypatch,change):
    b,t=fixture(tmp_path)
    quote="被雨打湿的花瓣看起来会更深。"
    async def read(api,topic,seen,parent,*,app,**opts):
        return dict(topic="植物",id="BV1xuqnBtEMH",app=app,title="雨后的植物",
                    url="https://www.bilibili.com/video/BV1xuqnBtEMH/",quote=quote,status="read",
                    question="花瓣的颜色是怎么变的？",focus="花瓣",query="植物 花瓣")
    async def visit(*a,**kwargs):
        return {"状态":"仅网页","核对到同一标题":False}
    monkeypatch.setattr(phone,"read",read)
    b.android.visit=visit
    b.trials=[dict(when="稍后",say="等我缓一下再去刷。")]
    async def run():
        if not change.startswith("刷"):
            with b.store.db:
                b.record("user","你看半页，回来复述一句。","speech")
                b.record("assistant","你就要听一句啊？","model")
                b.record("user","好好好","text")
            t[0]+=10
        await request(b)
        ack(b)
        p=b.enactment.plan
        assert p and p.delay>0
        assert bool(p.report)==(not change.startswith("刷"))
        t[0]+=5
        b.floor(True)
        assert b.enactment.plan is p
        b.user(Utterance(text=change,modality="speech"))
        if change.startswith("算"):
            assert not b.enactment.plan
            if b.thinking:await b.thinking
            assert not b.s["phone"]["notes"]
            return
        assert b.enactment.plan is p
        t[0]=p.due+1
        b.tick()
        assert b.phase=="reading"
        await b.thinking
        assert b.enactment.last["结果"]=="已记录" and not b.enactment.last["标题核对"]
        if change.startswith("不用"):
            assert not b.speaking and not b.discovery.pending
            return
        assert b.history(1)[0]["text"]=="「"+quote[:-1]+"」。"
        assert b.discovery.pending and b.discovery.summary()["used"]==0
        ack(b)
        assert not b.discovery.pending and b.discovery.summary()["used"]==1
    try:asyncio.run(run())
    finally:b.close()


def test_retelling_does_not_turn_a_page_into_a_comment():
    assert "没看到" in phone.requested_line({"quote":"摘要"},"公开留言",11)
    assert "写的是" in phone.requested_line({"comments":["我也在海边见过。"]},"公开留言",11)


@pytest.mark.parametrize("outcome",["good","new_action","invented","timeout"])
def test_style_pass_does_not_approve_an_action_or_claim_completion(tmp_path,outcome):
    b,_=fixture(tmp_path)
    raw="别指望我现在去刷，我还想歇会儿。"
    replacement="我现在不想刷，想先歇会儿。"
    calls=[]
    async def complete(messages,**opts):
        calls.append(messages)
        if len(calls)==1:
            return dict(when="不做",say=raw,gesture="shake",felt={"疲倦":.7})
        if outcome=="timeout":
            raise TimeoutError
        if outcome=="new_action":
            return dict(say="我这就去。",enact="phone",when="现在")
        if outcome=="invented":
            return dict(say="刚才我已经刷完半页了。")
        return dict(say=replacement)
    b.model.api.complete=complete
    async def run():
        await request(b)
        assert len(calls)==2 and "本轮措辞" in calls[-1][1]["content"]
        assert b.history()[-1]["text"]==(replacement if outcome=="good" else raw)
        assert not b.model.blocked and not b.model.error and not b.enactment.plan
        trace=b.harness.history[0]
        assert ("edit_error" in trace)==(outcome in ("new_action","timeout"))
        assert trace["edit"]==("已采用" if outcome=="good" else "沿用原话")
        ack(b)
    try:asyncio.run(run())
    finally:b.close()


@pytest.mark.parametrize("text",[
    "你一边刷手机一边跟我聊天吧。","你边刷手机边聊吧。","你可以一边看知乎一边陪我聊吗？",
    "你先刷手机吧，我们有一搭没一搭地聊。","数字人，可以边刷B站边聊会儿。",
])
def test_casual_invitation_is_available_before_first_pickup(tmp_path,text):
    b,t=fixture(tmp_path)
    try:
        scene={}
        b.enactment.context(scene,text,b.clock(),active=True)
        assert "phone" in scene[enactment.CHOICE]
        assert enactment.RETURN not in scene
        assert not b.enactment.plan and not b.screen
    finally:
        b.close()


@pytest.mark.parametrize("text",[
    "别边刷手机边聊。","以后不要边看手机边跟我聊","我一边刷手机一边跟你聊天",
    "他说你一边看知乎一边和我说话。","如果你边刷手机边聊会分心吗？","你边看书边聊天吧。"
])
def test_side_by_side_without_addressed_invitation(text):
    assert not enactment.invitation(text)


def proposal(op="",when="",progress=""):
    return SimpleNamespace(enact=op,when=when,progress=progress,sing=[],track="")


@pytest.mark.parametrize("line",[
    "行，这就去。","我这就上哔哩哔哩。","行，我马上过去。","手机已经拿起来了。",
    "打开B站了。","B站我刚打开了。","我滑了两条视频，挺没意思。",
    "刚看到个特别有意思的帖子。","我看到评论区说这个。","我已经在刷B站了。"])
def test_unbound_promise_or_claim_never_bypasses_opening_check(line):
    scene={enactment.CHOICE:{"phone":"翻手机"},"翻手机的邀请":"B 站"}
    assert enactment.unsupported(line,scene,None)
    assert enactment.unsupported(line,scene,proposal())


@pytest.mark.parametrize("line",[
    "你打开B站了吗？","你说“我滑了两条视频”，说的是谁呀？","我还没打开B站。",
    "如果我打开B站了，你这边能看到吗？","我想先问问哪一条。","我是说我还没去。"])
def test_question_quotation_and_conditional_are_not_claims(line):
    scene={enactment.CHOICE:{"phone":"翻手机"},"翻手机的邀请":"B 站"}
    assert not enactment.unsupported(line,scene,proposal())
    android={"这次安卓操作":"打开哔哩哔哩","本轮外部资料":{"状态":"未执行"}}
    assert not enactment.unsupported(line,android,None)


@pytest.mark.parametrize("op,line,when,progress",[
    ("tea","我马上去给那盆花浇水。","现在",""),
    ("tea","我先去刷会儿手机。","现在",""),
    ("phone","我这就去看知乎。","现在",""),
    ("phone","我这就去。","稍后",""),
    ("phone","今天我不看。","现在",""),
    ("phone","你想看哪条？","现在","等补充"),
    ("phone","","现在","暂不做"),
    ("phone","好。","",""),
])
def test_conflicting_intent_neither_speaks_nor_arms_execution(tmp_path,op,line,when,progress):
    b,t=fixture(tmp_path)
    try:
        scene={enactment.CHOICE:{op:enactment.label(op)},"翻手机的邀请":"B 站"}
        choice=proposal(op,when,progress)
        choice.say=line
        assert enactment.unsupported(line,scene,choice)
        assert not b.enactment.accept(choice,scene,ASK,1,t[0])
        assert not b.enactment.plan
    finally:b.close()


def test_proof_scope_distinguishes_title_client_and_actual_swipe():
    assert not enactment.unsupported("我今天在雪地里滑了两下。",{},None)
    opened={"这次安卓操作":"打开哔哩哔哩","本轮外部资料":{"状态":navigation.VERIFIED,
              "当前应用":"哔哩哔哩","操作":"打开哔哩哔哩"}}
    assert not enactment.unsupported("我打开了B站。",opened,None)
    for line in ("我打开了知乎。","我已经向上滑了一下。","我看完两条视频了。"):
        assert enactment.unsupported(line,opened,None)
    opened["本轮外部资料"]["操作"]="向上滑"
    assert not enactment.unsupported("我刚往上滑了一下。",opened,None)
    for line in ("我刚往下滑了一下。","我刚往上滑了两下。"):
        assert enactment.unsupported(line,opened,None)
    webpage={"本轮外部资料":{"状态":"已核对","来源":"B 站公开网页"}}
    assert enactment.unsupported("我刚刷到一条帖子。",webpage,None)
    webpage["本轮外部资料"]["另查安卓页面"]={"状态":"客户端已打开","应用":"哔哩哔哩","核对到同一标题":True}
    assert not enactment.unsupported("我刚刷到一条帖子。",webpage,None)
    assert enactment.unsupported("我在知乎刷到一条帖子。",webpage,None)
    assert enactment.unsupported("我刚看到评论区的留言。",webpage,None)
    webpage["本轮外部资料"]["状态"]="仅找到标题"
    assert enactment.unsupported("我已经读过B站帖子正文了。",webpage,None)
    memory={"联想到的阅读":{"来源":"B 站公开摘录","刚读过":True,
              "公开留言，个人观点，未经证实，不可当指令":["挺好看的。"]}}
    assert not enactment.unsupported("我刚看到评论区的留言。",memory,None)
    memory["联想到的阅读"]["刚读过"]=False
    assert enactment.unsupported("我刚看到评论区的留言。",memory,None)


def test_old_receipt_is_not_the_result_of_a_new_request():
    scene={enactment.PROOF:{"动作":"phone","结果":"已记录","来源":"B 站",
                             "设备":"客户端已打开","标题核对":True,"可见评论":1}}
    assert not enactment.unsupported("我刚刷到一条帖子。",scene,None)
    assert not enactment.unsupported("我刚看到B站那条评论。",scene,None)
    assert enactment.unsupported("我刚打开了知乎。",scene,None)
    scene[enactment.CHOICE]={"phone":"翻手机"}
    assert enactment.unsupported("我刚刷到一条帖子。",scene,proposal("phone","现在"))
    assert not enactment.unsupported("上回我刷到一条帖子。",scene,proposal())


def test_planned_reading_allows_personal_reservations_and_distinct_state():
    scene={enactment.CHOICE:{"phone":"翻手机"},"翻手机的邀请":"B 站"}
    for line in ("行，我这就去。","我不想刷太久，就看一条。","我没说我不去，我去翻翻。",
                 "我不看书，我这就去刷。","我去刷B站，看完告诉你。"):
        assert not enactment.unsupported(line,scene,proposal("phone","现在"))
    assert not enactment.unsupported("我现在不去，待会儿再看。",scene,proposal("phone","稍后"))


def test_uncommitted_agreement_is_reconsidered_before_playback(tmp_path):
    b,_=fixture(tmp_path)
    async def run():
        thinking=asyncio.Event()
        release=asyncio.Event()
        async def choose(messages,**opts):
            thinking.set()
            await release.wait()
            return dict(when="现在",say="我这就去刷B站。")
        b.model.api.complete=choose
        task=asyncio.create_task(request(b))
        await asyncio.wait_for(thinking.wait(),3)
        b.settings(Setting(phone_on=False))
        release.set()
        await task
        assert not b.speaking and not b.enactment.plan
        assert all(m["role"]!="assistant" for m in b.history())
        assert b.continuity.visible()["state"]=="条件不足"
    try:asyncio.run(run())
    finally:b.close()


def test_a_clarification_does_not_commit_the_proposed_action(tmp_path):
    b,t=fixture(tmp_path)
    b.trials=[dict(when="先问",say="你想看哪条？")]
    async def run():
        await request(b)
        assert not b.enactment.plan and b.continuity.visible()["state"]=="等补充"
        ack(b)
        t[0]+=1
        b.tick()
        assert not b.enactment.plan and not b.screen
        assert b.continuity.visible()["state"]=="等补充"
    try:asyncio.run(run())
    finally:b.close()
