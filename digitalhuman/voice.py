"""Shared PCM framing and playback cues, plus delivery for DeepSeek voices."""
import asyncio
import math
from contextlib import aclosing
import re
import wave
from io import BytesIO
from . import intonation, prosody

RATE = 24000
VOICES = {"stella": "海星", "tide": "暗潮"}
RATES = {"平静": 1., "亲近": .992, "欣喜": 1.022, "好奇": 1.012, "担心": .983, "难过": .978,
         "困惑": 1., "不耐烦": 1.018, "生气": 1.012, "惊讶": 1.02, "慌张": 1.02, "害怕": .97, "不安": .99, "疲倦": .982}


def wav(pcm, rate=RATE):
    stream = BytesIO()
    with wave.open(stream, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm)
    return stream.getvalue()

# Tempo, pitch (semitones), onset contrast, gain dB, high shelf dB.
# Artistic targets, not population measurements. Keep Mandarin syllable contours intact.
DELIVERY = {
    "平静": (1., 0., 0., 0., 0.),
    "欣喜": (1.095, 1.09, .74, 1.12, 2.6),
    "亲近": (.973, .29, .41, -.7, -.4),
    "好奇": (1.033, .45, .65, .15, 1.25),
    "担心": (.925, .05, .48, -1.55, -1.55),
    "难过": (.884, -.93, -.58, -2.35, -3.05),
    "困惑": (.954, .29, -.58, -.31, .28),
    "不耐烦": (1.076, -.48, .8, .55, 1.62),
    "生气": (1.055, .11, 1.28, 1.52, 2.16),
    "惊讶": (.956, .53, 2.51, .72, 2.85),
    "慌张": (1.096, .91, 1.82, .38, 1.38),
    "害怕": (.91, .24, .66, -2.2, -1.37),
    "不安": (.956, .15, .54, -1.3, -.9),
    "疲倦": (.873, -.87, -.39, -2.0, -2.35),
}


# Pause scale, focal lift, phrase ending, final gain. Approximate speech groups are
# inferred from actual quiet regions. These are not word timestamps or phonemes.
SHAPE = {
    "平静":  (.93, .78, -.54, -.95),
    "亲近":  (1.04, 1.17, -.85, -2.1),
    "欣喜":  (.70, 1.50, -.34, -.48),
    "好奇":  (.84, 1.34, .47, -.32),
    "担心":  (1.17, .95, -.7, -2.32),
    "难过":  (1.34, .76, -1.32, -3.2),
    "困惑":  (1.12, 1.14, .84, -.54),
    "不耐烦": (.64, 1.52, -1.33, -.85),
    "生气":  (.78, 1.62, -1.52, .25),
    "惊讶":  (.90, 1.46, .56, -.32),
    "慌张":  (.69, 1.76, .21, -1.45),
    "害怕":  (1.28, .98, -.24, -2.66),
    "不安":  (1.14, .79, -.28, -1.85),
    "疲倦":  (1.24, .63, -1.02, -2.61),
}
STEP = RATE//100  # a 10 ms energy frame
WORD = re.compile(r"[\u3400-\u9fff]|[A-Za-z0-9]+")


class TimedPCM(bytes):
    """PCM with (sample, character) end offsets on the rendered playback clock."""
    def __new__(cls,pcm,marks):
        data=super().__new__(cls,pcm)
        data.marks=marks
        return data


def _phrases(samples,landmarks):
    """Open only an existing low-energy valley. Never cut a voiced syllable."""
    import numpy as np
    out=[]
    head=shift=0
    marks=[]
    fade=round(RATE*.005)
    for end,safe,offset,rest in landmarks:
        if rest>.025:
            left=max(head+fade,end-round(RATE*.042))
            right=min(len(samples)-fade,end+round(RATE*.032),safe)
            if right-left>fade*3:
                local=samples[left:right]
                rms=np.sqrt(np.convolve(local**2,np.ones(fade*2)/(fade*2),mode="valid"))
                cut=left+fade+int(np.argmin(rms))
                # Limit both the level at the splice and the total quiet interval.
                low=min(.009,.029*float(abs(samples).max()))
                # A 5–10 ms closure inside a consonant is not a phrase
                # boundary. Count only the connected valley around the cut.
                peak=int(np.argmin(rms))
                above=np.flatnonzero(rms>=low)
                lo=above[above<peak]
                hi=above[above>peak]
                silence=(int(hi[0]) if len(hi) else len(rms))-(int(lo[-1])+1 if len(lo) else 0)
                pad=round(RATE*min(.235,rest))-silence
                if pad>RATE*.025 and silence>=RATE*.035 and rms.min()<low:
                    block=samples[head:cut]
                    block[-fade:]*=np.linspace(1.,0.,fade)
                    samples[cut:cut+fade]*=np.linspace(0.,1.,fade)
                    out.extend([block,np.zeros(pad)])
                    marks.append((cut+shift,offset))
                    shift+=pad
                    head=cut
                    continue
        marks.append((safe+shift,offset))
    return (np.concatenate([*out,samples[head:]]) if out else samples),marks


