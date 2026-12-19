"""Calendar-time replay of an untouched room. A separate --live run checks real model output.

The clock advances between transactions. Only --live calls DeepSeek (one early private
session, one logic problem and one interrupted turn). No personal state or accounts.
"""
import argparse
import asyncio
import itertools
import json
import random
import sys
import tempfile
import time
from collections import Counter
from dataclasses import replace
from datetime import datetime
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import ambition, living, phone, pocket, trends
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt,Utterance


def fixtures(b):
    serial=itertools.count(1)
    quote="窗外的光透过云层，在叶子上留下了影子"
    phase="月相会随着月球相对地球和太阳的位置变化而改变。"
    async def study_search(q,*,count,content):
        assert q=="月相变化" and content
        return [dict(url="https://example.org/moon",title="月相 · 测试材料",content="模拟课本。"+phase)]
    async def search(q,host="www.bilibili.com",*,excerpts=False):
        n=next(serial)
        today=datetime.fromtimestamp(b.clock(),trends.ZONE)
        if host=="www.news.cn":
            path=f"/tech/{today:%Y%m%d}/{n:032x}/c.html"
            return [dict(url="https://"+host+path,title="画室测试新闻",date=today.isoformat(),
                         summary="这是一条仿真测试语料。"+quote+"。")]
        if host=="www.thepaper.cn":
            assert excerpts
            return [dict(url=f"https://{host}/newsDetail_forward_{n:08d}",title="画室测试用语",
                         date=today.isoformat(),content="大家用“灵光一闪”来形容突然出现的好想法和新点子。")]
        paths={"www.bilibili.com":f"/video/BV{n:010d}/","www.kepuchina.cn":f"/article/articleinfo?ar_id={n}",
               "www.douyin.com":f"/video/{n:018d}","zhuanlan.zhihu.com":f"/p/{n:05d}"}
        return [dict(url="https://"+host+paths[host],title="画室例句",summary="这是一条仿真测试语料。"+quote+"。")]
    async def complete(messages,**kwargs):
        data=json.loads(messages[-1]["content"])
        if "最近学过的方向" in data:
            options=data["可以选"]
            if "查资料" in options and "月相变化" not in data["最近学过的方向"]:
                return dict(mode="查资料",topic="月相变化")
            if "复习" in options:
                return dict(mode="复习")
            if "练编程" in options and data["编程下一课"]=="秒数":
                return dict(mode="练编程")
            return dict(mode="改天")
        if data.get("主题")=="月相变化" and "资料" in data:
            return dict(index=1,fragment=1,key="太阳")
        if "填空" in data:
            assert "太阳" not in str(data)
            return dict(answer="太阳")
        if data.get("练习")=="秒数":
            return dict(answer="60*m+s")
        if "练习情境" in data and "应用" in data:
            return {"app":"weather"}
        if "findings" in data:
            return dict(body="窗台的水在光线里闪。")
        if "items" in data:
            if "fragments" in data["items"][0]:
                return dict(index=1,fragment=1,term="灵光一闪",occasion="惊喜",question="最早是谁说的？")
            return dict(index=1,quote=quote,question="影子是怎么来的？")
        if "操作代码" in data:
            return dict(title="玻璃杯"+str(next(serial)),purpose="想泡杯茶写几句。",steps=["tea","taste","write"],kind="小诗")
        raise AssertionError("没有用户时不应该有对话请求")
    b.model.api.complete=complete
    b.model.api.search_bilibili=search
    b.model.api.search_public=search
    b.model.api.search=study_search


async def conversation(b,clock,report):
    """The first two facts contradict each other, so the third must be false."""
    prompt="请认真推理一下。甲乙丙三个盒子中只有一个装着画笔。甲上写着“画笔不在甲”，乙上写着“画笔在甲”，丙上写着“画笔不在丙”。恰好一句是真的。画笔在哪？说说关键依据。"
    b.subscribe()
    b.user(Utterance(text=prompt))
    assert b.last_choice=="认真推理" and b.thinking,b.last_choice
    start=time.monotonic()
    await b.thinking
    if b.model.error:
        raise RuntimeError(b.model.error)
    row=b.history()[-1]
    assert row["role"]=="assistant"
    report["logic"]=dict(question=prompt,answer=row["text"],source=row["source"],seconds=round(time.monotonic()-start,2))
    print(report["logic"],flush=True)
    b.acknowledge(Receipt(action_id=b.speaking,status="done"))
    clock[0]+=8
    b.user(Utterance(text="再认真推演一下，如果三句话都是真的呢？"))
    task=b.thinking
    assert task is not None
    await asyncio.sleep(.16)
    assert not task.done()
    clock[0]+=.16
    b.user(Utterance(text="先停一下"))
    await task
    assert not b.thinking and not b.speaking and b.history()[-1]["text"]=="先停一下"
    report["interruption"]="cancelled, no late speech"


