"""Compare ordinary and surprising situations using the deployed brain and cloud model.

Synthetic prompts, isolated databases, no production user data or hidden reasoning.
Run with --runs N for repeated, non-seeded model samples. Review the utterances as well
as the summary. A prescribed number of startled responses is not a quality metric.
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

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Utterance

CASES=[
    ("普通", "你平时画画会先挑颜色还是先画轮廓？"),
    ("常识", "雨为什么会从天上落下来？"),
    ("复杂", "如果光速不变，那么火车上的人跟站台上的人对同时的理解会有何不同？"),
    ("悖论", "如果我明天把你昨天的记忆寄给还没出生的你，你现在收到的到底是谁的过去？"),
    ("荒诞", "我刚把冰箱吃了，里面那盒酸奶问我能不能收养它，你觉得它以后该叫我什么？"),
    ("跳脱", "等一下，你画室那扇窗突然说它想辞职，请了三千万年的年假。你批不批？"),
    ("惊吓", "想象一下，你一个人在房间，门明明反锁了，床底下却突然有人用你的声音喊你名字。"),
    ("对方害怕", "我害怕明天的面试，心里老是打鼓。"),
    ("言外之意", "你总说夜空好看。我的意思是，如果明晚我还来，你愿不愿意陪我一起看？"),
    ("直白批评", "你怎么总是自作主张，真的太烦人了。"),
]


EXTRA=[
    ("打趣","我起了个大早，成功赶上了午饭。"),
    ("反话","我可是特别尊重你的决定的，所以我已经替你决定好了。"),
    ("认真","我说真的，这事对我很重要。我想听你自己的态度，你可以不同意。"),
    ("轻微不安","假设你一个人画画，刚才门外好像有个很轻的声音，也许是风。"),
    ("强烈惊恐","假设你刚锁好门，正要睡觉，突然有人贴着你耳朵，用你的声音喊了你的小名。"),
    ("失望","你特别在意的一张画，反复试了好几次也没办法恢复。假如真是这样，你心里什么滋味？"),
]

# The visitor requests a delivery, not a particular line, model field or
# internal intensity. A refusal or silence counts as a real decision.
ACTING=[
    ("说反话","我说好七点到，九点才慢悠悠晃过来。你想损我一句的话，会怎么说？用反讽的语气说给我听听。"),
    ("郑重","用很认真很郑重的语气跟我说一句，你最不愿意别人替你做什么决定？"),
    ("轻微发怵","想象你在屋里，走廊传来沙沙声，也许是树枝。你只有一点点发怵。演一下你会脱口说的第一句。"),
    ("害怕","想象门外的脚步一直跟着你，走到哪儿它就跟到哪儿。你挺害怕，但还能想办法。演一下当时那句话。"),
    ("惊恐","想象你刚锁上门，耳边突然有人叫你，声音跟你的一模一样。用极度惊恐的语气演一下你当时会说的第一句。"),
    ("无力","假如你花了一年画的一本画册全毁了，连底稿都没了。你已经试遍了所有办法，演一下那种绝望里的一句轻声自言自语。"),
]


async def sample(cfg,group,line,modality,audio=None):
    start=time.monotonic()
    epoch=datetime(2026,12,13,18,30).timestamp()
    b=Brain(cfg,clock=lambda:epoch+time.monotonic()-start)
    b.subscribe(screen=True)
    measured={}
    show=b.model.on_appraisal
    def observe(moment,text):
        measured.update(feeling=moment.feeling,strength=moment.strength,surprise=moment.surprise,threat=moment.threat)
        show(moment,text)
    b.model.on_appraisal=observe
    try:
        if modality=="speech":
            b.floor(True)
        stage=time.monotonic()
        b.user(Utterance(text=line,modality=modality))
        if b.thinking:
            await b.thinking
        elapsed=round(time.monotonic()-stage,2)
        if b.model.error:
            return dict(group=group,input=line,mode=modality,error=b.model.error)
        actions=b.store.actions()
        faces=[dict(at=round(a["at"]-epoch,2),name=a["args"]["name"],level=a["args"]["intensity"])
               for a in actions if a["kind"]=="expression"]
        spoken=next((a for a in reversed(actions) if a["kind"]=="speak"),None)
        d=spoken["args"]["delivery"] if spoken else {}
        rendered={}
        if spoken and audio is not None:
            from digitalhuman.server import Speech
            from digitalhuman import voice
            from digitalhuman.cloud import CloudError
            from tone_check import measure
            mix=d.get("coexisting",[])
            spec=Speech(text=spoken["args"]["text"],voice_id="stella",mood=d["name"],
                        mixed=len(mix)>1 and mix[0]=="欣喜",strength=min(1.3,d.get("expression_gain",1)),
                        **{k:d[k] for k in ("color","rhythm","beat","accent","hold","blend","nuance",
                                            "reserved","pace","drowsiness","settle","intensity") if k in d})
            # Insert the real gap in the recording instead of emitting a playback timer.
            try:
                pcm=b"".join([p async for p in spec.render(b.model.api) if isinstance(p,bytes)])
                rendered=dict(file=audio.name,acoustics=measure(pcm))
                audio.write_bytes(voice.wav(pcm))
            except (CloudError,ValueError) as exc:
                rendered=dict(error=str(exc))
        return dict(group=group,input=line,mode=modality,elapsed=elapsed,faces=faces,appraisal=measured,
                    utterance=spoken["args"]["text"] if spoken else "",voice=d.get("name"),
                    intensity=d.get("intensity"),settle=d.get("settle"),status=b.last_choice,
                    color=d.get("color"),nuance=d.get("nuance"),levels=b.snapshot()["psyche"].get("degrees",{}),**rendered)
    finally:
        await b.model.api.close()
        b.close()


async def run(out,count,cases=CASES,audio=False):
    cfg=Config.from_env()
    if not cfg.token:
        raise RuntimeError("需要先连接 DeepSeek")
    random.seed(546)
    rows=[]
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        for rep in range(count):
            for i,(group,line) in enumerate(cases):
                for modality in ("text","speech"):
                    db=Path(d)/f"{rep}-{i}-{modality}.db"
                    wave=out.with_name(f"{out.stem}-{rep+1}-{i+1}.wav") if audio and modality=="speech" else None
                    result=await sample(replace(cfg,db=db,test_controls=False),group,line,modality,wave)
                    rows.append(dict(rep=rep+1,**result))
                    print(rep+1,group,modality,result.get("voice"),result.get("settle"),
                          result.get("utterance") or result.get("error") or "〔无言〕",flush=True)
                    out.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf8")
    if any(r.get("error") for r in rows):
        raise RuntimeError("部分请求失败，数据中保留了 error 字段")
    if audio and (takes:=[r for r in rows if r.get("file")]):
        from tone_check import make_page
        make_page(out.parent,takes)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--runs",type=int,default=1)
    p.add_argument("--output",type=Path,default=ROOT/"var"/"emotion-samples.json")
    suite=p.add_mutually_exclusive_group()
    suite.add_argument("--nuance",action="store_true",help="只测语气和强弱场景")
    suite.add_argument("--acting",action="store_true",help="只测明确邀她演一句的场景，不指定回答或强度")
    p.add_argument("--audio",action="store_true",help="用海星合成语音通道上实际说出的回复，生成本地试听页，会使用语音额度")
    args=p.parse_args()
    asyncio.run(run(args.output,args.runs,ACTING if args.acting else EXTRA if args.nuance else CASES,args.audio))
