"""Verify the three original SoulX performances locally. --render starts a new cloud audition."""
import argparse
import asyncio
import hashlib
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import av
import numpy as np
import pyworld

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import qwen_singing,qwen_voice,song,voice
from digitalhuman.cloud import CloudError
from digitalhuman.config import Config


GUIDE="风吹来一点桂花香，月亮摇摇晃晃。"
REFERENCE="feng1 chui1 lai2 yi4 dian3 gui4 hua1 xiang1 yue4 liang4 yao2 yao2 huang4 huang4"
ORIGINALS={
    "moon":("yue4 liang4 luo4 jin4 cha2 bei1 li3 feng1 chui1 bei1 kou3 qi3 lian2 yi1",
            "0c3bc7479945442bcf0d9703a59f010022e1b283dde04493da661a0529dc9bc1"),
    "street-q":("chang2 jie1 de5 deng1 hai2 mei2 shui4 feng1 ba3 wan3 xia2 qing1 qing1 chui1",
                "8d6526e7fc926b2ca7f1908f6015e52d5fbdb7e1a6215551f671e736d2611bdb")}
NAMES=("moon","moon-air","street-q")
SEED=314718


def pitch(pcm):
    samples=np.frombuffer(pcm,"<i2").astype(float)/32768.
    f,t=pyworld.dio(samples,voice.RATE,f0_floor=86,f0_ceil=720)
    return pyworld.stonemask(samples,f,t,voice.RATE),t


def inspect_take(name,pcm):
    parts,total=qwen_singing.arrange(song.TAKES[name],"平静")
    f,t=pitch(pcm)
    misses=[]
    errors=[]
    for p in parts:
        start=p.start
        for key,ms in p.notes:
            window=(t>=(start+ms*.25)/1000)&(t<=(start+ms*.86)/1000)
            voiced=f[window&(f>0)]
            if len(voiced)<4:
                misses.append(start)
            else:
                errors.append(abs(round(1200*math.log2(float(np.median(voiced))/440.)+100*(69-key))))
            start+=ms
    count=len(misses)+len(errors)
    return dict(track=name,ms=round(len(pcm)*500/voice.RATE),planned_ms=total,notes=count,
                within_semitone=sum(e<=100 for e in errors),undetected_ms=misses,
                median_error_cents=float(np.median(errors)) if errors else None)


def metadata(events):
    ms=round(sum(e[0] for e in events)*1000)
    return dict(index="vocal_0_"+str(ms),language="Mandarin",time=[0,ms],
        duration=" ".join(f"{e[0]:.2f}" for e in events),
        text=" ".join(e[1] or "<SP>" for e in events),
        phoneme=" ".join("zh_"+e[2] if e[2] else "<SP>" for e in events),
        note_pitch=" ".join(str(e[3]) for e in events),note_type=" ".join(str(e[4]) for e in events))


def shape(events):
    durations=[e[0] for e in events]
    midis=[e[3] for e in events]
    ends=np.cumsum(durations)
    f0=[]
    for t in np.arange(0,round(sum(durations)*1000),20)/1000:
        i=min(np.searchsorted(ends,t,side="right"),len(events)-1)
        k=midis[i]
        if not k:
            f0.append(0.)
            continue
        u=t-ends[i]+durations[i]
        v=ends[i]-t
        prev=midis[i-1] if i else 0
        nxt=midis[i+1] if i+1<len(midis) else 0
        a=np.clip((prev-k)*.66,-3.1,3.2) if prev else -1.87
        b=np.clip((nxt-k)*.32,-1.58,1.52) if nxt else -1.32
        drift=.21*math.sin(math.tau*(t*1.22+i*.12))+.13*math.sin(math.tau*t*2.9)
        vibrato=.36*math.sin(math.tau*(t*5.35+.06*math.sin(7*t)))*np.clip((u-.14)/.29,0,1)
        tone=k+a*math.exp(-u/.066)+b*math.exp(-v/.065)+.36*math.exp(-((u-.14)/.078)**2)+drift+vibrato
        f0.append(440*2**((tone-69)/12))
    return f0


def score(name):
    # Do not accept a conversation, learned tune, uploaded song or path.
    if name not in NAMES:raise ValueError("仅支持随附的两首原创作品。")
    phonemes,expected=ORIGINALS["moon" if name=="moon-air" else name]
    parts,total=qwen_singing.arrange(song.TAKES[name],"平静")
    pron=iter(phonemes.split())
    at=0
    events=[]
    for p in parts:
        if p.start>at:events.append(((p.start-at)/1000,"","",0,1))
        raw=iter(p.notes)
        for char,n in zip(p.line,p.spans,strict=True):
            syllable=next(pron)
            for j in range(n):
                midi,ms=next(raw)
                events.append((ms/1000,char,syllable,midi,3 if j else 2))
        at=p.start+p.ms
    if total>at:events.append(((total-at)/1000,"","",0,1))
    row=metadata(events)
    encoded=json.dumps({k:row[k] for k in ("text","phoneme","duration","note_pitch","note_type")},
                       ensure_ascii=False,sort_keys=True).encode()
    if hashlib.sha256(encoded).hexdigest()!=expected:raise ValueError("原创谱词发生变化，未发送。")
    f0=shape(events)
    row["f0"]=" ".join(f"{f:.2f}" for f in f0)
    hz=np.repeat(f0,round(.02*voice.RATE))
    carrier=np.sin(math.tau*np.cumsum(hz)/voice.RATE)*.07*(hz>0)
    return row,voice.wav(np.int16(carrier*32767).tobytes())


