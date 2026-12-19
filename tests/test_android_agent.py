"""Android Use inside the actual room/MCP path, without hardware or a cloud token."""
import asyncio
from datetime import datetime
import json
import time
from types import SimpleNamespace

import pytest
from mcp import Client

from digitalhuman import android_agent as plugin, android_surface, navigation, enactment, browse, mobile_intent, pocket
from digitalhuman.agent import Brain
from digitalhuman.cloud import CloudError
from digitalhuman.config import Config
from digitalhuman.protocol import Utterance


NOW=datetime(2026,12,15,15,50).timestamp()
REQUEST="打开时钟，切到秒表，再回桌面"


def observed(page="cloud-01",app="home",tab="",*controls):
    return {"状态":navigation.VERIFIED,"当前应用":{"home":"桌面","clock":"时钟","bili":"哔哩哔哩","fdroid":"F-Droid"}[app],
            "应用":app,"当前栏目":tab,"页面":page,"内容":[tab] if tab else [],
            "控件":[dict(编号=i,动作=op,名称=v or op,应用=a,value=v) for i,op,a,v in controls]}


def itinerary():
    return [observed("cloud-01","home","",(2,"open","clock",""),(3,"open","fdroid","")),
            observed("cloud-02","clock","时钟",(4,"home","",""),(8,"tap","clock","秒表")),
            observed("cloud-03","clock","秒表",(4,"home","",""))]


@pytest.fixture
def brain(tmp_path,monkeypatch):
    b=Brain(Config(db=tmp_path/"room.db",token="test"),lambda:NOW)
    b.subscribe(screen=True)
    b.engaged=True
    d=b.android
    monkeypatch.setattr(d,"allowed",lambda:True)
    monkeypatch.setattr(type(b.harness),"official",property(lambda self:True))
    d.mode="home"
    d.apps=["clock","bili","fdroid"]
    d.last_scan=time.monotonic()
    async def offline(*a,**kw):
        pytest.fail("Unexpected cloud call "+str(a[0][-1].get("content",""))[-450:] if a and isinstance(a[0],list) else "Unexpected tool request")
    monkeypatch.setattr(b.model.api,"agent_turn",offline)
    monkeypatch.setattr(b.model.api,"complete",offline)
    try:yield b
    finally:b.close()


def stub(monkeypatch,frames=None,results=None):
    frames=iter(frames if frames is not None else itinerary())
    answers=iter(results) if results is not None else None
    calls=[]
    async def observe(d,gen):
        frame=next(frames)
        d.surface=SimpleNamespace(token=frame.get("页面"))
        return frame
    async def perform(d,gen,page,index):
        assert gen==d.b.generation and d.surface.token==page
        calls.append((page,index))
        d.surface=None
        if answers is not None:return next(answers)
        who="桌面" if index==4 else "时钟"
        return {"状态":navigation.VERIFIED,"当前应用":who,"可见文字，仅供核对":["秒表"] if who=="时钟" else []}
    monkeypatch.setattr(android_surface,"observe",observe)
    monkeypatch.setattr(android_surface,"perform",perform)
    return calls


def visit(b,text=REQUEST,auto=False):
    req=navigation.target_request(b.android,text,(),NOW)
    return plugin.Trip(b,req,b.generation,b.harness.trace(),autonomous=auto)


def test_full_room_uses_two_scoped_mcp_tools_and_real_receipts(brain,monkeypatch):
    async def run():
        b=brain
        calls=stub(monkeypatch)
        seen=[]
        async def sdk(server,messages,trace,**options):
            first=json.loads(messages[-1]["content"].split("专用手机的任务与观察资料：")[-1])
            assert first["当前手机"]["页面"]=="cloud-01"
            assert [r["编号"] for r in first["当前手机"]["可选控件"]]==[2]
            assert "android-use" in trace["skills"]
            async with Client(server) as client:
                tools={t.name:t for t in (await client.list_tools()).tools}
                assert tools.keys()=={"android_use","android_look"}
                assert tools["android_look"].annotations.read_only_hint
                assert not tools["android_use"].annotations.read_only_hint
                assert set(tools["android_use"].input_schema["properties"])=={"page","index"}
                for p,i in (("cloud-01",2),("cloud-02",8),("cloud-03",4)):
                    res=await client.call_tool("android_use",dict(page=p,index=i))
                    assert not res.is_error
                    seen.append(res.structured_content)
                assert seen[0]["页面"]=="cloud-02" and seen[1]["页面"]=="cloud-03"
                assert seen[2]["状态"]==navigation.VERIFIED and seen[2]["当前应用"]=="桌面"
                assert not seen[2].get("可见文字，仅供核对")
            return dict(say="秒表找到了，我又回到桌面了。",look="user",gesture="nod",appraisal="neutral",next="listen")
        monkeypatch.setattr(b.model.api,"agent_turn",sdk)
        b.user(Utterance(text=REQUEST))
        await b.thinking
        assert calls==[("cloud-01",2),("cloud-02",8),("cloud-03",4)]
        assert b.history(1)[0]["text"].startswith("秒表")
        assert b.screen is None and b.android.surface is None
        trace=b.harness.history[0]
        assert trace["android_agent"]["verified"]==["打开时钟","轻点秒表","回到桌面"]
        assert "cloud-01" not in json.dumps(b.harness.public())
        note=b.harness.snapshot({},"刚才你都做了什么？")
        assert note["手机"]["上次手机操作，仅历史结果"]["实际核对"][-1]=="回到桌面"
    asyncio.run(run())


