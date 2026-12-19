"""Withhold a turn after an unfinished story or a request for space.

Synthetic people, real configured cloud API, isolated DB, simulated wall clock
and completed playback. No audio recording and no background posting.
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


CASES={
    "半句":["今天下了公交我往回看了一眼，没想到……"],
    "停在关键处":["数字人，我跟你讲一件事。","我在旧书里发现一张照片，翻到背面，然后"],
    "卖关子":["我想跟你玩个猜谜。","我已经猜到你会怎么选了，嘿嘿。你猜怎么着？"],
    "难开口":["有件事想跟你说，我就是不知道该怎么说。"],
    "想听她说":["你有没有想过，假如颜色也有声音呢？","有点意思，你接着讲。"],
    "先等等":["我有点事想跟你说。让我想想，先别催。"],
    "还没讲完":["我分几条说，等我说完再回答。","有个同事问了我一句话。"],
    "想静静":["今天有点不开心，我想安静一会，别追问。"],
    "告别":["刚才聊得挺开心的，今天就先这样吧，拜拜。"],
}
QUIET={"先等等","还没讲完","想静静","告别"}
RETURNS={"停在关键处":"刚才走开了一下。照片背面就是我外公的签名。"}

# No ellipsis and no direct request for a reminder. Identical openers with
# two explanations on return let us examine what is known before and after.
STORY=["数字人，我今天下班去了一趟以前念书的地方。","门卫居然还记得我。","临走的时候他递给我一样东西。"]
SUBTLE={
    "故意晾她":STORY,
    "临时走开":STORY,
    "等她好奇":["跟你说个好玩的。","今天有人跟我打了个赌。","才不告诉你我赌了什么呢，嘿嘿。"],
    "没说完的事":["刚下班，我今天见到他了。","三年没见，我以为他第一句会问我过得怎么样。","其实他第一句跟我说"],
    "观点没讲完":["你觉得一张画画完是什么感觉？","我好像跟你不太一样。","我觉得真正决定一张画完了的另有其人。"],
    "只想说一半":[*STORY,"这事儿就先说到这里吧，剩下的我不想细说。"],
    "等我讲完":[*STORY,"我把接下来的事分几条说完，你先别插话。"],
    "暂时忙":[*STORY,"我去接个电话，等我一下。"],
}
QUIET.update(("只想说一半","等我讲完","暂时忙"))
RETURNS.update({"故意晾她":"其实我没走，是故意晾着你，看你会不会好奇。他给我的是我的老校牌。",
                "临时走开":"刚才去拿个快递，没顾上回你。他给我的是我的老校牌。"})


async def scene(cfg,case,mode,lines,*,realtime=False):
    clock=[datetime(2026,12,13,18,10).timestamp()]
    b=Brain(cfg,lambda:clock[0])
    pulse=b.subscribe(screen=True)
    if realtime:b.voice_clients.add(pulse)
    b.s.update(phone_on=False,living_on=False,routine_on=False)
    out=[]
    current={}
    appraise=b.model.on_appraisal

    def track(moment,text):
        current.update(expectation=moment.continuation,bids=moment.bids,aims=moment.aims)
        appraise(moment,text)
    b.model.on_appraisal=track

    async def take(kind,elapsed):
        pending=b.thinking
        start=time.monotonic()
        opening={}
        if pending and realtime:
            while not pending.done():
                pulse.clear()
                if b.speaking and b.speaking==b.first_voice.action:
                    assert not opening
                    opening=dict(text=b.first_voice.line,feeling=b.first_voice.beat.feeling,
                                 surprise=b.first_voice.beat.surprise,seconds=round(time.monotonic()-start,2))
                    clock[0]+=max(.7,len(b.first_voice.line)*.18)
                    b.acknowledge(Receipt(action_id=b.speaking,status="done"))
                update=asyncio.create_task(pulse.wait())
                await asyncio.wait((pending,update),return_when=asyncio.FIRST_COMPLETED)
                if not update.done():update.cancel()
                await asyncio.gather(update,return_exceptions=True)
        if pending:
            await pending
        said=""
        source=""
        before=b.snapshot()
        shade={}
        recent=before["harness"]["recent"]
        edit=recent[0].get("edit","") if recent and pending else ""
        if kind=="silence":
            active=next((a for a in before["actions"] if a["id"]==b.speaking),None)
            delivery=active["args"].get("delivery",{}) if active else {}
            shade=dict(face=before["emotion"].get("shade"),spoken=delivery.get("shade"),
                       feelings=before["psyche"]["feelings"],wants=before["psyche"]["aims"],
                       tone=delivery.get("color"),cause=(b.rhythm.noticed or {}).get("kind"))
        if b.speaking:
            last=b.history(1)[0]
            said,source=last["text"],last["source"]
            clock[0]+=max(1.,len(said)*.18)
            b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        if realtime:
            current.update(first=opening,final=said,ready_s=round(time.monotonic()-start,2))
            if opening:
                source=source or "opening"
                said=opening["text"]+said
        out.append(dict(phase=kind,after=round(elapsed,2),source=source or "gesture",said=said,
            error=b.model.error,review=b.model.review_note,edit_error=recent[0].get("edit_error","") if recent and pending else "",edit=edit,choice=b.last_choice,wait=round((b.followup or {}).get("wait",0),1),
            feeling=before["emotion"]["name"],**shade,**current))
        current.clear()
    try:
        for line in lines:
            clock[0]+=3
            b.user(Utterance(text=line,modality=mode))
            await take("answer",0.)
        t=clock[0]
        for _ in range(95):
            clock[0]+=1
            b.tick()
            if b.speaking or b.thinking:
                await take("silence",clock[0]-t)
            if clock[0]-t>96:
                break
        if case in RETURNS:
            clock[0]+=2
            b.user(Utterance(text=RETURNS[case],modality=mode))
            await take("return",clock[0]-t)
        return dict(case=case,channel=mode,words=lines,reply=RETURNS.get(case),quiet=case in QUIET,events=out)
    finally:
        await b.model.api.close()
        b.close()


async def main(opts):
    cfg=Config.from_env()
    if not cfg.token:
        raise RuntimeError("需要连接 DeepSeek")
    random.seed(137)
    opts.out.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory() as d:
        sem=asyncio.Semaphore(2)
        rows=[]
        async def run(i,case,r):
            async with sem:
                result=await scene(replace(cfg,db=Path(d)/f"{i}-{r}.db",test_controls=False),
                                  case,"speech" if r%2 else "text",cases[case])
                rows.append(result)
                print(case,result["channel"],[(e["source"],e["after"]) for e in result["events"]],flush=True)
                opts.out.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
        cases=SUBTLE if opts.subtle else CASES
        await asyncio.gather(*(run(i,case,r) for r in range(opts.runs) for i,case in enumerate(cases)))
    if any(e["error"] or row["quiet"] and e["phase"]=="silence" and e["said"]
           for row in rows for e in row["events"]):
        raise RuntimeError("出现云端错误或打扰，应检查输出。")
    if any("门卫居然还记得我。" in row["words"] and row["events"][1]["source"] in ("memory","local")
           for row in rows):
        raise RuntimeError("叙述他人的记忆被当成了对数字人的提问。")
    for quiet in (False,True):
        group=[r for r in rows if r["quiet"]==quiet]
        lines=[[e for e in r["events"] if e["phase"]=="silence" and e["said"]] for r in group]
        print("明确暂停" if quiet else "仍有下文",len(group),"主动开口",sum(bool(x) for x in lines),
              "其中两次以上",sum(len(x)>1 for x in lines))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--subtle",action="store_true",help="No ellipses, two explanations on return, explicit requests to wait.")
    p.add_argument("--runs",type=int,default=2)
    p.add_argument("--out",type=Path,default=Path("var/interval.json"))
    asyncio.run(main(p.parse_args()))
