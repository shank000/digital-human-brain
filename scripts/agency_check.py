"""Controlled life of an isolated creative agent. Charges cloud usage and public searches.
The clock advances between steps, never during inference. No accounts or real user data."""
import sys
from pathlib import Path
from dataclasses import replace
from datetime import datetime
import argparse
import asyncio
import tempfile
import json
import time
import random

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.agent import Brain
from digitalhuman.cognition import Cognition
from digitalhuman.config import Config
from digitalhuman import phone, home

async def run(args):
    cfg=Config.from_env()
    model=Cognition(cfg)
    result={"seed":args.seed,"model":cfg.model,"projects":[],"apps":[]}
    random.seed(args.seed)
    out=ROOT/"var"/("revisit.json" if args.revisit else "agency.json")
    out.parent.mkdir(exist_ok=True)
    try:
        if not await model.check():
            raise RuntimeError(model.error or "请连接 DeepSeek")
        with tempfile.TemporaryDirectory() as folder:
            now=[datetime(2026,12,13,10,20).timestamp()]
            config=replace(cfg,db=Path(folder)/"home.db")
            b=Brain(config,lambda:now[0],model)
            if args.revisit:
                # Replay the first spontaneous question from a prior isolated run,
                # without showing the cloud model any of the later choices or text.
                record=json.loads((ROOT/"docs"/"云端接续初测.json").read_text(encoding="utf-8"))
                first=record["projects"][0]["work"].copy()
                first.pop("continued_by",None)
                now[0]=first["at"]+3600
                b.s["home"]["works"]=[first]
                result["previous"]={k:first[k] for k in ("title","question","when")}
                b.save()
                b.close()
                b=Brain(config,lambda:now[0],model)
            b.subscribe()
            h=b.s["home"]
            starting={w["id"] for w in h["works"]}
            try:
                for cycle in range(args.cycles):
                    # A free moment with no prompt. The first priority here is a personal project.
                    h.update(next_plan=now[0]+48,next_move=now[0]+90)
                    b.s.update(phone_on=False,topics=2)
                    now[0]+=53
                    start=time.monotonic()
                    b.tick()
                    assert b.phase=="planning", (b.phase,b.last_choice)
                    await b.thinking
                    entry={"plan_s":round(time.monotonic()-start,2),"requested":False}
                    plan=h["plan"]
                    if plan:
                        entry.update(title=plan["title"],objective=plan["purpose"],steps=list(plan["steps"]))
                        print(entry,flush=True)
                        for step in range(20):
                            now[0]=max(now[0]+.05,plan["next"]+.2)
                            if h["job"]:
                                now[0]=h["job"]["until"]+.2
                            b.tick()
                            if b.thinking:
                                await b.thinking
                            if h["plan"] is None:
                                break
                        entry.update(adjusted=plan["adjusted"],performed=plan["steps"],observations=plan["findings"])
                        assert h["plan"] is None
                    entry["seconds"]=round(time.monotonic()-start,2)
                    if h["last_error"]:
                        entry["error"]=h["last_error"]
                    else:
                        entry["work"]=h["works"][0]
                        assert entry["work"]["title"]==entry["title"] and not b.history()
                    print(entry.get("error") or entry["work"]["body"][:80],flush=True)
                    result["projects"].append(entry)
                    if cycle+1<args.cycles:
                        now[0]+=45
                b.close()
                b=Brain(config,lambda:now[0],model)
                expected=starting|{x["work"]["id"] for x in result["projects"] if "work" in x}
                saved=b.s["home"]["works"]
                assert {w["id"] for w in saved}==expected and len(saved)==len(expected)
                if args.revisit:
                    parent=next(w for w in saved if w["id"]==first["id"])
                    result["previous"]["continued_by"]=parent.get("continued_by")
                    if parent.get("continued_by"):
                        assert any(w.get("earlier",{}).get("id")==parent["id"] and
                                   w["title"]==parent["continued_by"] for w in saved)
                result["reopened"]=len(b.s["home"]["works"])
                if args.apps:
                    for app,topic in zip(("bili","zhihu","science","douyin"),("夜空","音乐","月亮",args.douyin)):
                        item={"app":app,"topic":topic,"cards":0}
                        async def display(items,selected):
                            item.update(cards=len(items),selected=selected)
                        try:
                            n=await phone.read(model.api,topic,[],app=app,progress=display)
                            item.update(url=n["url"],take=n["take"],excerpt=n["quote"],question=n["question"],corrected=n["corrected"])
                        except Exception as exc:
                            from digitalhuman.cloud import CloudError
                            if not isinstance(exc,CloudError):
                                raise
                            item["error"]=str(exc)
                        print(item,flush=True)
                        result["apps"].append(item)
            finally:
                b.close()
    finally:
        out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        await model.api.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--cycles",type=int,choices=range(0,6),default=3)
    cli.add_argument("--seed",type=int,default=41)
    cli.add_argument("--apps",action="store_true")
    cli.add_argument("--revisit",action="store_true",help="重放一条旧疑问，重启后再观察她的选择")
    cli.add_argument("--douyin",choices=list(phone.TOPICS),default="泡茶")
    asyncio.run(run(cli.parse_args()))
