"""Sung turns. Keep a relative score, never a visitor's waveform, timbre or formants."""
import asyncio
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from .cloud import CloudError
from .voice import RATE

# Duration in ms, MIDI pitch (0 = rest). The first note is transposed with the phrase.
MAX_TIME=48_000
MAX_NOTES=96
PITCHES=(0,0,2,4,5,7,9,11)
NUMBERED=re.compile(r"(?:简谱|数字谱|音符)[：:\s]+\s*([0-7+－\-'.，,|/ \t\n]+)")
TITLE=re.compile(r"《([^《》\r\n]{1,34})》")
TEXT=re.compile(r"(?:歌词|填词|唱词|词是)[：:\s]*([\u3400-\u9fff，。？！、,.!?…～~ \t\n]{1,178})")
CJK=re.compile(r"[\u3400-\u9fff]")
TEACH=re.compile(r"(?<![给帮让要请听教跟])我(?:来|想|给你|先|再|现在|试着|亲自|会){0,3}哼(?:个|段|一|给|一下|两|几|首|点)|(?:听我|教你|我来教|学我).{0,7}(?:哼|唱|曲调|调子|旋律)|(?:你|请).{0,3}(?:跟着|学).{0,5}(?:我哼|我的调)")
BPM=re.compile(r"(?:速度|BPM)\s*[:：=]?\s*(\d{2,3})",re.I)
REST=0


def validate(steps):
    notes=[p for p,ms in steps if p]
    if len(notes)<3 or max(notes)-min(notes)<1 or sum(ms for p,ms in steps if p)<660:
        raise ValueError("没听出一段稳定的旋律。试着清哼三个以上有高低变化的音，先关掉伴奏。")
    if len(notes)>MAX_NOTES or sum(ms for _,ms in steps)>MAX_TIME:
        raise ValueError("这段旋律太长了。请分成每段 48 秒、96 个音以内。")
    if any(p and ms>3800 for p,ms in steps):
        raise ValueError("有单个音超过 3.8 秒，请分成两个延音。")
    if max(notes)-min(notes)>26:
        raise ValueError("音高跨度超过两个八度，可能同时有几个人或伴奏。请只留一个声部。")
    if not all(isinstance(p,int) and (30<=p<=95 or p==0) and 55<=ms<=48000 for p,ms in steps):
        raise ValueError("这段谱子的音高或时值超出了演唱范围。")
    return [list(item) for item in steps]


def notation(text):
    found=NUMBERED.search(text)
    if not found:
        return None
    speed=BPM.search(text)
    bpm=int(speed[1]) if speed else 115
    if not 40<=bpm<=200:
        raise ValueError("速度请用每分钟 40 到 200 拍。")
    units=found[1].strip().strip(",，")
    if not re.search(r"[1-7]",units):
        raise ValueError("请在简谱后写 1 到 7 的音符，0 表示休止。")
    steps=[]
    for symbol in units:
        if symbol.isdigit():
            p=int(symbol)
            steps.append([60+PITCHES[p] if p else 0,1.])
        elif symbol in ("-","－") and steps:
            steps[-1][1]+=1.
        elif symbol=="." and steps:
            steps[-1][1]+=0.5
        elif symbol=="/" and steps:
            steps[-1][1]/=2.
        elif symbol in ("'","+",",") and steps and steps[-1][0]:
            steps[-1][0]+=12 if symbol!="," else -12
    return validate([(p,round(60000*d/bpm)) for p,d in steps])


