"""One isolated idle review and synthetic conversation. --live sends only the invented cases to DeepSeek."""
import argparse
import asyncio
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt,Utterance
from digitalhuman import extensions,home


async def check(folder):
    now=[datetime(2026,12,15,14,15).timestamp()]
    b=Brain(replace(Config.from_env(),db=folder/"only-examples.db"),lambda:now[0])
    b.subscribe(screen=True)
    b.engaged=True
    b.s.update(living_on=False,phone_on=False,routine_on=False)
    r=b.style_review
    assert r.permitted(), "需要开启长期记录，连接本项目的云端模型"
    stats=[]
    call=b.model.api.complete
    async def timed(*a,**kw):
        start=time.monotonic()
        try:return await call(*a,**kw)
        finally:stats.append(round(time.monotonic()-start,2))
    b.model.api.complete=timed
    try:
        h=b.s["home"]
        h["swatch"]="#83b3bb"
        home.create(h,now[0],"明信片","窗前那座桥","画了一幅雨停后的桥，用了 #83b3bb。",origin="self")
        b.record("user","你最近做了什么？","text")
        b.say("最近做的是《窗前那座桥》。画了一幅雨停后的桥，用了 #83b3bb。","living")
        b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        first=b.history()
        for _ in range(2):
            now[0]+=75
            assert r.idle()
            await r.step()
            print("复核结果",r.public()["last"],flush=True)
            assert first==b.history() and not b.speaking and not b.thinking
            if not r.candidate():break
        assert r.public()["recent"][0]["issue"]=="参数口播"
        b.user(Utterance(text="你最近画了什么啊？"))
        if b.thinking:await b.thinking
        replies=[x["text"] for x in b.history() if x["id"]>first[-1]["id"] and x["role"]=="assistant"]
        t=b.harness.history[0]
        assert replies and all(not home.SWATCH.search(x) for x in replies)
        assert not t.get("plugin_error") and set(extensions.VERSIONS)-{"dsh-memory-evolve","dsh-world"}<=set(t["plugins"])
        print(json.dumps(dict(answers=replies,plugins=t["plugins"],version=t.get("wording_revision"),
               state=r.public(),durations=stats,effort=b.model.info()["reasoning_effort"]),ensure_ascii=False))
    finally:
        await b.model.api.close()
        b.close()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live",action="store_true",required=True)
    p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(check(Path(tmp)))
