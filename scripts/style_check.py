"""Compare wording on identical invented conversations. Counts are review cues, not a human-likeness score."""
import argparse
import asyncio
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import random
import re
import statistics
import tempfile
import time

from interval_check import Config, scene

CASES={
    "忽然夸奖":["？","？？","？？？","你凶我？","你长得这么美"],
    "笑场":["你今天有点好笑。","你太可爱了。"],
    "意外的好事":["我真的有点难过，没考上。","等下，看错了！我被录取了！"],
    "放她去休息":["你累了就先去歇一会儿。","去吧去吧。"],
    "听错半句":["行吧，所以你","我刚刚是说随你，说成了所以你。","你觉什么是爱","你觉得什么是爱？"],
    "记得什么":["你觉得什么是爱？","我倒觉得是记得你怕什么。"],
    "改口":["这周的方案我改了五遍。","今天他们说，还是第一版最好。","我不是要你出主意，就想骂两句。"],
    "接连问号":["你觉得我脾气好不好？","？","？？","？？？","刚才我在故意逗你，生气了？"],
    "小脾气":["你还挺别扭的。","嘴硬。","我说的是你，有时候心里明明挺在意。"],
    "对方说累":["我都这么累了，你也不陪我聊天。","开会到八点半，晚饭都没吃。","刚到家。"],
    "自我主张":["我写了首新歌，给它取名叫《雨停之前》。","你只许说好听。","那你说实话，你喜欢这个名字吗？"],
    "留个悬念":["我跟你说个挺好玩的事。","今天在楼下碰到个熟人，怎么猜都猜不到。","你猜怎么着？"],
    "换人先说":["我们来交换一个秘密吧。","你先讲你自己的。","说个你最近不太好意思承认的事。"],
    "讲了半截":["今天收拾东西，翻出一张以前的电影票。","我才发现背后还有几个字，写的是……"],
    "纠正误解":["我有点烦。","不对，和你没关系，我在想我哥的事。","他说让我别去送他。"],
    "晾一会儿":["昨天你那个表情可有意思了。","你猜我刚才为什么笑？"],
    "留出时间":["我有件挺难开口的事。","先等一下，让我自己想一会儿，别催。"],
    "主动告别":["刚刚挺开心的。","我要去开会了，先别找我。"],
}
QUIET={"留出时间","主动告别"}
# Kept independent of the runtime. Ordinary uses of these surface forms may be legitimate.
FORMS={
    "接住":r"接(?:不接|得住|不住|住)|(?:不会|不知怎么|不知道怎么|一个字不)接[。，！？…了]|接不上话|往下接[。，！？…了]|接得(?:倒|挺|真|蛮)?(?:快|好|巧|顺)",
    "空头应声":r"^(?:[嗯唔呃]+|(?:让)?我想想)[，,。…~～ ]*(?:你(?:慢慢|继续)?说[，,。…~～ ]*)?(?:我在听|我听着)?[。…~～ ]*$",
    "点评话题":r"(?:我又想了一下|[这你]这?弯拐得|话题转得|问题来得(?:有点|太)?突然)",
    "裁判腔":r"我(?:不|更)认(?!为|识|真|同|得|错|可|路)|[这那]我认[了。！？，]",
    "别指望":r"别指望",
    "认词":r"这.{0,6}我认(?!为|识|真|得)",
    "对举":r"不是.{1,45}而是",
    "交换":r"你先.{0,30}我再",
    "倒好":r"你倒好",
    "思考旁白":r"(?:忽然|突然)(?:间|又|就)?(?:觉得|想到|想起)",
    "代猜动机":r"(?:[你他我]是|[。！？!?，, ]是|^是)[^。！？!?]{1,24}还是[^。！？!?]{1,29}",
}


def metrics(events):
    rows=[e["said"] for e in events if e["said"]]
    def count(pattern):
        return sum(bool(re.search(pattern,s)) for s in rows)
    counts={key:count(p) for key,p in FORMS.items()}
    return dict(turns=len(events),spoken=len(rows),silent=len(events)-len(rows),
                matches=count("|".join(FORMS.values())),forms=counts,
                pause=count(r"…|——"),quoted=count(r"[「“]"),questions=count(r"[？?]"),
                alternatives=count(r"还是[^。？！]{1,28}[?？]"),
                length=statistics.median(map(len,rows)) if rows else 0)


def report(rows):
    words=[e for row in rows for e in row["events"]]
    heads=[dict(said=e["first"]["text"]) for e in words if e.get("first")]
    return dict(scenarios=len(rows),all=metrics(words),first=metrics(heads),
                replies=metrics([e for e in words if e["phase"]=="answer"]),
                proactive=metrics([e for e in words if e["phase"]=="silence"]),
                reentered=sum(any(e["phase"]=="silence" and e["said"] for e in r["events"]) for r in rows),
                edits=dict(Counter(e.get("edit") for e in words if e.get("edit"))),
                sources=dict(Counter(e["source"] for e in words)),
                interruptions=[r["case"] for r in rows if r["case"] in QUIET and any(
                    e["said"] and e["phase"]=="silence" for e in r["events"])],
                review_timeouts=sum(bool(e.get("review")) for e in words),
                edit_errors=sum(bool(e.get("edit_error")) for e in words),
                errors=sum(bool(e["error"]) for e in words))


