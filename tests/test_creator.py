"""Offline tests: no authorization, upload or post ever leaves this process."""
import asyncio
from dataclasses import replace
import hashlib
import json
import sys
import time
from urllib.parse import parse_qs,urlsplit

from fastapi.testclient import TestClient
import httpx
import pytest

from digitalhuman import craft,creator
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.server import create_app


HEADERS={"origin":"http://testserver","x-digitalhuman-creator":"owner","sec-fetch-site":"same-origin"}
TARGET=creator.Account("test-client","example-uid","fake-access",int(time.time())+3000,"画室试验")
PROFILE=dict(open_id=TARGET.uid,nickname=TARGET.nickname,client_key=TARGET.key,error_code="0")
CALLBACK="https://example.org/authorized"


def response(**data):
    return httpx.Response(200,json=dict(data={"error_code":0,**data},extra={"error_code":0}))


def sample(b,op="plot",share=True):
    script=craft.Script(title="深蓝曲线",x="u*1.5-.75",y="(.42+.21*cos(2*pi*t))*cos(6*pi*u+2*k)+.25*k",share=share)
    data,proof=craft.render(op,script)
    with b.store.db:
        work=b.workshop.commit(op,dict(data=data,proof=proof,script=script.model_dump(),checks=[],
                   digest=hashlib.sha256(data).hexdigest()),b.clock())
        b.save()
    return work["asset"]


def test_oauth_does_not_accept_an_unrelated_or_partly_authorized_account():
    state="fixed_state"
    url=creator.consent_url(TARGET.key,CALLBACK,state)
    parsed=urlsplit(url)
    assert parsed.netloc=="open.douyin.com" and parse_qs(parsed.query)["scope"]==[creator.SCOPE]
    reply=CALLBACK+"?state=fixed_state&code=one&scopes=user_info%2Cvideo.create.bind"
    assert creator.callback_code(reply,CALLBACK,state)=="one"
    for bad in (reply+"&state=fixed_state",reply+"&error=no",reply.replace(".org",".com"),reply+"&code=two",
                reply.replace("fixed_state","other"),reply.replace("video.create.bind","video.data")):
        with pytest.raises(creator.Issue):creator.callback_code(bad,CALLBACK,state)
    for dst in ("http://untrusted.test","https://user@host.org","https://example.org/?param=0"):
        with pytest.raises(creator.Issue):creator.consent_url(TARGET.key,dst,state)
    def wire(request):
        assert request.url.host=="open.douyin.com" and request.method=="POST"
        if request.url.path=="/oauth/access_token/":
            assert parse_qs(request.content.decode())["code"]==["one"]
            return response(access_token=TARGET.token,open_id=TARGET.uid,scope=creator.SCOPE,expires_in=500)
        assert request.url.path=="/oauth/userinfo/"
        return response(**PROFILE)
    new=asyncio.run(creator.connect(TARGET.key,"unused","one",httpx.MockTransport(wire)))
    assert new.ref==TARGET.ref and new.nickname==TARGET.nickname and new.token not in repr(new)


@pytest.mark.skipif(sys.platform!="win32",reason="Windows account protection")
def test_dpapi_only_keeps_account_for_this_windows_user(tmp_path):
    secret=tmp_path/"test.dpapi"
    TARGET.save(secret)
    assert TARGET.token.encode() not in secret.read_bytes() and creator.load(secret)==TARGET
    secret.write_bytes(b"corrupt")
    with pytest.raises(creator.Issue):creator.load(secret)