async def reference():
    client=qwen_voice.Realtime(enabled=True)
    client.account.check((Config.from_env().token,))
    marks=[]
    pcm=b"".join([frame async for frame in qwen_voice.stream(client.account,qwen_voice.DEFAULT,
        "温柔明亮，像在微笑着轻声哼着歌，气息连贯，句尾稍微拉长。",GUIDE,pace=.91,song_marks=marks)])
    if not voice.RATE<len(pcm)<=voice.RATE*24:raise ValueError("参照音频长度异常。")
    f,t=pitch(pcm)
    events=[]
    last=0
    for w,syllable,char in zip(marks,REFERENCE.split(),song.HAN.findall(GUIDE),strict=True):
        start=w["begin_time"]/1000
        end=w["end_time"]/1000
        if "".join(song.HAN.findall(w["text"]))!=char or end<=start:raise ValueError("参照字音错位。")
        if start-last>=.02:events.append((round(start-last,2),"","",0,1))
        samples=f[(t>=start)&(t<end)&(f>80)]
        if len(samples)<3:raise ValueError("参照音节缺少音高，未送到歌声服务。")
        midi=round(69+12*math.log2(float(np.median(samples))/440.))
        events.append((round(end-start,2),char,syllable,midi,2))
        last=end
    gap=len(pcm)/(2*voice.RATE)-last
    if gap>=.02:events.append((round(gap,2),"","",0,1))
    row=metadata(events)
    duration=row["time"][1]
    line=np.interp(np.arange(0,duration,20),np.linspace(0,duration,len(f)),f)
    row["f0"]=" ".join(f"{v:.1f}" for v in line)
    return row,voice.wav(pcm)


def render(name):
    try:
        from gradio_client import Client,handle_file
    except ImportError:
        raise SystemExit("在线试唱需要可选依赖 gradio_client==2.7.2。日常使用与离线检验不需要它。") from None
    plan,guide=score(name)
    ref,sample=asyncio.run(reference())
    with TemporaryDirectory(prefix="digitalhuman-svs-") as temp:
        base=Path(temp)
        paths=[]
        for key,blob in (("reference.wav",sample),("score.wav",guide),("reference.json",ref),("score.json",plan)):
            path=base/key
            path.write_bytes(blob if isinstance(blob,bytes) else json.dumps([blob],ensure_ascii=False).encode())
            paths.append(handle_file(str(path)))
        client=Client("https://soul-ailab-soulx-singer.hf.space",token=False,verbose=False,
                      download_files=base/"result",max_workers=3,analytics_enabled=False,httpx_kwargs={"timeout":140})
        job=None
        try:
            job=client.submit(*paths,"melody" if name=="moon-air" else "score",False,0,SEED,
                              "Mandarin","Mandarin",False,False,api_name="/synthesis_function")
            result=job.result(timeout=170)
            file=Path(result[0]).resolve()
            if not file.is_relative_to((base/"result").resolve()) or not 1024<file.stat().st_size<4_000_000:
                raise ValueError("试唱文件未通过检查。")
            with av.open(str(file),format="wav") as stream:
                fmt=av.AudioResampler(format="s16",layout="mono",rate=voice.RATE)
                pcm=bytearray()
                for frame in stream.decode(audio=0):
                    for out in fmt.resample(frame):pcm.extend(out.to_ndarray().tobytes())
                    if len(pcm)>voice.RATE*28:raise ValueError("云端试唱过长。")
                for out in fmt.resample(None):pcm.extend(out.to_ndarray().tobytes())
                return bytes(pcm)
        finally:
            if job is not None and not job.done():job.cancel()
            client.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render",choices=NAMES,help="将固定千问合成试音和指定原创谱词送到 SoulX 官方演示，可能留存。")
    args=parser.parse_args()
    if args.render:
        try:
            pcm=render(args.render)
        except CloudError as exc:raise SystemExit(str(exc)) from None
        except Exception as exc:
            detail="演示算力额度暂不可用" if "quota" in str(exc).lower() else type(exc).__name__
            raise SystemExit("试唱未完成，现有曲库未修改。请核对官方演示是否可用。"+detail) from None
        if len(pcm)<voice.RATE:raise SystemExit("试唱没有完整音频，现有曲库未修改。")
        path=ROOT/"var"/"rehearsals"
        path.mkdir(parents=True,exist_ok=True)
        wav=voice.wav(pcm)
        dest=path/(args.render+"-"+hashlib.sha256(wav).hexdigest()[:16]+".wav")
        if not dest.exists():dest.write_bytes(wav)
        print(dest,inspect_take(args.render,pcm))
    else:
        for name in NAMES:
            score(name)
            report=inspect_take(name,song._decode(name))
            print(json.dumps(report,ensure_ascii=False))
            if report["notes"]!=report["within_semitone"] or abs(report["ms"]-report["planned_ms"])>50:
                raise SystemExit("已有试唱与基准不符，请核对音频和谱面。")


if __name__=="__main__":main()
