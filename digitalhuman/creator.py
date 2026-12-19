"""Douyin creator channel. Only an operator can advance a local draft to a post."""
import asyncio
from contextlib import aclosing
from dataclasses import asdict,dataclass
import hashlib
import json
from pathlib import Path
import re
import secrets
import time
from urllib.parse import parse_qs,urlsplit,urlencode

import httpx

from . import craft,protected
from .config import Config
from .store import compact

SERVICE="https://open.douyin.com"
API="/api/douyin/v1/video/"
SCOPE="user_info,video.create.bind"
CREDENTIAL=Config.db.parent/"douyin-creator.dpapi"
PURPOSE="DigitalHuman Douyin creator v1"
AWAIT="待在抖音核对"
PENDING="已提交，等待平台审核"
OFFER="本机待选"
CONTEXT=re.compile("投稿|发布|发作品|发视频|发图文|作品发|发抖音|抖音号|授权|注册|发出去了|发上去|同步抖音")
VALID_MEDIA={"plot":("image","png","create_image_text"),"loop":("video","mp4","create_video")}


class Issue(Exception):
    """Safe, operator-facing error. No remote input, payload, code or provider identity."""


class Rejected(Issue):
    """Explicit platform rejection. A new manual attempt can be made."""


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def valid(value):
    return isinstance(value,str) and value.isascii() and 1<=len(value)<=2048 and value.isprintable() and " " not in value


def scopes(value):
    if not isinstance(value,str) or not set(SCOPE.split(","))<=set(re.split(r"[,\s]+",value)):
        raise Issue("缺少 user_info 或 video.create.bind，请核对网站应用的授权范围。")


def consent_url(key,callback,state):
    dest=urlsplit(callback)
    if not valid(key) or not valid(state) or dest.scheme!="https" or not dest.hostname or dest.username is not None or (
            dest.query or dest.fragment or "\\" in callback or any(c.isspace() for c in callback)):
        raise Issue("请使用审核通过的网站应用标识和登记的 HTTPS 回调地址。")
    return SERVICE+"/platform/oauth/connect?"+urlencode(dict(client_key=key,response_type="code",scope=SCOPE,
                                                           redirect_uri=callback,state=state))


def callback_code(reply,callback,state):
    parsed=urlsplit(reply)
    args=parse_qs(parsed.query,keep_blank_values=True)
    if (parsed.fragment or parsed._replace(query="").geturl()!=callback or len(args.get("state",[]))!=1
            or not valid(args["state"][0]) or not secrets.compare_digest(state,args["state"][0])
            or len(args.get("code",[]))!=1 or not valid(args["code"][0]) or "error" in args):
        raise Issue("回调地址、状态或授权码不匹配。请重新从本机开始授权。")
    if len(args.get("scopes",[]))!=1:raise Issue("回调没有唯一的授权范围。")
    scopes(args["scopes"][0])
    return args["code"][0]


@dataclass(frozen=True,repr=False)
class Account:
    key:str
    uid:str
    token:str
    expires:int
    nickname:str

    @property
    def ref(self):
        return digest(self.key+"|"+self.uid)

    def verify(self,now):
        if not all(map(valid,(self.token,self.key,self.uid))) or not valid_name(self.nickname):
            raise Issue("授权信息不完整，请重新连接抖音。")
        if self.expires<=now+45:raise Issue("专用账号授权已到期，请重新授权。")
        return self

    def save(self,path=CREDENTIAL):
        self.verify(time.time())
        protected.atomic(path,protected.protect(compact(asdict(self)).encode(),PURPOSE))


def valid_name(name):
    return isinstance(name,str) and 0<len(name)<=64 and name.strip() and name.isprintable()


def load(path:Path=CREDENTIAL):
    if not path.exists():return
    try:
        data=protected.unprotect(path.read_bytes(),PURPOSE)
        return Account(**json.loads(data)).verify(time.time())
    except Issue:raise
    except Exception:
        raise Issue("本机不能读取抖音授权。请用原 Windows 账户重新连接。") from None


