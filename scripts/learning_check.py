"""Isolated four-day replay. Invented article, no user data, account or Android."""
import argparse
import asyncio
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from digitalhuman.agent import Brain
from digitalhuman.config import Config

T=datetime(2026,12,15,14,20).timestamp()
QUOTE="月球绕地球运行时，太阳照亮的部分和从地球看到的部分会发生变化。"
NOTE=dict(id="zh12345678",app="zhihu",url="https://zhuanlan.zhihu.com/p/12345678",
          title="月球的运动（测试材料）",at=T-720,topic="月亮",status="read",quote=QUOTE,
          insight="月亮像碎瓷片",comments=["示例留言，不计为知识"])
INTERESTS=("为什么月亮总看着缺了一角？","我得再想想光是从哪边来的。","我开始在意观察的位置。","想画一张月相图看看。")


async def check(folder,live):
    cfg=replace(Config.from_env(),db=folder/"learning.db") if live else Config(db=folder/"learning.db",token="test")
    if live and not cfg.token:
        raise SystemExit("需要配置 DeepSeek 凭据。")
    at=T
    for i in range(4):
        # Re-open the same file across days. Decisions here are fixed to isolate
        # learning, retention and revision from the independent activity timer.
        b=Brain(cfg,lambda:at)
        b.subscribe(screen=True)
        desk=b.living.desk
        api=b.model.api
        real=api.complete
        queries=[]
        async def answer(messages,**options):
            query=json.loads(messages[1]["content"])
            if "可以选" in query:
                if i:
                    assert INTERESTS[i-1] in query["待复习"]["上次我在意的细节"]
                    return dict(mode="复习",interest=INTERESTS[i])
                assert "回读" in query["可以选"]
                return dict(mode="回读",pick=1,interest=INTERESTS[i])
            queries.append(query)
            assert "碎瓷片" not in str(query) and "留言" not in str(query)
            if i:
                if "原句" in query:
                    assert query["原句"]==QUOTE and "上次作答" in query
                else:
                    assert set(query) in ({"填空"},{"填空","思路"}) and target not in str(query)
                if not live:assert ("原句" in query)==(i==2)
            if live:
                return await real(messages,**options)
            if not i:
                return dict(index=1,fragment=1,key="的",alternatives=[dict(index=1,fragment=1,key="太阳")])
            return dict(answer="星星" if i==1 else "太阳")
        try:
            if not i:
                with b.store.db:b.discovery.record(NOTE)
            b.s.update(routine_on=False)
            api.complete=answer
            desk.begin(at)
            await b.thinking
            assert len(queries)==1 and not b.history() and not b.speaking
            items=desk.public()["items"]
            assert items and items[0]["tries"]==i,b.s["home"]["study_error"]
            item=items[0]
            target=item["target"]
            assert target in QUOTE and target not in item["problem"]
            print("day",i,"word",target,"answer",item.get("answer","—"),item["status"],
                  "interests",len(item.get("outlook",[])),flush=True)
            assert item.get("passed",False)==(not item.get("guided") and item.get("answer")==target)
            if not live and i==3:
                assert desk.public()["progress"]["corrected"]==1
            if i==3:
                assert desk.recall("你最近学了什么？") and item["outlook"]==list(INTERESTS[-3:])
                with b.store.db:b.discovery.record(dict(NOTE,status="questioned"))
                assert not desk.public()["total"] and not desk.recall("你最近学了什么？")
                print("PASS disputed source withdrawn")
            at=max(at+86401,item["due"]+2)
        finally:
            await api.close()
            b.close()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live",action="store_true",help="Let DeepSeek select the term and try each recall")
    args=p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(check(Path(tmp),args.live))
