"""Cloud audio checks on synthetic lines. Does not use conversations or the microphone."""
import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from digitalhuman.cloud import DeepSeek, CloudError
from digitalhuman.config import Config
from digitalhuman.server import Speech
from digitalhuman.voice import RATE, wav, thought

# Intentionally include light endings, short turns, repairs, protected details
# and near-homophones. Each line also serves as an unmodified control.
SCENES=[
    ("松口气","我还以为，今天也见不到你了呢。","亲近","以为","今天","释然","先慢后快","今天也","欣喜"),
    ("改口","我刚才有点生气……不对，是有点委屈。","生气","气","委屈","不服","咬重","不对","难过"),
    ("撒娇","就五分钟嘛，再陪我待一会儿。","亲近","嘛","五分钟","轻声","先快后慢","",""),
    ("犹豫","嗯……我想想。要不，明天再去吧？","困惑","嗯","明天","试探","犹豫","我想想","平静"),
    ("打趣","你也有今天啊？谁让你老捉弄我！","欣喜","啊","捉弄","打趣","中间快","",""),
    ("惊住","啊？你再说一遍，刚才那声是你学的？","惊讶","啊","你学的","惊住","先慢后快","你再说","好奇"),
    ("不服","谁说我不敢了，我只是不干。","不耐烦","","不干","不服","咬重","",""),
    ("放轻","别动，好像有人在敲门。","害怕","好像","敲门","轻声","犹豫","",""),
    ("时间","是星期三下午三点十五分。","平静","","三点","认真","中间快","",""),
    ("很短","嗯？","好奇","嗯","","试探","","",""),
    ("利落","走吧。","平静","","","","","",""),
    ("迟疑","我……我其实挺想你的。","亲近","挺","想你","轻声","犹豫","我其实","亲近"),
]


def compact(text):
    return "".join(re.findall(r"[\u3400-\u9fff0-9A-Za-z]",text))


class Capture:
    """Save the remote inputs as received so tuning passes can use identical PCM."""
    def __init__(self,api,folder,offline):
        self.api=api
        self.folder=folder
        self.offline=offline

    async def speech(self,words,voice):
        import hashlib
        key=hashlib.sha256((voice+words).encode()).hexdigest()[:20]
        path=self.folder/(key+".pcm")
        if not path.exists():
            if self.offline:
                raise FileNotFoundError("没有缓存的合成片段，请先不带 --offline 运行。")
            data=b"".join([p async for p in self.api.speech(words,voice)])
            path.write_bytes(data)
        yield path.read_bytes()


async def run(out,offline=False,listen=False,voice="stella"):
    out.mkdir(parents=True,exist_ok=True)
    api=DeepSeek(Config.from_env().token)
    cache=Capture(api,out,offline)
    rows=[]
    try:
        for name,line,mood,draw,stress,color,rhythm,after,settle in SCENES:
            base=dict(text=line,voice_id=voice,mood=mood,intensity=.85,color=color,rhythm=rhythm,
                      hold=line.index(draw)+len(draw)-1 if draw else -1,
                      accent=line.index(stress) if stress else -1)
            beat=thought(line,after,settle,dict(name=mood,intensity=.85,color=color))
            req=Speech(**base,beat=beat)
            trace=[]
            track=bytearray()
            async for item in req.render(cache):
                if isinstance(item,dict):
                    trace.append(dict(cursor=round(len(track)/(2*RATE),3),**item))
                else:
                    track.extend(item)
            reference=b"".join([v async for v in cache.speech(line,voice)])
            pair=reference+bytes(RATE)+bytes(track)
            (out/f"{name}-对比.wav").write_bytes(wav(pair))
            (out/f"{name}.wav").write_bytes(wav(track))
            samples=np.frombuffer(track,dtype="<i2")
            summary=dict(case=name,script=line,seconds=round(len(samples)/RATE,3),cues=trace,
                         peak=int(abs(samples.astype(int)).max()),lengthened=draw)
            if listen and not offline:
                try:
                    heard=await api.transcribe(wav(track))
                    summary.update(heard=heard,match=compact(heard)==compact(line))
                    if not summary['match']:
                        summary['original']=await api.transcribe(wav(reference))
                except CloudError as error:
                    summary["error"]=str(error)
            print(name,summary["seconds"],summary.get("match",""),flush=True)
            rows.append(summary)
            (out/"results.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:
        await api.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,default=Path("var/intonation"))
    parser.add_argument("--voice",choices=["stella","tide"],default="stella")
    parser.add_argument("--offline",action="store_true")
    parser.add_argument("--listen",action="store_true",help="Also run DeepSeek ASR on the synthetic audio.")
    args=parser.parse_args()
    asyncio.run(run(args.output,args.offline,args.listen,args.voice))