def from_audio(data):
    """One monophonic demonstration. Ignore short pitch flips and bridge consonants only."""
    import numpy as np
    import pyworld as pw
    from .perception import audio_input
    wave,_=audio_input(data,limit=MAX_TIME//1000)
    x=np.frombuffer(wave,dtype="<i2",offset=44)/32768.
    f,t=pw.dio(x,16000,f0_floor=75,f0_ceil=805,frame_period=10.)
    f=pw.stonemask(x,f,t,16000)
    rms=np.sqrt(np.mean(np.pad(x,(80,80))[:len(f)*160].reshape(-1,160)**2,axis=1))
    voiced=(f>76)&(f<790)&(rms>max(.0017,np.percentile(rms,94)*.068))
    if np.count_nonzero(voiced)<62 or voiced.mean()<.18:
        raise ValueError("发声太短或伴奏太响。请清哼几句，尽量不要同时说话。")
    midi=69+12*np.log2(np.maximum(1.,f)/440.)
    # Use a 90 ms median to keep vibrato from becoming a sequence of new notes.
    active=np.flatnonzero(voiced)
    curve=np.interp(t,t[voiced],midi[voiced])
    curve=np.median(np.lib.stride_tricks.sliding_window_view(np.pad(curve,(4,4),mode="edge"),9),axis=1)
    if np.percentile(np.abs(np.diff(curve[active])),75)>.58:
        raise ValueError("我分不清主旋律，试试不带伴奏的片段。")
    chunks=[a for a in np.split(active,np.flatnonzero(np.diff(active)>15)+1) if len(a)>=9]
    def segments(start,stop):
        i=start
        # Measure sustained changes. Keep repeated notes articulated at energy valleys.
        for j in range(start+10,stop-9):
            if j<i+11:
                continue
            a=curve[max(i,j-13):j]
            b=curve[j:j+10]
            p=float(np.median(a))
            q=float(np.median(b))
            gap=not voiced[j] and np.count_nonzero(~voiced[j:j+6])>=5
            strike=(rms[j]<min(rms[j-10:j-3].mean(),rms[j+3:j+10].mean())*.34 and rms[j]<=rms[j-3:j+4].min())
            if abs(p-q)>1.32 and abs(float(curve[j])-q)<abs(float(curve[j])-p) or gap or strike:
                yield i,j
                i=j
        yield i,stop
    raw=[]
    for group in chunks:
        for a,b in segments(int(group[0]),int(group[-1])+1):
            body=curve[a:b][voiced[a:b]]
            if len(body)<6:
                continue
            v=float(np.median(body))
            if len(body)<12 and np.ptp(body)>2.8:
                continue
            raw.append((a,b,v))
    if not raw or sum(b-a for a,b,v in raw)<.48*(active[-1]-active[0]):
        raise ValueError("没有辨出清楚的旋律。请用同一声部连续哼一小段。")
    # A singer need not be in concert pitch. Keep intervals, not an identifiable register.
    shift=63.-float(np.median([v for a,b,v in raw]))
    steps=[]
    prev=0
    for a,b,v in raw:
        if steps and a-prev>12:
            steps.append([0,(a-prev)*10])
        duration=(b-a)*10
        steps.append([round(v+shift),duration])
        prev=b
    return validate(steps)


def key(title,steps,lyrics=""):
    s=json.dumps([title,steps,lyrics],ensure_ascii=False)
    return "m-"+hashlib.sha256(s.encode()).hexdigest()[:13]


def song_info(steps,message,*,source):
    title=TITLE.search(message)
    text=TEXT.search(message)
    if text:
        line=re.split(r"[。！？\n](?:再|请|帮|能|你|想|就|唱|简谱|曲名|歌名|速度|歌词)",text[1])[0]
        words="".join(CJK.findall(line))
    else:
        words=""
    notes=[p for p,_ in steps if p]
    if words and len(words)!=len(notes):
        raise ValueError(f"这段旋律有 {len(notes)} 个音，歌词有 {len(words)} 个字。每音配一个字，也可以先只教旋律。")
    label=title[1].strip() if title else "刚学的调子"
    if not re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9·\- ]{1,34}",label):
        raise ValueError("请用简短的中英文歌名。")
    if not title:
        label+=" "+key("",steps)[-4:]
    return dict(id=key(label,steps,words),title=label,steps=steps,seconds=round(sum(ms for _,ms in steps)/1000,2),
                words=words,source=source)


class Book:
    """Only validated scores enter memory. Per-session studies are discarded on reset."""
    def __init__(self,store):
        self.db=store.db
        self.temporary={}

    def learn(self,info,at,retain):
        if retain:
            self.db.execute("INSERT OR IGNORE INTO song_memory(id,at,title,score) VALUES(?,?,?,?)",
                (info["id"],at,info["title"],json.dumps(info,ensure_ascii=False)))
        else:
            self.temporary[info["id"]]=info

    def list(self,retain):
        if not retain:
            return list(reversed(self.temporary.values()))
        return [json.loads(row[0]) for row in self.db.execute("SELECT score FROM song_memory ORDER BY at DESC,rowid DESC")]

    def entries(self,retain):
        options={}
        for item in self.list(retain):
            for hum in ([False,True] if item["words"] else [True]):
                song_id=("h-" if hum else "")+item["id"]
                label="轻哼" if hum else "带词片段" if item.get("evidence") else "填词演唱"
                track=dict(id=song_id,title=item["title"],kind="一起学的",version=label+" · "+item["source"],
                    seconds=item["seconds"],hum=hum,steps=item["steps"],words="" if hum else item["words"],
                    notes=[p for p,_ in item["steps"] if p],text="《"+item["title"]+"》 · "+label,engine="Sung-vowels" if hum else "DeepSeek-PSOLA")
                if item.get("evidence"):
                    track.update(artist=item["artist"],evidence=item["evidence"])
                    if not hum:
                        track.update(spans=item["spans"],breaks=item["breaks"])
                options[song_id]=track
        return options


