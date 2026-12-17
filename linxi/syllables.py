"""Locate likely Mandarin vowel nuclei on an existing utterance.

These are acoustic estimates, not forced alignment. Keep the speaker's original
syllables intact. Timing and energy controls are evaluated at the pitch marks
already extracted by Praat. No audio is recognised, stored or re-synthesised here.
"""
from dataclasses import dataclass
import re

HAN=re.compile(r"[\u3400-\u9fff]")
UNSURE=re.compile(r"[a-zA-Z\d%￥$]")
ERHUA=re.compile(r"(?<=[哪这那会事玩点边块味份劲空花门影样串兜圈面])儿(?!童|子|女|歌|科|戏|时)")
QUANTITY=re.compile(r"(?:星期|周)?[一二三四五六七八九十两零百千万亿]+(?:分钟|小时|[时分天年月号点元块岁次米秒]|个半)?")
LIGHT=set("的得地了着过吗啊呀嘛呢呗吧哇啦哦咯哟哪喽呀")
ENDING=set("吗呀啊嘛吧呢呗咯噢哦啦哟诶欸呐哇喽")
GENTLE={"亲近","难过","疲倦","担心","不安","困惑"}
HURRIED={"慌张","不耐烦","生气"}
HANG=re.compile(r"([嗯呃唔哦啊诶欸唉咦哇]|本来|以为|可能|好像|其实|就是|有点|那个|这个|然后|怎么说|想想|应该|要不)(?=[…—，、。！？,!?～~]|$)")
BREATHE=re.compile(r"([，,、。?!！？…—～~])")


@dataclass(frozen=True)
class Nucleus:
    character: str
    offset: int
    at: float
    before: float
    after: float
    confidence: float


def nuclei(x,sr,voiced,line,*,guide=None):
    """Find one ordered path through voiced energy peaks, allowing contractions.

    A sibilant can have much more energy than the vowel. Use the low band
    and voiced frames, with a weak tempo prior to avoid counting ripples as
    additional syllables. Skip uncertain scripts or implausible speech rates.
    """
    import numpy as np
    joined={m.start() for m in ERHUA.finditer(line)}
    units=[m for m in HAN.finditer(line) if m.start() not in joined]
    n=len(units)
    if not n or n>36 or len(voiced)<4 or UNSURE.search(line):
        return []
    hop=round(sr*.01)
    width=hop*3
    if len(x)<width*3:
        return []
    windows=np.lib.stride_tricks.sliding_window_view(x,width)[::hop]
    clock=(np.arange(len(windows))*hop+width/2)/sr
    # Short-time energy in 100-1900 Hz. A 30 ms Hann window retains the
    # vowel's fundamental and low formants without tracking every glottal pulse.
    spectrum=np.fft.rfft(windows*np.hanning(width),axis=1)
    band=abs(spectrum[:,3:58])
    power=(band**2).sum(axis=1)
    if not power.max():
        return []
    energy=10*np.log10(np.maximum(power/power.max(),1e-7))
    near=voiced.searchsorted(clock)
    distance=np.minimum(abs(clock-voiced[np.maximum(0,near-1)]),
                        abs(clock-voiced[np.minimum(len(voiced)-1,near)]))
    support=(distance<.029)&(energy>-28)
    active=np.flatnonzero(support)
    if len(active)<n*3:
        return []
    start=max(0.,clock[active[0]]-.016)
    end=min(len(x)/sr,clock[active[-1]]+.022)
    period=(end-start)/n
    if not .083<period<(1.45 if guide is not None else .75 if n<4 else .4):
        return []
    radius=max(4,min(12,round(period*46)))
    smoothed=np.convolve(np.pad(energy,2,mode="edge"),[.06,.24,.40,.24,.06],"valid")
    surrounding=np.lib.stride_tricks.sliding_window_view(np.pad(smoothed,radius,mode="edge"),radius*2+1)
    dips=np.maximum(surrounding[:,:radius].min(1),surrounding[:,radius+1:].min(1))
    clarity=np.clip((smoothed-dips)/8,0,1)
    # A flat tone with no landmarks is not evidence for n different words.
    if n>1 and np.count_nonzero(clarity>.19)<n:
        return []
    peaks=(smoothed[1:-1]>=smoothed[:-2])&(smoothed[1:-1]>smoothed[2:])
    peaks=np.r_[False,peaks,False]
    cand=np.flatnonzero(support & (peaks | (np.arange(len(clock))%3==0)))
    if len(cand)<n:
        return []
    times=clock[cand]
    evidence=.76*clarity[cand]+.21*peaks[cand]+np.clip(smoothed[cand]/24,-1,0)-np.minimum(distance[cand]*13,.36)
    # Word-final lengthening and light syllables are priors, not hard cuts.
    weights=np.array([.84 if u[0] in LIGHT else 1. for u in units])
    weights[-1]*=1.31
    ideal=start+(np.cumsum(weights)-.46*weights)*(end-start)/weights.sum()
    prior=1.3 if n>6 else .86
    cost=.32*((times-ideal[:,None])/(period*prior))**2-evidence
    # Provider word boundaries are approximate and can even be evenly
    # spaced. Prefer a measured vowel within reach, never cut at the hint.
    if guide is not None and len(guide)==n:
        centers=np.array(guide)
        scale=np.clip(period*.43,.08,.24)
        cost+=.46*((times-centers[:,None])/scale)**2
    cost[0]+=1.5*((times-ideal[0])/period)**2
    cost[-1]+=1.3*((times-ideal[-1])/period)**2
    delta=times[:,None]-times[None,:]
    jumps=.44*((delta/period)-1)**2
    jumps[(delta<.064)|(delta>max(1.6 if guide is not None else .38,period*2.35))]=np.inf
    back=[]
    path=cost[0]
    for row in cost[1:]:
        edges=jumps+path
        back.append(edges.argmin(1))
        path=edges.min(1)+row
    if not np.isfinite(path).any():
        return []
    picks=[int(path.argmin())]
    for table in reversed(back):
        picks.append(int(table[picks[-1]]))
    seq=cand[picks[::-1]]
    cuts=[start]
    for a,b in zip(seq,seq[1:]):
        # A minimum near a vowel peak can actually be inside it. Keep at
        # least a portion of each side unless there is clear contrary evidence.
        mid=(a+b)/2
        lo,hi=a+2,b-1
        trough=lo+int(np.argmin(smoothed[lo:hi]+.38*abs(np.arange(lo,hi)-mid)))
        cuts.append(float(np.clip(clock[trough],clock[a]*.69+clock[b]*.31,clock[b]*.67+clock[a]*.33)))
    cuts.append(end)
    return [Nucleus(u[0],u.start(),float(clock[j]),cuts[i],cuts[i+1],
                    float(np.clip(.32+.59*clarity[j]+.14*peaks[j]+min(0.,(energy[j]+14)/25),.12,1.)))
            for i,(u,j) in enumerate(zip(units,seq))]

