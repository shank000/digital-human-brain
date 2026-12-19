"""Isolated, opt-in DeepSeek Web Search check. The room gets no real user's messages."""
import argparse
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import random
import re
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import phone, trends
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt, Utterance

EXAMPLES={"赞叹":"我把那幅大画完成了，朋友都说好看！","惊喜":"哇塞，没想到雨后的阳光照出了两道彩虹！",
          "好笑":"哈哈哈，猫坐在笔记本上把自己发给了同事。","共鸣":"这也太真实了，周五下班前的十分钟真长。",
          "自嘲":"我把衣服穿反了，哈哈，自己都想笑。"}


async def main(tag):
    config=Config.from_env()
    if not config.token:
        raise RuntimeError("请先连接 DeepSeek")
    random.seed(546)
    result={"model":config.model,"checks":[],"turns":[]}
    out=ROOT/"var"/("trends-"+tag+".json")
    out.parent.mkdir(exist_ok=True)
    def save():
        out.write_text(json.dumps(result,ensure_ascii=False,indent=2),"utf-8")
    with tempfile.TemporaryDirectory() as d:
        # Use the real date on each browse, with an earlier time for the first opportunity.
        now=[time.time()-5000]
        b=Brain(replace(config,db=Path(d)/"test.db"),lambda:now[0])
        p=b.s["phone"]
        b.subscribe()
        async def talk(text):
            now[0]+=10
            b.user(Utterance(text=text))
            if b.thinking:
                await b.thinking
            if b.model.error:
                raise RuntimeError(b.model.error)
            answer=b.history(1)[0]["text"] if b.speaking else ""
            result["turns"].append(dict(user=text,said=answer))
            print(text,answer,flush=True)
            if b.speaking:
                b.acknowledge(Receipt(action_id=b.speaking,status="done"))
            save()
        try:
            for topic in (trends.NEWS,trends.SLANG):
                if topic==trends.SLANG:
                    now[0]=time.time()
                # A day change resets the daily schedule. Explicitly exercise that source if needed.
                forced=trends.next_topic(p,now[0])!=topic
                assert not (problem:=b.start_reading(topic if forced else "",private=True)),problem
                assert b.reading_topic==topic
                await b.thinking
                row=dict(topic=topic,selected_by_schedule=not forced,error=p["error"])
                if not p["error"]:
                    n=p["notes"][0]
                    assert trends.fresh(n,now[0]) and n["topic"]==topic
                    row.update({k:n[k] for k in ("title","published","app","url","term","occasion","quote") if k in n})
                    if topic==trends.SLANG:
                        assert n["term"] in n["quote"] and trends.SENSE.search(n["quote"])
                result["checks"].append(row)
                print({k:v for k,v in row.items() if k!="quote"},flush=True)
                assert not b.speaking
                save()
            if not result["checks"][1]["error"] and (example:=EXAMPLES.get(p["notes"][0]["occasion"])):
                await talk(example)
            await talk("你最近读到了什么新闻？")
            await talk("你最近学到了什么网络热梗？")
            await talk("这个词平常怎么用？")
            now[0]+=86400*4
            assert not trends.select(p,"新闻",now[0])
            await talk("现在有什么最新的新闻吗？")
            assert phone.used(p,now[0])==0
            if any(c["error"] for c in result["checks"]):
                raise RuntimeError("有阅读没有完成。参见 "+str(out))
        finally:
            await b.model.api.close()
            b.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--tag",default="live",type=lambda s:re.sub(r"[^\w-]","",s)[:40])
    asyncio.run(main(parser.parse_args().tag))