@lru_cache(maxsize=2)
def _vowels(nasal=False):
    # Cloud DiffSinger performance of an open vowel. No stored prompts or listener audio.
    import av
    import numpy as np
    with av.open(str(Path(__file__).parent/"recordings"/("soft.flac" if nasal else "vowels.flac"))) as stream:
        values=np.concatenate([f.to_ndarray().ravel() for f in stream.decode(audio=0)])
        return values.astype(float)/32768.


def _humming(midi,color):
    """Pick a single legato run in a matching vocal register, never a sequence of clicks."""
    import numpy as np
    pcm=_vowels(color in ("closed","bright"))
    upper=[.143,.57,1.026,1.393,1.84,2.256,2.616,3.396]
    lower=[3.67,4.088,4.527,4.91,5.27,5.675,6.05,6.968]
    n=len(midi)
    def error(pair):
        marks,pitches=pair
        return min((float(np.mean((midi-pitches[i:i+n])**2)),i) for i in range(8-n))
    samples=[(upper,[60,60,67,67,69,69,67]),(lower,[65,65,64,64,62,62,60])]
    if color=="closed":
        samples=[([.108,.535,.973,1.344,1.795,2.225,2.588,3.405],[58,58,65,65,67,67,65])]
    elif color=="bright":
        samples=[([3.618,4.051,4.463,4.855,5.247,5.645,6.04,6.997],[63,63,62,62,60,60,58])]
    run=min(samples,key=error)
    _,i=error(run)
    times=np.array(run[0][i:i+n+1])
    return pcm[round(times[0]*RATE):round(times[-1]*RATE)],times-times[0],np.zeros(n)


