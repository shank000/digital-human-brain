"""Exercise the public input, actual cloud dialogue and delivery -> silence clock on new DBs."""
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
from digitalhuman import dialogue
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt,Utterance

CASES=[
    ("原句","我都这么累了，你也不陪我聊天","项目改了六遍，下班前又被打回来了。"),
    ("语音","我都这么累了你也不陪我聊天。","连着值了两个夜班。"),
    ("埋怨","我今天真的好累，你都不理我。","其实是搬家，来来回回跑了四趟。"),
    ("原因已讲","为了赶方案我熬了一晚，累得不行，你怎么也不陪我聊聊。","最气的是，最后还是用回了第一版。"),
    ("状态和情绪","我忙完了，但今天心里有点难受。","刚从前同事的欢送会回来。"),
    ("先听","我很累，先听我说就好，别问原因。",""),
    ("想换话题","累死我了，不想聊这个，陪我说点别的吧。",""),
    ("恢复","刚才不是在生你的气，我就想跟你说说话。","")
]

async def scene(cfg,case):
    tag,text,reply=case
    now=[datetime(2026,12,13,19,17).timestamp()]
    b=Brain(cfg,lambda:now[0])
    b.subscribe()
    b.s["phone_on"]=False
    b.s["home"].update(next_move=now[0]+1,next_plan=now[0]+1)
    if tag=="状态和情绪":
        b.s["busy"]=True
    rows=[]
    async def result(kind):
        if b.thinking:
            await b.thinking
        msg=b.history(1)[-1]
        said=msg["text"] if b.speaking else ""
        data=dict(kind=kind,source=msg["source"] if said else "silent",said=said,
               error=b.model.error,question=dialogue.question(said),busy=b.s["busy"],
               quiet=b.s["quiet"],feeling=b.snapshot()["emotion"],psyche=b.snapshot()["psyche"],seconds=now[0]-start)
        rows.append(data)
        if b.speaking:
            now[0]+=max(1,len(said)*.17)
            b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        return now[0]
    try:
        start=now[0]
        b.user(Utterance(text=text,modality="speech" if tag=="语音" else "text"))
        stamp=await result("first")
        for sec in (5,8,12,16,21,27):
            now[0]=stamp+sec
            b.tick()
            if b.thinking or b.speaking:
                await result("silence")
                break
        if reply:
            now[0]+=3
            b.user(Utterance(text=reply))
            await result("answer")
        return dict(tag=tag,events=rows)
    finally:
        await b.model.api.close()
        b.close()


async def main(opts):
    cfg=Config.from_env()
    if not cfg.token:
        raise RuntimeError("需要配置 DeepSeek")
    random.seed(37)
    with tempfile.TemporaryDirectory() as temp:
        limit=asyncio.Semaphore(3)
        async def task(i,case):
            async with limit:
                data=await scene(replace(cfg,db=Path(temp)/f"{i}.db",test_controls=False),case)
                print(i,data['tag'],[r["source"] for r in data["events"]],flush=True)
                return data
        rows=await asyncio.gather(*(task(i,c) for i,c in enumerate(CASES*opts.runs)))
        opts.out.parent.mkdir(parents=True,exist_ok=True)
        opts.out.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--runs",type=int,default=1)
    p.add_argument("--out",type=Path,default=Path("var/companionship.json"))
    asyncio.run(main(p.parse_args()))
