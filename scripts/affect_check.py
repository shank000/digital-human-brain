"""One source utterance, contrasting deliveries, plus spontaneous-style lines.
No microphone. Running this script incurs DeepSeek TTS / ASR usage."""
import argparse
import asyncio
from pathlib import Path
import sys
import json
import re

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import voice
import numpy as np
from digitalhuman.config import Config
from digitalhuman.cognition import Cognition
from digitalhuman.cloud import TemporaryFailure

LINE="原来你还记得啊。我以为你早就忘了。"
ORDER=["平静","欣喜","难过","惊讶","生气","慌张","不耐烦","亲近","害怕","担心","不安","疲倦","好奇","困惑"]
TURNS=[("好奇","喂，在不在呀？你忙什么呢？","忙什么"),("欣喜","真的呀？太好了！你最想先告诉谁？","太好"),
       ("生气","我不想再猜了，先停一下吧。","不想"),("慌张","哎，等一下……刚才那是什么声音？","什么声音"),
       ("害怕","等等……门那边，好像又响了一声。","又响"),("惊讶","啊？你把明天的雨寄到昨天了？","昨天"),
       ("难过","真替你高兴。可是……想到要分开，我也有点舍不得。","舍不得")]


def metrics(audio):
    """Descriptive only. Normalized autocorrelation over voiced frames; possible octave errors."""
    x=np.frombuffer(audio,dtype="<i2").astype(float)/32768
    pitch=[]
    for i in range(0,len(x)-1200,240):
        y=x[i:i+1200]
        if np.std(y)<.015:
            continue
        corr=np.fft.irfft(abs(np.fft.rfft((y-y.mean())*np.hanning(1200),n=2400))**2,n=2400)
        lag=int(np.argmax(corr[54:255]))+54
        if corr[lag]>.55*corr[0]:
            pitch.append(voice.RATE/lag)
    return dict(seconds=round(len(x)/voice.RATE,3),
                pitch_p10_to_p90_hz=np.percentile(pitch,[10,90]).round(1).tolist() if pitch else None,rms_dbfs=round(10*np.log10(np.mean(x*x)+1e-12),2),
                peak=round(float(np.max(abs(x))),3),
                approx_median_hz=round(float(np.median(pitch)),1) if pitch else None)


async def main(out):
    cfg=Config.from_env()
    out.mkdir(parents=True,exist_ok=True)
    model=Cognition(cfg)
    try:
        if not await model.check():
            raise RuntimeError(model.error or "请连接 DeepSeek")
        retries=[]
        async def verified(operation,label):
            # Only the test bench can discard an interrupted synthetic take
            # before auditioning it. The live player never restarts a sentence.
            try:
                return await operation()
            except TemporaryFailure as err:
                retries.append(dict(sample=label,error=str(err)))
                print("retry",retries[-1],flush=True)
                await asyncio.sleep(1.5)
                return await operation()
        async def sample(line):
            return [chunk async for chunk in model.api.speech(line,"stella")]
        parts=await verified(lambda:sample(LINE),"同句原声")
        async def original(clips):
            for chunk in clips:
                yield chunk

        results=dict(text=LINE,speaker="stella",intensity=.98,measurements=[],turns=[],retries=retries)
        words=lambda s:re.sub(r"\W","",s)
        (out/"原声.wav").write_bytes(voice.wav(b"".join(parts)))
        clips=[]
        for name in ORDER:
            pcm=b"".join([chunk async for chunk in voice.phrased(original(parts),name,.98,False,text=LINE)])
            data=voice.wav(pcm)
            check=await verified(lambda:model.api.transcribe(data),name+"转写")
            item=dict(mood=name,**metrics(pcm),asr=check,exact_words=words(check)==words(LINE))
            results["measurements"].append(item)
            print(item,flush=True)
            (out/(name+".wav")).write_bytes(data)
            clips.append(pcm)
        (out/"comparison.wav").write_bytes(voice.wav(bytes(18000).join(clips[:4])))
        (out/"second.wav").write_bytes(voice.wav(bytes(18000).join(clips[4:8])))
        (out/"contrast.wav").write_bytes(voice.wav(bytes(18000).join(clips[i] for i in (0,3,8))))
        scenes=[]
        for name,line,word in TURNS:
            packets=await verified(lambda:sample(line),name+"场景原声")
            pcm=b"".join([p async for p in voice.phrased(original(packets),name,.98,"舍不得" in line,
                                                        text=line,accent=line.index(word))])
            check=await verified(lambda:model.api.transcribe(voice.wav(pcm)),name+"场景转写")
            item=dict(mood=name,text=line,word=word,**metrics(pcm),asr=check,exact_words=words(check)==words(line))
            if not item["exact_words"]:
                item["raw_asr"]=await model.api.transcribe(voice.wav(b"".join(packets)))
            print(item,flush=True)
            results["turns"].append(item)
            (out/("场景-"+name+".wav")).write_bytes(voice.wav(pcm))
            scenes.append(pcm)
        (out/"scenes.wav").write_bytes(voice.wav(bytes(20000).join(scenes)))
        (out/"result.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
    finally:
        await model.api.close()


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,default=ROOT/'var'/'voices-check')
    asyncio.run(main(p.parse_args().output))