def _vocalise(x,edges,onsets,midi,seconds,*,energy,swelling,prior,following,phase,releases=None,spans=None):
    """A continuous pitch and time tier for a phrase. Preserve consonants and breath."""
    import numpy as np
    from .prosody import _LOCK
    import parselmouth as pm
    from parselmouth.praat import call
    marks=np.r_[0,np.cumsum(seconds)]
    with _LOCK:
        # Praat caps overlap-add output at three times the input length. Reserve
        # zeroed workspace for sustained vowels, then cut at the notated end.
        required=round(marks[-1]*RATE)
        padding=max(0,round(required/2.94)-len(x))
        wave=pm.Sound(np.pad(x,(0,padding)),sampling_frequency=RATE)
        manipulation=call(wave,"To Manipulation",.006,79,690)
        tone=call(manipulation,"Extract pitch tier")
        timing=call(manipulation,"Extract duration tier")
        if call(tone,"Get number of points")<len(midi)*4:
            raise CloudError("这段原声缺少稳定的元音，请重唱。")
        points=call(call(tone,"Down to TableOfReal","Hertz"),"To Matrix").values
    times=points[:,0]
    knots=[]
    gains=[]
    # A melisma stretches one vowel over several notes. The consonant is
    # articulated once, pitch changes continue on the original score clock.
    holds=seconds if spans is None else np.add.reduceat(seconds,np.r_[0,np.cumsum(spans)[:-1]])
    for i,(size,target) in enumerate(zip(np.diff(edges),holds)):
        start=edges[i]
        head=min(size*.76,target*.64,max(.019,onsets[i]))
        stretch=target/size
        attack=1.+(stretch-1)*.065
        # Keep rests short when the following note is sustained.
        tail=min(.38*(size-head),.23*target,releases[i]) if releases is not None and stretch>1.25 else 0.
        release_rate=1.
        if spans is not None:
            # The provider sometimes starts a syllable on a consonant or
            # silence. Use the same pitch marks as PSOLA. Otherwise a short
            # first/last note in a melisma may fall entirely outside voicing.
            sequence=times[(times>=start)&(times<edges[i+1])]
            if len(sequence)<3:
                raise CloudError("这句里有一个字的元音不够清楚。")
            runs=np.split(sequence,np.flatnonzero(np.diff(sequence)>.026)+1)
            core=max(runs,key=len)
            first=sum(spans[:i])
            last=first+spans[i]-1
            head=min(size*.76,max(.009,core[0]-start+.004))
            tail=min(.78*(size-head),max(0.,edges[i+1]-core[-1]-.004))
            attack=min(1.06,attack,seconds[first]*.37/head)
            if tail:
                release_rate=min(1.,seconds[last]*.18/tail)
        if tail<.012:
            tail=0.
        hold=(target-head*attack-tail*release_rate)/(size-head-tail)
        knots.extend((start+.0001,start+head-.0001,start+head+.0001,edges[i+1]-tail-.0001))
        gains.extend((attack,attack,hold,hold))
        if tail:
            knots.extend((edges[i+1]-tail+.0001,edges[i+1]-.0001))
            gains.extend((release_rate,release_rate))
    knots=np.r_[0.,knots,edges[-1]]
    gains=np.r_[gains[0],gains,gains[-1]]
    stamps=np.r_[0,np.cumsum(np.diff(knots)*(.5*(gains[1:]+gains[:-1])))]
    with _LOCK:
        call(tone,"Remove points between",0.,len(x)/RATE)
        for t,v in zip(knots,gains):
            call(timing,"Add point",float(t),float(v))
        if padding:
            call(timing,"Add point",float(edges[-1]+.00001),1.)
        call([timing,manipulation],"Replace duration tier")
        z=np.interp(times,knots,stamps)
        index=np.minimum(np.searchsorted(marks[1:],z),len(midi)-1)
        u=z-marks[index]
        v=marks[index+1]-z
        target=midi[index]
        prev=np.r_[prior if prior else midi[0]-2.3,midi[:-1]][index]
        after=np.r_[midi[1:],following if following else midi[-1]-2.6][index]
        # Portamento and a small swell before vibrato. Preserve the source micro-prosody.
        pitch=target+np.clip((prev-target)*.55,-3.1,2.6)*np.exp(-((u+.014)/.063)**2)
        pitch+=np.clip((after-target)*.45,-2.12,2.64)*np.exp(-((v+.012)/.058)**2)
        pitch+=.245*np.exp(-((u-.122)/.056)**2)-.094*np.exp(-((v-.127)/.069)**2)
        pitch+=swelling*np.sin(2*np.pi*(5.13*z+.097*np.sin(z*7)+phase))*np.clip((u-.147)/.294,0,1)
        pitch+=.091*np.sin(z*12.4+phase)+.058*np.sin(z*7.18+.32)
        for i in range(len(midi)):
            section=index==i
            if not np.any(section):
                raise CloudError("有个音缺少声带振动，没有用朗读代替。")
        for t,f in zip(times,440*2.**((pitch-69)/12)):
            call(tone,"Add point",float(t),float(f))
        call([tone,manipulation],"Replace pitch tier")
        y=call(manipulation,"Get resynthesis (overlap-add)").values[0,:required].copy()
        if len(y)<required-36:
            raise CloudError("这句的延音意外缩短，已停止演唱。")
        if len(y)<required:
            y=np.pad(y,(0,required-len(y)))
    sec=np.arange(len(y))/RATE
    y*=np.minimum(1,sec/(.009 if prior else .029))*np.clip((sec[-1]-sec)/(.013 if following else min(.146,seconds[-1]*.41)),0,1)
    y*=1.-.125*np.exp(-((sec[:,None]-marks[None,:-1])/.032)**2).sum(1)
    y*=.95+.094*np.sin(sec*np.pi/marks[-1])
    level=float(np.std(y))
    if not np.isfinite(y).all() or level<.001:
        raise CloudError("这一小节没能合成可用的歌声。")
    return np.int16(np.tanh(y*min(4.,energy/level))*32767).tobytes()


