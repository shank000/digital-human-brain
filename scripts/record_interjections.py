"""Record only the published, non-personal lines with Qwen, into a new folder."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys

import av
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import qwen_voice as q, vocal_bank, voice

READINGS={
    "想词":("话说到嘴边在找词，声音放低，末尾轻轻悬住",.97),
    "回忆":("回忆旧事，慢半拍，像是跟自己嘀咕，尾音收轻",.95),
    "斟酌":("有点犹豫，先轻轻哼一声再接下去，尾音含一点笑",.96),
    "推敲":("想把事情理清，靠近身边的朋友轻声自言自语",1.02),
    "疑惑":("有一点没听明白，短促地扬一下，接着若有所思",.98),
    "犯困":("眼皮很沉，贴近、小声、慵懒，嘴唇像没张开，后几个字越来越轻",.89)
}


def trim(pcm):
    data=np.frombuffer(pcm,dtype="<i2")
    audible=np.flatnonzero(abs(data.astype(np.int32))>=315)
    if len(audible)<480:raise ValueError("试音过弱")
    start=max(0,int(audible[0])-.045*voice.RATE)
    end=min(len(data),int(audible[-1])+.12*voice.RATE)
    sound=data[int(start):int(end)].copy()
    if not .23*voice.RATE<=len(sound)<=3.6*voice.RATE:
        raise ValueError("音长不适合当前场合")
    n=144
    sound[:n]=(sound[:n]*np.linspace(0,1,n)).astype(np.int16)
    sound[-n:]=(sound[-n:]*np.linspace(1,0,n)).astype(np.int16)
    return sound.tobytes()


def write(folder,takes):
    index=[]
    for line,pcm in takes:
        index.append(dict(voice="lingxin",text=line,samples=len(pcm)//2,sha256=hashlib.sha256(pcm).hexdigest()))
    with av.open(str(folder/"inbetween.flac"),mode="w") as out:
        codec=out.add_stream("flac",rate=voice.RATE)
        codec.cctx.layout='mono'
        audio=av.AudioFrame.from_ndarray(np.frombuffer(b"".join(x for _,x in takes),dtype='<i2')[None,:],format="s16",layout="mono")
        audio.sample_rate=voice.RATE
        for pkt in codec.encode(audio):out.mux(pkt)
        for pkt in codec.encode(None):out.mux(pkt)
    (folder/"inbetween.json").write_text(json.dumps(index,ensure_ascii=False,indent=2)+"\n","utf8")


async def render(folder):
    account,_=q._load()
    account.check(())
    takes=[]
    folder.mkdir(exist_ok=False,parents=True)
    for context,lines in vocal_bank.INTERJECTIONS.items():
        style,pace=READINGS[context]
        for text in lines:
            guide="请用口语普通话，"+style+"。只说给的几个字，不加其他内容。"
            blocks=[part async for part in q.stream(account,"lingxin",guide,text,pace=pace)]
            pcm=trim(b''.join(blocks))
            print(context,text,round(len(pcm)/48000,2),flush=True)
            takes.append((text,pcm))
    write(folder,takes)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--render",type=Path,help="指定一个新目录。调用已配置的千问，只发送这组固定短音。")
    target=parser.parse_args().render
    if target:asyncio.run(render(target))
    else:print(vocal_bank.INTERJECTIONS)
