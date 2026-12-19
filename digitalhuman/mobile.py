"""Optional, paired mobile room behind a same-machine HTTPS reverse proxy.

The normal 8765 application never accepts remote hosts. This adapter serves
a narrow subset of that application over a second, loopback-only socket.
"""
import asyncio
from contextlib import contextmanager, suppress
import hmac
from ipaddress import ip_address
import json
from pathlib import Path
import re
import secrets
import socket
import time
from urllib.parse import urlsplit

from anyio import CancelScope
from fastapi import HTTPException
from starlette.requests import HTTPConnection, Request
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.websockets import WebSocket

from . import protected
from .config import ROOT
from .handset import body, digest, qr


COOKIE="__Host-digitalhuman-mobile"
WEB=ROOT/"web"
TICKET_TTL=300
DEVICE_TTL=30*86400
ALPHABET="23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
PUBLIC={"/mark.svg","/mobile-login.css","/mobile-login.js","/manifest.webmanifest",
        "/assets/app-192.png","/assets/app-512.png","/assets/app-touch.png"}
GET={"/api/state","/api/history","/api/skills","/api/android/frame","/api/recognition","/api/music"}
POST={"/api/say","/api/stop","/api/composing","/api/floor","/api/hearing","/api/listen",
      "/api/observe","/api/ack","/api/asr","/api/vision","/api/document",
      "/api/music/learn","/api/voice/prepare","/api/voice/stream"}
WS={"/ws","/api/native-voice"}


def normalize(origin):
    info=urlsplit(origin)
    if (info.scheme!="https" or info.path not in ("","/") or info.query or info.fragment
            or not info.hostname or info.username is not None or info.password is not None
            or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,251}[a-z0-9]",info.hostname)
            or not 0<(info.port or 443)<=65535 or info.port==0):
        raise ValueError("手机版需要完整的 HTTPS 站点地址，不能带路径、账号或参数。")
    return "https://"+info.hostname+(":"+str(info.port) if info.port not in (443,None) else "")


def permitted(method,path):
    if method in ("GET","HEAD"):
        return (path in GET or path=="/" or
                re.fullmatch(r"/api/(?:studio/asset/[0-9]+|music/[\w.-]+)",path) is not None or
                re.fullmatch(r"/(?!creator\.|full-duplex\.)[a-z][\w-]*\.(?:css|js|svg)",path) is not None or
                re.fullmatch(r"/assets/breath/(?:cycle|exhale|gasp|light|nose|release|yawn-(?:stella|tide)(?:-soft)?)\.wav",path) is not None or
                re.fullmatch(r"/assets/[\w-]+\.(?:png|webp|svg|wav|json|obj)",path) is not None)
    if method=="POST":
        return path in POST or re.fullmatch(r"/api/song/[0-9]+/play",path) is not None
    return method=="DELETE" and path in ("/api/vision/camera","/api/document")