def _lyrics(pcm,line,guide=None):
    n=len(line)
    import numpy as np
    import pyworld as pw
    from .song import _syllables
    samples=np.frombuffer(pcm,"<i2").astype(float)/32768.
    if len(samples)<RATE*.15 or len(samples)>RATE*20:
        raise CloudError("合成歌词的音频时长异常。")
    from .syllables import nuclei
    f,t=pw.dio(samples,RATE,f0_floor=68,f0_ceil=640)
    marked=nuclei(samples,RATE,t[f>0],line,guide=guide)
    if len(marked)==n:
        # Position each syllable on the measured vowel. Keep unvoiced onsets and
        # adjacent consonants short even when the note is sustained.
        active=np.flatnonzero(abs(samples)>max(.002,max(abs(samples))*.022))
        start=max(0,int(active[0])-.015*RATE) if len(active) else 0
        end=min(len(samples),round((marked[-1].after+.035)*RATE))
        start=min(round(start),round(marked[0].before*RATE))
        anchors=np.array([v.at for v in marked])
        cuts=np.r_[start/RATE,[m.after for m in marked[:-1]],end/RATE]
        ahead=[]
        releases=[]
        for i,center in enumerate(anchors):
            voiced=t[(f>0)&(t>=cuts[i])&(t<=center+.012)]
            end_voicing=t[(f>0)&(t>center-.012)&(t<cuts[i+1])]
            releases.append(max(0,cuts[i+1]-end_voicing[-1]-.008) if len(end_voicing) else 0.)
            begin=voiced[0] if len(voiced) else center-.038
            ahead.append(max(.014,begin-cuts[i]+.01))
        if min(np.diff(cuts))>.051:
            return samples[start:end],cuts-cuts[0],np.array(ahead),releases
    parts=list(_syllables(samples,n))
    boundaries=[0.]
    attacks=[]
    cleaned=[]
    for p in parts:
        f,t=pw.dio(p,RATE,f0_floor=68,f0_ceil=640)
        mask=np.where(f>0)[0]
        if len(mask)<6:
            raise CloudError("唱词里有一个字没发出声，可以换一个字再试。")
        p=p[:round((t[mask[-1]]+.035)*RATE)]
        env=np.maximum.accumulate(abs(p))
        offset=int(np.argmax(env>max(.0015,env[-1]*.022)))
        head=max(0,offset-round(.012*RATE))
        attacks.append(max(.018,t[mask[0]]-head/RATE))
        p=p[head:]
        p*=min(3.,.09/max(.001,np.std(p)))
        cleaned.append(p)
        boundaries.append(boundaries[-1]+len(p)/RATE)
    return np.concatenate(cleaned),np.array(boundaries),np.asarray(attacks),None


def _phrase(notes,pcm,dynamics,line="",color="open"):
    import numpy as np
    pitches,ms=np.array(notes,dtype=float).T
    inp=_lyrics(pcm,line) if line else _humming(pitches,color)
    body=_vocalise(*inp[:3],pitches,ms/1000,**dynamics,releases=inp[3] if line else None)
    if not line:
        # A rounded /m/ has less energy above the first formant. Shade the
        # transition into an open vowel without modulating the actual notes.
        y=np.frombuffer(body,dtype="<i2").astype(float)/32768.
        secs=np.arange(len(y))/RATE
        proximity=.5+.5*np.cos(4.*secs+dynamics["phase"])
        dark=np.convolve(y,np.hanning(19)/9.,"same")
        u=(.67 if color=="closed" else .28)*(.7+.3*proximity)
        y=(1-u)*y+u*dark
        y*=.935+.065*np.sin(secs*5.2-dynamics["phase"])+.042*np.sin(secs*11.43)
        return np.int16(np.clip(y,-.98,.98)*32767).tobytes()
    return body


def bars(steps,voice,mood,*,has_words=False,spans=(),breaks=()):
    """Keep relative pitch and meter across key changes, breaths and streamed chunks."""
    from statistics import median
    pitches=[p for p,d in steps if p]
    if not pitches:
        raise CloudError("曲谱里没有可唱的音。")
    center=62 if voice in ("stella","lingxin") else 52
    shift=min(center+13-max(pitches),max(center-14-min(pitches),round(center-median(pitches))))
    # Lift or lower whole phrases, never fold individual notes into a different octave.
    tempo=.961 if mood in ("好奇","欣喜","惊讶") else 1.043 if mood in ("难过","亲近","疲倦") else 1.
    group=[]
    syllable=remaining=0
    for p,ms in steps:
        if p:
            if spans and not remaining:
                if syllable>=len(spans) or not 1<=spans[syllable]<=6:
                    raise CloudError("唱词和旋律没有对齐。",422)
                remaining=spans[syllable]
                syllable+=1
            if remaining:remaining-=1
            shortest=167 if has_words and not spans else 83
            if ms>3800:
                raise CloudError("一个音超过 3.8 秒，请分成几个延音。",422)
            group.append((p+shift,max(shortest,round(ms*tempo))))
        if remaining:
            if not p:raise CloudError("延音中间有休止，唱词对不上。",422)
            continue
        if not p or syllable in breaks or len(group)>=7 or len(group)>=4 and sum(d for _,d in group)>3950:
            if group:
                yield group
                group=[]
            if not p:
                yield round(ms*tempo)
    if remaining or syllable!=len(spans):
        raise CloudError("唱词和旋律没有对齐。",422)
    if group:yield group


