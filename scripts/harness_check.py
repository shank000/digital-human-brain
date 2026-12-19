"""Opt-in, real DeepSeek Harness integration test using an isolated, fictional room."""
import argparse
import asyncio
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.agent import Brain
from digitalhuman import ambition,browse
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt,Utterance


async def smoke(opts):
    cases={
        "song":"你你你不是现在有手机吗？你打开手机，上B站搜一下。",
        "network":"你的手机能上网啊？怎么就上不了网呢？",
        "url":"帮我看看 https://api-docs.deepseek.com/zh-cn/guides/ocr/ ，这里支持哪种识别？",
        "fetch":"抓取这个网页的正文，主要讲了什么？ https://api-docs.deepseek.com/zh-cn/guides/asr/",
        "web":"联网查一下 DeepSeek 最新的网页抓取接口",
        "deep":"深入调研 DeepSeek 官方文件解析和 OCR 的区别，给一个选择方案。",
        "observe":"你能用哪些工具？刚刚画室里的窗户开着吗？",
        **({"android":"打开手机里的时钟"} if opts.android else {}),
        "plan":""
    }
    with tempfile.TemporaryDirectory(dir=ROOT/"var") as folder:
        cfg=replace(Config.from_env(),db=Path(folder)/"lab.db")
        clock=[datetime(2026,12,14,14,20).timestamp()]
        b=Brain(cfg,lambda:clock[0])
        b.subscribe()
        result=[]
        try:
            assert await b.model.check()
            assert b.harness.official
            if opts.android:
                b.android.enabled=True
                await b.android.refresh()
                assert b.android.public()["connected"],"专用安卓尚未就绪。"
            for case,line in cases.items():
                if opts.only and case not in opts.only:
                    continue
                if case=="song":
                    b.record("user","你唱一遍周杰伦的《发如雪》，你不用知道它内容是什么，我就想，我就想听你哼这个调儿。","speech")
                    b.record("assistant","那个调子我还没学过呀。","model")
                start=time.monotonic()
                before=b.history(1)
                detail={}
                try:
                    if case=="plan":
                        p=await ambition.plan(b.model.api,b.s,b.clock(),delegate=lambda msg:b.harness.plan(msg,b.generation))
                        answer=p["title"]
                        detail["steps"]=p["steps"]
                    else:
                        b.user(Utterance(text=line,modality="speech" if case in ("song","network") else "text"))
                        if b.thinking:
                            await b.thinking
                        rows=b.history(1)
                        answer=rows[-1]["text"] if rows!=before and rows[-1]["role"]=="assistant" else ""
                    trace=b.harness.public()["recent"][0]
                    tools=[t["name"] for t in trace["tools"] if t["ok"]]
                    ok=bool(answer and trace["status"]=="已返回" and trace["engine"]=="DeepSeek Harness")
                    if case=="android":
                        detail["front"]=b.android.public()["app"]
                        ok=bool(ok and tools.count("android_use")==1 and detail["front"]=="clock")
                    if case in ("song","url","web","fetch","deep"):
                        key={"song":"public_search","url":"read_url","fetch":"read_url","web":"web_research","deep":"deep_research"}[case]
                        ok=bool(ok and key in tools and trace["sources"])
                        detail["sources"]=len(trace["sources"])
                        detail["calls"]=[k for t in trace["tools"] for k in t.get("calls",[])]
                    if case=="song":
                        ok=ok and any("发如雪" in item["title"] for item in trace["sources"])
                        detail["lookup"]=browse.info(b.s["phone"])
                        if opts.android:
                            ok=bool(ok and "android_read" in tools and detail["lookup"].get("当时的安卓界面核对",{}).get("核对到同一标题"))
                    if case in ("song","network"):
                        ok=bool(ok and not browse.contradiction(answer,{"当前实况":{},"本轮外部资料":{"状态":"仅找到标题"}}))
                    if case=="plan":
                        ok=bool(ok and tools and len(p["steps"])>=2)
                    item=dict(test=case,ok=ok,answer=answer,error=b.model.error if not ok else "",
                              engine=trace["engine"],runtime_version=trace.get("runtime_version",""),effort=trace.get("reasoning_effort",""),
                              plugins=trace.get("plugins",[]),plugin_error=trace.get("plugin_error",""),
                              rounds=trace.get("steps",0),tools=tools,
                              status=trace.get("status",""),recovery=trace.get("recovery",""),
                              trace_error=trace.get("error",""),**detail)
                    if not ok:
                        item["failure"]=[str(t.get("error",t.get("result",""))) for t in trace["tools"]]
                except Exception as exc:
                    item=dict(test=case,ok=False,error=(type(exc).__name__+" "+str(exc)).replace(cfg.token,"***")[:140])
                item["elapsed"]=round(time.monotonic()-start,2)
                print(item,flush=True)
                result.append(item)
                opts.out.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf8")
                if b.speaking:
                    b.acknowledge(Receipt(action_id=b.speaking,status="done"))
                clock[0]+=18
                if case!="song":
                    b.reset_session()
        finally:
            await b.model.api.close()
            b.close()
        if not result or any(not i["ok"] for i in result):
            raise RuntimeError("未满足全部测试条件，请检查记录。")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",required=True)
    parser.add_argument("--only",nargs="*")
    parser.add_argument("--android",action="store_true",help="同屏核对项目已启动的专用模拟器，绝不操作个人手机")
    parser.add_argument("--out",type=Path,default=ROOT/"var/harness_checks.json")
    asyncio.run(smoke(parser.parse_args()))
