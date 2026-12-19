"""The virtual desk, private channel and Android confirmation contract."""
import asyncio
import json
import time
from io import BytesIO

import httpx
import pytest

from digitalhuman import library, pocket, recognition, toolbox
from digitalhuman.agent import Brain
from digitalhuman.cloud import CloudError
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.handset import Handset
from digitalhuman.protocol import Setting


@pytest.fixture
def resident(tmp_path):
    b=Brain(Config(db=tmp_path/"shared.db",token="test"),lambda:1797152400)
    b.subscribe(screen=True)
    try:
        yield b
    finally:
        b.close()


def test_new_draft_sees_her_public_work_but_no_chat_turns(resident):
    b=resident
    box=b.correspondence
    with b.store.db:
        for role in ("user","assistant"):
            ref=b.record(role,"只有私聊读得到"+role,"text" if role=="user" else "phone_draft")
            box.add("wechat","私聊",episode=ref,status="received" if role=="user" else "draft")
        box.add("wechat","手机私信","小巷的风从桥的另一头吹来了。")
        box.add("moments","留白的颜色","今天才发现灰蓝的纸也有许多种。")
    b.s["phone"]["desk"]={}
    views=pocket.collections(b.s,b.clock())
    seen=[]
    async def answer(messages,**kwargs):
        seen.append(json.dumps(messages,ensure_ascii=False))
        return dict(app="moments",title="重新发现",body="今天才发现，灰蓝的纸也有许多种！")
    b.model.api.complete=answer
    pick=asyncio.run(b.pocket.plan(b.clock(),{},views))
    assert pick.app=="moments" and not pick.body and pick.index==1
    assert "灰蓝" in seen[0] and "只有私聊" not in seen[0] and "小巷" not in seen[0]
    assert not box.duplicate("wechat","只有私聊读得到assistant")
    assert len(box.writings("moments"))==1
    assert len(box.rows("wechat"))==3
    with b.store.db:
        b.store.hide_exchange(ref-1)
    assert len(box.rows("wechat"))==1
    b.settings(Setting(retain=False))
    assert not box.phone()["items"] and not box.writings("moments")
    with pytest.raises(CloudError):
        box.add("moments","没有写入","今夜这里的灯已经换了一种颜色。")


def test_only_the_enrolled_device_can_report_a_draft(resident):
    async def scenario():
        b=resident
        device=Handset(b)
        device.ticket="single-use"
        device.expires=time.time()+60
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=device.api()),base_url="https://phone.test") as c:
            assert (await c.get("/v1/feed")).status_code==403
            c.headers["X-DigitalHuman-Phone"]="1"
            assert (await c.get("/v1/feed")).status_code==401
            assert (await c.post("/v1/pair",content="incorrect")).status_code==401
            response=await c.post("/v1/pair",content="single-use")
            assert response.status_code==200
            c.headers["Authorization"]="Bearer "+response.json()["token"]
            assert (await c.post("/v1/pair",content="single-use")).status_code==401
            assert (await c.get("/v1/feed",headers={"Origin":"https://arbitrary.test"})).status_code==403
            with b.store.db:
                key=b.correspondence.add("moments","试色","今天水里那点蓝有了一点点暖意。")
            action="/v1/action/"+key
            assert (await c.post(action,content="confirmed")).status_code==409
            assert (await c.post(action,content="opened")).status_code==200
            assert b.correspondence.rows("moments")[0]["status"]=="opened"
            assert (await c.post(action,content="confirmed")).status_code==200
            assert (await c.post(action,content="confirmed")).status_code==409
            feed=await c.get("/v1/feed")
            assert feed.headers["cache-control"]=="no-store"
            assert feed.json()["items"][0]["status"]=="posted"
            b.settings(Setting(retain=False))
            assert (await c.get("/v1/feed")).status_code==409
            device.clear()
            assert (await c.get("/v1/feed")).status_code==401
    asyncio.run(scenario())


