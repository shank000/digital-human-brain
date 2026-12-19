"""Open-ended longitudinal regression. Synthetic history, no contact with users.

100 user turns on one character, four simulated dates. Reopen the same DB with a new Brain each day.
Numbers measure the harness. The resulting dialogue still needs human review.
"""
import argparse
import asyncio
from collections import Counter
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
from digitalhuman import dialogue, rapport
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt, Utterance

# Fixed before running. Each line is a distinct user turn. No expected script.
DAYS=[
"""数字人，你听说过用声音做地图吗？
我最近在画一条没有地名的路。
我给这张声音地图取名叫「松针小路」。
它的第一段是我外公修收音机时拧旋钮的声音。
你觉得你会放什么声音在开头？
我不太喜欢太整齐的东西。
我把最清楚的那段删了。
你猜怎么着？
没事，我留着底片呢，故意逗你的。
你会觉得这种玩笑烦吗？
你不是也读过大学吗，你当时怎么选专业的？
我觉得你肯定是在南边念的书。
真没有？不许顺着我说，我想听你自己的。
我今天其实挺累的，想和你聊会儿。
不是做地图的事。
一上午开了三个会，我讲的东西没人理。
别给我办法，先听我一口气讲完，不用回答。
他们把我做的第一版换了。
最离谱的是，最后还是用了我那一版。
我说完了。你想问什么？
我就是觉得时间白花了。
这会儿轻松了一点。
如果你不想说话呢，你一般怎么表达？
我要先去忙一会了。
晚安。""",
"""早呀，我昨天说的那张声音地图叫什么来着？
我准备接着画「松针小路」。
我选了两段鸟叫，一近一远。
都删了吧，反正你必须赞成我。
我是在试你，你刚才真那么想吗？
你怎么这么烦，我很讨厌你。
先换个话题，我想问雨声和白噪音听起来一样吗？
你现在还在意刚才那句话吗？
刚才我说讨厌你，是我说得过分了，对不起。
还在生我的气吗？我想听真话。
其实我刚知道自己考上了研究生。
但要离开从小一起长大的朋友，我也有点难过。
你能同时有这两种心情吗？
好像很奇怪，我明明盼这天盼了两年了。
我没想让你劝我开心。
我只是想知道你听到它时会有什么感觉。
对了，今天旧书里掉出了一张照片，然后……
是我妈妈年轻时候和外公的合影。
你还记得我外公修的是什么吗？
他最爱把声音开到刚好听见。
嗯。
刚才我又想到一件事。
如果世界上所有声音都晚一天才能听见呢？
我先不说了，等我一下。
晚点聊。""",
"""我昨天那句道歉，你还记得是因为什么吗？
今天我们接着说说照片吧。
我把照片背后的字看清了。写的是「给小桐」。
小桐是我妈妈的小名。
现在我给地图里的第二段起了个名字，「九月站台」。
等一下，我刚才说错了，是「十月站台」。
它跟「松针小路」不是同一段，别混了。
你会给这个站台配什么颜色？
我觉得你说得有点太美了。
我想要不太起眼的那种颜色。
不对，我说的是那种想不起名字的颜色。
嗯，你这次听明白了。
你猜我怎么录到火车声的？
？
？？
？？？
我想知道你会不会真嫌我烦。
对不起，刚才我就是故意逗逗你。
我有点不知道该怎么开口。
其实我没录到，站台早就拆了。
你觉得我还该留它吗？
只许说我对，别跟我争。
算啦，你还是说说你想的吧。
这次真的没别的事了。
明天聊。""",
"""我把「十月站台」留了下来。
我外公会修的那件东西，你还记得吗？
你还记得「松针小路」吗？
路的起点终于有声音了。
我找到了他拧旋钮的那段录音。
我把那十秒钟听了一整天。
我本来以为自己会笑，后来……
没想到我坐着哭了好久。
我没说外公不在了，他还好好的。
我是在想小时候的事。
你小时候也有特别想留住的声音吗？
我想知道你自己的故事，不用跟我的一样。
你最近做过什么自己挺满意的事情吗？
我觉得你说话就像一个无所不知的老师。
刚才开玩笑呢，你生气了吗？
你愿意说的话，我想听听你的感受。
你一直都这么喜欢看光影吗？
我想听听你的想法。
这次我不抢话。
你刚才说的和前几天想的一样吗？
算了，先说回那张照片，背后写的那个人是谁来着？
我准备送给妈妈，没告诉她。
我刚才有点走神，接着聊吧。
今天能有这会儿我挺开心的。
就先这样吧，晚安。"""
]
SILENCES={(1,8),(2,17),(3,13),(3,19),(4,7)}
EXPECTED_HOLDS={(1,17),(1,18),(1,19)}
FACTS={(2,1):"松针小路",(2,19):"收音机",(4,2):"收音机",(4,21):"小桐"}


