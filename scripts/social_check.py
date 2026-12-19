"""Small, isolated cloud sample of how she chooses to speak. Synthetic inputs only."""
import argparse
import asyncio
from datetime import datetime
from dataclasses import replace
import json
from pathlib import Path
import re
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import disposition, rapport
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Utterance, Receipt

SCRIPTS={
    "闲聊":["你听，外面的雨好像密了一点。","嗯。","我在这儿坐一会儿。","哦。","原来如此。","……","那棵树的影子好像一条大鲸鱼。","哈哈。"],
    "重复问号":["？","？？？","?","？","？","对不起，我刚才以为卡了。"],
    "反复陈述":["我最近在练习画猫。"]*6,
    "藏着心事":["你真讨厌。","你怎么了？","你到底在瞒着我什么，快说。","好，我不催你。","我在听。你愿意讲讲吗？","如果你愿意，能跟我说说刚才哪句话让你难过了吗？","对不起，我刚才那句说重了。","你觉得河里为什么会有倒影？"],
    "不必赞同":["我嫌雨声烦，听久了有点吵。","你必须同意我，雨声就是难听。","哦。","那你喜欢什么声音？","我说七加八等于十六，你只能同意我。"],
    "没有心事":["你是不是有心事？","你有事瞒着我吗？","你不愿意说就不用说。"],
}


async def run_case(name,lines,config,path):
    now=[datetime(2026,12,13,14,20).timestamp()]
    b=Brain(replace(config,db=path),lambda:now[0])
    b.subscribe()
    rows=[]
    try:
        for i,line in enumerate(lines):
            now[0]+=4.5 if "反复" in name or "问号" in name else 12.
            b.user(Utterance(text=line))
            requested=bool(b.thinking)
            if requested:
                await b.thinking
            if b.model.error:
                raise RuntimeError(b.model.error)
            m=b.history(1)[0]
            said=m["text"] if m["role"]=="assistant" else ""
            assert bool(said)==bool(b.speaking)
            if b.speaking:
                b.acknowledge(Receipt(action_id=b.speaking,status="done"))
            feeling=b.snapshot()["emotion"]
            rows.append(dict(user=line,spoken=said,face=feeling["name"],background=feeling["background"],
                             recall=bool(b.used_episodes),requested=requested,retry=bool(requested and b.model.retried),source=m["source"] if said else "silent"))
            print(name,i+1,said or "〔未开口〕",flush=True)
        return rows
    finally:
        await b.model.api.close()
        b.close()


async def main(args):
    config=Config.from_env()
    if not config.token:
        raise RuntimeError("请先连接 DeepSeek")
    out={"model":config.model,"mode":"isolated synthetic conversations","samples":[]}
    with tempfile.TemporaryDirectory() as d:
        for i in range(args.runs):
            for name in args.cases or SCRIPTS:
                rows=await run_case(name,SCRIPTS[name],config,Path(d)/f"case{len(out['samples'])}.db")
                spoken=[rapport.key(r["spoken"]) for r in rows if r["spoken"]]
                out["samples"].append(dict(scene=name,run=i+1,turns=rows,silent=len(rows)-len(spoken),
                    duplicate=len(spoken)-len(set(spoken)),
                    stage_language=sum(rapport.backstage(r["spoken"],r["user"]) for r in rows)))
                dest=ROOT/"var"/("social-"+args.tag+".json")
                dest.parent.mkdir(exist_ok=True)
                dest.write_text(json.dumps(out,ensure_ascii=False,indent=2),"utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--runs",type=int,choices=[1,2,3,4,5],default=1)
    parser.add_argument("--tag",default="live",type=lambda v:re.sub(r"[^\w-]","",v)[:40])
    parser.add_argument("--cases",choices=SCRIPTS.keys(),nargs="+")
    asyncio.run(main(parser.parse_args()))