async def run(live,seed,output=None):
    random.seed(seed)
    start=datetime(2026,12,13,7,0).timestamp()
    clock=[start]
    span=360 if live else 86400
    report=dict(mode="live" if live else "time simulation with fixed provider",seed=seed,step_s=2,
                span_s=span,decisions=[],search=[],desk=[],study=[],activity={},first_activity_s=None)
    acts,autonomous=Counter(),Counter()
    with tempfile.TemporaryDirectory() as folder:
        config=Config.from_env() if live else Config(token="test")
        b=Brain(replace(config,db=Path(folder)/"solo.db"),lambda:clock[0])
        if not live:
            fixtures(b)
        try:
            if live and not await b.model.check():
                raise RuntimeError(b.model.error or "请配置 DeepSeek")
            h=b.s["home"]
            p=b.s["phone"]
            for elapsed in range(0,span,2):
                clock[0]=start+elapsed
                b.tick()
                if h["job"] and h["job"]["start"]==clock[0]:
                    if report["first_activity_s"] is None:
                        report["first_activity_s"]=elapsed
                    acts[h["job"]["op"]]+=1
                    if h["job"]["origin"]=="self":
                        autonomous[h["job"]["op"]]+=1
                if b.thinking:
                    phase=b.phase
                    assert phase in (*living.THINKING,"reading") and b.s["life"]["mode"]=="awake",phase
                    entry=dict(phase=phase,time=datetime.fromtimestamp(clock[0]).strftime("%H:%M:%S"))
                    if phase=="reading":
                        entry.update(app=b.screen["app"],topic=b.reading_topic,local=bool(b.screen.get("local")))
                    await b.thinking
                    if phase=="studying":
                        book=b.living.desk.public()
                        entry.update(error=h.get("study_error",""),result=b.last_choice,total=book["total"])
                        if book["items"] and book["items"][0]["at"]==clock[0]:
                            latest=book["items"][0]
                            entry.update(topic=latest["topic"],status=latest["status"])
                        report["study"].append(entry)
                    elif phase=="reading" and entry["local"]:
                        desk=p["desk"]
                        current=next((e for e in desk.get("recent",()) if e["at"]>=clock[0]),{})
                        entry.update(app=current.get("app","rest"),action=current.get("action"),error=desk.get("error",""))
                        report["desk"].append(entry)
                    elif phase=="reading":
                        entry.update(error=p["error"],link=p["notes"][0]["url"] if not p["error"] else "")
                        report["search"].append(entry)
                    else:
                        entry["error"]=h["last_error"]
                        if h["plan"]:
                            entry.update(title=h["plan"]["title"],steps=list(h["plan"]["steps"]))
                        elif not entry["error"]:
                            w=h["works"][0]
                            entry.update(title=w["title"],kind=w["kind"],results=len(w["evidence"]))
                            if live:
                                entry.update(body=w["body"],evidence=w["evidence"],feeling=w.get("feeling"),share=w.get("share"),revisit=w.get("revisit"))
                        report["decisions"].append(entry)
                    if live:
                        print(entry,flush=True)
                    assert phone.used(p,clock[0])<=phone.LIMIT
                    assert ambition.budget(h,clock[0])<=ambition.LIMIT
                assert not b.speaking and not b.listeners
            report.update(activity=dict(acts),ambient=dict(autonomous),clock=[x["label"] for x in b.s["life"]["log"]],messages=len(b.history()),
                          works_retained=len(h["works"]),projects_retained=sum(bool(w["evidence"]) for w in h["works"]),
                          learned=len(h["skills"]),page_off=True)
            assert not report["messages"] and acts and report["decisions"] and report["search"]
            assert len(report["desk"])<=pocket.LIMIT
            assert len(report["search"])<=phone.LIMIT and sum(row["phase"]=="planning" for row in report["decisions"])<=ambition.LIMIT
            if not live:
                assert report["study"] and not any(e["error"] for e in report["study"]),report["study"]
                assert any(e.get("status")=="初次通过" for e in report["study"]),report["study"]
                assert any(e["time"]>="13:00:00" for e in report["study"]),report["study"]
                assert report["desk"] and all(x["app"]=="weather" and not x["error"] for x in report["desk"])
                assert report["projects_retained"]==sum(x["phase"]=="creating" for x in report["decisions"])
                assert autonomous["tea"]<=7
                assert "睡下了" in report["clock"]
                assert set(e.split(" · ")[0] for e in report["clock"])>={"早餐","午饭","晚饭"}
            else:
                await conversation(b,clock,report)
        finally:
            b.close()
            await b.model.api.close()
            target=output or ROOT/"var"/("day-live.json" if live else "day-time.json")
            target.parent.mkdir(exist_ok=True)
            target.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
            print({k:v for k,v in report.items() if k not in ("decisions","search","desk","logic")},flush=True)
            print("plans and works",len(report["decisions"]),"read attempts",len(report["search"]),"local app visits",len(report["desk"]),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--seed",type=int,default=20261213)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    asyncio.run(run(args.live,args.seed,args.out))
