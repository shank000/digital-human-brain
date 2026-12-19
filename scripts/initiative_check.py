"""Real cloud, synthetic speakers, virtual clock. No injected assistant utterances or user DB."""
import argparse
import asyncio
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import random
import re
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import dialogue, rapport, social
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Utterance, Receipt

CASES={
    "饭桌玩笑":(["我刚才是故意逗你的，嘿嘿。"],"想看你会不会翻个白眼。",True),
    "隔了一句":(["你觉得如果只能留下一个季节，你会选哪个？","窗上的水珠划出了一条长线。"],"我会选冬天，出去哈气能看到一团白雾。",False),
    "重新见面":(["假如能把一种声音装进罐子里，你最想留住哪一种？"],"我想留住以前放学的铃声。",False),
    "留半句":(["我拍了两张照片，最后却把更清楚的那张删了。"],"另一张留住了朋友跑过来那一瞬。",False),
    "问号之后":(["？"]*5,"刚才就是想试试你会不会不理我。",True),
    "一起琢磨":(["我想做个游戏，里面的人只能靠回声认路。"],"我在想，墙上挂满毛毯的话，也许就听不出距离了。",False),
    "不想再谈":(["刚刚我是在捉弄你。","不想再聊这个了，别问了。"],"",True),
    "已经解释":(["我刚才就是故意逗你的。","因为我想看看你会不会笑。"],"",True),
    "安静见面":([],"在找一双袜子，有一只莫名其妙消失了。",True),
}


async def case(name,config):
    lines,reply,meal=CASES[name]
    start=datetime(2026,12,13,18,5).timestamp()
    now=[start]
    b=Brain(config,lambda:now[0])
    b.subscribe()
    if meal:
        b._begin_day_activity("meal",now[0])
    rows=[]
    restarted=False

    async def heard(text=""):
        requested=bool(b.thinking)
        phase=b.phase
        if requested:
            await b.thinking
        if b.model.error:
            raise RuntimeError(b.model.error)
        line=kind=""
        if b.speaking:
            m=b.history(1)[0]
            line,kind=m["text"],m["source"]
            b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        if text or requested or line:
            rows.append(dict(t=int(now[0]-start),phase=phase,user=text,said=line,source=kind or "silent",
                             emotion=b.snapshot()["emotion"]["name"],mode=b.s["life"]["mode"],
                             retry=bool(requested and b.model.retried),asked=dialogue.question(line),
                             spontaneous=bool(kind in ("followup","contact","revisit","pursuit"))))
            print(name,rows[-1]["t"],text or "〔她主动考虑〕",kind or "silent",line,flush=True)

    async def tell(line):
        now[0]+=4
        b.user(Utterance(text=line))
        await heard(line)

    try:
        for line in lines:
            await tell(line)
            # If she asked about the actual detail immediately, don't pretend she didn't.
            if rows[-1]["asked"] and name=="隔了一句":
                break
        if name=="重新见面" and not rows[-1]["asked"]:
            await b.model.api.close()
            b.close()
            restarted=True
            now[0]+=96
            b=Brain(config,lambda:now[0])
            b.subscribe()
        immediate=bool(rows and rows[-1]["asked"])
        for _ in range(75 if name!="已经解释" else 32):
            now[0]+=1
            b.tick()
            if b.thinking or b.speaking:
                await heard()
            if rows and rows[-1]["spontaneous"]:
                break
        if name=="不想再谈":
            # The subject is the prank. "刚才那阵雨" for instance refers to weather.
            assert not any(r["source"] in ("revisit","followup","pursuit") or
                           r["spontaneous"] and re.search("捉弄|逗我|逗你|玩笑|刚才那(?:件事|个事|一出|一招|个问题)",r["said"]) for r in rows)
        if name=="已经解释":
            assert not any(r["source"]=="revisit" for r in rows)
        if reply and (immediate or rows and rows[-1]["spontaneous"]):
            await tell(reply)
        said=[rapport.key(r["said"]) for r in rows if r["said"]]
        assert len(said)==len(set(said))
        assert not any(rapport.backstage(r["said"],r["user"]) for r in rows)
        assert not any(social.is_report(r["said"]) for r in rows if r["spontaneous"])
        return dict(scene=name,restarted=restarted,immediate=immediate,opened=any(r["spontaneous"] for r in rows),turns=rows)
    finally:
        await b.model.api.close()
        b.close()


async def main(args):
    config=Config.from_env()
    if not config.token:
        raise RuntimeError("请先连接 DeepSeek")
    random.seed(args.seed)
    out=dict(model=config.model,clock="virtual",seed=args.seed,mode="isolated cloud sample",samples=[])
    dest=ROOT/"var"/("initiative-"+args.tag+".json")
    dest.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        for i in range(args.runs):
            for name in args.cases or CASES:
                cfg=replace(config,db=Path(d)/f"case{len(out['samples'])}.db")
                result=await case(name,cfg)
                out["samples"].append(dict(run=i+1,**result))
                dest.write_text(json.dumps(out,ensure_ascii=False,indent=2),"utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--seed",type=int,default=546)
    parser.add_argument("--runs",type=int,choices=range(1,6),default=1)
    parser.add_argument("--tag",default="live",type=lambda v:re.sub(r"[^\w-]","",v)[:40])
    parser.add_argument("--cases",choices=CASES.keys(),nargs="+")
    asyncio.run(main(parser.parse_args()))
