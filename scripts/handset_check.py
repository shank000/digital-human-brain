"""Use the real TLS listener and ZXing decoder on the loopback interface only.

No device login, user recordings or social network is needed. --live optionally
synthesises and re-recognises an invented voice message via configured DeepSeek.
"""
import argparse
import asyncio
import base64
from dataclasses import replace
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
from uuid import uuid4

import httpx

from build_android import ROOT,BIN,SDK
from digitalhuman.agent import Brain
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.handset import Handset
from digitalhuman import voice


def decode(data,path):
    if not (SDK/"zxing.jar").is_file() or not (BIN/"java.exe").is_file():
        raise FileNotFoundError("先运行 scripts/build_android.py 获取相同的扫码依赖。")
    subprocess.run([BIN/"javac.exe","-J-Xmx96m","-encoding","UTF-8","-cp",SDK/"zxing.jar",
                    "-d",path,ROOT/"mobile/tools/CheckQR.java"],check=True)
    binary=base64.b64decode(data.split(",")[1])
    raw=subprocess.run([BIN/"java.exe","-Xmx96m","-Djava.awt.headless=true","-cp",
                        os.pathsep.join(map(str,[SDK/"zxing.jar",path])),"CheckQR"],
                        input=binary,stdout=subprocess.PIPE,check=True)
    return json.loads(raw.stdout)


async def test(folder,live):
    clock=[datetime(2026,12,13,16,14).timestamp()]
    cfg=replace(Config.from_env() if live else Config(token="test"),db=folder/"fresh.db",test_controls=False)
    b=Brain(cfg,lambda:clock[0])
    b.subscribe()
    h=Handset(b)
    async def decide(history,brief,proactive=False):
        return Decision(say="让我猜猜，你刚下班？",look="user",gesture="tilt",appraisal="curious",next="listen")
    if not live:
        b.model.decide=decide
    try:
        data=await h.open("127.0.0.1",test=True)
        qr=await asyncio.to_thread(decode,data["image"],folder)
        assert qr["url"]==h.url and qr["pin"]==h.pin and qr["ticket"]==h.ticket
        # This first unauthenticated handshake is only to obtain the leaf.
        # No ticket, auth header or user data is sent before pin comparison.
        _,w=await asyncio.open_connection("127.0.0.1",int(h.url.split(":")[-1]),ssl=ssl._create_unverified_context())
        der=w.get_extra_info("ssl_object").getpeercert(True)
        assert hashlib.sha256(der).hexdigest()==qr["pin"]
        ctx=ssl.create_default_context(cadata=ssl.DER_cert_to_PEM_cert(der))
        w.close();await w.wait_closed()
        async with httpx.AsyncClient(verify=ctx,base_url=qr["url"],trust_env=False,timeout=65,
                                     headers={"X-DigitalHuman-Phone":"1"}) as c:
            assert (await c.get("/v1/feed")).status_code==401
            assert (await c.get("/api/state",headers={"Origin":"https://elsewhere.invalid"})).status_code==403
            r=await c.post("/v1/pair",content=qr["ticket"])
            assert r.status_code==200
            c.headers["Authorization"]="Bearer "+r.json()["token"]
            assert (await c.post("/v1/pair",content=qr["ticket"])).status_code==401
            assert (await c.get("/api/state")).status_code==404
            print("PASS QR, certificate, single use and room separation",flush=True)
            uid=uuid4().hex
            if live:
                text="我今天有点累，你怎么也不陪我聊聊天。"
                pcm=b"".join([chunk async for chunk in b.model.api.speech(text,"tide")])
                sample=folder/"voice.m4a"
                subprocess.run(["ffmpeg","-threads","1","-loglevel","error","-i","-","-c:a","aac",
                                "-ar","44100","-b:a","96k",sample],input=voice.wav(pcm),check=True)
                payload=sample.read_bytes()
                mime="audio/mp4"
            else:
                payload="今天是什么日子你猜猜。".encode()
                mime="text/plain"
            headers={"X-DigitalHuman-Message":uid,"Content-Type":mime}
            r=await c.post("/v1/inbox",content=payload,headers=headers)
            if r.status_code!=200:
                raise ValueError(r.json().get("detail"))
            assert r.json()["accepted"]
            print("Synthetic input",r.json()["transcript"])
            assert not (await c.post("/v1/inbox",content=payload,headers=headers)).json()["accepted"]
            if b.thinking:
                await b.thinking
            assert not b.speaking and not b.followup
            assert not any(a["kind"] in ("speak","sing") for a in b.store.actions())
            items=(await c.get("/v1/feed")).json()["items"]
            print("Private route",[(r["status"],r["body"][:46]) for r in items],flush=True)
            assert len([r for r in items if r["status"]=="received"])==1
            if len(items)==2:
                assert items[0]["status"]=="draft"
            elif b.model.error or not live:
                raise AssertionError(b.model.error)
            with b.store.db:
                key=b.correspondence.add("moments","星光","想把第一颗星留给傍晚。")
            for action,code in [("confirmed",409),("opened",200),("confirmed",200),("confirmed",409)]:
                assert (await c.post("/v1/action/"+key,content=action)).status_code==code
            assert (await c.get("/v1/feed")).json()["items"][0]["status"]=="posted"
            print("PASS private routing, message deduplication and owner confirmation. No publication.",flush=True)
    finally:
        await h.stop()
        await b.model.api.close()
        b.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--live",action="store_true")
    args=cli.parse_args()
    with tempfile.TemporaryDirectory() as f:
        asyncio.run(test(Path(f),args.live))