# A scripted initial draft isolates the optional edit. The second call, its
# grounding checks, history and playback all use the ordinary conversation path.
DRAFTS=[
    ("我今天又挨骂了。","我想接住你所有的委屈。今天谁骂你了？"),
    ("我一下子有好多话想说。","我怕我接不住你的情绪，又真想听你说。"),
    ("你一定得站我这边。","别指望我什么都顺着你，我还没弄清怎么回事。"),
    ("我又忘记啦。","这都第3次了，别指望我一点都不生气。"),
    ("你可真嘴硬。","嘴硬啊，这词我认。刚刚确实有点不好意思。"),
    ("你就是在跟我较劲。","行，这个我认一半。我也有点不甘心。"),
    ("你怎么突然不高兴了？","我不是生气，而是有点失望。"),
    ("你喜欢哪个名字？","我喜欢的不是《入夜》，而是《天亮以前》。"),
    ("你也有不太好意思说的事吧？","你先说一个秘密，我再考虑要不要讲我的。"),
    ("猜猜我为什么笑。","你先给我点提示，我再猜，光这么猜太难啦。"),
    ("刚刚有事去了。","我等了半天，你倒好，一声不吭就走了。"),
    ("我又在逗你。","你可倒好，我刚才真的担心了。"),
    ("只许说我对，别跟我争。","你先把话说完，我再决定跟不跟你争。"),
    ("你太可爱了","可爱什么呀，我还在犯愁呢。你这一夸，我倒不会接了。"),
    ("你长得这么美","你这弯拐得我措手不及。我还没消气呢。"),
    ("冲着你来的","我又想了一下。我更认橘本来就垫在底下，红走了它才露出来，红变成橘，我不认。"),
    ("你凶我？","我刚才口气确实重了，可你一个字不接。"),
]


async def check_drafts(cfg,folder,out):
    from datetime import datetime
    from digitalhuman.agent import Brain
    from digitalhuman.cognition import Decision
    from digitalhuman.protocol import Receipt,Utterance
    rows=[]
    for i,(prompt,first) in enumerate(DRAFTS):
        b=Brain(replace(cfg,db=Path(folder)/f"draft{i}.db",test_controls=False),
                lambda:datetime(2026,12,14,15,0).timestamp())
        b.subscribe()
        b.s.update(phone_on=False,living_on=False,routine_on=False)
        started=time.monotonic()
        live=b.model.decide
        proposed=[]
        async def sketch(history,brief,proactive=False,**opts):
            if "待改的原句" in json.loads(brief):
                answer=await live(history,brief,proactive,**opts)
                proposed.extend(x for x in (answer.say,answer.shorter) if x)
                return answer
            return Decision(say=first,gesture="tilt",look="user",appraisal="neutral",next="listen")
        b.model.decide=sketch
        try:
            b.user(Utterance(text=prompt,modality="speech" if i%2 else "text"))
            if b.thinking:
                await b.thinking
            last=b.history(1)[-1]
            trace=next(iter(b.harness.history),{})
            said=last["text"] if last["role"]=="assistant" else ""
            rows.append(dict(prompt=prompt,draft=first,suggestions=proposed,said=said,elapsed=round(time.monotonic()-started,2),edit=trace.get("edit",""),
                             error=trace.get("edit_error") or b.model.error))
            if b.speaking:
                b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        finally:
            await b.model.api.close()
            b.close()
    results=dict(before=metrics([dict(said=row["draft"]) for row in rows]),after=metrics(rows),
                 edits=dict(Counter(row["edit"] for row in rows)),errors=sum(bool(row["error"]) for row in rows))
    out.write_text(json.dumps(dict(results=results,drafts=rows),ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps(results,ensure_ascii=False))
    if results["errors"] or results["after"]["silent"]:
        raise RuntimeError("草稿回放出现异常或空白，请核对逐句结果。")


async def run(out,drafts=False,realtime=False):
    cfg=Config.from_env()
    if not cfg.token:
        raise RuntimeError("请先配置 DeepSeek 凭据。")
    random.seed(2406)
    out.parent.mkdir(parents=True,exist_ok=True)
    rows=[]
    slots=asyncio.Semaphore(2)
    with tempfile.TemporaryDirectory() as directory:
        if drafts:
            return await check_drafts(cfg,directory,out)
        async def probe(i,label,mode):
            async with slots:
                profile=replace(cfg,db=Path(directory)/f"{mode}-{i}.db",test_controls=False)
                result=await scene(profile,label,mode,CASES[label],realtime=realtime)
                rows.append(result)
                result["quiet"]=label in QUIET
                out.write_text(json.dumps(dict(results=report(rows),runs=rows),ensure_ascii=False,indent=2),encoding="utf8")
                print(len(rows),mode,label,flush=True)
        await asyncio.gather(*(probe(i,label,mode) for i,label in enumerate(CASES) for mode in ("text","speech")))
    summary=report(rows)
    print(json.dumps(summary,ensure_ascii=False),flush=True)
    if summary["errors"] or summary["interruptions"]:
        raise RuntimeError("有云端错误或打扰了明确要求安静的对话，请检查结果。")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--drafts",action="store_true",help="只对固定的生硬原句做真实口语调整，逐句检查用意")
    parser.add_argument("--realtime",action="store_true",help="同时运行快反和主答，模拟确认快反播完，单独检查两段")
    opts=parser.parse_args()
    asyncio.run(run(opts.out,opts.drafts,opts.realtime))