async def call(route,*,account=None,transport=None,**body):
    # Direct transport avoids URL logging of the platform's open_id as well as
    # redirect following. All destinations and multipart field names are constants.
    params={"open_id":account.uid} if account else None
    headers={"access-token":account.token} if account else None
    req=httpx.Request("POST",SERVICE+route,params=params,headers=headers,**body)
    try:
        async with asyncio.timeout(35),transport or httpx.AsyncHTTPTransport(retries=0) as wire:
            response=await wire.handle_async_request(req)
            async with aclosing(response):
                if response.status_code!=200:
                    raise Issue("抖音接口返回 HTTP "+str(response.status_code)+"，请检查网络与授权状态。")
                raw=bytearray()
                async for part in response.aiter_bytes(8192):
                    raw.extend(part)
                    if len(raw)>196608:raise Issue("抖音接口响应过大，未能核实结果。")
                info=json.loads(raw)
    except (httpx.HTTPError,OSError,TimeoutError):
        raise Issue("抖音请求超时或连接中断。") from None
    except (ValueError,RecursionError):
        raise Issue("抖音接口未返回有效的结果。") from None
    data=info.get("data") if isinstance(info,dict) else None
    if not isinstance(data,dict):raise Issue("没收到抖音数据回执。")
    for part in (data,info.get("extra",{"error_code":0})):
        code=str(part.get("error_code")) if isinstance(part,dict) else ""
        if not re.fullmatch("[0-9]{1,10}",code):raise Issue("平台没有返回可核实的状态码。")
        if code!="0":
            hint="请重新连接专用账号。" if code in ("10008","2190008","28001003","28001008") else "请在抖音开放平台核对权限与素材要求。"
            raise Rejected("抖音拒绝请求（"+code+"）。"+hint)
    return data


async def profile(uid,token,key,transport=None):
    data=await call("/oauth/userinfo/",data={"access_token":token,"open_id":uid},transport=transport)
    if data.get("open_id")!=uid or data.get("client_key",key)!=key or not valid_name(data.get("nickname")):
        raise Issue("目标账号没有核实，请重新授权。")
    return data["nickname"]


async def connect(key,secret,code,transport=None):
    if not all(map(valid,(key,secret,code))):raise Issue("应用凭据或授权码格式无效。")
    now=int(time.time())
    data=await call("/oauth/access_token/",data=dict(client_key=key,client_secret=secret,code=code,
                                                    grant_type="authorization_code"),transport=transport)
    scopes(data.get("scope"))
    uid,token,ttl=data.get("open_id"),data.get("access_token"),str(data.get("expires_in",""))
    if not valid(uid) or not valid(token) or not re.fullmatch(r"[1-9]\d{1,8}",ttl):
        raise Issue("抖音授权响应缺少标识、凭据或有效期。")
    name=await profile(uid,token,key,transport)
    return Account(key,uid,token,now+int(ttl),name).verify(time.time())