LEAD=re.compile(r"^(?:嗯+|呃+|啊+|唉|哇|我想想|我觉得|说实话|怎么说呢|说真的|我本来|等一下|有时候|你知道吗|要我说|我记得)")
PIVOT=re.compile(r"不过|可是|我才|我就想|我以为|然后|忽然|其实|怎么说|要不|要是|所以|那时候|只是|好像|反正|慢慢地|不对")


def group_ends(line,rests=(),rhythm=""):
    """A few meaning-bearing boundaries, never a metronome or a split number."""
    candidates={end:.17 for end in rests if 0<end<len(line)}
    if rhythm=="一字一顿":
        # Restrict this marked delivery to the opening, even in a long reply.
        for i in range(1,min(len(line),5)):
            candidates[i]=.145 if i%2 else .205
    else:
        if m:=LEAD.match(line):
            candidates.setdefault(m.end(),.125)
        for m in PIVOT.finditer(line):
            if m.start()>=3 and len(line)-m.start()>=3:
                candidates.setdefault(m.start(),.105)
    protected={i for m in QUANTITY.finditer(line) for i in range(m.start(),m.end()+1)}
    out={}
    for cut in sorted(candidates):
        if (cut in protected or cut>=len(line) or not HAN.fullmatch(line[cut-1]) or not HAN.fullmatch(line[cut])
                or ERHUA.match(line,cut) or line[cut] in LIGHT and rhythm!="一字一顿"):
            continue
        if rhythm!="一字一顿" and out and cut-max(out)<3:
            continue
        out[cut]=candidates[cut]
        if len(out)>=(4 if rhythm=="一字一顿" else 2):
            break
    return out