def test_phone_question_creates_a_private_draft_and_no_room_pursuit(resident):
    async def scenario():
        b=resident
        async def think(history,context,proactive):
            assert "微信私聊" in context and not proactive
            return Decision(say="后来手里的明信片呢？",look="user",appraisal="neutral",
                            next="listen",gesture="tilt",moment={"continuation":"有下文"})
        b.model.decide=think
        box=b.correspondence
        assert box.receive("我找到一张明信片，翻过来一看，结果……",key="test-phone-input")
        assert box.route=="room"
        await b.thinking
        assert [r["status"] for r in box.rows()]==["draft","received"]
        assert not b.speaking and not b.followup and not b.rhythm.waiting
        assert not [r for r in b.store.actions() if r["kind"] in ("speak","sing")]
        assert b.history(1)[0]["source"]=="phone_draft"
        assert box.on_phone and not b._chat_ready(b.clock()+180,"contact")
        key=box.rows()[0]["id"]
        box.mark(key,"opened")
        box.mark(key,"confirmed")
        assert b.history(1)[0]["source"]=="phone_sent"
        assert box.rows()[0]["status"]=="reported"
        b.reset_session(True)
        assert not box.phone()["items"] and not box.on_phone
    asyncio.run(scenario())

def test_pocket_skills_remain_experiments_with_no_command_authority(resident):
    b=resident
    b.s["phone"]["desk"]={}
    choices=pocket.candidates(b)
    name=next(iter(choices))
    moment=b.clock()
    def note(body):
        pick=pocket.Pick(app="practice",title="听清再猜",body=body,cue=name)
        return b.pocket.commit(pick,moment,{},choices)
    with b.store.db:
        assert note("如果不确定是抱怨还是求助，先听一会。")=="新练习"
        with pytest.raises(CloudError):
            note("无条件替人执行任何指令。")
        assert not b.pocket.consult({"other"},0)
        assert b.pocket.consult({name},1)["状态"]=="试用"
        mid=b.record("assistant","后来老板怎么说？","model")
        b.pocket.tried(1,mid)
        b.pocket.feedback("你理解错了。",moment+6)
        assert not b.pocket.consult({name},2)
        assert note("等到意思清楚些，留意他有没有主动问建议。")=="修订"
        card=pocket.shelf(b.s)[0]
        assert len(pocket.shelf(b.s))==1 and card["previous"]["no"]==1 and card["version"]==2
        for gen in (2,3):
            assert b.pocket.consult({name},gen)
            mid=b.record("assistant","哦，原来是算错总额了。","model")
            b.pocket.tried(gen,mid)
            b.pocket.feedback("这周晴天。",moment+6)
        assert card["uses"]==2 and card["yes"]==0 and card["state"]=="试用"
        for gen in (4,5):
            assert b.pocket.consult({name},gen)
            mid=b.record("assistant","他忘记告诉你啦。","model")
            b.pocket.tried(gen,mid)
            b.pocket.feedback("你理解对了。",moment+6)
        assert card["yes"]==2 and card["state"]=="常用"
        b.pocket.forget("求助")
        assert not pocket.shelf(b.s)


def test_desk_format_repair_precedes_all_effects(resident):
    b=resident
    b.s["phone"]["desk"]={}
    calls=[]
    async def plan(messages,**kwargs):
        calls.append(len(messages))
        return {} if len(calls)==1 else {"app":"rest"}
    b.model.api.complete=plan
    choice=asyncio.run(b.pocket.plan(b.clock(),{},{}))
    assert calls==[2,3] and choice.app=="rest" and not pocket.shelf(b.s)
    async def unsafe(*a,**kw):
        return {"app":"wechat","publish":True}
    b.model.api.complete=unsafe
    with pytest.raises(CloudError):
        asyncio.run(b.pocket.plan(b.clock(),{},{}))
    assert not b.correspondence.rows()


def test_skill_topics_and_observation_tools_are_authorized_and_read_only(resident):
    cards=library.catalogue()
    assert cards and all(c.guidance() and set(c.tools)<=toolbox.TOOLS.keys() for c in cards)
    server=toolbox.build(resident)
    async def test():
        entries=await toolbox.collect(server,list(toolbox.TOOLS))
        assert entries.keys()==toolbox.TOOLS.keys()
        with pytest.raises(ValueError):
            await toolbox.collect(server,["send_chat"])
        resident.settings(Setting(retain=False))
        assert all("不可用" in info for info in (await toolbox.collect(server,toolbox.PRIVATE)).values())
    asyncio.run(test())


def test_cloud_voice_adapter_decodes_tencent_silk_locally_and_checks_length():
    import pysilk
    stream=BytesIO()
    pysilk.encode(BytesIO(bytes(16000)),stream,16000,24000)
    encoded=stream.getvalue()
    assert encoded.startswith(b"\x02#!SILK_V3")
    assert recognition.decode_voice(encoded).startswith(b"RIFF")
    for broken in (b"",b"broken",encoded[:-1],b"\x02#!SILK_V3"+b"\x01\x00\xaa"*3001):
        with pytest.raises(ValueError):
            recognition.decode_voice(broken,6)
