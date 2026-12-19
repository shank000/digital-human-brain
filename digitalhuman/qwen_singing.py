"""Qwen Realtime provides the voice. The selected score supplies pitch and time.

Only validated sung syllables leave the process. The catalogue labels, app
history, song names and the user's demonstration are not synthesis input.
"""
import asyncio
from contextlib import aclosing
from dataclasses import dataclass
import re

from . import melody, qwen_voice, song
from .cloud import CloudError
from .voice import RATE

# These two original takes predate the score index. Negative milliseconds
# denote rests, as in recordings/index.json. Each positive value consumes one
# pitch. A tie counts notes held on a single character, without repeating it.
ORIGINAL={
    "street":[-160,320,270,180,740,230,290,510,590,-370,390,220,410,660,230,340,290,480,840,-380],
    "evening":[-240,520,380,240,620,370,440,1150,-320,520,330,510,570,340,410,1420,-250],
}
TIES={
    "street":{0:(1,1,1,1,1,1,2),1:(1,1,1,1,1,1,3)},
    "birthday":{2:(1,1,1,1,1,2)},
    "farewell":{0:(1,2,1),2:(1,2,1,2,1),3:(1,2,1,1,1,1,1),4:(1,2,1,1,1),
                6:(1,2,1),7:(2,2,2,2,1),8:(1,1,1,2,1,1,1),9:(1,2,1,1,1)},
}
READINGS={"发如雪":"fa4 ru2 xue3","长亭":"chang2 ting2","长街":"chang2 jie1","海之角":"hai3 zhi1 jiao3",
          "零落":"ling2 luo4","快乐":"kuai4 le4","两只":"liang3 zhi1","一只":"yi4 zhi1"}


@dataclass(frozen=True)
class Phrase:
    start:int
    notes:tuple
    line:str
    spans:tuple

    @property
    def ms(self):
        return sum(d for _,d in self.notes)


def _catalogue(item):
    key="street" if item["id"]=="street-q" else item["id"]
    pitches=item["notes"]
    if item.get("onsets"):
        # These recordings have display labels instead of singable text.
        starts=[round(t*1000) for t in item["onsets"]]
        end=round(item["seconds"]*1000)
        lengths=[(b-a) for a,b in zip(starts,starts[1:]+[end])]
        if starts[0]:yield starts[0]
        pos=0
        for i,cue in enumerate(item["cues"]):
            until=round(item["cues"][i+1]["at"]*1000) if i+1<len(item["cues"]) else end
            last=sum(at<until for at in starts)
            line="" if item.get("hum") or key=="snow" and i else "".join(song.HAN.findall(cue["line"]))
            rest=until-starts[last-1]-672 if key.startswith("snow") and not i else 0
            lengths[last-1]-=rest
            group=tuple(zip(pitches[pos:last],lengths[pos:last]))
            if key=="snow" and not i:
                # The long first vowel in the second half needs its own fresh
                # onset, not the end of the preceding sustained syllable.
                yield group[:4],line[:4],(1,)*4
                yield group[4:],line[4:],(1,)*5
            else:
                yield group,line,(1,)*len(line)
            if rest:yield rest
            pos=last
        return
    durations=item.get("durations") or ORIGINAL.get(key)
    if not durations:
        raise CloudError("这份录音还没有可供千问演唱的逐音时值。",422)
    words="".join(song.HAN.findall(item["text"]))
    pos=char=bar=0
    notes=[]
    for duration in [*durations,0]:
        if duration>0:
            if pos>=len(pitches):
                raise CloudError("清唱谱缺少音高。",422)
            notes.append((pitches[pos],duration))
            pos+=1
            continue
        if notes:
            counts=TIES.get(key,{}).get(bar,(1,)*len(notes))
            if sum(counts)!=len(notes):
                raise CloudError("清唱谱的连音没有对齐。",422)
            cursor=0
            # Split a long line on its repeated musical figure.
            width=len(counts) if len(counts)<=8 else 6
            for n in range(0,len(counts),width):
                group=counts[n:n+width]
                yield tuple(notes[cursor:cursor+sum(group)]),words[char:char+len(group)],group
                cursor+=sum(group)
                char+=len(group)
            bar+=1
            notes=[]
        if duration<0:yield -duration
    if pos!=len(pitches) or char!=len(words):
        raise CloudError("这份清唱谱的字数和音符没有对齐。",422)