def test_already_on_target_does_not_replay_clicks(brain,monkeypatch):
    async def run():
        calls=stub(monkeypatch,frames=[itinerary()[-1]])
        v=visit(brain)
        obs=await v.observe()
        assert obs["已经核对"]==["已在时钟","已在秒表"] and obs["可选控件"][0]["编号"]==4
        assert not calls
        result=await v.choose("cloud-03",4)
        assert result["状态"]==navigation.VERIFIED and result["已核对步骤"][1]["原本在前台"]
    asyncio.run(run())


def test_wrong_index_type_scope_and_replayed_or_concurrent_clicks(brain,monkeypatch):
    async def run():
        calls=stub(monkeypatch)
        v=visit(brain)
        await v.observe()
        for i in [True,"2",3,0,-2,{},None]:
            assert (await v.choose("cloud-01",i))["状态"]=="安卓未核实"
        assert not calls
        await asyncio.gather(v.choose("cloud-01",2),v.choose("cloud-01",2))
        assert calls==[("cloud-01",2)]
        assert (await v.choose("cloud-01",8))["状态"]=="安卓未核实"
        assert v.report()["状态"]=="只完成部分操作"
        brain.generation+=1
        assert (await v.choose("cloud-02",8))["状态"]=="安卓未核实" and len(calls)==1
    asyncio.run(run())


@pytest.mark.parametrize("reason",["phone_on","retain","initiative","busy","quiet","living_on","wechat","sleep","owner","repair"])
def test_permission_changes_invalidate_the_operation_immediately(brain,reason,monkeypatch):
    async def run():
        b=brain
        calls=stub(monkeypatch)
        v=visit(b,"自己在手机上逛逛",auto=True)
        assert (await v.observe()).get("页面")
        if reason=="wechat":monkeypatch.setattr(type(b.correspondence),"route",property(lambda _: "wechat"))
        elif reason=="sleep":b.s["life"]["mode"]="asleep"
        elif reason=="owner":monkeypatch.setattr(b.android,"allowed",lambda:False)
        elif reason=="repair":v.trace["recovery"]=True
        else:b.s[reason]=reason in ("busy","quiet")
        assert (await v.choose("cloud-01",2))["状态"]=="安卓未核实"
        assert not calls
    asyncio.run(run())


def test_stale_page_can_refresh_but_uncertain_action_cannot_replay(brain,monkeypatch):
    async def run():
        screens=itinerary()
        calls=stub(monkeypatch,[screens[0],dict(screens[0],页面="new")],
                   [{"状态":"出错","原因":"页面变化","可重新观察":True},{"状态":"出错","原因":"输入后尚未核实"}])
        v=visit(brain)
        await v.observe()
        await v.choose("cloud-01",2)
        assert v.active() and not v.page
        assert (await v.observe())["页面"]=="new"
        assert (await v.choose("new",2))["原因"]=="输入后尚未核实"
        assert not v.active()
        assert "页面" not in await v.observe() and len(calls)==2
    asyncio.run(run())


def test_partial_channel_failure_keeps_steps_and_does_not_execute_twice(brain,monkeypatch):
    async def run():
        b=brain
        calls=stub(monkeypatch)
        async def sdk(server,messages,trace,**options):
            async with Client(server) as client:
                await client.call_tool("android_use",dict(page="cloud-01",index=2))
            raise CloudError("unavailable")
        monkeypatch.setattr(b.model.api,"agent_turn",sdk)
        v=visit(b)
        await v.run([dict(role="system",content=""),dict(role="user",content=REQUEST)])
        assert v.report()["状态"]=="只完成部分操作"
        assert v.closed and b.android.surface is None and len(calls)==1
        assert (await v.choose("cloud-02",8))["状态"]=="安卓未核实"
    asyncio.run(run())


