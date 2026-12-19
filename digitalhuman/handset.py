"""Optional dedicated Android companion. A separate TLS listener, never the room API."""
import asyncio
import base64
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from io import BytesIO
import ipaddress
import json
from pathlib import Path
import secrets
import socket
import ssl
import tempfile
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from .cloud import CloudError

LAN=tuple(ipaddress.ip_network(k) for k in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))


def addresses():
    try:
        addrs=socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET,socket.SOCK_STREAM)
    except OSError:
        return []
    return list(dict.fromkeys(r[4][0] for r in addrs if any(ipaddress.ip_address(r[4][0]) in lan for lan in LAN)))


def qr(content):
    import qrcode
    raw=BytesIO()
    image=qrcode.make(content,box_size=7,border=4)
    image.save(raw,format="PNG")
    return "data:image/png;base64,"+base64.b64encode(raw.getvalue()).decode("ascii")


def certificate(addr,folder,password):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes,serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,"DigitalHuman Companion")])
    now=datetime.now(timezone.utc)
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name)
          .serial_number(x509.random_serial_number()).public_key(key.public_key())
          .not_valid_before(now-timedelta(minutes=5)).not_valid_after(now+timedelta(days=90))
          .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(addr))]),False)
          .add_extension(x509.BasicConstraints(ca=False,path_length=None),True)
          .sign(key,hashes.SHA256()))
    pem=serialization.Encoding.PEM
    (folder/"tls.crt").write_bytes(cert.public_bytes(pem))
    (folder/"tls.key").write_bytes(key.private_bytes(pem,serialization.PrivateFormat.PKCS8,
                                    serialization.BestAvailableEncryption(password.encode())))
    return cert.fingerprint(hashes.SHA256()).hex()


def digest(value):
    return hashlib.sha256(value.encode()).digest()


async def body(req,limit=8192):
    data=bytearray()
    async for block in req.stream():
        if len(data)+len(block)>limit:
            raise HTTPException(413,"内容太大。")
        data.extend(block)
    return bytes(data)


