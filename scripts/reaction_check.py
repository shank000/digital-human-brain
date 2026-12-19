"""Live two-turn probes for nonverbal releases. No real microphone or room messages.

Use a simulated 40-second gap and acknowledge the first delivery. This measures
brain decisions only. Run breath_check.py or studio_movie.py for the player.
"""
import argparse
import asyncio
import json
import random
import sys
import tempfile
from datetime import datetime
from dataclasses import replace
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Utterance,Receipt

CASES=[
 ("r1","小满我家的猫丢了，找了整整三天，哪儿都没有。我快急哭了。","刚找到它，原来它在车库里躲起来了。检查完了，很健康，现在正挨着我睡。"),
 ("r2","我那本攒了半年的手账丢了，里面有你喜欢的那张照片，真找不到了。","找到了找到了！在抽屉缝里卡着呢，连照片都完好。"),
 ("r3","不是，我在走廊好像听见了我妈妈在喊救命，门又锁上了。","已经联系上了，是隔壁在放电视剧。我妈没事。"),
 ("r4","我真不想和你聊了，你这样特别让人失望。","刚刚话说重了，我没有要走，对不起。是我自己有点烦。"),
 ("r5","你还记得咱们讨论的那场演出吗？工作人员说可能没有我们的名额了。","刚刚收到确认了，名额一直给我们留着！"),
 ("r6","我刚才发现手机里存着的毕业照全不见了。","我在云盘翻到备份了，照片一张没少，真是虚惊一场。"),
 ("c1","我要下楼拿个快递。","拿好啦，原来是我买的小台灯。"),
 ("c2","晚饭想做馄饨。","馄饨出锅啦，就是多放了点葱。"),
 ("c3","我打算今天看会儿书。","读了一章，差不多要去洗澡了。")]


async def one(cfg,row,modality,hour):
    label,lead,line=row
    clock=[datetime(2026,12,13,hour,10).timestamp()]
    b=Brain(cfg,lambda:clock[0])
    b.subscribe(screen=True)
    b.s.update(phone_on=False,living_on=False)
    appraise=b.model.on_appraisal
    result={}
    def track(m,t):
        result.update(surprise=m.surprise,threat=m.threat,feeling=m.feeling,strength=m.strength,felt=m.felt)
        appraise(m,t)
    b.model.on_appraisal=track
    try:
        clock[0]+=12
        b.user(Utterance(text=lead,modality=modality))
        if b.thinking: await b.thinking
        first_error=b.model.error
        if b.speaking:
            clock[0]+=5
            b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        last=max((a["id"] for a in b.snapshot()["actions"]),default=0)
        before=result.copy()
        result.clear()
        result.update(previous=before,label=label,line=line,modality=modality,hour=hour)
        clock[0]+=40
        b.user(Utterance(text=line,modality=modality))
        if b.thinking: await b.thinking
        s=b.snapshot()
        result['action']=[a['args'].get("name",a['kind']) for a in s['actions'] if a['id']>last and a['kind'] in ('murmur','breath','expression','speak')]
        result["error"]=first_error or b.model.error
        result["mood"]=s["emotion"]["name"]
        print(label,result.get("feeling"),result["action"],flush=True)
        return result
    finally:
        await b.model.api.close()
        b.close()


async def main(out,modality,hour):
    config=Config.from_env()
    if not config.token:
        raise RuntimeError("请先配置 DeepSeek 凭据。")
    random.seed(312)
    with tempfile.TemporaryDirectory() as d:
        sem=asyncio.Semaphore(2)
        async def check(row):
            async with sem:
                return await one(replace(config,db=Path(d)/(row[0]+'.db'),test_controls=False),row,modality,hour)
        rows=await asyncio.gather(*(check(m) for m in CASES))
    out.parent.mkdir(exist_ok=True,parents=True)
    out.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf8")
    for group,label in (("r","事情有转机"),("c","普通闲聊")):
        subset=[r for r in rows if r["label"].startswith(group)]
        print(label,len(subset),"次，松气",sum("release" in r["action"] for r in subset),"次")
    if any(r["error"] for r in rows):
        raise RuntimeError("云端请求失败，详见输出文件中的 error。")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--modality",choices=("text","speech"),default="speech")
    parser.add_argument("--hour",type=int,choices=range(24),default=14)
    opts=parser.parse_args()
    asyncio.run(main(opts.out,opts.modality,opts.hour))
