"""Paired voice measurements. Same remote PCM per pair, no microphone or user data."""
import argparse
import asyncio
import json
from pathlib import Path
import re
import statistics
import sys
from unittest.mock import patch

import numpy as np
import pyworld

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import voice,cloud
from digitalhuman.config import Config
from digitalhuman.server import Speech

CASES=[("亲近","嗯……我还在听呢。"),("欣喜","刚才那个，我记得呀。"),
       ("疲倦","我再眯一会儿。"),("好奇","好啊，那就再来一遍。"),
       ("不耐烦","这次你怎么不喊我了？"),("平静","唔，我有点儿困了。")]


class PairedAudio:
    def __init__(self,remote):
        self.remote=remote
        self.cache={}

    async def speech(self,words,voice_id):
        key=(voice_id,words)
        if key not in self.cache:
            self.cache[key]=b"".join([piece async for piece in self.remote.speech(words,voice_id)])
        yield self.cache[key]


def upper_band_peak(x):
    """Peak RMS above 10 kHz in 10 ms windows, relative to full scale."""
    frames=x[:len(x)//240*240].reshape(-1,240)
    window=np.hanning(240)
    spectrum=np.abs(np.fft.rfft(frames*window,axis=-1))**2
    power=(2*spectrum[:,100:-1].sum(axis=1)+spectrum[:,-1])/(240*(window**2).sum())
    return round(float(10*np.log10(max(1e-12,power.max()))),2)


def stats(pcm):
    x=np.frombuffer(pcm,"<i2").astype(float)/32768.
    pitch,_=pyworld.dio(x,24000,f0_floor=75,f0_ceil=645)
    pitch=pitch[pitch>0]
    y=x[:len(x)//480*480].reshape(-1,480)
    y=y[np.std(y,axis=1)>.006]
    if not len(pitch) or not len(y):
        raise ValueError("没有可测的有声帧")
    energy=np.square(np.abs(np.fft.rfft(y*np.hanning(y.shape[-1]),axis=-1))).sum(0)
    return dict(seconds=round(len(x)/24000,3),f0=round(float(np.median(pitch)),2),
                loudness=round(20*np.log10(float(np.std(y))),2),
                high=round(10*np.log10(float(np.sum(energy[60:])/np.sum(energy[2:60]))),2),
                peak=round(float(np.max(abs(x))),3))


def summary(rows):
    pairs=list(zip(rows[::2],rows[1::2],strict=True))
    def delta(key,percent=False):
        return round(statistics.median((b[key]/a[key]-1)*100 if percent else b[key]-a[key] for a,b in pairs),2)
    def clean(line):
        return re.sub(r"\W","",line)
    matched=sum(clean(d["text"])==clean(d.get("recognized","")) for _,d in pairs)
    return dict(pairs=len(pairs),duration_pct=delta("seconds",True),f0_pct=delta("f0",True),
                active_rms_delta_db=delta("loudness"),high_ratio_delta_db=delta("high"),
                asr_exact=matched,peak=max(v["peak"] for v in rows))


async def run(folder):
    api=cloud.DeepSeek(Config.from_env().token)
    if not api.configured:
        raise RuntimeError("请连接 DeepSeek 后再评估语音")
    folder.mkdir(parents=True,exist_ok=True)
    paired=PairedAudio(api)
    rows=[]
    try:
        for i,(mood,text) in enumerate(CASES):
            for label,amount in (("awake",0),("night",.98)):
                params=dict(name=mood,intensity=.61,drowsiness=amount)
                request=Speech(text=text,mood=mood,intensity=.61,drowsiness=amount,
                               beat=voice.thought(text,"","",params))
                # Measure the very same samples either side of the de-esser. Re-running
                # overlap-add would introduce variation in the unvoiced consonants.
                levels=[]
                soften=voice.prosody.soften_sibilants
                def monitor(x,rate):
                    y=soften(x,rate)
                    levels.append((upper_band_peak(x),upper_band_peak(y)))
                    return y
                with patch.object(voice.prosody,"soften_sibilants",monitor):
                    pcm=b"".join([piece async for piece in voice.express(request,paired) if isinstance(piece,bytes)])
                audio=voice.wav(pcm)
                name=str(i)+"-"+label
                (folder/(name+".wav")).write_bytes(audio)
                row=dict(id=name,mood=mood,text=text,**stats(pcm),
                         before_upper_dbfs=max(a for a,_ in levels),after_upper_dbfs=max(b for _,b in levels))
                if label=="night":
                    try:
                        row["recognized"]=(await api.transcribe(audio))[:45]
                    except cloud.CloudError as exc:
                        row["error"]=str(exc)
                rows.append(row)
                print(name,flush=True)
        result=summary(rows)
        print(result,flush=True)
        (folder/"pairs.json").write_text(json.dumps(dict(metrics=result,clips=rows),ensure_ascii=False,indent=2),encoding="utf8")
        if result["duration_pct"]<=0 or result["f0_pct"]>=0 or result["active_rms_delta_db"]>=0 or result["peak"]>=1:
            raise RuntimeError("困意的时长、音高或电平没有达到预设方向，请复听。")
    finally:
        await api.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",required=True)
    parser.add_argument("--out",type=Path,required=True)
    asyncio.run(run(parser.parse_args().out))