def _learned(item,mood):
    for notes,line,counts in melody.sung_bars(item,qwen_voice.DEFAULT,mood):
        if isinstance(notes,int):
            yield notes
        else:
            yield tuple(notes),line,counts


def arrange(item,mood):
    time=0
    plan=[]
    for bar in (_learned(item,mood) if item.get("steps") else _catalogue(item)):
        if isinstance(bar,int):
            time+=bar
            continue
        notes,line,counts=bar
        if (not notes or len(line)!=len(counts) or line and sum(counts)!=len(notes)
                or any(not 28<=p<=100 or not 60<=ms<=3800 for p,ms in notes)
                or not re.fullmatch(r"[\u3400-\u9fff]{0,12}",line)):
            raise CloudError("清唱谱缺少对应的音符、唱词或时值。",422)
        part=Phrase(time,notes,line,counts)
        plan.append(part)
        time+=part.ms
    if not plan or time>60000:
        raise CloudError("这段清唱的时长不合适，请把谱分开。",422)
    return plan,time


def sketch(text,notes,mood):
    words="".join(song.HAN.findall(text))
    if len(words)!=len(notes) or not song.lyrics(text):
        raise CloudError("没有与原词对应的旋律。",422)
    from math import log2
    steps=[]
    for hz,duration,breath in song.notes(notes,"stella",mood):
        steps.append((round(69+12*log2(hz/440)),round(duration*1000)))
        if breath:steps.append((0,145))
    return dict(title="即兴小曲",words=words,steps=steps)


def centers(words,line):
    """Convert the provider's Han and hot-fix initial/final tokens to soft time hints."""
    hints=[]
    start=None
    for w in words:
        if not isinstance(w,dict):return None
        a,b,text=w.get("begin_time"),w.get("end_time"),w.get("text")
        if (type(a)!=int or type(b)!=int or not 0<=a<b<=20000 or not isinstance(text,str)):
            return None
        if start is None:start=a
        chars=song.HAN.findall(text)
        finals=[ph for ph in re.findall(r"\[([^]]+)]",text) if re.search("[aeiouüāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ]",ph)]
        count=len(chars)+len(finals)
        if not count:continue
        hints.extend((start+(i+.54)*(b-start)/count)/1000 for i in range(count))
        start=None
    return hints if len(hints)==len(line) and all(b>a for a,b in zip(hints,hints[1:])) else None