class Mobile:
    def __init__(self,app,cfg):
        self.app=app
        self.text_assets=GZipMiddleware(app,minimum_size=1024,compresslevel=5)
        self.origin=""
        self.port=cfg.mobile_port
        self.error=""
        self.file=Path(cfg.db).with_suffix(".mobile.json")
        self.session=self.ticket=None
        self.expires=self.deadline=0
        self.server=self.task=None
        self.revoked=asyncio.Event()
        self.foreground=[]
        self.playing=None
        self.owner=None
        if cfg.mobile_origin:
            try:
                if not 1024<=self.port<=65535:
                    raise ValueError("手机版代理端口应在 1024 到 65535 之间。")
                self.origin=normalize(cfg.mobile_origin.strip())
                self._load()
            except ValueError as exc:
                self.error=str(exc) if "手机版" in str(exc) else "请检查手机版 HTTPS 地址及端口。"

    def _load(self):
        if not self.file.is_file():return
        try:
            row=json.loads(self.file.read_bytes())
            if (row["origin"]==self.origin and time.time()<row["until"]<=time.time()+DEVICE_TTL
                    and re.fullmatch(r"[a-f0-9]{64}",row["sha256"])):
                self.session=bytes.fromhex(row["sha256"])
                self.expires=row["until"]
        except (OSError,KeyError,TypeError,ValueError):
            self.error="手机配对记录无法读取，请重新配对。"

    @property
    def running(self):
        return bool(self.server and self.server.started and self.task and not self.task.done())

    @property
    def paused(self):
        return not self.app.state.brain.s["retain"]

    def elsewhere(self,brain,pulse,mobile):
        # A live call owns its speaker even if a second screen opens. Between
        # calls, finish any ongoing phrase on the display that started it.
        if brain.live_call:
            return bool(mobile)!=bool(getattr(brain,"mobile_live_call",False))
        if not brain.speaking or self.playing!=brain.speaking:
            self.playing=brain.speaking
            self.owner=self.foreground[-1] if self.foreground else None
        if self.owner is not None and self.owner not in self.foreground:
            self.owner=None
        return self.owner is not pulse if mobile else self.owner is not None

    def status(self):
        return dict(paused=self.paused,configured=bool(self.origin),listening=self.running,origin=self.origin,
                    paired=bool(self.session and self.expires>time.time()),expires=self.expires,
                    inviting=bool(self.ticket and time.monotonic()<self.deadline),
                    viewing=bool(self.foreground),error=self.error)

    def invite(self):
        if self.paused:raise HTTPException(403,"临时对话期间暂停手机配对。")
        if not self.running:raise HTTPException(409,self.error or "手机版入口没有启用。")
        code="".join(secrets.choice(ALPHABET) for _ in range(20))
        self.ticket=digest(code)
        self.deadline=time.monotonic()+TICKET_TTL
        link=self.origin+"/pair#"+code
        return dict(**self.status(),code=" ".join(code[i:i+5] for i in range(0,20,5)),
                    image=qr(link),ttl=TICKET_TTL)

    def release(self,pulse):
        if pulse not in self.foreground:return
        self.foreground.remove(pulse)
        b=self.app.state.brain
        if self.owner is pulse:
            self.owner=None
            if self.playing and self.playing==b.speaking and not b.live_call:
                # A lost display cannot acknowledge delivery. Never replay that
                # speech on another device or remember it as a completed answer.
                with b.store.db:
                    b.interrupt("手机播放连接中断",False,playback={})
                    b.save()
        b.publish()

    def pause(self):
        self.revoked.set()
        self.revoked=asyncio.Event()
        self.ticket=None
        self.deadline=0
        for pulse in list(self.foreground):self.release(pulse)
        self.owner=self.playing=None

    def _invalidate(self):
        self.pause()
        self.session=None
        self.expires=0

    def forget(self):
        self._invalidate()
        try:
            self.file.unlink(missing_ok=True)
        except OSError:
            self.error="本次连接已断开，磁盘记录未能删除。请检查文件权限，解决前不要重启远程入口。"
            raise HTTPException(503,self.error)

    def redeem(self,code):
        if (not isinstance(code,str) or not self.ticket or time.monotonic()>=self.deadline
                or not hmac.compare_digest(digest(code.replace(" ","").upper()),self.ticket)):
            return JSONResponse({"detail":"配对码无效、已用过或已过期。请在电脑上重新生成。"},401)
        token=secrets.token_urlsafe(32)
        until=int(time.time())+DEVICE_TTL
        fingerprint=digest(token)
        # The bearer value exists only in the Set-Cookie response. Saving a
        # salted password is unnecessary for a uniformly random 256-bit token.
        data={"origin":self.origin,"until":until,"sha256":fingerprint.hex()}
        try:
            protected.atomic(self.file,json.dumps(data).encode())
        except OSError:
            return JSONResponse({"detail":"配对没有保存。请检查电脑上数据目录的写入权限。"},503)
        self._invalidate()
        self.error=""
        self.session=fingerprint
        self.expires=until
        res=JSONResponse({"paired":True})
        res.set_cookie(COOKIE,token,max_age=DEVICE_TTL,secure=True,httponly=True,samesite="strict",path="/")
        return res

    def valid(self,conn):
        key=conn.cookies.get(COOKIE,"")
        return (self.session is not None and time.time()<self.expires and len(key)==43
                and hmac.compare_digest(self.session,digest(key)))

    def accepts(self,conn):
        h=conn.headers
        try:
            loopback=ip_address(conn.client.host).is_loopback
        except (ValueError,AttributeError):
            return False
        # Keep uvicorn proxy_headers off. Reject ambiguous proxy and Origin headers.
        return bool(self.origin and loopback and h.getlist("host")==[self.origin[8:]]
                    and h.getlist("x-forwarded-proto")==["https"]
                    and ("origin" not in h or h.getlist("origin")==[self.origin]))

    async def authenticate(self,scope,receive,send):
        try:
            data=json.loads(await body(Request(scope,receive),512))
            res=self.redeem(data.get("code") if isinstance(data,dict) else None)
        except (ValueError,UnicodeError,HTTPException):
            res=JSONResponse({"detail":"请填写电脑上显示的配对码。"},400)
        await res(scope,receive,send)

    async def __call__(self,scope,receive,send):
        conn=HTTPConnection(scope)
        ws=scope["type"]=="websocket"
        path,method=conn.url.path,scope.get("method","")
        if ws:path=scope["path"]
        async def reject(status=403):
            if ws:
                return await WebSocket(scope,receive,send).close(code=1008)
            res=JSONResponse({"detail":"请先在电脑上配对。" if status==401 else "此操作仅限电脑端。"},status,
                             headers={"Cache-Control":"no-store"})
            return await res(scope,receive,send)
        if not self.accepts(conn) or path!=scope["path"] or "%" in path or "\\" in path or "//" in path:
            return await reject()
        if (ws or method not in ("GET","HEAD")) and (
                conn.headers.get("origin")!=self.origin or conn.headers.get("sec-fetch-site","same-origin")!="same-origin"):
            return await reject()
        async def output(message):
            if message["type"]=="http.response.start":
                from starlette.datastructures import MutableHeaders
                h=MutableHeaders(scope=message)
                h["Referrer-Policy"]="no-referrer"
                h["X-Content-Type-Options"]="nosniff"
                h["X-Frame-Options"]="DENY"
                h["Permissions-Policy"]="microphone=(self), camera=(self), geolocation=()"
                h["Content-Security-Policy"]=("default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; "
                      "form-action 'self'; img-src 'self' blob: data:; media-src 'self' blob: data:; worker-src 'self' blob:; "
                      "style-src 'self' 'unsafe-inline'; connect-src 'self' blob: wss://"+self.origin[8:])
                if path.startswith(("/api/","/mobile/")) or path in ("/","/pair"):
                    h["Cache-Control"]="no-store"
                elif path in ("/phone-main.js","/room-layout.css") and re.fullmatch(rb"v=[a-f0-9]{12}",scope.get("query_string",b"")):
                    h["Cache-Control"]="private, max-age=86400"
            await send(message)
        if not ws:
            if method in ("GET","HEAD") and path in PUBLIC:
                return await FileResponse(WEB/path[1:])(scope,receive,output)
            if method in ("GET","HEAD") and (path=="/pair" or path=="/" and not self.valid(conn)):
                return await FileResponse(WEB/"mobile-login.html")(scope,receive,output)
            if method=="POST" and path=="/mobile/connect":
                if self.paused or conn.headers.get("x-digitalhuman-mobile")!="pair":return await reject()
                return await self.authenticate(scope,receive,output)
        if not self.valid(conn):return await reject(401)
        if not ws and method=="POST" and path=="/mobile/leave":
            try:self.forget()
            except HTTPException as exc:
                return await JSONResponse({"detail":exc.detail},exc.status_code)(scope,receive,output)
            res=JSONResponse({"paired":False})
            res.delete_cookie(COOKIE,secure=True,httponly=True,samesite="strict",path="/")
            return await res(scope,receive,output)
        if self.paused:
            if not ws and method=="GET" and path=="/":
                page=(WEB/"mobile-login.html").read_text("utf-8").replace('<html lang="zh-CN">','<html lang="zh-CN" data-paused="true">')
                return await HTMLResponse(page)(scope,receive,output)
            return await reject()
        if not (path in WS if ws else permitted(method,path)):return await reject()
        if not ws and path=="/":
            return await GZipMiddleware(FileResponse(WEB/"phone.html"),compresslevel=5)(scope,receive,output)
        # Re-enter the existing in-process ASGI room only after checking the real
        # mobile Host, Origin, client, route and cookie. Never forward credentials.
        headers=[(k,v) for k,v in scope["headers"] if k not in (b"cookie",b"authorization",b"host",b"origin",b"forwarded")
                 and not k.startswith((b"x-forwarded-",b"x-digitalhuman-"))]
        headers.extend([(b"host",b"127.0.0.1"),(b"origin",b"http://127.0.0.1")])
        local=dict(scope,headers=headers,state={**scope.get("state",{}),"paired_mobile":True})
        # Revocation must stop voice, uploads and in-flight replies, even
        # when the caller never sends another packet. Do not release a late
        # private snapshot into the outgoing queue.
        ended=self.revoked
        started=False
        async def guarded(message):
            nonlocal started
            if ended.is_set() or time.time()>=self.expires or self.paused:return
            if message["type"]=="http.response.start":started=True
            await output(message)
        # Only compress static text. Voice chunks and API replies must never be buffered here.
        app=self.text_assets if method=="GET" and not path.startswith("/api/") and path.endswith((".js",".css",".svg")) else self.app
        worker=asyncio.create_task(app(local,receive,guarded))
        invalid=asyncio.create_task(ended.wait())
        try:
            await asyncio.wait((worker,invalid),timeout=max(0,self.expires-time.time()),return_when=asyncio.FIRST_COMPLETED)
            if worker.done() and not ended.is_set() and self.valid(conn) and not self.paused:
                return worker.result()
            worker.cancel()
            with suppress(OSError,RuntimeError):
                if ws:
                    await send({"type":"websocket.close","code":4002 if self.paused else 4001})
                elif not started:
                    await reject(403 if self.paused else 401)
                else:
                    await send({"type":"http.response.body","body":b"","more_body":False})
        except asyncio.CancelledError:
            # A client may close its WebSocket between consuming the last
            # frame and our session monitor noticing the disconnect.
            if not ws:raise
        finally:
            # Do not let request cancellation cancel the room's cleanup twice.
            with CancelScope(shield=True):
                for task in (worker,invalid):
                    if not task.done() and not task.cancelling():task.cancel()
                await asyncio.gather(worker,invalid,return_exceptions=True)

    async def start(self):
        if not self.origin:return
        import uvicorn
        class Relay(uvicorn.Server):
            @contextmanager
            def capture_signals(self):
                yield
        config=uvicorn.Config(self,host="127.0.0.1",port=self.port,access_log=False,
                              log_config=None,proxy_headers=False,lifespan="off",timeout_graceful_shutdown=2,
                              ws_max_size=262144,limit_concurrency=32)
        sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1",self.port))
            self.server=Relay(config)
            self.task=asyncio.create_task(self.server.serve(sockets=[sock]))
            for _ in range(80):
                if self.running:return
                if self.task.done():break
                await asyncio.sleep(.025)
            await self.stop()
            self.error="手机版本机代理没有启动，请检查启动日志。"
        except OSError:
            self.error=f"无法使用本机端口 {self.port}，请检查端口占用。"
            sock.close()

    async def stop(self):
        self._invalidate()
        if self.server:self.server.should_exit=True
        if self.task:
            with suppress(asyncio.CancelledError,OSError):
                await self.task
        self.server=self.task=None


class SnapshotUpdates:
    """Each phone connection starts with a full snapshot. Delay-sensitive
    updates omit unchanged history, UI panels and the local phone archive."""
    def __init__(self):
        self.previous=None

    def next(self,data):
        from copy import deepcopy
        last=self.previous
        self.previous=deepcopy(data)
        if last is None or last.get("revision",0)>data.get("revision",0) or last.keys()!=data.keys():
            return data
        changes=[]
        def compare(before,now,path):
            if isinstance(now,dict) and isinstance(before,dict) and now.keys()==before.keys() and len(path)<3:
                for key,value in now.items():
                    if value!=before[key]:compare(before[key],value,[*path,key])
            else:
                changes.append([path,now])
        compare(last,data,[])
        return {"mobile_update":changes}
