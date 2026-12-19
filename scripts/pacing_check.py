"""Audible, synthetic DeepSeek speech probes. No user recordings or chat history."""
import argparse
import asyncio
import json
from pathlib import Path
import re
import sys
import time
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.cloud import CloudError, DeepSeek
from digitalhuman.config import Config
from digitalhuman.server import Speech
from digitalhuman import voice

SCENES=[
    ("想词","嗯……怎么说呢，我是有点儿舍不得。","亲近","找词","怎么说","轻声","难过","嗯"),
    ("改口","我没生气……不对，是有一点儿。","不耐烦","","不对","不服","亲近","气"),
    ("惊喜","哇！你居然真的把它修好啦？","惊讶","","你居然","惊住","欣喜","哇"),
    ("想一会","有件事我没想明白……要是你，你会回去吗？","困惑","斟酌","要是你","试探","好奇","明白"),
    ("欲言又止","其实啊，我刚才想的是……我可能也会怕。","不安","斟酌","我可能","轻声","害怕","是"),
    ("沉思","嗯……要是再选一次，我想我会把那封信留下来。","不安","沉思","要是再","认真","亲近","嗯"),
    ("短问","啊？怎么了？","好奇","","怎么了","试探","担心","啊"),
    ("利落","走吧，趁现在还早。","欣喜","","","","",""),
    ("书写转读音","emmmmm……这个，我想再改一次。","困惑","找词","这个","试探","平静",""),
    ("拉长感叹","waaaaaaa！是你做的吗？","惊讶","","是你","惊住","好奇",""),
]


class Probe(DeepSeek):
    def reset(self):
        self.modes=[]
    async def vocal(self,text,voice):
        if (voice,text) in self.vocals:
            self.modes.append("short-cue")
        return await super().vocal(text,voice)
    async def speech_ws(self,*args,**kwargs):
        self.modes.append("ws")
        async for part in super().speech_ws(*args,**kwargs):
            yield part
    async def speech(self,*args,**kwargs):
        self.modes.append("http")
        async for part in super().speech(*args,**kwargs):
            yield part


def stats(data):
    import pyworld
    values=np.frombuffer(data,"<i2").astype(float)/32768.
    f0,_=pyworld.dio(values,voice.RATE,f0_floor=65,f0_ceil=570,frame_period=10)
    voiced=f0[f0>0]
    return {"duration":round(len(values)/voice.RATE,3),"peak":round(float(abs(values).max()),3),
            "voiced":round(len(voiced)/100,2),
            "pitch_percentiles":np.percentile(voiced,[10,50,90]).round(1).tolist() if len(voiced) else []}


async def run(options):
    options.output.mkdir(parents=True,exist_ok=True)
    results=[]
    combined=bytearray()
    api=Probe(Config.from_env().token)
    try:
        api.reset()
        await api.prepare_voice("stella")
        for name,line,mood,kind,after,color,settle,draw in SCENES:
            if options.only and name not in options.only:
                continue
            beat=voice.thought(line,after,settle,dict(name=mood,intensity=.76,color=color),
                               kind=kind,deliberate=kind=="沉思")
            spec=Speech(text=line,mood=mood,intensity=.76,beat=beat,color=color,
                        hold=line.index(draw)+len(draw)-1 if draw else -1)
            api.reset()
            body=bytearray()
            start=time.monotonic()
            row=dict(script=line,case=name,style=kind,beat=beat)
            try:
                async for frame in spec.render(api):
                    if isinstance(frame,dict):
                        row[frame["kind"]]=round(len(body)/(voice.RATE*2),4)
                    else:
                        row.setdefault("latency",round(time.monotonic()-start,3))
                        body.extend(frame)
                row["modes"]=api.modes[:]
                row.update(stats(body))
                if beat:
                    assert abs(row["resume"]-row["pause"]-beat["seconds"])<.001
                assert row["peak"]<.999 and row["voiced"]>.28
                (options.output/(name+".wav")).write_bytes(voice.wav(body))
                if not options.only and name in ("想词","改口","惊喜","想一会","欲言又止"):
                    combined.extend(body)
                    combined.extend(bytes(int(voice.RATE*1.35)//2*2))
                row["heard"]=await api.transcribe(voice.wav(body))
                clean=lambda s:re.sub("[^一-龥a-zA-Z0-9]","",s)
                row["match"]=clean(row["heard"])==clean(voice.spoken_form(line))
            except (CloudError,AssertionError) as error:
                row["error"]=str(error) or type(error).__name__
            print(row,flush=True)
            results.append(row)
            (options.output/"results.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf8")
        if combined:
            (options.output/"试听.wav").write_bytes(voice.wav(combined))
    finally:
        await api.close()
    if any(row.get("error") for row in results):
        raise RuntimeError("有试听场景未完成")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live",action="store_true",required=True)
    p.add_argument("--output",type=Path,default=ROOT/"var"/"pacing")
    p.add_argument("--only",nargs="*")
    asyncio.run(run(p.parse_args()))
