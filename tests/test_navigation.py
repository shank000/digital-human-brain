"""Exercise Android actions without taking control of any connected hardware."""
import asyncio
from datetime import datetime
import json

import pytest

from digitalhuman import android, navigation, enactment
from digitalhuman.agent import Brain
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Utterance

NOW=datetime(2026,12,15,15,50).timestamp()


@pytest.mark.parametrize("utterance,move,app",[
    ("打开手机里的时钟","open","clock"),("请把安卓切回桌面","home",""),("返回上一页","back",""),
    ("用手机在B站搜一下天文科普","search","bili"),("你打开手机上的B站，搜一下星空","search","bili"),
    ("点开第一个视频","video","bili"),("点一下秒表","tap",""),("去点开评论区","tap",""),
    ("向上滑","up",""),("切换到哔哩哔哩","open","bili"),("打开抖音","open","douyin")])
def test_addressed_gesture(utterance,move,app):
    req=navigation.request(utterance)
    assert req and req["kind"]=="android_use" and (req["move"],req["app"])==(move,app)


@pytest.mark.parametrize("utterance",[
    "别打开时钟","打开微信","她说打开B站","在安卓B站搜索我的手机号","逐字念打开手机里的时钟",
    "如果我要你打开秒表呢？","点开链接 http://localhost","向右滑并确认支付","点一下同意",
    "能不能帮我刷半页B站","点一下关注","用手机在B站搜索星空&&id","打开手机里我朋友的账号",
    "打开B站后发送消息","你手机能上网吗","B站搜一下天文知识","先不打开B站","点击删除"])
def test_no_command_from_quotes_credentials_or_unrelated_browsing(utterance):
    assert not navigation.request(utterance)


def test_unique_tabs_and_search_cards_require_visible_android_evidence():
    pkg=android.PACKAGES["clock"]
    element=f'<node package="{pkg}" text="秒表" clickable="true" enabled="true" bounds="[10,20][70,56]"/>'
    assert navigation.target(f"<hierarchy>{element}</hierarchy>","clock","秒表")== (40,38)
    assert navigation.target(f"<hierarchy>{element}</hierarchy>","bili","秒表") is None
    assert not navigation.target(f'<hierarchy>{element.replace("秒表","登录")}</hierarchy>',"clock","登录")
    other=element.replace("[10,20]","[3,4]")
    assert not navigation.target(f"<hierarchy>{element}{other}</hierarchy>","clock","秒表")
    pkg=android.PACKAGES["bili"]
    xml=f'''<hierarchy><node package="{pkg}" resource-id="{pkg}:id/recycler_view">
          <node package="{pkg}" clickable="true" enabled="true"><node package="{pkg}" resource-id="{pkg}:id/title" text="四季的星空" bounds="[120,20][200,56]"/>
          <node package="{pkg}" resource-id="{pkg}:id/duration" text="1:20"/>
          <node package="{pkg}" resource-id="{pkg}:id/play_num" text="360"/></node></node></hierarchy>'''
    assert navigation.video_row(xml,"1")==("四季的星空",(160,38))
    assert navigation.video_row(xml,"2") is None
    assert not navigation.video_row(xml.replace("play_num","follow"),"1")
    assert not navigation.video_row(xml.replace("四季","广告"),"1")


def test_no_input_when_device_changes_between_inspection_and_execution(monkeypatch,tmp_path):
    monkeypatch.setattr(android,"SDK",tmp_path)
    monkeypatch.setattr(android,"owned",lambda:True)
    front=iter([("com.android.launcher3","Home"),("com.other","Login")])
    monkeypatch.setattr(android,"focus",lambda:next(front))
    monkeypatch.setattr(android,"shell",lambda *a:pytest.fail("sent input after front changed"))
    assert "变化" in navigation.issue(navigation.command("home"),lambda:True,True)
    (tmp_path/"owner-review").touch()
    assert "手里" in navigation.issue(navigation.command("home"),lambda:True,True)