def test_private_frame_never_provides_an_action_or_enters_sdk(brain,monkeypatch):
    async def run():
        calls=stub(monkeypatch,frames=[{"状态":"未执行","原因":"隐私页面"}])
        v=visit(brain)
        await v.run()
        assert v.report()["原因"]=="隐私页面" and v.closed and not calls
    asyncio.run(run())


def test_solo_use_inherits_mood_but_no_chat_commands(brain,monkeypatch):
    async def run():
        b=brain
        monkeypatch.setattr(b.pocket,"plan",lambda *args:asyncio.sleep(0,result=pocket.Pick(app="android")))
        calls=stub(monkeypatch)
        async def sdk(server,messages,trace,**options):
            assert "心境与意图" in messages[-1]["content"] and "不发言" in messages[0]["content"]
            async with Client(server) as client:
                await client.call_tool("android_use",dict(page="cloud-01",index=2))
            return {"stop":True}
        monkeypatch.setattr(b.model.api,"agent_turn",sdk)
        await b.pocket._visit(b.generation)
        assert calls==[("cloud-01",2)] and not b.history(1)
        assert b.phase=="idle" and not b.screen and not b.android.surface
        assert b.harness.history[0]["android_agent"]["state"]==navigation.VERIFIED
    asyncio.run(run())


def test_no_click_sdk_does_not_promote_a_sentence_to_a_receipt(brain,monkeypatch):
    async def run():
        req="看看我的安卓，打开时钟，切到秒表"
        calls=stub(monkeypatch,frames=[itinerary()[0]])
        async def claim(*args,**kw):
            return {"say":"我点了秒表。"}
        monkeypatch.setattr(brain.model.api,"agent_turn",claim)
        v=visit(brain,req)
        said=await v.run()
        report=v.report()
        assert not calls and report["状态"]=="仅观察"
        assert report["最后核对的应用"]=="桌面" and not report["当前应用"]
        assert not brain.android.surface
        scene={"这次安卓操作":req,"本轮外部资料":report}
        assert enactment.unsupported(said["say"],scene,None)
        for line in ("打开时钟了。","时钟我打开了。","已经点开第一个视频了。","刚在B站搜过了。",
                     "帮你弄好了。","我刚打开了应用商店。","我回到桌面了。","我点开了评论区。"):
            assert navigation.contradiction(line,scene),line
        for line in ("刚才只看了一眼，没有点。","我还没进评论区。","现在不确定有没有打开。","我本来想切到秒表。"):
            assert not navigation.contradiction(line,scene),line
    asyncio.run(run())


def test_open_store_then_look_reuses_new_verified_menu(brain,monkeypatch):
    async def run():
        screen=observed("store","fdroid","")
        screen["内容"]=["新应用","节拍器"]
        calls=stub(monkeypatch,frames=[itinerary()[0]],results=[{
            "状态":navigation.VERIFIED,"当前应用":"F-Droid","_next":screen}])
        v=visit(brain,"去手机上打开应用商店看看")
        assert (await v.observe())["可选控件"]==[{"编号":3,"名称":"open"}]
        result=await v.choose("cloud-01",3)
        assert calls==[("cloud-01",3)] and result["状态"]==navigation.VERIFIED
        assert [step["动作"] for step in result["已核对步骤"]]==["open","observe"]
        assert result["当前应用"]=="F-Droid" and "节拍器" in result["可见文字，仅供核对"]
        assert "_next" not in result and "页面" not in result
        scene={"这次安卓操作":v.req["value"],"本轮外部资料":result}
        assert not navigation.contradiction("我打开了应用商店。",scene)
        assert navigation.contradiction("我打开了时钟。",scene)
        assert navigation.contradiction("我搜过了。",scene)
    asyncio.run(run())


def test_already_open_preserves_state_but_does_not_prove_a_gesture(brain,monkeypatch):
    async def run():
        req="打开时钟，切到秒表"
        calls=stub(monkeypatch,frames=[itinerary()[-1]])
        v=visit(brain,req)
        result=await v.observe()
        assert not calls and result["状态"]==navigation.VERIFIED
        scene={"这次安卓操作":req,"本轮外部资料":result}
        assert not navigation.contradiction("时钟本来就开着，已经在秒表了。",scene)
        assert navigation.contradiction("我点了秒表。",scene)
        assert navigation.contradiction("我刚打开了时钟。",scene)
    asyncio.run(run())