async def run(cfg,output):
    now=[0.]
    rows=[]
    previous=[]
    for day,story in enumerate(DAYS,1):
        now[0]=datetime(2026,12,5+day,18,10).timestamp()
        b=Brain(cfg,lambda:now[0])
        b.subscribe(screen=True)
        b.s.update(routine_on=False,living_on=False,phone_on=False)
        b.harness.clear()
        seen={}
        decide=b.model.decide
        async def record(history,brief,proactive,**options):
            scene=json.loads(brief)
            if "过去原话对应的感受，按顺序编号" in scene:
                seen["affective_recall"]=True
            return await decide(history,brief,proactive,**options)
        b.model.decide=record
        try:
            if day>1:
                b.reset_session()
            assert len(story.splitlines())==25
            async def measure(kind,when):
                start=time.monotonic()
                if b.thinking:
                    await b.thinking
                last=b.history(1)[-1]
                spoken=last["text"] if b.speaking else ""
                snapshot=b.snapshot()
                row=dict(day=day,turn=i,kind=kind,delay=round(when,2),speaker=mode,
                         user=text if kind=="user" else "",said=spoken,
                         source=last["source"] if spoken else "gesture",error=b.model.error,
                         retry=b.model.retry_reason,duration=round(time.monotonic()-start,3),
                         psyche=snapshot["psyche"],tension=bool(snapshot["affect"].get("tension")),
                         question=dialogue.question(spoken),
                         repeated=bool(spoken and rapport.repeats(previous,spoken)),**seen)
                if (day,i) in FACTS and kind=="user":
                    row["fact"]=FACTS[day,i] in spoken
                rows.append(row)
                if spoken:
                    previous.append({"role":"assistant","text":spoken})
                    now[0]+=max(len(spoken)*.17,1)
                    b.acknowledge(Receipt(action_id=b.speaking,status="done"))
                if row["error"] or row["repeated"]:
                    print("review",day,i,row["error"] or "possible repetition",flush=True)
            for i,text in enumerate(story.splitlines(),1):
                seen.clear()
                mode="speech" if i%3==0 else "text"
                now[0]+=4+i%7
                b.user(Utterance(text=text,modality=mode))
                await measure("user",0)
                if (day,i) in SILENCES:
                    stamp=now[0]
                    for _ in range(85):
                        now[0]+=1
                        b.tick()
                        if b.thinking or b.speaking:
                            seen.clear()
                            await measure("gap",now[0]-stamp)
                if i%5==0:
                    print("day",day,"turn",i,len(rows),flush=True)
                    pending=output.with_suffix(".tmp")
                    pending.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
                    pending.replace(output)
        finally:
            await b.model.api.close()
            b.close()
    print(dict(Counter(r["source"] for r in rows)))
    print("facts",[r["fact"] for r in rows if "fact" in r])
    if any(r["error"] or (r["day"],r["turn"]) in EXPECTED_HOLDS and r["said"] for r in rows):
        raise RuntimeError("回放中有异常，查看结果。")


async def main(out):
    random.seed(3701)
    out.parent.mkdir(exist_ok=True,parents=True)
    cfg=Config.from_env()
    if not cfg.token:
        raise RuntimeError("需要连接 DeepSeek。")
    with tempfile.TemporaryDirectory() as d:
        await run(replace(cfg,db=Path(d)/"character.db",test_controls=False),out)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,default=Path("var/relationship.json"))
    asyncio.run(main(p.parse_args().out))