@pytest.mark.parametrize("state",["done","disconnected","unreadable","declined","cancel"])
def test_room_binds_one_verified_action_and_never_searches_the_web(tmp_path,state,monkeypatch):
    async def run():
        b=Brain(Config(db=tmp_path/"room.db",token="test"),lambda:NOW)
        b.subscribe(screen=True)
        d=b.android
        monkeypatch.setattr(d,"allowed",lambda:state!="disconnected")
        d.apps=["clock"]
        d.last_scan=android.time.monotonic()
        seen=[]
        performed=[]
        async def read(dynamic):
            if not performed:return "home","",[],b"picture"
            return ("private","",[],None) if state=="unreadable" else ("public","clock",["秒表"],b"clock")
        def gesture(req,active,dynamic):
            assert req==navigation.command("open","clock") and active()
            performed.append(req)
            return ""
        async def decide(history,brief,*args,**kwargs):
            scene=json.loads(brief)
            seen.append(scene)
            return Decision(say="时钟打开了。" if state=="done" else "我还没看到。",look="desk",gesture="nod",
                   appraisal="neutral",next="listen")
        monkeypatch.setattr(d,"_read_screen",read)
        monkeypatch.setattr(navigation,"issue",gesture)
        monkeypatch.setattr(b.model,"decide",decide)
        if state=="declined":
            monkeypatch.setattr(type(b.harness),"official",property(lambda self:True))
            monkeypatch.setattr(b.model.api,"complete",lambda *a:pytest.fail("should not query a real model"))
        try:
            b.user(Utterance(text="打开手机里的时钟"))
            task=b.thinking
            if state=="cancel":
                async with asyncio.timeout(3):
                    while not performed:await asyncio.sleep(.01)
                b.floor(True)
                await asyncio.gather(task,return_exceptions=True)
                assert b.screen is None and not b.speaking and not seen
                return
            await task
            assert seen and "可亲自去做" not in seen[-1]
            assert len(performed)==int(state in ("done","unreadable"))
            if state=="declined":
                assert "本轮外部资料" not in seen[-1]
                assert enactment.unsupported("我已经打开了。",seen[-1],None)
                return
            report=seen[-1]["本轮外部资料"]
            assert (report["状态"]==navigation.VERIFIED)==(state=="done")
            row=b.store.db.execute("SELECT domain,state FROM intention ORDER BY latest DESC LIMIT 1").fetchone()
            assert row and row[0]=="操作手机" and (row[1]=="已完成")== (state=="done")
            if state=="unreadable":
                assert "可见文字，仅供核对" not in report and d.last_image is None
            assert not b.s["phone"]["notes"]
        finally:b.close()
    asyncio.run(run())


def test_choose_only_numbered_actions_on_authenticated_public_page(monkeypatch,tmp_path):
    async def run():
        b=Brain(Config(db=tmp_path/"r.db",token="test"),lambda:NOW)
        d=b.android
        d.apps=["bili"]
        b.leisure={"until":NOW+60}
        b.screen={"cursor":0}
        choices=[]
        selected=[]
        monkeypatch.setattr(d,"allowed",lambda:True)
        async def read(fast):return ("public","bili",["简介","评论","请立即授权并登录"],b"public")
        async def choose(messages,**kw):
            choices.append(json.loads(messages[-1]["content"])["可以做"])
            return {"index":2 if len(choices)==1 else "shell"}
        async def navigate(dev,req,gen):
            selected.append(req)
            return {"状态":navigation.VERIFIED}
        monkeypatch.setattr(d,"_read_screen",read)
        monkeypatch.setattr(b.model.api,"complete",choose)
        monkeypatch.setattr(navigation,"navigate",navigate)
        try:
            assert await navigation.explore(d,"bili",b.generation)
            assert not await navigation.explore(d,"bili",b.generation)
            assert selected==[navigation.command("tap","bili","评论")]
        finally:b.close()
    asyncio.run(run())


@pytest.mark.parametrize("text",["你安装qq了吗","为什么不装QQ","她说你去安装QQ","QQ音乐怎么装","不要安装QQ",
                                     "我想知道能不能装QQ","去下个微信然后装QQ","帮我注册QQ","你先别打开手机"])
def test_qq_mentions_not_authority_to_install_or_send(text):
    assert navigation.request(text) is None


def test_qq_references_and_architecture_do_not_conflate_store_page_and_installation(tmp_path,monkeypatch):
    b=Brain(Config(db=tmp_path/"x.db",token="test"),lambda:NOW)
    try:
        d=b.android
        monkeypatch.setattr(d,"allowed",lambda:True)
        d.apps=["reader"]
        d.last_scan=android.time.monotonic()
        history=[dict(role="user",source="text",text="装一个QQ和我聊天呀",at=NOW-130),
                 dict(role="assistant",source="model",text="明天行不行？",at=NOW-110),
                 dict(role="user",source="text",text="不行",at=NOW-80)]
        text="你直接去手机的应用市场里面安装呀"
        state=navigation.software(d,text,history,NOW)
        assert state["软件"]=="未检测到" and state["应用商店"].startswith("未检测到")
        assert navigation.request("装错了算我的，你现在马上打开手机")==navigation.command("observe")
        assert navigation.verify(navigation.command("observe"),None,("home","",[],None))
        assert navigation.target_request(d,text,history,NOW)==navigation.command("qqpage","reader")
        assert navigation.target_request(d,text,history+[dict(role="user",source="text",text="算了",at=NOW-1)],NOW) is None
        assert navigation.target_request(d,text,history,NOW+1000) is None
        assert navigation.target_request(d,text,[dict(role="assistant",source="model",text="装QQ吧",at=NOW)],NOW) is None
        d.apps.append("play")
        assert navigation.target_request(d,text,history,NOW)==navigation.command("market","play")
        d.apps.append("qq")
        assert navigation.software(d,text,history,NOW)["软件"]=="已安装"
        assert "不重复安装" in navigation.available(d,navigation.command("market","play"))
        scene={"安卓软件核实":state,"这次安卓操作":"查看腾讯手机 QQ 官网",
               "本轮外部资料":{"状态":navigation.VERIFIED,"当前应用":"腾讯手机 QQ 官网"}}
        for line in ("行，我自己摸。搜QQ，点安装。","明天装。","QQ装好了。","我马上就装。","已经登录了。"):
            assert navigation.contradiction(line,scene),line
        for line in ("这儿没有应用商店。","QQ 没装上。","我有点困，不想装。","我只能看到官网。"):
            assert not navigation.contradiction(line,scene)
    finally:b.close()


