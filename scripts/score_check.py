"""Exhaustive singing smoke test. Render in memory; retain only aggregate acoustic diagnostics."""
import argparse
import asyncio
from pathlib import Path
import json
import sys
import time
from zipfile import ZipFile
import numpy as np
import pyworld as pw
from songbook import ROOT,verify
from digitalhuman import melody,scores,voice


async def check(item,mood):
    start=time.perf_counter()
    body=bytearray()
    async for x in melody.perform(None,item,"stella",mood):
        if not body:
            first=time.perf_counter()-start
        body.extend(x)
    sound=np.frombuffer(body,"<i2")/32768.
    f,t=pw.dio(sound,voice.RATE,f0_floor=86,f0_ceil=675,frame_period=10.)
    errors=[]
    notes=0
    at=0
    for phrase in melody.bars(item["steps"],"stella",mood):
        if isinstance(phrase,int):
            at+=phrase
            continue
        for n,d in phrase:
            if d>=130:
                notes+=1
                voiced=f[(t>(at+d*.28)/1000)&(t<(at+d*.76)/1000)&(f>0)]
                if len(voiced)>=3:
                    errors.append(abs(6900+1200*np.log2(np.median(voiced)/440)-100*n))
            at+=d
    if not errors or len(sound)!=24*at or not np.isfinite(sound).all():
        raise ValueError("没有可验证的基频，或时长未与曲谱对齐。")
    return dict(notes=notes,measured=len(errors),duration_ms=at,median_cents=round(float(np.median(errors)),2),
                pitch_ok=sum(int(e<=70) for e in errors),peak=round(float(abs(sound).max()),3),
                first_ms=round(1000*first,1))


async def main(opts):
    verify(scores.BUNDLE,False)
    entries=list(scores.EXCERPTS.values())
    metrics=[]
    with ZipFile(scores.BUNDLE) as corpus:
        def choices():
            yield from entries
            for key,(code,title,artist,sha) in scores.CATALOG.items():
                yield scores.extract(key,corpus.read(f"POP909/{code}/{code}.mid"))
        for j,item in enumerate(choices()):
            if opts.only and item["title"] not in opts.only and item["id"] not in opts.only:
                continue
            try:
                data=await check(item,opts.mood)
                usable=data["duration_ms"]>=5200 and data["median_cents"]<=55 and data["measured"]>=data["notes"]*.78
                metrics.append(dict(id=item["id"],ok=usable,**data))
            except Exception as exc:
                metrics.append(dict(id=item["id"],ok=False,error=type(exc).__name__,why=str(exc)[:80]))
            if not metrics[-1]["ok"] or len(metrics)%100==0:
                print(len(metrics),metrics[-1],flush=True)
            if len(metrics)%100==0:
                opts.out.write_text(json.dumps(metrics,ensure_ascii=False),encoding="utf8")
    opts.out.write_text(json.dumps(metrics,ensure_ascii=False,indent=1),encoding="utf8")
    print("完成",len(metrics),"首，符合时长与可测基频要求",sum(r["ok"] for r in metrics),
          "检测到中心音高的音",sum(r.get("measured",0) for r in metrics),
          "其中在目标音70音分内",sum(r.get("pitch_ok",0) for r in metrics),flush=True)
    if not metrics or not all(r["ok"] for r in metrics):
        raise RuntimeError("检查单曲记录，确认哪些片段需要重新分句。")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--only",nargs="*")
    p.add_argument("--mood",default="平静")
    p.add_argument("--out",type=Path,default=ROOT/"var"/"pitch.json")
    asyncio.run(main(p.parse_args()))
