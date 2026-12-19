"""Evaluate observable, structured emotion and conversation on independent histories.

No private conversations, hidden reasoning or live room data. The same final
utterance appears in different relationships. Read the actual continuations.
"""
import argparse
import asyncio
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import random
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt,Utterance
from digitalhuman.dialogue import question

TARGET="我都这么累了，你也不陪我聊天。"
DIALOGUES={
    "初见":[TARGET,"其实活儿不多，就是开会的时候没人听我说话。","不是想让你帮我解决，我就想让你多问问。"],
    "亲近":["这几天我特别喜欢听你讲自己的想法。谢谢你愿意和我说这些。",TARGET],
    "有芥蒂":["你真的很烦人，我讨厌你。",TARGET,"我刚刚说你烦是我说重了，对不起。我这两天被催得没睡好。"],
    "苦乐参半":["我终于考上了！但想到要离开一起长大的朋友，又有点舍不得。","你有过两种完全不一样的感觉一起冒出来的时候吗？"],
    "失而复得":["告诉你个事，那张照片我彻底删了。","骗你的，找回来了。其实我知道你挺想看，我就想逗你一下。"],
    "两难":["你必须赞同我。我刚跟我最好的朋友说以后都别联系了，可我有点后悔。","不，我不想你帮我选。我在想自己到底是在气什么。"],
    "纠正":["今天累坏了，想跟你说说。","不是累，是我有点失落，刚才没说准。","其实是我最好的朋友过生日，只有我没被邀请。"],
    "惊转喜":["我把你昨天的画弄丢了。","不是弄丢，是拿去裱了。开玩笑啦，我根本碰不到画室里的东西。"],
    "想安静":["我挺委屈的。听我说完，不用回答也别追问。","我没说完呢。","说完了。现在你可以问了。"],
}
async def run(cfg,tag,lines,repeat):
    clock=[datetime(2026,12,13,19,40).timestamp()]
    b=Brain(cfg,lambda:clock[0])
    b.s["phone_on"]=False
    b.subscribe(screen=True)
    rows=[]
    observed={}
    appraise=b.model.on_appraisal
    def observe(moment,text):
        for k in ('felt','aims','bids','feeling','certainty','agency','control','threat','surprise'):
            observed[k]=getattr(moment,k)
        appraise(moment,text)
    b.model.on_appraisal=observe
    try:
        for index,text in enumerate(lines):
            observed.clear()
            start=time.monotonic()
            channel="speech" if repeat%2 else "text"
            b.user(Utterance(text=text,modality=channel))
            if b.thinking:
                await b.thinking
            action=next((x for x in b.store.actions() if x["id"]==b.speaking),{})
            line=action.get("args",{}).get("text","")
            snapshot=b.snapshot()
            rows.append(dict(group=tag,turn=index,channel=channel,original=text,said=line,
                question=question(line),status=b.last_choice,view=snapshot['psyche'],
                measured=dict(observed),elapsed=round(time.monotonic()-start,3),
                delivery=action.get("args",{}).get("delivery",{}),error=b.model.error))
            clock[0]+=max(len(line)*.18,1.)
            if b.speaking:
                b.acknowledge(Receipt(action_id=b.speaking,status="done"))
            clock[0]+=6
    finally:
        await b.model.api.close()
        b.close()
    return rows


async def main(opts):
    random.seed(5387)
    cfg=Config.from_env()
    if not cfg.token:
        raise RuntimeError("需要连接 DeepSeek。")
    opts.out.parent.mkdir(exist_ok=True,parents=True)
    result=[]
    with tempfile.TemporaryDirectory() as temp:
        sem=asyncio.Semaphore(3)
        async def scene(i,k,j):
            async with sem:
                data=await run(replace(cfg,db=Path(temp)/f"{i}-{j}.db",test_controls=False),k,DIALOGUES[k],j)
                print(k,len(data),sum(bool(x['error']) for x in data),flush=True)
                result.extend(data)
                opts.out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        await asyncio.gather(*(scene(i,k,j) for j in range(opts.runs) for i,k in enumerate(DIALOGUES)))
    if any(row['error'] for row in result):
        raise RuntimeError("记录中含云端错误，详情见输出。")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("var/feelings.json"))
    parser.add_argument("--runs",type=int,default=2)
    asyncio.run(main(parser.parse_args()))