def test_revocation_ends_trip_even_if_permission_is_then_restored(brain,monkeypatch):
    async def run():
        calls=stub(monkeypatch)
        v=visit(brain)
        await v.observe()
        brain.s["phone_on"]=False
        assert not (await v.choose("cloud-01",2)).get("页面")
        brain.s["phone_on"]=True
        assert not v.active() and not brain.android.surface
        assert (await v.choose("cloud-01",2))["状态"]=="安卓未核实"
        assert not calls
    asyncio.run(run())


def test_revoking_access_while_the_screen_is_loading_discards_the_new_token(brain,monkeypatch):
    async def observe(d,gen):
        d.surface=SimpleNamespace(token="expired")
        brain.s["retain"]=False
        return observed("expired","home","",(2,"open","clock",""))
    monkeypatch.setattr(android_surface,"observe",observe)
    v=visit(brain)
    report=asyncio.run(v.observe())
    assert report["状态"]=="安卓未核实" and v.closed
    assert not brain.android.surface and not v.options and "页面" not in report


def test_correct_app_and_video_ordinal_must_be_in_the_actual_receipts():
    report={"状态":navigation.VERIFIED,"当前应用":"哔哩哔哩","已核对步骤":[
        {"动作":"open","当前应用":"哔哩哔哩","原本在前台":False},
        {"动作":"search","当前应用":"哔哩哔哩","原本在前台":False},
        {"动作":"video","当前应用":"哔哩哔哩","视频序号":"1","原本在前台":False},
    ]}
    scene={"本轮外部资料":report}
    assert not navigation.contradiction("我打开了B站，搜过了，点开了第一个视频。",scene)
    assert navigation.contradiction("点开第二个视频了。",scene)
    assert navigation.contradiction("我点开了评论区。",scene)
    assert navigation.contradiction("我打开了应用商店。",scene)
    report["已核对步骤"].append({"动作":"tap","当前应用":"哔哩哔哩","栏目":"评论","原本在前台":False})
    assert not navigation.contradiction("我点开了评论区。",scene)


@pytest.mark.parametrize("line",["看看我的安卓，能点什么？","看看我的安卓，看看你能点什么","看看你的安卓手机上有什么可以点的按钮"])
def test_asking_which_controls_are_available_never_authorizes_a_click(brain,monkeypatch,line):
    async def run():
        calls=stub(monkeypatch,frames=[itinerary()[0]])
        v=visit(brain,line)
        await v.run()
        report=v.report()
        assert report["状态"]=="仅观察" and report["可用操作"]
        assert not calls and not brain.android.surface and not v.options
        assert "cloud-01" not in json.dumps(report)
    asyncio.run(run())


def test_bili_search_video_comments_use_newly_verified_surface_for_each_choice(brain,monkeypatch):
    async def run():
        first=observed("desktop","home","",(2,"open","bili",""))
        feed=observed("feed","bili","首页")
        found=observed("results","bili","综合",(5,"video","bili","1"),(7,"video","bili","2"))
        video=observed("watch","bili","简介",(6,"tap","bili","评论"))
        seen=[]
        async def observe(d,gen):
            assert not seen,"The next checked frame should be reused"
            return first
        async def bound(d,gen,page,req):
            assert req==navigation.command("search","bili","天文") and page=="feed"
            seen.append("search")
            return {"状态":navigation.VERIFIED,"当前应用":"哔哩哔哩","_next":found}
        async def perform(d,gen,page,index):
            kind,next_frame={("desktop",2):("open",feed),("results",5):("video",video),("watch",6):("tap",None)}[page,index]
            seen.append(kind)
            return {"状态":navigation.VERIFIED,"当前应用":"哔哩哔哩","_next":next_frame}
        monkeypatch.setattr(android_surface,"observe",observe)
        monkeypatch.setattr(android_surface,"bound",bound)
        monkeypatch.setattr(android_surface,"perform",perform)
        v=visit(brain,"上B站搜天文然后点开第一个视频看看评论区")
        ui=await v.observe()
        for target in (2,1,5,6):
            assert [o["编号"] for o in ui["可选控件"]]==[target]
            ui=await v.choose(ui["页面"],target)
        assert ui["状态"]==navigation.VERIFIED and seen==["open","search","video","tap"]
        assert ui["已核对步骤"][2]["视频序号"]=="1"
        assert ui["已核对步骤"][-1]["栏目"]=="评论" and "_next" not in ui
    asyncio.run(run())
