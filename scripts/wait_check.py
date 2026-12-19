"""Repeatable, isolated follow-up probe. Seed only the opening pair, then let the cloud choose."""
import argparse
import asyncio
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import random
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from digitalhuman.agent import Brain
from digitalhuman import social, dialogue, living
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt, Utterance

CASES=[
    ("两张照片","我拍了两张照片，却把最清晰的那张删了。","你更舍不得那张模糊的？","因为另一张拍下了他朝我跑来的那一瞬。"),
    ("玩笑","刚才那句我是故意逗你的。","你是想把我逗笑，还是想看我气鼓鼓的？","我其实只想你多跟我说说话。"),
    ("故事","我笔下的人，一听见有人喊他名字就会失去一段回忆。","那他最怕谁喊他的名字？","其实我想的是他自己。"),
    ("放学","要是能留住一个声音，我会选以前放学的铃。","你想回到最后一节课，还是铃响以后？","铃响以后。以前有个人会在门口等我。"),
    ("假期","终于把年假请下来了，我打算一个人出门。","你准备去哪呀？","云南，我想找个小镇住一个月。"),
    ("近况","今天见了一个很久没见的人。","隔那么久再见，会觉得有点陌生吗？","完全不会，一开口又是从前的样子。")
]


async def scene(cfg,case):
    title,seed,opening,answer=case
    start=datetime(2026,12,13,15,10).timestamp()
    now=[start]
    b=Brain(cfg,lambda:now[0])
    b.subscribe()
    b.s["home"].update(next_move=start+1,next_plan=start+1,study_at=start+1)
    b.s["phone_on"]=False
    orig=b.model.decide
    result=[]
    async def setup(*args):
        return Decision(say=opening,look="user",gesture="tilt",appraisal="curious",next="listen",
                        moment={"strength":.92,"feeling":"好奇"})
    def ack():
        if b.speaking:
            b.acknowledge(Receipt(action_id=b.speaking,status="done"))
    try:
        b.model.decide=setup
        b.user(Utterance(text=seed))
        await b.thinking
        b.model.decide=orig
        now[0]+=18
        ack()
        assert b.rhythm.waiting and b.followup,title
        origin=now[0]
        async def advance(second):
            now[0]=origin+second
            b.tick()
            assert not b.s["home"]["job"] and b.phase not in (*living.THINKING,"reading")
            if b.thinking:
                await b.thinking
                if b.model.error:
                    raise RuntimeError(b.model.error)
                line=b.history(1)[0]["text"] if b.speaking else ""
                result.append(dict(second=second,kind=b.history(1)[0]["source"] if line else "silent",
                                   line=line,question=dialogue.question(line),report=social.is_report(line)))
                ack()
        for t in (1,3,6,10,15,21,30,39,46,52,63,72,82,91):
            await advance(t)
            if not b.rhythm.waiting:
                break
        now[0]+=3
        b.user(Utterance(text=answer))
        if b.thinking:
            await b.thinking
        reply=b.history(1)[0]["text"] if b.speaking else ""
        assert not b.rhythm.waiting
        ack()
        return dict(scene=title,seed=seed,question=opening,decisions=result,answer=answer,reply=reply)
    finally:
        await b.model.api.close()
        b.close()


async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,default=Path("var/wait36.json"))
    parser.add_argument("--runs",type=int,default=1)
    args=parser.parse_args()
    cfg=Config.from_env()
    if not cfg.token:
        raise SystemExit("需要已连接 DeepSeek")
    random.seed(821)
    with tempfile.TemporaryDirectory() as d:
        results=[]
        for i in range(args.runs):
            for start in range(0,len(CASES),2):
                async with asyncio.TaskGroup() as group:
                    tasks=[group.create_task(scene(replace(cfg,db=Path(d)/f"{i}_{start}_{j}.db"),case))
                           for j,case in enumerate(CASES[start:start+2])]
                results.extend(t.result() for t in tasks)
                args.output.parent.mkdir(exist_ok=True,parents=True)
                args.output.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf8")

if __name__=="__main__":
    asyncio.run(main())