class Handset:
    def __init__(self,b):
        self.b=b
        self.server=self.task=None
        self.url=self.pin=self.ticket=self.error=""
        self.token=None
        self.expires=0
        self.seen=0
        self.lock=asyncio.Lock()
        self.timed=None
        self.epoch=0

    def status(self):
        return dict(online=bool(self.task and not self.task.done()),paired=bool(self.token),
                    expires=self.expires,last_seen=self.seen,error=self.error,url=self.url)

    def clear(self):
        self.token=None
        self.ticket=""
        self.expires=self.seen=0
        self.epoch+=1
        if self.server:
            self.server.should_exit=True

    def granted(self,auth):
        return self.token is not None and auth.startswith("Bearer ") and hmac.compare_digest(self.token,digest(auth[7:]))

    def api(self):
        app=FastAPI(openapi_url=None,docs_url=None,redoc_url=None)
        b=self.b
        social=b.correspondence

        @app.middleware("http")
        async def authorize(req,call):
            # This listener is for the enrolled client, never remote web pages.
            if req.headers.get("Origin") or req.headers.get("X-DigitalHuman-Phone")!="1":
                return JSONResponse({"detail":"仅供数字人专用手机连接。"},403)
            if req.url.path!="/v1/pair":
                if not self.granted(req.headers.get("Authorization","")):
                    return JSONResponse({"detail":"请重新扫码配对。"},401)
                self.seen=time.time()
                if not b.s["retain"]:
                    return JSONResponse({"detail":"网页端处于临时会话，手机同步已暂停。"},409)
            res=await call(req)
            res.headers["Cache-Control"]="no-store"
            return res

        @app.exception_handler(CloudError)
        async def failure(req,err):
            return JSONResponse({"detail":str(err)},err.status)

        @app.post("/v1/pair")
        async def pair(req:Request):
            raw=await body(req,160)
            if (not self.ticket or not b.s["retain"] or time.time()>=self.expires or
                    not hmac.compare_digest(raw,self.ticket.encode())):
                raise HTTPException(401,"配对码已失效，请从电脑重新获取。")
            self.ticket=""
            self.expires=0
            actual=secrets.token_urlsafe(32)
            self.token=digest(actual)
            self.seen=time.time()
            self.epoch+=1
            return {"token":actual}

        @app.get("/v1/feed")
        async def feed():
            return social.phone()

        def valid(req):
            if not self.granted(req.headers.get("Authorization","")):
                raise HTTPException(401,"配对已取消。")

        @app.post("/v1/inbox")
        async def inbox(req:Request):
            msg_id=req.headers.get("X-DigitalHuman-Message","")
            if not 16<=len(msg_id)<=64 or not msg_id.isascii():
                raise HTTPException(422,"消息编号有误。")
            data=await body(req,8*1024*1024)
            valid(req)
            key="phone-"+hashlib.sha256(msg_id.encode()).hexdigest()
            if b.store.rows("SELECT 1 FROM seen WHERE id=?",key):
                return {"accepted":False,"detail":"已经接收过这条消息。"}
            is_voice=req.headers.get("content-type","").startswith("audio/")
            if is_voice:
                result=await b.recognizer.recognize(data,source="安卓语音")
                if not result.get("text"):
                    raise HTTPException(422,"没有听清这条语音，请换个安静的位置再说。")
                text=result["text"]
            else:
                try:
                    text=data.decode("utf8")
                except UnicodeError:
                    raise HTTPException(422,"请使用文字或语音。")
            valid(req)
            return {"accepted":social.receive(text,speech=is_voice,key=key),"transcript":text}

        @app.post("/v1/action/{key}")
        async def mark(key:str,req:Request):
            status=(await body(req,18)).decode("ascii","replace")
            valid(req)
            social.mark(key,status)
            return {"ok":True}

        @app.post("/v1/moments")
        async def prepare():
            return await social.prepare()

        return app

    async def open(self,ip,*,test=False):
        import uvicorn
        class CompanionServer(uvicorn.Server):
            @contextmanager
            def capture_signals(self):
                # The parent room service owns process signal handlers.
                yield

        async with self.lock:
            if self.token:
                raise CloudError("已有一部专用手机，请先解除配对。",409)
            if not self.b.s["retain"]:
                raise CloudError("临时对话期间不开放配对。",409)
            if not (test and ip=="127.0.0.1") and ip not in await asyncio.to_thread(addresses):
                raise CloudError("请选本机局域网 IPv4 地址，与安卓手机连到同一网络。",422)
            await self.stop()
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    folder=Path(tmp)
                    password=secrets.token_urlsafe(24)
                    pin=await asyncio.to_thread(certificate,ip,folder,password)
                    config=uvicorn.Config(self.api(),host=ip,port=0,log_level="warning",access_log=False,
                        ssl_keyfile=str(folder/"tls.key"),ssl_certfile=str(folder/"tls.crt"),
                        ssl_keyfile_password=password,lifespan="off",ws="none",proxy_headers=False,
                        timeout_keep_alive=5,timeout_graceful_shutdown=2,limit_concurrency=10,log_config=None)
                    config.load()
                    config.ssl.minimum_version=ssl.TLSVersion.TLSv1_2
                sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
                try:
                    sock.bind((ip,0))
                    port=sock.getsockname()[1]
                    server=CompanionServer(config)
                    self.server=server
                    self.task=asyncio.create_task(server.serve(sockets=[sock]))
                    for _ in range(80):
                        if server.started or self.task.done():
                            break
                        await asyncio.sleep(.025)
                    if not server.started:
                        raise OSError("手机通道未启动")
                except BaseException:
                    sock.close()
                    raise
            except OSError as exc:
                await self.stop()
                raise CloudError("无法启用手机连接，请检查网卡和本机网络权限。"+type(exc).__name__,503) from exc
            self.url=f"https://{ip}:{port}"
            self.pin=pin
            self.ticket=secrets.token_urlsafe(32)
            self.expires=time.time()+180
            self.error=""
            self.timed=asyncio.create_task(self._expire())
            raw=json.dumps(dict(v=1,url=self.url,pin=pin,ticket=self.ticket),separators=(",",":"))
            return dict(**self.status(),image=await asyncio.to_thread(qr,raw))

    async def _expire(self):
        await asyncio.sleep(181)
        if not self.token:
            await self.stop()

    async def stop(self):
        self.clear()
        if self.timed and self.timed is not asyncio.current_task():
            self.timed.cancel()
        self.timed=None
        if self.task:
            with suppress(asyncio.CancelledError,OSError):
                await self.task
        self.server=self.task=None
        self.url=self.pin=""