def _hum(raw,notes):
    """Find a stable voiced nucleus in this performance's own humming take."""
    import numpy as np
    import pyworld as pw
    voice=np.frombuffer(raw,"<i2").astype(float)/32768.
    if len(voice)<RATE*.12:
        raise CloudError("千问没有返回可用的哼声。")
    f,t=pw.dio(voice,RATE,f0_floor=96,f0_ceil=630)
    voiced=np.flatnonzero(f>0)
    run=max(np.split(voiced,np.flatnonzero(np.diff(voiced)>2)+1),key=len)
    if len(run)<24:raise CloudError("这次哼声没有稳定的元音，未播放。")
    start=round((t[run[0]]+.008)*RATE)
    end=round((t[run[-1]]-.008)*RATE)
    x=voice[start:end].copy()
    # For a long phrase, cross-fade a periodic continuation rather than
    # stretching a brief attack all the way across several pitch changes.
    hop=round(RATE/np.median(f[run]))
    width=hop*3
    goal=round(RATE*max(len(notes)*.09,sum(d for p,d in notes)/2900))
    if len(x)<goal and len(x)>width*3:
        repeat=x[len(x)//5:4*len(x)//5]
        blend=np.sin(np.linspace(0,np.pi/2,width))**2
        while len(x)<goal:
            seam=x[-width:]
            overlap=np.lib.stride_tricks.sliding_window_view(repeat[:width+hop*2],width)
            pos=int(np.argmax(overlap@seam/(np.linalg.norm(overlap,axis=1)+1e-8)))
            x[-width:]=seam*(1-blend)+repeat[pos:pos+width]*blend
            x=np.concatenate((x,repeat[pos+width:]))
    return x,np.array([0.,len(x)/RATE]),np.array([.012]),None


def render(part,raw,hints,quiet,prior,following):
    import numpy as np
    x,cuts,onsets,releases=(melody._lyrics(raw,part.line,guide=hints) if part.line else _hum(raw,part.notes))
    midi,duration=np.asarray(part.notes,dtype=float).T
    pcm=melody._vocalise(x,cuts,onsets,midi,duration/1000,energy=.077 if quiet else .092,
                  swelling=.21 if quiet else .17,phase=part.start/1000,prior=prior,following=following,
                  releases=releases,spans=part.spans or (len(midi),))
    # A rendered length alone does not establish that the retained vowels
    # actually followed the pitches. Check the middle of sustained notes.
    import pyworld as pw
    pitch,t=pw.dio(np.frombuffer(pcm,"<i2").astype(float)/32768.,RATE,f0_floor=76,f0_ceil=740)
    start=0
    for key,ms in part.notes:
        if ms>=240:
            voiced=pitch[(t>=(start+.25*ms)/1000)&(t<=(start+.86*ms)/1000)&(pitch>0)]
            if len(voiced)<4 or abs(69+12*np.log2(np.median(voiced)/440)-key)>2.5:
                raise CloudError("清唱时有个长音没有稳在谱上，已停下。")
        start+=ms
    return pcm


async def take(account,speaker,line,quiet,*,clear=False):
    if line:
        text=line+"。"
        pronunciation=[{k:v} for k,v in READINGS.items() if k in line]
        instruction=("用轻柔的普通话女声，连贯而清晰，字头短，韵母稍长，声音平稳。"
                     if quiet else "普通话，清亮自然，元音饱满，咬字清楚，字与字连贯，像在练声。")
        if clear:
            instruction="自然清晰的普通话，放慢一点读准每个字，不要加字。"
    else:
        text="嗯——。"
        pronunciation=[{"嗯":"en1"}]
        instruction="轻轻哼出一个平稳的长音，闭口鼻音，气息保持两秒。"
    marks=[]
    raw=bytearray()
    async with aclosing(qwen_voice.stream(account,speaker,instruction,text,pace=.91 if clear else .98,
                                           pronunciation=pronunciation,song_marks=marks)) as upstream:
        async for chunk in upstream:
            raw.extend(chunk)
            if len(raw)>RATE*2*20:
                raise CloudError("千问返回的这一小节过长，无法对齐。")
    if len(raw)<.12*RATE*2 or len(raw)%2 or not any(raw):
        raise CloudError("千问没有返回这句可用的原声。")
    return bytes(raw),centers(marks,line)


async def perform(client,speaker,item,mood,*,cues=False,offset=0,active=None):
    """Acquire one phrase ahead. No cache of submitted lyrics survives the performance."""
    account=client.account
    plan,total=arrange(item,mood)
    if offset<0 or offset>=total or offset>=plan[-1].start+plan[-1].ms:
        raise CloudError("这段演唱已到结尾，可以从头听。",409)
    quiet=mood in ("难过","亲近","疲倦","担心","不安")
    def check():
        if client.account is not account or active and not active():
            raise CloudError("本轮演唱已结束。",409)
    pending={}
    async def make(i):
        check()
        part=plan[i]
        end=part.start+part.ms
        prior=plan[i-1].notes[-1][0] if i and plan[i-1].start+plan[i-1].ms==part.start else None
        following=plan[i+1].notes[0][0] if i+1<len(plan) and plan[i+1].start==end else None
        for attempt in range(2):
            key=part.line,attempt
            if key not in takes:
                takes[key]=asyncio.create_task(take(account,speaker,part.line,quiet,clear=bool(attempt)))
            raw,guide=await takes[key]
            check()
            try:
                return await asyncio.to_thread(render,part,raw,guide,quiet,prior,following)
            except CloudError:
                # Only a failed acoustic fit can request another take, before
                # its first byte. Network/provider errors do not change singers.
                if attempt:raise
    takes={}
    position=offset
    begin=next(i for i,p in enumerate(plan) if p.start+p.ms>offset)
    try:
        for i in range(begin,len(plan)):
            for n in range(i,min(i+2,len(plan))):
                if n not in pending:
                    pending[n]=asyncio.create_task(make(n))
            part=plan[i]
            body=await pending[i]
            pending.pop(i)
            check()
            if part.start>position:
                yield bytes((part.start-position)*RATE//1000*2)
            if cues:
                yield dict(kind="verse",title=item["title"],line=part.line or "轻声哼唱")
            skip=max(0,position-part.start)*RATE//1000*2
            for j in range(skip,len(body),12000):
                check()
                yield body[j:j+12000]
            position=part.start+part.ms
        if position<total:
            yield bytes((total-position)*RATE//1000*2)
        check()
        client.verified=True
    finally:
        for task in (*pending.values(),*takes.values()):
            if not task.done():
                task.cancel()
        await asyncio.gather(*pending.values(),*takes.values(),return_exceptions=True)