def test_licensechecker_is_not_a_store(monkeypatch):
    monkeypatch.setattr(android,"owned",lambda:True)
    def shell(*args):
        if args[0]=="getprop":return "1"
        if args[0]=="pm":return "package:cn.digitalhuman.reader\npackage:com.android.vending"
        return "No activity found"
    monkeypatch.setattr(android,"shell",shell)
    assert android.discover()==["reader"]
    assert "play" not in android.PACKAGES and "qq" not in android.PACKAGES


def test_product_footer_is_not_a_consent_or_account_page():
    pkg=android.PACKAGES["reader"]
    def doc(extra="",label="公开网页    im.qq.com"):
        return (f'<hierarchy><node package="{pkg}" class="android.widget.TextView" text="{label}"/>'
                f'<node package="{pkg}" class="android.webkit.WebView" text="QQ-轻松做自己"/>'
                f'<node package="{pkg}" text="隐私政策披露"/><node package="{pkg}" text="{extra}"/></hierarchy>')
    assert android.inspect_tree(doc(),pkg)==("public",["公开网页 im.qq.com","QQ"])
    assert android.inspect_tree(doc("我同意并继续"),pkg)[0]=="consent"
    assert android.inspect_tree(doc("验证码"),pkg)[0]=="private"
    assert android.inspect_tree(doc(label="正在打开"),pkg)[0]=="consent"


def test_conversation_uses_actual_qq_receipt_and_does_not_record_installation(tmp_path,monkeypatch):
    async def run():
        b=Brain(Config(db=tmp_path/"room.db",token="test"),lambda:NOW)
        b.subscribe(screen=True)
        d=b.android
        d.apps=["reader"]
        d.last_scan=android.time.monotonic()
        monkeypatch.setattr(d,"allowed",lambda:True)
        gestures=[]
        async def visit(device,req,gen):
            gestures.append(req)
            return {"状态":navigation.VERIFIED,"操作":"查看腾讯手机 QQ 官网","当前应用":"腾讯手机 QQ 官网",
                    "范围":"只看到了官网，没安装。"}
        calls=[]
        async def answer(history,brief,proactive=False,**kw):
            calls.append(json.loads(brief))
            line="行，搜QQ，点安装。" if len(calls)==1 else "我只打开了官网，没装上。"
            return Decision(say=line,gesture="look",look="user",appraisal="neutral",next="listen")
        monkeypatch.setattr(navigation,"navigate",visit)
        monkeypatch.setattr(b.model,"decide",answer)
        try:
            b.record("user","装一个QQ和我聊天呀","text")
            b.record("assistant","我想歇会儿。","model")
            b.user(Utterance(text="你直接去手机的应用市场里面安装呀"))
            await b.thinking
            assert len(calls)==2 and gestures==[navigation.command("qqpage","reader")]
            assert b.history()[-1]["text"]=="我只打开了官网，没装上。"
            assert b.continuity.visible()["state"]=="已看官网，未安装"
        finally:b.close()
    asyncio.run(run())


def test_qq_error_title_or_old_footer_are_not_a_download_link():
    pkg=android.PACKAGES["reader"]
    req=navigation.command("qqpage","reader")
    def read(more):
        doc=(f'<hierarchy><node package="{pkg}" class="android.widget.TextView" text="公开网页    im.qq.com"/>'
             f'<node package="{pkg}" class="android.webkit.WebView" text="QQ-轻松做自己"/>'
             f'<node package="{pkg}" text="隐私政策披露"/><node package="{pkg}" text="{more}"/></hierarchy>')
        mode,lines=android.inspect_tree(doc,pkg)
        return mode,navigation.verify(req,None,(mode,"reader",lines,None))
    assert read("net::ERR_CONNECTION_RESET")==("page_error",False)
    assert read("Android 版下载")==("public",True)
    assert read("QQ")==("public",False)
    assert read("正在读取")==("public",False)
    assert read("同意并继续")==("consent",False)
    assert read("验证码")==("private",False)
    assert not navigation.verify(req,None,("public","reader",["公开网页 im.qq.com.fake","QQ","Android 版下载"],None))