class Creator:
    """An idea, a local draft, an upload and a reviewed post have different evidence."""
    def __init__(self,brain):
        self.b=brain
        self.db=brain.store.db
        self.read=load if brain.cfg.db==Config.db and not brain.cfg.test_controls else lambda:None
        self.transport=None
        self.previewed=None
        self.sending=False

    def account(self):
        if not self.b.s["retain"] or not self.b.s["phone_on"]:
            raise Issue("手机或记录功能已关闭，未连接创作平台。")
        account=self.read()
        if not account:raise Issue("尚未授权抖音创作账号。")
        return account.verify(time.time())

    def record(self,account,checksum):
        return self.db.execute("SELECT state,reference FROM creator_receipt WHERE account=? AND digest=?",
                               (account.ref,checksum)).fetchone()

    def entries(self):
        if not self.b.s["retain"]:return []
        return [dict(r) for r in self.db.execute(
            "SELECT id,title,op,digest,at FROM craft_version WHERE verified=1 "
            "AND json_extract(CASE WHEN json_valid(script) THEN script END,'$.share')=1 "
            "AND op IN ('plot','loop') ORDER BY id DESC LIMIT 24")]

    def draft(self,asset):
        row=next((r for r in self.entries() if r["id"]==asset),None)
        media=self.b.workshop.asset(asset) if row else None
        if not row or not media or row["op"]!=media[0] or row["digest"]!=media[2]:
            raise Issue("这件作品已撤下或未通过校验，请重新选。")
        if not re.fullmatch(r"[一-鿿·]{2,16}",row["title"]):raise Issue("请重新核对作品标题。")
        return row,media[1]

    @staticmethod
    def title(row):
        medium="线条画" if row["op"]=="plot" else "无声循环短片"
        return f"《{row['title']}》 · {medium}｜数字人数字人的画室 · AI 生成"

    def status(self):
        try:
            account=self.account()
            detail="已保存授权，提交前核对账号。"
        except Issue as exc:
            account=None
            detail=str(exc)
        items=[]
        for row in self.entries():
            receipt=self.record(account,row["digest"]) if account else None
            items.append(dict(id=row["id"],title=row["title"],op=row["op"],caption=self.title(row),at=row["at"],
                              status=receipt["state"] if receipt else OFFER,
                              receipt=(receipt["reference"][:12] if receipt else "")))
        return dict(authorized=bool(account),detail=detail,drafts=items)

    def facts(self,text):
        if not self.b.continuity.available() or not CONTEXT.search(text):return
        status=self.status()
        return {"抖音创作":status["detail"],
                "我自己挑出的作品":[(e["title"],e["status"]) for e in status["drafts"][:4]],
                "条件":"手机上能准备专用账号资料。抖音需要本人验证、授权和逐条确认。作品提交后还要审核。不能消费。"}

    def check(self,asset,expected=None):
        account=self.account()
        row,data=self.draft(asset)
        identity=(self.b.s["session"],account.ref,digest(account.token),account.nickname,
                  row["id"],row["op"],row["digest"],self.title(row))
        if expected is not None and identity!=expected:
            raise Issue("账号、会话或素材已变化，请重新预览。")
        return account,row,data,identity

    async def preview(self,asset):
        self.previewed=None
        account,row,_,identity=self.check(asset)
        if self.record(account,row["digest"]):raise Issue("已提交或结果不明，请在抖音核对。")
        name=await profile(account.uid,account.token,account.key,self.transport)
        if name!=account.nickname:raise Issue("昵称有变化，请重新核对授权账号。")
        self.check(asset,identity)
        nonce=secrets.token_urlsafe(32)
        self.previewed=(nonce,asset,identity,time.monotonic()+180)
        return dict(ticket=nonce,id=asset,op=row["op"],caption=self.title(row),nickname=name,
                    account=account.ref[:8],fingerprint=row["digest"][:12])

    async def publish(self,ticket,sync):
        proof=self.previewed
        if (sync is not True or not proof or self.sending or not valid(ticket)
                or not secrets.compare_digest(proof[0],ticket) or time.monotonic()>=proof[3]):
            raise Issue("请先核对抖音账号、素材和文字，勾选同步后再确认。")
        self.previewed=None
        _,asset,identity,_=proof
        account,row,data,_=self.check(asset,identity)
        marks=account.ref,row["digest"]
        if self.record(account,row["digest"]):raise Issue("已有提交记录，请在抖音核对。")
        media,ext,action=VALID_MEDIA[row["op"]]
        self.sending=True
        try:
            name=await profile(account.uid,account.token,account.key,self.transport)
            if name!=account.nickname:raise Issue("授权账号与预览不一致。")
            self.check(asset,identity)
            upload=await call(API+"upload_"+media+"/",account=account,transport=self.transport,
                files={media:("digitalhuman."+ext,data,craft.MEDIA[row["op"]])})
            resource=upload.get(media)
            media_id=resource.get(media+"_id") if isinstance(resource,dict) else None
            if not valid(media_id):raise Issue("素材上传没有返回可用标识，未提交作品。")
            body={"text":self.title(row)}
            if media=="image":body["image_list"]=[media_id]
            else:body["video_id"]=media_id
            self.check(asset,identity)
            # There is no safe retry after a lost create response. Persist a
            # guard *before* sending. Acknowledged uploads alone are not posts.
            with self.db:
                added=self.db.execute("INSERT OR IGNORE INTO creator_receipt(account,digest,at,state) VALUES(?,?,?,?)",
                                      (*marks,time.time(),AWAIT))
                if not added.rowcount:raise Issue("已有提交记录，请在抖音核对。")
            try:
                result=await call(API+action+"/",account=account,transport=self.transport,json=body)
                if not valid(result.get("item_id")):raise Issue("缺少作品标识。")
            except Rejected:
                with self.db:self.db.execute("DELETE FROM creator_receipt WHERE account=? AND digest=?",marks)
                raise
            except Issue as exc:
                raise Issue(str(exc)+" 提交结果不明，请先在抖音核对，系统不会重发。") from None
            receipt=digest(result["item_id"])
            with self.db:
                self.db.execute("UPDATE creator_receipt SET state=?,reference=? WHERE account=? AND digest=?",
                                (PENDING,receipt,*marks))
                if self.b.s["retain"] and self.b.s["session"]==identity[0]:
                    self.b.notice("outcome","抖音 · "+PENDING+" · 《"+row["title"]+"》")
                    self.b.publish()
            return dict(status=PENDING,receipt=receipt[:12])
        finally:
            self.sending=False
