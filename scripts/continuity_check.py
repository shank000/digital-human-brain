"""Isolated temporal/affective memory test. Default runs locally on constructed data only.
--live exercises DeepSeek with synthetic conversations and a new SQLite database."""
import argparse
import asyncio
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.cognition import RecallHint
from digitalhuman.protocol import Utterance,Receipt


def depth(b,n,now):
    with b.store.db:
        text="我昨天在旧码头捡到一枚印着银杏叶的黄铜书签。"
        start=now-60*(n+3)
        b.store.append(start-30,1,"user","我每周请老师教我弹钢琴。","text")
        origin=b.store.append(start,1,"user",text,"text")
        b.recall.index(origin,text,RecallHint(quote="旧码头捡到一枚印着银杏叶的黄铜书签",keys=["金属书签","树叶","港口","意外收获"]))
        for i in range(n):
            b.store.append(start+(i+1)*60,2+i//30,"user",f"我昨晚把纸箱编号为{i}，放回储物间。","text")
        b.s["session"]=3+n//30
        b.save()
    out=[]
    for q in ("你还记得旧码头那枚书签上有什么图案吗？","你还记得我在港口的意外收获吗？"):
        for session in (1,b.s["session"]):
            start=perf_counter()
            data=b.recall.passages(q,session,set())
            out.append(dict(question=q,session=session,first=bool(data and data[0]["id"]==origin),
                included=origin in [r["id"] for r in data],elapsed_ms=round(1000*(perf_counter()-start),2)))
    return out


async def run(cfg,n=2800,live=False):
    # Only the virtual clock moves. No reads from the real conversation.
    now=[datetime(2026,12,13,10,0).timestamp()]
    b=Brain(cfg,lambda:now[0])
    b.subscribe()
    out={"distractors":n,"mode":b.recall.status,"depth":depth(b,n,now[0]),"turns":[]}
    async def turn(line,advance=8):
        now[0]+=advance
        b.user(Utterance(text=line))
        if b.thinking:
            await b.thinking
        if b.model.error:
            raise RuntimeError(b.model.error)
        snapshot=b.snapshot()
        msg=snapshot["messages"][-1]
        spoken=msg["text"] if msg["role"]=="assistant" else ""
        sound=next((r["args"]["delivery"] for r in snapshot["actions"] if r["id"]==b.speaking),{})
        record=dict(text=line,response=spoken,minutes=round((now[0]-initial)/60,1),
            source=msg["source"] if spoken else "",tone=sound.get("name"),face=snapshot["emotion"]["name"],
            baseline=snapshot["emotion"]["background"],tension=bool(snapshot["affect"].get("tension")),
            linked=[r["text"] for r in snapshot["episodes"]])
        if b.speaking:
            b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        out["turns"].append(record)
        print(record,flush=True)
        return record
    initial=now[0]
    try:
        if live:
            if not await b.model.check():
                raise RuntimeError(b.model.error)
            semantic="你还记得我在学哪种乐器吗？"
            plain=b.recall.passages(semantic,b.s["session"],set())
            out["unhinted_before"]=any("钢琴" in row["text"] for row in plain)
            proof=await turn(semantic)
            out["unhinted_found"]=("钢琴" in proof["response"] and any("钢琴" in t for t in proof["linked"]))
            await turn("你还记得我在港口的意外收获吗？")
            await turn("你还记得我捡的那枚书签是谁做的吗？")
            b.reset_session()
            await turn("你真讨厌。")
            await turn("先换个话题。你觉得为什么河里会有倒影？")
            b.reset_session()
            await b.model.api.close()
            b.close()
            now[0]+=357
            b=Brain(cfg,lambda:now[0])
            b.subscribe()
            assert not b.history()
            out["empty_dialogue_after_restart"]=True
            await turn("你还在生我的气吗？")
            await turn("是我刚才哪句话让你难过了？")
            await turn("对不起，我刚才说得有点过分。")
            b.reset_session()
            await turn("你还记得刚才为什么生气吗？",156)
            await turn("你今天过得怎么样？")
        out["passed_retrieval"]=sum(r["first"] for r in out["depth"])
        return out
    finally:
        await b.model.api.close()
        b.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--distractors",type=int,default=2800)
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        cfg=Config.from_env() if args.live else Config(model="")
        report=asyncio.run(run(replace(cfg,db=Path(tmp)/"test.sqlite"),args.distractors,args.live))
    file=ROOT/"var"/("continuity-live.json" if args.live else "continuity.json")
    file.parent.mkdir(exist_ok=True)
    file.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print(report["mode"],report["passed_retrieval"],"/ 4",file)
    assert report["passed_retrieval"]==4
