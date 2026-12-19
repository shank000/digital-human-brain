"""Compare a single cloud take per phrase, before/after, with playback-clock checks."""
import argparse
import asyncio
import json
from pathlib import Path

from tone_check import Config, DeepSeek, Speech, Take, make_page, measure, np, voice
from intonation_check import compact

CASES=[
    ("琢磨","我觉得爱一个人多少得有点偏心。","亲近","轻声","先慢后快",["我觉得","爱一个人"],"偏心","觉得"),
    ("改口","我本来想说算了，可一看见你我又有点不甘心。","难过","试探","犹豫",["我本来","一看见你"],"不甘心","算了"),
    ("认真","我没答应你，别替我拿主意。","生气","严肃","一字一顿",[],"没答应",""),
    ("玩笑","哎呀，我这点出息，连只猫都哄不好。","欣喜","打趣","中间快",["我这点","连只猫"],"出息","呀")]


def pauses(pcm):
    x=np.frombuffer(pcm,dtype="<i2").astype(float)
    step=voice.RATE//100
    p=np.sqrt(np.mean(x[:len(x)//step*step].reshape(-1,step)**2,axis=1))
    loc=np.flatnonzero(p>max(100,p.max()*.026))
    return [int((d-1)*10) for d in np.diff(loc) if d>=7]


async def compare(out,listen,repeat):
    out.mkdir(parents=True,exist_ok=True)
    api=DeepSeek(Config.from_env().token)
    report=[]
    rows=[]
    try:
        for i,(name,line,mood,color,rhythm,breaks,focus,hold) in enumerate(CASES):
            raw=out/f"{i+1}-原声.wav"
            if repeat and raw.exists():
                import wave
                with wave.open(str(raw)) as wf:
                    assert wf.getframerate()==voice.RATE
                    source=wf.readframes(wf.getnframes())
            else:
                phrased=line[0]+"，"+line[1]+"，"+line[2:] if voice.marked_opening(line,rhythm) else line
                source=b"".join([p async for p in voice.speaking(api,phrased,"stella")])
                raw.write_bytes(voice.wav(source))
            speech=Speech(text=line,mood=mood,intensity=.84,color=color,rhythm=rhythm,
                    accent=line.index(focus),hold=line.index(hold)+len(hold)-1 if hold else -1,
                    rests=[line.index(a)+len(a) for a in breaks],timing=True,cues=True)
            data=bytearray()
            marks=[]
            async for packet in speech.render(Take(source)):
                if isinstance(packet,bytes):
                    marks.extend((len(data)//2+at,end) for at,end in getattr(packet,"marks",()))
                    data.extend(packet)
            assert all(a[0]<b[0] and a[1]<b[1] for a,b in zip(marks,marks[1:])),marks
            assert all(0<at<=len(data)//2 and 0<end<len(line) for at,end in marks)
            for mode,pcm in [("原声",source),("调整",bytes(data))]:
                path=out/f"{i+1}-{mode}.wav"
                path.write_bytes(voice.wav(pcm))
                rows.append(dict(file=path.name,input=line,utterance=mood+" · "+color+" · "+rhythm,group=name+" · "+mode))
                info=dict(scene=name,mode=mode,**measure(pcm),pauses=pauses(pcm))
                if mode=="调整":
                    info["marks"]=[[round(t/voice.RATE,3),end] for t,end in marks]
                if listen:
                    heard=await api.transcribe(path.read_bytes())
                    info.update(heard=heard,match=compact(heard)==compact(line))
                report.append(info)
                print(name,mode,info.get("match"),info.get("heard"),info["seconds"],info["pauses"],len(info.get("marks",())),flush=True)
                (out/"results.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    finally:
        await api.close()
    make_page(out,rows)
    path=out/"情境试听.html"
    path.write_text(path.read_text("utf8").replace("听听她怎么回","同一句话，听两次").replace(
        "每段对话独立开始。浅绿是给她的话，米白是数字人自己说的。点一段听她的声音。","每组来自同一次云端合成。先听原声，再听加上停顿、重音和情绪的版本。").replace(
        "虚构情境 · 语音输入使用文字模拟，回复和语气由数字人生成。仅收录有发声的轮次。","固定测试句 · 原声与调整版均来自 DeepSeek 海星。速度、停顿和情绪参数用于比较。"),encoding="utf8")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--live",action="store_true",required=True)
    cli.add_argument("--asr",action="store_true")
    cli.add_argument("--repeat",action="store_true")
    cli.add_argument("--out",required=True,type=Path)
    args=cli.parse_args()
    asyncio.run(compare(args.out,args.asr,args.repeat))
