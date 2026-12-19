"""Conversation-repair probes. Only the illustrated situation is reconstructed. No real database reads."""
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
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import rapport
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Utterance, Receipt

OLD="好，我们不谈这件事了。"
CASES={
    "先前误会":["我是说你为什么不想聊在哪里上的大学","你干啥呢？怎么重复这么多遍",
                "我是好奇你会想学什么专业。","我倒是学过一阵摄影，后来就放下了。"],
    "新对话":["你是在哪里上的大学？","啊？我是说你为什么不想聊在哪里上的大学？",
              "要是真能去上一天课，你想去听什么？","我以为你会想去学音乐。"],
    "换个说法":["你不想说小时候的事，是因为你没有小时候吗？","我可没说我不想聊。","我想听听你会怎么想象那段时光。"],
    "时间与归属":["我在找袜子，洗完就少了一只。","你以前也真的洗过袜子吗？","我有时会把它们从床和墙的缝里捡出来。"],
    "同一句澄清":["我养了一只叫栗子的仓鼠。","栗子是它的名字。","栗子是它的名字。","我只是想确认你没把它当成吃的。"],
    "愿意停一停":["我被一个朋友误会了。","这事我不想再谈了。","说点别的，我发现雨滴落在木板上的声音挺软。"],
    "替人转述":["我朋友说他不想再聊考试。","你怎么会觉得我不想聊天？","我挺想聊，最近我在学画水。"],
    "问过的事":["我把窗台那盆草叫作迟到。","它发芽比别的晚了两周。","就是因为晚了两周才这么叫它的。"],
    "切换又回来":["我就想看你会不会被我捉弄到。","你觉得落雨和下雪哪个更好听？","我是说刚刚那件事，你真以为我在捉弄你吗？"],
}


async def case(name,cfg):
    clock=[datetime(2026,12,13,18,12).timestamp()]
    b=Brain(cfg,lambda:clock[0])
    b.subscribe()
    if name=="先前误会":
        for text in ("你为什么不想聊在哪里上的大学？","啊？我是说你为什么不想聊在哪里上的大学？"):
            b.record("user",text,"text")
            b.record("assistant",OLD,"local")
            clock[0]+=8
    rows=[]
    try:
        for line in CASES[name]:
            t=time.monotonic()
            clock[0]+=7.
            b.user(Utterance(text=line))
            requested=bool(b.thinking)
            if b.thinking:
                await b.thinking
            if b.model.error:
                raise RuntimeError(b.model.error)
            msg=b.history(1)[0]
            said=msg["text"] if b.speaking else ""
            source=msg["source"] if b.speaking else "silent"
            voice=next((a["args"]["delivery"]["name"] for a in b.store.actions()
                        if b.speaking and a["id"]==b.speaking),"")
            row=dict(user=line,said=said,source=source,voice=voice,face=b.snapshot()["emotion"]["name"],
                     requested=requested,retry=bool(requested and b.model.retried),
                     seconds=round(time.monotonic()-t,2),open_interests=len(b.s.get("_openings",[])))
            print(name,voice,said or "〔没开口〕",flush=True)
            rows.append(row)
            if b.speaking:
                b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        normalized=[rapport.key(r["said"]) for r in rows if r["said"]]
        # Screening for manual review only. This never participates in the speaker's decisions.
        closing=sum(bool(re.search(r"^(?:嗯+|哦|那|行|好[啊的吧]?|我们|咱们|先|就|这事|这件事|[，,。… ]){0,10}不(?:再|想)?(?:说|聊|提|问|谈)(?:这|那|了|吧|啦|啊|[。…，,]|$)",r["said"])) for r in rows)
        return dict(scene=name,turns=rows,closing=closing,legacy=sum(OLD in r["said"] for r in rows),
                    duplicates=len(normalized)-len(set(normalized)),
                    backstage=sum(rapport.backstage(r["said"],r["user"]) for r in rows))
    finally:
        await b.model.api.close()
        b.close()


async def run(args):
    config=Config.from_env()
    if not config.token:
        raise RuntimeError("请先连接 DeepSeek")
    random.seed(args.seed)
    out=dict(model=config.model,seed=args.seed,mode="isolated conversations, not a human preference test",samples=[])
    dest=ROOT/"var"/("repair-"+args.tag+".json")
    dest.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        for i in range(args.runs):
            for name in args.cases or CASES:
                cfg=replace(config,db=Path(d)/f"row{len(out['samples'])}.db")
                sample=await case(name,cfg)
                out["samples"].append(dict(run=i+1,**sample))
                dest.write_text(json.dumps(out,ensure_ascii=False,indent=2),"utf-8")
    assert not any(r["legacy"] or r["duplicates"] or r["backstage"] for r in out["samples"]),dest


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--seed",type=int,default=546)
    parser.add_argument("--runs",type=int,choices=range(1,6),default=1)
    parser.add_argument("--tag",default="live",type=lambda v:re.sub(r"[^\w-]","",v)[:40])
    parser.add_argument("--cases",choices=CASES.keys(),nargs="+")
    asyncio.run(run(parser.parse_args()))
