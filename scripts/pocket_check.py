"""Exercise voluntary phone choices on invented daily contexts. No account or outgoing API."""
import argparse
import asyncio
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman import mind,pocket
from digitalhuman.cloud import CloudError
from digitalhuman.threads import Moment


CONDITIONS=[
 ("新鲜",{"期待":.72,"好奇":.67},{"探索":.77,"创作":.62},"learn"),
 ("想分享",{"得意":.65,"自豪":.8},{"分享":.86,"创作":.39},"work"),
 ("想靠近",{"思念":.65,"牵挂":.73},{"亲近":.92,"陪伴":.69},"praise"),
 ("刚被纠正",{"犹豫":.58,"尴尬":.37},{"修复":.84,"了解":.52},"discussion"),
 ("想独处",{"疲倦":.68,"感慨":.67},{"独处":.72,"保留":.52},"ease"),
]


async def simulate(cfg,case,count):
    condition,feel,aim,event=case
    clock=[datetime(2026,12,13,13,5).timestamp()]
    b=Brain(cfg,lambda:clock[0])
    b.subscribe(screen=True)
    rows=[]
    async def skip(delay):
        clock[0]+=delay
        if not stages or stages[-1]!=b.screen["stage"]:
            stages.append(b.screen["stage"])
        await asyncio.sleep(0)
    b.pocket.sleep=skip
    try:
        if condition=="刚被纠正":
            b.s["phone"]["desk"]={"entries":[dict(id="old",app="practice",title="听完再猜",when="分清倾诉和求助",
                body="有疑惑时先多问一句。",state="待修正",uses=3,yes=0,no=1,cue="request-or-story",version=1)]}
        for k in range(count):
            clock[0]+=3800
            now=clock[0]
            with b.store.db:
                origin=b.record("user","测试资料，不得传入手机计划。","text")
                b.experience.add(b.s,now-43,event)
                b.experience.register(b.s,now-6,Moment(felt=feel,aims=aim,feeling="好奇"),origin)
                mind.settle(b.s,now)
                b.save()
            stages=[]
            h=b.s["home"]
            h.update(next_move=now+999,next_plan=now+999)
            assert b.pocket.start(now,chosen=True)
            await b.thinking
            trail=b.s["phone"]["desk"].get("recent",[])
            latest=trail[0] if trail and trail[0]["at"]>=now else {}
            row=dict(scene=condition,round=k+1,app=latest.get("app","rest"),action=latest.get("action"),
                     error=b.s["phone"]["desk"].get("error",""),stages=stages)
            rows.append(row)
            assert b.screen is None and not b.speaking
        if condition=="想分享":
            result=await b.correspondence.prepare()
            print("voluntary draft",result,flush=True)
        return rows
    finally:
        await b.model.api.close()
        b.close()


async def run(opts):
    cfg=Config.from_env()
    if not cfg.token:
        raise RuntimeError("需要连接 DeepSeek")
    with tempfile.TemporaryDirectory() as d:
        semaphore=asyncio.Semaphore(2)
        async def one(i,c):
            async with semaphore:
                return await simulate(replace(cfg,db=Path(d)/f"{i}.db"),c,opts.runs)
        rows=sum(await asyncio.gather(*(one(i,c) for i,c in enumerate(CONDITIONS))),[])
        opts.out.parent.mkdir(exist_ok=True,parents=True)
        opts.out.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf8")
        print(len(rows),"errors",sum(bool(e["error"]) for e in rows))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,default=Path("var/pocket.json"))
    p.add_argument("--runs",type=int,default=3)
    asyncio.run(run(p.parse_args()))
