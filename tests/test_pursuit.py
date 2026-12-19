"""A blocked request can lead to verification, never automatic installation or speech."""
import asyncio

import httpx
import pytest

from digitalhuman import pursuit
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.harness import Harness

NOW=1797307000.
APK="https://downv6.qq.com/qqweb/QQ_1/android_apk/9.3.95.44050_012a.apk"


@pytest.mark.parametrize("case",["ok","redirect","old","mismatch","html","empty","wrong_host","bad_json","timeout","blocked"])
def test_official_metadata_is_read_only(case):
    calls=[]
    def handler(req):
        calls.append(req)
        if req.method=="GET":
            assert str(req.url)==pursuit.MANIFEST and "authorization" not in req.headers
            if case=="timeout":raise httpx.ReadTimeout("not a prompt")
            if case=="blocked":return httpx.Response(403)
            if case=="bad_json":return httpx.Response(200,json=[42])
            link=APK.replace("downv6.qq.com","elsewhere.invalid") if case=="wrong_host" else APK
            return httpx.Response(200,json={"android":{"version":"9.3.90" if case=="old" else "9.3.95",
                       "x64Link":link if case!="mismatch" else link+"?id=2"}})
        assert req.method=="HEAD" and str(req.url)==APK
        if case=="redirect":return httpx.Response(302,headers={"location":"https://example.org/elsewhere"})
        return httpx.Response(200,headers={"content-type":"text/html" if case=="html" else
               "application/vnd.android.package-archive","content-length":"0" if case=="empty" else "500"})
    result,version,retry=asyncio.run(pursuit.official_qq(httpx.MockTransport(handler)))
    assert (version=="9.3.95")== (case=="ok")
    assert "安装完成" not in result and len(calls)<=2
    assert retry==(case=="timeout")


@pytest.fixture
def visitor(tmp_path,monkeypatch):
    monkeypatch.setattr(Harness,"official",property(lambda self:True))
    t=[NOW]
    b=Brain(Config(db=tmp_path/"temp.db",token="test"),lambda:t[0])
    b.subscribe(screen=True)
    monkeypatch.setattr(b.android,"enabled",True)
    monkeypatch.setattr(b.android,"public",lambda:dict(connected=True,apps={"reader":"安卓网页"}))
    b.s.update(phone_on=True,initiative=True,last_user=NOW,last_spoke=NOW-88)
    try:yield b,t
    finally:b.close()


async def mention(b,text):
    ref=b.record("user",text,"text")
    scene={"安卓软件核实":{"软件":"未检测到"}}
    await b.pursuit.prepare(scene,text,b.history(8),b.generation)
    return ref,scene["安卓软件核实"].get("另一条途径")


def test_recovery_learns_and_stops_silently(visitor,monkeypatch):
    b,t=visitor
    attempts=[]
    async def probe():
        attempts.append(t[0])
        return ("暂时失败","",True) if len(attempts)==1 else ("官网有安卓下载入口","9.3.95",False)
    monkeypatch.setattr(pursuit,"official_qq",probe)
    async def exercise():
        ref,advice=await mention(b,"你给手机安装qq了吗")
        assert advice["打算"] and not advice.get("安卓版本号")
        t[0]+=15
        await b.pursuit.revisit()
        assert len(attempts)==1
        t[0]+=22
        b.s["busy"]=True
        await b.pursuit.revisit()
        assert len(attempts)==1
        b.s["busy"]=False
        await b.pursuit.revisit()
        row=b.pursuit.public()
        assert row["attempts"]==2 and row["version"]=="9.3.95" and not row["due"]
        t[0]+=61
        await b.pursuit.revisit()
        _,remembered=await mention(b,"装好QQ了吗")
        assert remembered["时间"] and len(attempts)==2 and not b.speaking
        assert all(r["role"]=="user" for r in b.history(8))
        b.store.db.execute("UPDATE episode SET active=0 WHERE id=?",(ref,))
        assert b.pursuit.public() is None
    asyncio.run(exercise())


@pytest.mark.parametrize("stop",["cancel","privacy","stale","sleep","offline","new_topic","forgot"])
def test_no_unrelated_background_operation(visitor,monkeypatch,stop):
    b,t=visitor
    attempts=[]
    async def probe():
        attempts.append(t[0])
        return "暂时失败","",True
    monkeypatch.setattr(pursuit,"official_qq",probe)
    async def check():
        _,advice=await mention(b,"不要查QQ官网，别安装。")
        assert not advice and not attempts
        ref,_=await mention(b,"QQ装好了吗")
        if stop=="cancel":b.record("user","算了","text")
        if stop=="new_topic":b.record("user","今天聊点别的","text")
        if stop=="privacy":b.s["retain"]=False
        if stop=="stale":t[0]+=7200
        if stop=="offline":b.s["phone_on"]=False
        if stop=="sleep":b.s["life"]["mode"]="sleep"
        if stop=="forgot":b.store.db.execute("DELETE FROM episode WHERE id=?",(ref,))
        t[0]+=60
        await b.pursuit.revisit()
        assert len(attempts)==1 and not b.speaking
    asyncio.run(check())


def test_changed_song_capability_is_not_permission_to_replay(visitor):
    b,t=visitor
    text="给我唱周杰伦的《花海》"
    ref=b.record("user",text,"text")
    b.continuity.record(ref,"演唱",t[0],"条件不足",form="带歌词")
    scene={"可选择清唱":"邀请","点的歌":["花海"],"想听的版本":"带歌词","曲库":[],"可换的带词曲目":["送别"]}
    asyncio.run(b.pursuit.prepare(scene,text,b.history(1),b.generation))
    assert b.pursuit.public()["area"]==pursuit.VOICE
    b.pursuit.learned(dict(words=["风"],title="另一个标题"))
    assert b.pursuit.public()["attempts"]==1
    b.pursuit.learned(dict(words=["风"],title="花海"))
    assert b.pursuit.public()["attempts"]==2 and not b.speaking and not b.last_song
    b.record("user","先不唱了","text")
    assert not b.pursuit.public()