def articulation(x,sr,voiced,line,accent,hold,mood,color,strength,drowsiness=0.,*,rests=(),rhythm="",landmarks=None,plan=None,hz=None,restraint=0.):
    """Return local timing, level and register on a common clock.

    The emphasis is on the voiced rhyme. A held vowel can release into a
    lighter syllable. A hanging thought and a decisive ending are different.
    The wording, consonants and ordering are never changed.
    """
    import numpy as np
    units=nuclei(x,sr,voiced,line)
    if not units:
        return None
    clock=np.linspace(0,len(x)/sr,max(12,round(len(x)*125/sr)))
    duration,level,register=np.zeros((3,len(clock)))
    hesitations={m.end()-1 for m in HANG.finditer(line)}
    protected={j for m in QUANTITY.finditer(line) for j in range(m.start(),m.end())}
    groups=group_ends(line,rests,rhythm)
    quick=mood in HURRIED or color=="不服"
    soft=mood in GENTLE or color in ("轻声","试探")
    last=len(units)-1
    release=False
    for i,u in enumerate(units):
        if u.confidence<.22 or u.offset in protected:
            release=False
            continue
        char=u.character
        right=units[i+1].offset if i<last else len(line)
        gap=line[u.offset+1:right]
        stop=bool(BREATHE.search(gap))
        # A vowel onset following a word is conservative evidence for its end.
        # Store no syllable text. Unreliable sequences don't get completion marks.
        boundary=groups.get(right,0.) if i<last else 0.
        if i<last and landmarks is not None and min(u.confidence,units[i+1].confidence)>.34:
            next_unit=units[i+1]
            landmarks.append((u.after,next_unit.at,right,boundary*strength*(1+.45*drowsiness)))
        end=i==last or stop
        drawn=u.offset==hold or (gap.startswith("儿") and u.offset+1==hold) or "～" in gap or "~" in gap
        stress=u.offset==accent
        # One deliberate hesitation is enough. Tiny unstressed syllables
        # gain a little less compression than ones that already have space.
        delta=gain=tilt=0.
        if release and not end:
            delta=-.17
            gain=-.66
        if char in LIGHT and not end and not stress:
            delta-=.25 if u.after-u.before>.116 else .12
            gain-=1.6
        if i==last-1 and not quick and soft and char not in LIGHT:
            delta+=.1
        if stress:
            delta+=.30 if quick else .48
            gain+=1.23
            tilt+=.26
        if boundary:
            # Lengthen the rhyme of the last syllable. Let the next word start
            # slightly higher. If there is no acoustic gap this is the only break.
            delta+=min(.62,boundary*2.45)*(.68 if quick else 1.)
            gain-=.45
        elif u.offset in groups:
            tilt+=.39
            gain+=.34
        elif not end and i+1<last and units[i+2].offset in groups and not stress:
            delta-=.15
        trailing=char in ENDING and end
        hesitant=u.offset in hesitations or any(s in gap for s in "…—")
        if drawn or hesitant or trailing:
            if drawn:
                delta=max(delta,1.32 if trailing or hesitant else 1.16)
            elif hesitant:
                delta=max(delta,.68 if soft else .49)
            elif trailing:
                delta=max(delta,.14 if quick else .67 if soft else .49)
            gain-=.84 if not quick else .27
        elif end and char not in LIGHT:
            delta+=.05 if quick else .13
        if drowsiness:
            if char in LIGHT and not stress and not end:
                delta-=.18*drowsiness
                gain-=1.35*drowsiness
            elif trailing or hesitant or i==0 and char in "嗯唔哦啊呃":
                delta+=.49*drowsiness
                gain-=1.12*drowsiness
            elif end and not stress:
                delta+=.27*drowsiness
                gain-=1.18*drowsiness
                tilt-=.35*drowsiness
        release=drawn or stress or hesitant
        if not (delta or gain):
            continue
        # Flat inner core, rounded joins. A faint coda can lie a little
        # beyond the last energy peak; it must still decay on the held vowel.
        a=max(.024,u.at-u.before)
        b=max(.035,u.after-u.at)
        rel=(clock-u.at)/np.where(clock<u.at,a,b)
        bell=np.exp(-(.72 if drawn else 1.07)*abs(rel)**4)
        # A cloud voice can have lengthened the final itself already.
        # Suppress double stretching, especially for a one-syllable answer.
        if delta>0:
            delta*=min(1.,(.255 if drawn else .185)/max(.045,u.after-u.before))
        amount=strength*(.59+.41*u.confidence)
        duration+=amount*delta*bell
        level+=amount*gain*bell
        register+=amount*tilt*bell
        if (drawn or trailing or hesitant) and delta>.2:
            tail=bell*np.clip(rel+.1,0,1)
            level-=3.3*amount*tail
            if drawn:
                level+=1.1*bell*np.clip(.3-rel,0,1)
            if trailing or char in "嗯呃唔哦啊诶欸唉咦哇":
                register+=amount*(.68 if "？" in gap or "?" in gap else -.74)*tail
    if plan and hz is not None:
        from .intonation import inflect
        inflect(plan,units,clock,voiced,hz,register,level,duration,strength*(1.-.44*restraint),protected)
    return clock,np.clip(1+duration,.68,2.28),np.clip(level,-4.2,3.1),np.clip(register,-2.55,4.4)