class Phrasing:
    def __init__(self,text,mood,intensity,mixed,accent=-1,strength=1.,settle="",rhythm="",color="",hold=-1,blend=None,reserved=0.,pace=1.,drowsiness=0.,nuance=None,rests=(),accent_width=0):
        self.rhythm=rhythm
        self.color=color
        self.nuance={k:max(0.,min(1.,v)) for k,v in (nuance or {}).items() if k in ("alarm","control","hollow","depth","force") and math.isfinite(v)}
        self.mood=mood
        self.settle=settle if settle in DELIVERY else ""
        self.w=max(0.,min(1.,intensity))**.62
        self.scale=min(1.3,max(0.,strength))
        self.speaking_rate=min(1.13,max(.87,pace))
        self.sleep=min(1.,max(0.,drowsiness))*min(1.,self.scale**.6)
        self.mixed=mixed
        self.text=text
        self.accent=accent
        self.accent_width=accent_width
        self.focused=False
        self.hold=hold
        self.blend={k:float(v) for k,v in (blend or {}).items() if k in DELIVERY and 0<v<=1}
        self.restraint=min(1.,max(0.,reserved))
        self.index=0
        self.offset=0
        self.last=mood
        self.syllable=.201
        self.buffer=b""
        self.rests=rests
        self.marks=[]

    def _words(self,duration,final):
        """Use punctuation as a prior. Never split voiced audio at a guessed word."""
        rest=self.text[self.offset:]
        words=list(WORD.finditer(rest))
        expected=max(1,round(duration/self.syllable))
        stops=[i for i in range(1,len(words)) if re.search(r"[，,、。!！?？；;：:…]",rest[words[i-1].end():words[i].start()])]
        if not self.offset and marked_opening(self.text,self.rhythm):
            stops[:0]=[1,2]
        if final or not words or (not stops and len(words)<=expected*1.65+1):
            n=len(words)
        elif stops and abs((pick:=min(stops,key=lambda i:abs(i-expected)))-expected)<=max(2,expected*.48):
            n=pick
            self.syllable=.68*self.syllable+.32*min(.26,max(.14,duration/n))
        elif len(words)<=expected*1.28+1:
            n=len(words)
        else:
            n=min(expected,len(words))
        end=words[n].start() if n<len(words) else len(rest)
        line=rest[:end]
        pos=self.accent-self.offset
        self.offset+=end
        self.plan=intonation.phrase(line,pos,self.accent_width,self.color)
        pos=self.plan.start
        self.focused=pos>=0
        centre=.58+.42*(self.plan.stop-pos-1)
        focus=(len(WORD.findall(line[:pos]))+centre)/max(n,1) if self.focused else .5
        return line,max(.08,min(.92,focus))

    def _delivery(self,mood):
        original=DELIVERY[mood]
        if not self.blend:
            return original
        total=sum(self.blend.values())
        # Keep consonants and lexical tones intelligible. Mix control parameters
        # of one voice, never stack several waveforms or switch speakers.
        weight=min(.46,.39*total)*(1 if not self.index else .79)
        return tuple(v+weight*sum((DELIVERY[k][i]-v)*w for k,w in self.blend.items())/total
                     for i,v in enumerate(original))

    def _curve(self,seconds,mood,focus,line):
        """Slow movement around local lexical tones. Anchor, release and question are independent."""
        import numpy as np
        _,pitch,lift,db,_=self._delivery(mood)
        _,accent,end,tail=SHAPE[mood]
        u=np.linspace(0,1,max(18,round(seconds*100)))
        t=u*seconds
        w=self.w
        expressive=(.52+.48*w)*self.scale
        # A question opens the range near the point of interest. A wh-question
        # and a firm boundary need not climb on the very last syllable.
        question=bool(re.search("[?？]",line))
        wh=bool(re.search("什么|怎么|谁|哪|为什么|多少|几[个时点]",line))
        if question:
            end=max(end,.24 if wh else 1.34)
        elif re.search("[…]$",line):
            end-=.37
        if mood=="生气":
            pitch=.38 if not self.index else -.52
            end=-1.75
        elif mood=="欣喜" and self.index:
            pitch+=.41 if not question else .12
        elif mood=="难过" and self.index:
            pitch-=.37
        if not self.focused:
            accent=0.
        if mood in ("担心","难过","亲近","疲倦") and not question:
            accent*=.79
        span=min(.27,max(.094,.24/seconds))
        emphasis=np.exp(-((u-focus)/span)**2) if self.focused else np.zeros_like(u)
        attack=np.exp(-((t-.21)/.29)**2)
        fall=np.clip((u-.59)/.41,0,1)**1.42
        release=np.clip((u-focus-.03)/.29,0,1)
        arc=lift*attack
        if mood=="惊讶":
            # A fast intake, release and smaller rebound. Scale the arc to a
            # short interjection so it can turn even inside a single syllable.
            span=min(1.,seconds/.86)
            relative=t/span
            arc=(lift*np.exp(-((relative-.19)/.19)**2)
                 -1.64*np.exp(-((relative-.57)/.17)**2)
                 +.92*np.exp(-((relative-.94)/.21)**2))
            if self.index:
                arc*=.54
            else:
                accent*=.72
        elif mood in ("慌张","害怕"):
            arc+=-1.21*np.exp(-((t-.58)/.18)**2)+.79*np.exp(-((t-1.03)/.24)**2)
        elif mood=="生气":
            arc-=.92*np.exp(-((t-.58)/.27)**2)
        elif mood=="困惑":
            arc+=.76*np.exp(-((u-.71)/.21)**2)
        if self.mixed and self.index==0 and mood!="欣喜":
            arc+=1.44*np.exp(-((t-.43)/.7)**2)
        reset=(.17 if self.index==0 else -.15 if self.index%2 else .08)
        firm=mood in ("生气","不耐烦")
        tone=(pitch+reset)*w + w*self.scale*arc + expressive*(accent*emphasis-(1.18 if firm else .46)*release+end*fall)
        energy=(db+.93*arc)*w+expressive*((2.31 if firm else 1.68)*emphasis-.68*release+tail*fall)
        if mood in ("害怕","慌张","不安"):
            # A brief, uneven catch in the voice, strongest just after onset.
            # Pitch and amplitude move out of phase. No wobble in the pauses.
            depth={"害怕":1., "慌张":.69, "不安":.30}[mood]*w*self.scale
            flutter=(.87+.24*np.cos(8.1*t+self.index))*np.exp(-t/3.5)
            env=depth*flutter*np.minimum(t/.09,1.)*np.minimum((seconds-t)/.065,1.)
            phase=2*np.pi*(4.7*t+.09*np.sin(t*8.7)+.042*np.cos(t*15.2+self.index))
            tone+=env*(.78*np.sin(phase)+.19*np.sin(1.43*phase+.6))
            energy+=env*(2.01*np.sin(phase+.87)-.91*np.cos(phase*1.59))
            if mood=="害怕":
                energy-=3.1*w*np.exp(-((t-.38)/.085)**2)
        drive=self.nuance.get("force",.5+.56*w)
        shape,contrast=prosody.contour(seconds,mood,line,focus,drive*self.scale,self.color,self.index,focused=self.focused)
        modal,level,self.local_length=prosody.inflections(line,seconds,mood,self.color,(.66+.32*w)*self.scale,len(tone))
        if self.nuance.get("alarm") or self.nuance.get("hollow") or self.color in ("严肃","反讽","冷幽默","颤声","惊惧","僵住","无力","雀跃"):
            force=self.nuance.get("force",max(self.w,self.nuance.get("depth",0.)))
            strength=self.scale*force*(1-.46*self.restraint)
            extra,volume,stretch=prosody.bearing(seconds,focus,self.color,self.nuance,strength,self.index)
            if self.color in ("反讽","冷幽默","严肃","无力","僵住"):
                # Reduce the generic melodic arc, not the underlying lexical tones.
                tone*=1-min(.68,.55*strength)
                shape*=min(1.,.18+force)
            tone+=extra
            energy+=volume
            self.local_length=np.clip(self.local_length+stretch,-.24,.45)
        if self.restraint:
            # She may start to protest and then keep the rest to herself.
            conceal=self.restraint*np.clip((u-.19)/.73,0,1)
            energy-=2.25*conceal
            shape*=1-.45*conceal
        return np.clip(tone+shape+modal,-4.2,4.9),np.clip(energy+contrast+level,-9.,5.6)

    def _render(self,pcm,final):
        import numpy as np
        self.marks=[]
        if len(pcm)<STEP*2*10:
            return pcm
        seconds=len(pcm)/(2*RATE)
        start=self.offset
        line,focus=self._words(seconds,final)
        final=final or (bool(self.text) and self.offset>=len(self.text))
        mood="欣喜" if self.mixed and self.index==0 and not final else self.mood
        if self.index and self.settle:
            mood=self.settle
        speed,_,_,_,treble=self._delivery(mood)
        pitch,db=self._curve(seconds,mood,focus,line)
        # The overall pace is the centre, not the velocity of every syllable.
        stressed=mood in ("不耐烦","慌张")
        pace=1+(speed-1)*self.w
        if mood=="生气":
            pace+=self.w*(-.096 if self.index else .016)
        if self.index:
            pace+=self.w*(.048 if stressed else -.043 if final else -.018)
        if line.rstrip().endswith("…"):
            pace-=.048
        rate=prosody.curve(seconds,line,mood,focus,pace,self.w,self.scale,self.index,self.rhythm,focused=self.focused)
        rate=np.clip(rate*self.speaking_rate/(1+np.interp(np.linspace(0,1,len(rate)),np.linspace(0,1,len(self.local_length)),self.local_length)),.67,1.41)
        # Last lexical tone: a pitch dip combined with a duration stretch can
        # change the word a listener hears. Leave the native final contour mostly
        # intact. Modal particles and interjections carry the intonation itself.
        if seconds>.42 and WORD.search(line) and not prosody.FINAL.search(line) and not (
                prosody.CALL.search(line) and len(WORD.findall(line))<3):
            tail=np.clip((np.linspace(seconds,0,len(pitch))-.12)/.27,0,1)
            pitch*=.1+.9*tail
            db*=.28+.72*tail
            rate=1+(rate-1)*(.14+.86*np.interp(np.linspace(0,1,len(rate)),np.linspace(0,1,len(tail)),tail))
        # Shift the register as a whole after preserving the last lexical tone.
        # A tired surrender loses brightness, a deliberate statement keeps it.
        if self.color in ("无力","严肃","反讽","冷幽默"):
            force=self.nuance.get("force",max(self.w,self.nuance.get("depth",0.)))
            gain=min(1.,force*self.scale)
            down,dark={"无力":(1.9,2.8),"严肃":(.94,.1),"反讽":(.30,1.4),"冷幽默":(.77,.82)}[self.color]
            pitch=np.maximum(-4.65,pitch-down*gain)
            treble-=dark*gain
        elif self.color in ("颤声","惊惧","僵住"):
            # A short question may have just one full voiced syllable. Lift
            # the register together rather than rewriting its lexical ending.
            force=self.nuance.get("force",self.w)
            alert=self.nuance.get("alarm",self.w)
            gain=min(1.,force*self.scale)*min(1.,alert/.70)*(1-.46*self.restraint)
            if self.index:
                gain*=.53
            rise,brightness={"颤声":(1.62,1.82),"惊惧":(1.04,1.02),"僵住":(.43,-1.16)}[self.color]
            pitch=np.minimum(4.9,pitch+rise*gain)
            treble+=brightness*gain
        # Sleep pressure survives curiosity or affection. A jolt can briefly
        # break through, then breath support subsides on the vowel tails.
        sleepy=self.sleep
        if mood in ("惊讶","害怕","慌张","生气"):
            sleepy*=.42 if not self.index else .68
        if sleepy:
            pitch,db,rate,treble=prosody.slow_release(pitch,db,rate,treble,sleepy,mood,self.index,final)
        raw=np.frombuffer(pcm,dtype="<i2").astype(float)/32768.
        landmarks=[]
        phrasing=dict(line=line,accent=self.plan.start,hold=self.hold-start,rhythm=self.rhythm if not self.index else "",
                      plan=self.plan,restraint=self.restraint,
                      rests=[p-start for p in self.rests if start<p<self.offset],landmarks=landmarks,
                      mood=mood,color=self.color,strength=(.64+.36*self.w)*self.scale,drowsiness=sleepy)
        z=prosody.reshape(raw,RATE,pitch,db,rate,treble*max(self.w,sleepy),speech=phrasing if line else None)
        if z is None:  # an isolated breath or unvoiced consonant has no pitch marks
            z=raw*10.**(np.interp(np.linspace(0,1,len(raw)),np.linspace(0,1,len(db)),db)/20.)
        elif landmarks:
            z,marks=_phrases(z,landmarks)
            self.marks=[(i,j+start) for i,j in marks if 0<j+start<len(self.text)]
        if not final and self.offset<len(self.text) and line.rstrip().endswith(tuple(EDGE.strip())):
            self.marks.append((len(z),self.offset))
        # The first and last unvoiced windows in overlap-add contain no
        # reliable pitch marks. Taper only the outer 28 ms at real boundaries.
        edge=min(round(RATE*.028),len(z)//4)
        if edge:
            ramp=np.linspace(0.,1.,edge)
            z[:edge]*=ramp
            z[-edge:]*=ramp[::-1]
        z=prosody.soften_sibilants(z,RATE)
        hot=abs(z)>.79
        z[hot]=np.sign(z[hot])*(.79+.195*np.tanh((abs(z[hot])-.79)/.195))
        self.last=mood
        self.index+=1
        return (z*32767).astype("<i2").tobytes()

    def _pause(self,pcm):
        """Trim only low-energy regions. A quiet breath should remain audible."""
        import numpy as np
        if not self.index:
            return pcm[-2*STEP*5:]
        if len(pcm)<2*STEP*4:
            return pcm
        ratio=1+(SHAPE[self.last][0]-1)*self.w*self.scale+.56*self.sleep
        x=np.frombuffer(pcm,"<i2")
        target=max(STEP*3,len(x)+round(min(len(x),STEP*45)*(ratio-1)))
        if target==len(x):
            return pcm
        # Warp only the quiet gap. Do not discard the consonant or create a hard edge.
        return np.interp(np.linspace(0,len(x)-1,target),np.arange(len(x)),x).astype("<i2").tobytes()

    def packets(self,packet):
        # NumPy and Praat work must not stall floor/stop events on the server.
        return list(self.feed(packet))

    def feed(self,packet):
        """Finish a group at a real pause. Output is independent of HTTP packet size."""
        import numpy as np
        if packet is not None:
            self.buffer+=packet
        final=packet is None
        while self.buffer:
            n=len(self.buffer)//(2*STEP)
            if not final and n<24:
                return
            x=np.frombuffer(self.buffer,dtype="<i2",count=n*STEP).reshape(-1,STEP)
            env=np.sqrt(np.mean(x.astype("f")**2,axis=1)) if n else np.array([])
            active=np.flatnonzero(env>225)
            if len(active)<3:
                if final:
                    yield self.buffer
                    self.buffer=b""
                elif n>500:
                    yield self.buffer[:2*STEP*450]
                    self.buffer=self.buffer[2*STEP*450:]
                    continue
                return
            begin=max(0,int(active[0])-3)
            # A sustained low-energy gap, with enough material before it to speak.
            ends=active[(np.diff(active,append=n+1)>=12)&(active-active[0]>=14)]
            if len(ends) and int(ends[0])-begin<410:
                end=int(ends[0])+4
            elif n-begin>=420:
                end=begin+294+int(np.argmin(env[begin+294:begin+410]))
            elif final:
                end=min(n,int(active[-1])+5)
            else:
                return
            # Preserve an incomplete packet's tail until clean EOF. A last short
            # release is not another phrase.
            done=final and end>int(active[-1])
            pause=self._pause(self.buffer[:2*STEP*begin])
            pcm=self.buffer[2*STEP*begin:2*STEP*end]
            self.buffer=self.buffer[2*STEP*end:]
            group=self._render(pcm,done)
            yield TimedPCM(pause+group,[(sample+len(pause)//2,off) for sample,off in self.marks])
            if done:
                if self.buffer:
                    yield self.buffer
                self.buffer=b""
                return


async def phrased(stream,mood,intensity,mixed,*,text="",accent=-1,strength=1.,settle="",rhythm="",color="",hold=-1,blend=None,reserved=0.,pace=1.,drowsiness=0.,nuance=None,rests=(),accent_width=0):
    """One synthesis request. Flush only after clean EOF, never on cancellation."""
    async with aclosing(stream):
        if not intensity or mood not in DELIVERY or not strength or (not text and mood=="平静"):
            async for chunk in stream:
                yield chunk
            return
        actor=Phrasing(text,mood,intensity,mixed,accent,strength,settle,rhythm,color,hold,blend,reserved,pace,drowsiness,nuance,rests,accent_width)
        # Fixed steps keep processing cost bounded even with arbitrarily fragmented I/O.
        buf=b""
        async for chunk in stream:
            buf+=chunk
            while len(buf)>=STEP*2*8:
                for adjusted in await asyncio.to_thread(actor.packets,buf[:STEP*2*8]):
                    if adjusted:
                        yield adjusted
                buf=buf[STEP*2*8:]
    for packet in (buf,None):
        for adjusted in await asyncio.to_thread(actor.packets,packet):
            if adjusted:
                yield adjusted

# A shift of thought is separate from the pauses found in an acoustic signal.
# Only indices travel with the action, so private speech isn't copied to the log.
TURN = re.compile(r"(?:……+|…|——|[，,。？！!?]\s*(?=不对|等等|怎么说|让我想想|算了|应该说|我改主意|我又想|我想了想|其实我|好吧我))")
EDGE = "，。！：；？、—…,.!?:;~～ \n\t"
MURMURS=frozenset("嗯唔诶啊哇咦哦唉")
LEXICAL=re.compile(r"^(\s*)(em{2,}|hm{2,}|wa{3,}|a{3,}h?)(?=[，,。！？!?…—、~～\s]|$)",re.I)

def spoken_form(text):
    """A leading written hesitation is an utterance, not an English spelling exercise."""
    return LEXICAL.sub(lambda m:m[1]+{"w":"哇","a":"啊","e":"嗯","h":"嗯"}[m[2][0].lower()],text)


def may_reflect(text,deliberate=False):
    if re.search(r"快点|立刻|马上|赶紧|来不及|急着|不用想|不要等|别等|救命|赶时间",text):
        return False
    return deliberate or bool(re.search("不着急|不用急|慢慢想|可以想久一点|我等你想|认真想|仔细想|想十几秒|想二十秒|多想一会",text))


def thought(text,anchor,resume,delivery,*,kind="",deliberate=False):
    cut=-1
    if anchor:
        anchor=anchor.strip(EDGE)
        if len(anchor)>=2 and text.count(anchor)==1:
            cut=text.find(anchor,1)
            if cut>0 and text[cut-1] not in EDGE:
                # Don't separate an arbitrary Mandarin word, numeral or name.
                prior=[j+1 for j in range(max(0,cut-3),cut) if text[j] in EDGE]
                cut=prior[-1] if prior else -1
    if cut<1:
        # A written hanging pause outranks a guessed break immediately
        # before its lead-in ("嗯，怎么说呢……"). Keep just one synthesis split.
        breaks=[r for r in TURN.finditer(text) if WORD.search(text[:r.start()]) and
                len(WORD.findall(text[r.end():]))>=2]
        if breaks:
            match=next((r for r in breaks if r[0].startswith(("…","—"))),breaks[0])
            cut=match.end()
    if cut<1 and (lead:=re.match(r"^(?:嗯|唔|啊|呃|哇|咦|诶|哎呀|[eEhH][mM]{2,}|[wW][aA]{3,})[，,？！!?～~…— ]+",text)):
        cut=lead.end()
    if cut<1 or not WORD.search(text[:cut]) or len(WORD.findall(text[cut:]))<2:
        return None
    while cut<len(text) and text[cut] in EDGE:
        cut+=1
    if cut>=len(text) or not WORD.search(text[cut:]):
        return None
    mood=delivery.get("name","平静")
    latter=resume if resume in DELIVERY else delivery.get("settle") or mood
    first,after=text[:cut],text[cut:]
    said=WORD.findall(first)
    rest=WORD.findall(after)
    # A false start interrupts more quickly than searching for a word. A
    # drawled interjection already occupies the floor; don't add a second wait.
    reform=after.startswith(("不对","等等","应该说","不是","我说错","我的意思")) or said[-1]==rest[0]
    tentative=re.search(r"我想想|不知道|怎么说|可能|也许|其实|还没想好",first[-12:])
    call=prosody.CALL.search(spoken_form(first))
    short=len(said)<=2
    if reform:
        delay=.15+.021*min(len(said),4)
    elif tentative:
        delay=.45+min(.14,.015*len(said))
    elif short and call:
        delay=.25 if call[1] in ("嗯","唔","呃","唉") else .14
    elif "…" in first[-4:]:
        delay=.28+.027*min(len(said),9)
    elif "——" in first[-4:]:
        delay=.19
    else:
        delay=.18+.016*min(len(said),10)
    if mood in ("生气","慌张","不耐烦"):
        delay*=.76
    elif not reform and mood in ("难过","害怕","疲倦"):
        delay+=.11
    if not reform and delivery.get("color") in ("试探","轻声"):
        delay+=.045
    delay=max(.12,min(.90,delay*(.92+.22*delivery.get("intensity",.5))))
    # Deliberation is a separate state from stuttering or a short emphatic beat.
    # Elapsed time is realised by the playback clock, never by blocking the event loop.
    weight=min(1.,max(.0,delivery.get("intensity",.5)))
    if not reform and mood not in ("慌张","不耐烦","生气"):
        if kind=="沉思" and deliberate:
            delay=12+min(9,len(rest)*.22)+5.5*weight
        elif kind in ("沉思","斟酌") and ("…" in first or tentative or anchor):
            delay=1.7+min(1.9,.10*len(said))+.9*weight
        elif kind=="找词" or tentative and "…" in first[-4:]:
            delay=.7+.031*min(len(said),13)+.5*weight
        elif call and call[1] in ("嗯","唔","呃") and "…" in first[-4:] and cut<=10:
            delay=max(delay,.53+.42*weight)
    if not reform and mood not in ("慌张","惊讶","害怕","生气") and delay<1.6:
        delay+=delivery.get("drowsiness",0)*(.48 if short and call else .31)
    return dict(cut=cut,seconds=round(delay,2),resume=latter)


def _edge(pcm,front):
    """Keep 55 ms next to speech on each side, including unvoiced initials."""
    import numpy as np
    n=len(pcm)//(2*STEP)
    if n<7:
        return pcm
    data=np.frombuffer(pcm,dtype="<i2",count=n*STEP).reshape(n,STEP).astype("f")
    voiced=np.flatnonzero(np.mean(data*data,axis=1)>104**2)
    if not len(voiced):
        return pcm
    if front:
        return pcm[max(0,int(voiced[0])-6)*2*STEP:]
    return pcm[:(int(voiced[-1])+7)*2*STEP]


async def speaking(api,words,voice,*,preview=False):
    """Use incremental TTS where useful. Never repeat a phrase after sending audio."""
    from .cloud import TemporaryFailure, VOCALS
    words=spoken_form(words)
    if hasattr(api,"fixed_take"):
        prepared=await api.fixed_take(words,voice,preview=preview)
        if prepared:
            yield prepared
            return
    if getattr(api,"streaming_voice",False) and words in VOCALS:
        yield await api.vocal(words,voice)
        return
    if getattr(api,"streaming_voice",False) and len(words)>=24:
        emitted=False
        pieces=[chunk for chunk in re.split(r"(?<=[，。！？…；])",words) if chunk]
        try:
            async with aclosing(api.speech_ws(pieces,voice)) as stream:
                async for chunk in stream:
                    emitted=True
                    yield chunk
            return
        except TemporaryFailure as exc:
            if emitted:
                raise
            import logging
            logging.getLogger("digitalhuman").warning("流式 TTS 尚无音频，改用同音色 HTTP 合成一次（%s · %s）",type(exc).__name__,exc.status)
    async with aclosing(api.speech(words,voice)) as stream:
        async for chunk in stream:
            yield chunk


def marked_opening(line,rhythm):
    # A pronoun followed by an emphatic monosyllable is a natural boundary.
    # In particular, do not break up a following multi-character word or number.
    return rhythm=="一字一顿" and re.match(r"^[我你他她谁][没不才就又可真敢要][\u3400-\u9fff]",line)


async def express(request,api):
    """At most two TTS calls, one playback clock. Never re-synthesise played words."""
    def read(words,mood,focus,second=False):
        # A breath can split one intention across two cloud calls. Clear its
        # vocal colour only on an actual change, as the face does at resume.
        changed=second and mood!=request.mood
        base=tail_start if second else 0
        # Supply delivery punctuation to DeepSeek, never to history. Keep
        # the original Unicode offsets for the renderer and cut-off receipt.
        spoken=words
        if not second and request.intensity and request.strength and marked_opening(words,request.rhythm):
            spoken=words[0]+"，"+words[1]+"，"+words[2:]
        preview=bool(getattr(request,"preview",False) and not getattr(request,"speech_action",None) and not request.beat)
        return phrased(speaking(api,spoken,request.voice_id,preview=preview),mood,request.intensity,
                       request.mixed and not second,text=words,accent=focus,accent_width=getattr(request,"accent_width",0),
                       hold=request.hold-base,rests=[i-base for i in getattr(request,"rests",())],
                       blend={} if changed else request.blend,reserved=request.reserved,
                       strength=request.strength,pace=getattr(request,"pace",1.),drowsiness=getattr(request,"drowsiness",0.),settle="" if second else request.settle,
                       rhythm="" if second else request.rhythm,color="" if changed else request.color,
                       nuance={} if changed else getattr(request,"nuance",None))
    text=request.text
    beat=request.beat
    # Never accept arbitrary text/syllable substitutions or cut inside a word.
    if (not beat or not request.intensity or not request.strength or beat.cut>=len(text)
            or text[beat.cut-1] not in EDGE or not WORD.search(text[:beat.cut])
            or not WORD.search(text[beat.cut:])):
        async with aclosing(read(text,request.mood,request.accent)) as source:
            async for frame in source:
                yield frame
        return
    prefix=text[:beat.cut].strip()
    latter=text[beat.cut:].strip()
    tail_start=len(text)-len(text[beat.cut:].lstrip())
    tail_mood=beat.resume if beat.resume in DELIVERY else request.mood
    def piece(pcm,marks,lo=0,hi=None):
        end=len(pcm) if hi is None else hi
        return TimedPCM(pcm[lo:end],[(at-lo//2,pos) for at,pos in marks if lo<at*2<=end])
    async def after():
        async with aclosing(read(latter,tail_mood,request.accent-tail_start,True)) as source:
            data=bytearray()
            marks=[]
            async for chunk in source:
                marks.extend((len(data)//2+i,tail_start+j) for i,j in getattr(chunk,"marks",()))
                data.extend(chunk)
            return bytes(data),marks
    # Start the second branch alongside the first. Speech can start as soon as
    # the first voiced group arrives. A cancelled generation owns both requests.
    continuation=asyncio.create_task(after())
    try:
        buf=b""
        marks=[]
        async with aclosing(read(prefix,request.mood,request.accent if request.accent<beat.cut else -1)) as source:
            async for chunk in source:
                marks.extend((len(buf)//2+i,j) for i,j in getattr(chunk,"marks",()))
                buf+=chunk
                if len(buf)>RATE*2:
                    sent=len(buf)-RATE
                    yield piece(buf,marks,0,sent)
                    marks=[(at-sent//2,pos) for at,pos in marks if at*2>sent]
                    buf=buf[-RATE:]
        if buf:
            lead=await asyncio.to_thread(_edge,buf,False)
            yield piece(lead,[*marks,(len(lead)//2,beat.cut)])
        if request.cues and request.schedule_pause:
            yield {"kind":"pause","seconds":beat.seconds,"scheduled":True}
        else:
            yield {"kind":"pause","seconds":beat.seconds}
            yield bytes(2*round(RATE*beat.seconds))
        raw,marks=await continuation
        final=await asyncio.to_thread(_edge,raw,True)
        trim=(len(raw)-len(final))//2
        marks=[(at-trim,pos) for at,pos in marks if at>trim]
        yield {"kind":"resume","mood":tail_mood}
        for i in range(0,len(final),12000):
            yield piece(final,marks,i,min(len(final),i+12000))
    finally:
        if not continuation.done():
            continuation.cancel()
        await asyncio.gather(continuation,return_exceptions=True)
