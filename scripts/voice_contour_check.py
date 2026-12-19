"""Measure synthetic Mandarin on identical input PCM. Never reads conversations or opens a mic."""
import argparse
import asyncio
from pathlib import Path
import json
import re
import sys
import time

import numpy as np
import parselmouth as pm

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from digitalhuman.cloud import DeepSeek,CloudError
from digitalhuman.config import Config
from digitalhuman.server import Speech
from digitalhuman.voice import RATE,wav
from intonation_check import Capture

# (id, text, mood, explicit stress, delivery, scaled drowsiness)
CASES=[
    ("ask","你今天就要走？","疲倦","","",.85),
    ("tell","你今天就要走。","疲倦","","",.85),
    ("echo","明天就走？","困惑","","",.0),
    ("wh","你怎么还没睡？","担心","","",.12),
    ("particle","你是认真的吗？","困惑","","",0.),
    ("doubt","嗯？","困惑","","",0.),
    ("oh","哦，原来你也会啊。","欣喜","","打趣",0.),
    ("turn","啊？我还以为你明天才回来呢。","惊讶","","",0.),
    ("earlier","我说的是明天再去。","平静","明天","",0.),
    ("later","我说的是明天再去。","平静","再去","",0.),
    ("firm","我真的不想去了。","生气","","严肃",.2),
    ("thought","我本来想等你，后来又有点犹豫。","平静","","",.16),
    ("quiet","路上慢点，到家跟我说一声。","亲近","","",.4),
    ("number","下周三下午三点十五分。","平静","","",0.),
    ("double","明天？我怎么记得是周五啊？","困惑","","",0.),
    ("breath","好嘛，我再陪你待一会儿。","亲近","","",0.),
    ("plain","窗边那盆小花今天开了。","平静","","",0.),
    ("fixed","嗯，先不说了。","疲倦","","",.98),
    ("laugh","好啊你，居然还记得。","欣喜","","打趣",0.),
    ("flat","你今天就要走。","平静","","",0.),
]
def measure(pcm):
    x=np.frombuffer(pcm,"<i2").astype(float)/32768.
    f=pm.Sound(x,sampling_frequency=RATE).to_pitch(.006,80,560)
    hz=f.selected_array['frequency']
    voiced=hz>0
    pitch=12*np.log2(hz[voiced]/200)
    if len(pitch)<5:
        return {"duration":len(x)/RATE,"peak":float(abs(x).max()),"unvoiced":True}
    t=f.xs()[voiced]
    bins=np.array_split(np.arange(len(pitch)),min(12,len(pitch)))
    return {"duration":round(len(x)/RATE,3),"peak":round(float(abs(x).max()),4),
            "range":round(float(np.quantile(pitch,.94)-np.quantile(pitch,.06)),2),
            "late":round(float(np.median(pitch[t>t[-1]-.115])-np.median(pitch)),2),
            "contour":[round(float(np.median(pitch[v])),1) for v in bins]}


async def run(args):
    cfg=Config.from_env() if args.live else Config()
    api=DeepSeek(cfg.token,cfg.model_timeout)
    source=args.out/"source"
    folder=args.out/args.label
    for p in (source,folder):
        p.mkdir(parents=True,exist_ok=True)
    cap=Capture(api,source,not args.live)
    report={}
    try:
        for key,line,mood,focus,color,sleep in CASES:
            if args.only and key not in args.only.split(","):
                continue
            raw=b"".join([p async for p in cap.speech(line,args.voice)])
            req=Speech(text=line,voice_id=args.voice,intensity=.56,mood=mood,accent=line.index(focus) if focus else -1,
                       color=color,drowsiness=sleep,accent_width=len(focus))
            start=time.perf_counter()
            pcm=b"".join([p async for p in req.render(cap) if isinstance(p,bytes)])
            elapsed=round((time.perf_counter()-start)*1000,2)
            result=report[key]=dict(text=line,mode=mood,focus=focus,raw=measure(raw),processed=measure(pcm),ms=elapsed)
            (folder/(key+".wav")).write_bytes(wav(pcm))
            if args.asr:
                if not args.live:
                    raise SystemExit("Cloud ASR requires --live.")
                clean=lambda v: "".join(re.findall(r"[\u3400-\u9fff0-9a-zA-Z]",v))
                try:
                    result["asr"]=await api.transcribe(wav(pcm))
                    if clean(line)!=clean(result["asr"]):
                        result["control"]=await api.transcribe(wav(raw))
                except CloudError as exc:
                    result["exception"]=type(exc).__name__
            print(key,result["processed"],result.get("asr",""),flush=True)
            (folder/"metrics.json").write_text(json.dumps(report,ensure_ascii=False,indent=1),encoding="utf-8")
    finally:
        await api.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=Path("var/contours"))
    parser.add_argument("--live",action="store_true",help="request missing synthetic takes from DeepSeek")
    parser.add_argument("--asr",action="store_true",help="transcribe synthesized examples for comparison")
    parser.add_argument("--voice",choices=["stella","tide"],default="stella")
    parser.add_argument("--only",default="")
    parser.add_argument("--label",choices=["before","trial","after"],default="after")
    asyncio.run(run(parser.parse_args()))