@pytest.mark.parametrize("op,resource,endpoint",[("plot","image","create_image_text"),("loop","video","create_video")])
def test_operator_sees_exact_media_before_each_irreversible_call(tmp_path,op,resource,endpoint):
    seen=[]
    raw=None
    def platform(req):
        assert req.method=="POST" and req.url.host=="open.douyin.com"
        seen.append(req.url.path)
        if req.url.path=="/oauth/userinfo/":return response(**PROFILE)
        assert req.headers["access-token"]==TARGET.token and req.url.params["open_id"]==TARGET.uid
        if req.url.path==creator.API+"upload_"+resource+"/":
            assert raw and raw in req.content and ('name="'+resource+'"').encode() in req.content
            return response(**{resource:{resource+"_id":"@asset_signature"}})
        assert req.url.path==creator.API+endpoint+"/"
        assert json.loads(req.content)==dict(text=preview["caption"],**(
             {"image_list":["@asset_signature"]} if op=="plot" else {"video_id":"@asset_signature"}))
        return response(item_id="@item_1")
    app=create_app(Config(db=tmp_path/"studio.sqlite",model=""))
    with TestClient(app) as c:
        b=app.state.brain
        channel=b.creator
        channel.transport=httpx.MockTransport(platform)
        held=c.portal.call(sample,b,"plot",False)
        asset=c.portal.call(sample,b,op)
        drafts=c.get("/api/creator").json()
        assert not drafts["authorized"] and len(drafts["drafts"])==1 and not seen
        assert c.post("/api/creator/preview/"+str(asset),headers=HEADERS).status_code==409
        channel.read=lambda:TARGET
        endpoint_url="/api/creator/preview/"+str(asset)
        assert c.post(endpoint_url).status_code==403
        assert c.post(endpoint_url,headers={**HEADERS,"origin":"https://example.org"}).status_code==403
        assert c.post(endpoint_url,headers={**HEADERS,"sec-fetch-site":"cross-site"}).status_code==403
        assert c.post("/api/creator/preview/"+str(held),headers=HEADERS).status_code==409
        assert seen==[]
        raw=c.get("/api/studio/asset/"+str(asset)).content
        preview=c.post(endpoint_url,headers=HEADERS).json()
        assert preview["nickname"]==TARGET.nickname and preview["fingerprint"]==hashlib.sha256(raw).hexdigest()[:12]
        assert TARGET.token not in str(preview) and TARGET.uid not in str(preview) and "AI 生成" in preview["caption"]
        def submit(**kw):
            return c.post("/api/creator/submit",headers=HEADERS,json=dict(ticket=preview["ticket"],**kw))
        assert submit(sync=False).status_code==409
        assert submit(sync=1).status_code==422 and submit(sync=True,text="other").status_code==422
        assert seen==["/oauth/userinfo/"]
        result=submit(sync=True)
        assert result.status_code==200 and result.json()["status"]==creator.PENDING
        assert submit(sync=True).status_code==409 and c.post(endpoint_url,headers=HEADERS).status_code==409
        assert len(seen)==4 and seen[-1]==creator.API+endpoint+"/"
        assert c.get("/api/creator").json()["drafts"][0]["receipt"]==result.json()["receipt"]
        assert TARGET.token not in c.get("/api/state").text


@pytest.mark.parametrize("case",["change_account","expiry","upload_error","wrong_name","midflight","timeout","missing_receipt","rejected","no_retain"])
def test_no_replay_no_stale_consent_no_pretend_success(tmp_path,case):
    b=Brain(Config(db=tmp_path/"channel.db",model=""))
    c=b.creator
    c.read=lambda:TARGET
    asset=sample(b)
    calls=[]
    def platform(req):
        calls.append(req.url.path)
        if req.url.path=="/oauth/userinfo/":
            if len(calls)>1 and case=="wrong_name":
                return response(**{**PROFILE,"nickname":"其他人"})
            return response(**PROFILE)
        if req.url.path==creator.API+"upload_image/":
            if case=="upload_error":return response(error_code=2190005)
            if case=="midflight":b.s["phone_on"]=False
            return response(image={"image_id":"@id"})
        assert req.url.path==creator.API+"create_image_text/"
        if case=="timeout":raise httpx.ReadTimeout("do not print example-uid")
        if case=="missing_receipt":return response()
        if case=="rejected":return response(error_code=2190007)
        pytest.fail("unexpected public request")
    c.transport=httpx.MockTransport(platform)
    try:
        preview=asyncio.run(c.preview(asset))
        if case=="change_account":c.read=lambda:replace(TARGET,uid="replacement")
        if case=="expiry":c.read=lambda:replace(TARGET,expires=0)
        if case=="no_retain":b.s["retain"]=False
        with pytest.raises(creator.Issue) as failure:
            asyncio.run(c.publish(preview["ticket"],True))
        assert TARGET.uid not in str(failure.value) and TARGET.token not in str(failure.value)
        with pytest.raises(creator.Issue):asyncio.run(c.publish(preview["ticket"],True))
        if case in ("timeout","missing_receipt"):
            assert c.record(TARGET,b.workshop.asset(asset)[2])["state"]==creator.AWAIT
            with pytest.raises(creator.Issue):asyncio.run(c.preview(asset))
            assert calls.count(creator.API+"create_image_text/")==1
        else:
            assert not b.store.rows("SELECT * FROM creator_receipt")
            if case!="rejected":assert not any("create_" in url for url in calls)
    finally:b.close()