def sung_bars(item,voice,mood):
    """Both renderers must articulate a consonant only once per syllable."""
    words=item.get("words","")
    spans=item.get("spans",())
    cursor=0
    if spans and len(spans)!=len(words):
        raise CloudError("延音数与唱词不一致。",422)
    for part in bars(item["steps"],voice,mood,has_words=bool(words),spans=spans,breaks=item.get("breaks",())):
        if isinstance(part,int):
            yield part,"",()
            continue
        start=cursor
        if words:
            if spans:
                size=0
                while size<len(part) and cursor<len(spans):
                    size+=spans[cursor]
                    cursor+=1
                if size!=len(part):raise CloudError("延音与音符没有对齐。",422)
            else:
                cursor+=len(part)
        yield part,words[start:cursor],tuple(spans[start:cursor]) if spans else (1,)*(cursor-start)
    if cursor!=len(words):
        raise CloudError("唱词和旋律没有对齐。",422)


async def perform(api,item,voice,mood,*,cues=False,offset=0):
    """A score drives both the sound and the subtitles. Raw TTS never leaves this renderer."""
    words=item.get("words","")
    sections=list(sung_bars(item,voice,mood))
    pieces=[notes for notes,_,_ in sections]
    quiet=mood in ("难过","疲倦","亲近","担心")
    total=0
    plan=[]
    for i,(part,line,counts) in enumerate(sections):
        length=part if isinstance(part,int) else sum(ms for p,ms in part)
        begin=total
        total+=length
        if total>offset:
            plan.append((i,part,begin,length,line,counts))

    async def make(spec):
        i,part,begin,length,line,counts=spec
        if isinstance(part,int):
            return bytes(round(length*RATE/1000)*2)
        prior=pieces[i-1][-1][0] if i and isinstance(pieces[i-1],list) else None
        next_pitch=pieces[i+1][0][0] if i+1<len(pieces) and isinstance(pieces[i+1],list) else None
        dynamics=dict(energy=.083 if quiet else .098,swelling=.27 if quiet else .195,
                      prior=prior,following=next_pitch,phase=begin*.001)
        if not words:
            color=("bright" if mood in ("欣喜","好奇") and len(part)>=4 and i%3==1 else
                   "closed" if i%3!=1 else "open")
            return await asyncio.to_thread(_phrase,part,None,dynamics,"",color)
        if item.get("spans"):
            dynamics["spans"]=counts
        if len(line)!=len(counts) or sum(counts)!=len(part):
            raise CloudError("唱词的字数和音符不一致，停止演唱。",422)
        # Retry only a failed alignment, before emitting this phrase.
        for attempt,reading in enumerate((line,"、".join(line))):
            raw=b"".join([x async for x in api.speech(reading+"。",voice)])
            try:
                return await asyncio.to_thread(_phrase,part,raw,dynamics,line)
            except CloudError:
                if attempt or len(line)==1:
                    raise

    # Give the next phrase time to arrive while this one is heard; a breath
    # never occupies a network slot. Cancelling a turn cancels the lookahead.
    pending={}
    try:
        for j,spec in enumerate(plan):
            for k in range(j,len(plan)):
                if len(pending)>=2:
                    break
                if k not in pending and isinstance(plan[k][1],list):
                    pending[k]=asyncio.create_task(make(plan[k]))
            i,part,begin,length,line,counts=spec
            audio=await pending[j] if j in pending else await make(spec)
            pending.pop(j,None)
            if cues and isinstance(part,list):
                yield {"kind":"verse","title":item["title"],"line":line or "轻声哼唱"}
            skip=round(max(0,offset-begin)*RATE/1000)*2
            for k in range(skip,len(audio),12000):
                yield audio[k:k+12000]
    finally:
        for task in pending.values():
            if not task.done():
                task.cancel()
        await asyncio.gather(*pending.values(),return_exceptions=True)
