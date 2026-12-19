"""Intonation over the speaker's own syllables. No text or phonemes are inserted."""
from dataclasses import dataclass
import re

WH=re.compile(r"为什么|凭什么|怎么(?:会|样|着)?|什么|干嘛|谁|哪(?:里|儿|个|天|家|边|位)?|多少|几[个岁点天次时]")
ECHO=re.compile(r"真的假的|当真|真的|不会吧|就这|这就|认真的?|没听错|还真|竟然|居然|已经|这么快|这么早|才到")
RETORT=re.compile(r"凭什么|谁说|难道|怎么可能|哪有|你不都|有必要|你还好意思")
FOCUS=re.compile(r"最想|舍不得|不太想|不愿意|不想|别再|认真|真的(?!不|没)|终于|居然|竟然|原来|早就|一直|还记得|好不容易|千万|明明|根本|偏偏|特别|压根|真没|还以为|才发现|就要")
CORRECT=re.compile(r"(?:说的是|说的就是|在意的是|指的是|要的是|我说[，、]|其实是|我是说|明明是|换成|只剩|就剩)([\u3400-\u9fff]{1,3})")
PIVOT=re.compile(r"(?:后来|可我|可是|不过|哪知道|结果|其实|等等|不对|好像|要不|只是|倒是|反倒)")
TOKEN=re.compile(r"[\u3400-\u9fff]")
PARTICLES="吗呀啊吧呢咯哦啦哟哇呐诶喽"
CALL="嗯啊哦噢唔咦欸诶哎哇哈"


@dataclass(frozen=True)
class Phrase:
    form:str
    start:int=-1
    stop:int=-1


def phrase(line,accent=-1,width=0,color=""):
    """Prefer a validated word from the turn, then contrast or question focus."""
    last=re.split(r"(?<=[？?。！!；;])(?=[^？?。！!；;\s])",line.strip())[-1]
    words=TOKEN.findall(last)
    q=bool(re.search(r"[？?][？?！!…~～”’」\s]*$",last)) or (
        bool(words) and words[-1]=="吗" and not last.endswith(("！","!")))
    wh=WH.search(last)
    if not q:
        form="turn" if PIVOT.search(last) else "plain"
    elif color=="反问" or RETORT.search(last):
        form="retort"
    elif wh and len(words)>3:
        form="wh"
    elif len(words)<=2 and words and words[0] in CALL:
        form="call"
    elif ECHO.search(last) or len(words)<=4 and not last.endswith(("吗？","吗?")):
        form="echo"
    else:
        form="check"
    if 0<=accent<len(line) and TOKEN.match(line,accent):
        return Phrase(form,accent,min(len(line),accent+max(1,min(6,width))))
    if form in ("wh","retort") and wh:
        pos=line.rfind(last)+wh.start()
        return Phrase(form,pos,pos+len(wh[0]))
    if m:=CORRECT.search(line):
        word=m[1].rstrip("的了呢呀啊吗")
        if word and not word.startswith(("我","你","他","她","那个","这个")):
            return Phrase(form,m.start(1),m.start(1)+min(2,len(word)))
    if m:=FOCUS.search(line):
        return Phrase(form,m.start(),m.end())
    if form=="echo" and (m:=ECHO.search(last)):
        pos=line.rfind(last)+m.start()
        return Phrase(form,pos,pos+len(m[0].rstrip("的")))
    return Phrase(form)


def inflect(plan,units,clock,voiced,hz,register,level,length,amount,protected):
    """Colour measured vowel groups using relative semitones, dB and duration.

    These are performance targets, not measurements of an individual speaker.
    The pitch tier already includes phrase mood. Avoid adding a second big
    rise to a question the source voice has already inflected.
    """
    import numpy as np
    if not units or len(hz)<4 or amount<=0:
        return
    base=np.median(hz)
    st=12*np.log2(hz/base)
    form=plan.form
    end=units[-1]
    span=max(.08,end.after-units[0].before)

    def ramp(lo,hi):
        x=np.clip((clock-lo)/max(.025,hi-lo),0.,1.)
        return x*x*(3.-2.*x)

    def bell(t,width):
        return np.exp(-((clock-t)/width)**2)

    def median(a,b):
        values=st[(voiced>=a)&(voiced<=b)]
        return np.median(values) if len(values)>=3 else 0.

    # Lift a word as one group, release on the next one. Compress the following
    # register a little, not the voiced/unvoiced contrast or the pauses.
    group=[u for u in units if plan.start<=u.offset<plan.stop and u.offset not in protected]
    if group and len(units)>1 and max(u.confidence for u in group)>.36:
        a,b=group[0],group[-1]
        centre=(a.at+b.at)/2
        radius=min(.215,max(.105,(b.after-a.before)*.53))
        hit=bell(centre,radius)
        prep=bell(a.before-.048,.096)
        release=ramp(b.at+.015,b.after+.135)
        room=np.clip(1.-.11*median(a.before,b.after),.22,1.2)
        confidence=.56+.44*max(u.confidence for u in group)
        h=amount*confidence
        register+=h*(1.42*room*hit-.59*prep-.77*release)
        # De-emphasise later words without erasing local lexical contours.
        register-=h*.103*release*np.interp(clock,voiced,np.clip(st,-6.,6.))
        level+=h*(1.55*hit-.85*prep-.74*release)
        length+=h*(.105*hit-.082*prep)
    if form in ("plain","turn"):
        if not group and len(units)>=4 and len(protected)<2:
            # Preserve the speaker's chosen prominence in ordinary clauses.
            # A change of mind has a small pitch reset after the hesitation.
            u=max(units[1:-1],key=lambda x:x.confidence*min(.245,x.after-x.before))
            shape=bell(u.at,.19)-.73*bell(u.at+.29,.21)
            register+=amount*(.91 if form=="turn" else .57)*shape
            level+=amount*.92*shape
            length+=amount*.083*shape
        return
    if form=="retort":
        # The answer is implied. Accentuate the challenge and let it settle.
        bend=ramp(end.before-.19,end.before+.04)-1.45*ramp(end.before+.04,end.after)
        register+=amount*1.29*bend
        return
    if end.offset in protected or end.confidence<.21:
        return
    tail=median(max(end.before,end.after-.125),end.after)
    particle=end.character in PARTICLES or form=="call"
    # Wh-questions peak at the interrogative. Echo questions are more open.
    target={"wh":.55,"check":2.4,"echo":3.65,"call":3.1}[form]
    ceiling={"wh":1.32,"check":3.75,"echo":4.2,"call":3.1}[form]
    rise=np.clip(.91*(target-tail),0.,ceiling)
    depth=amount*(.74+.26*end.confidence)
    onset=max(units[0].before,end.before-min(.29,span*.45))
    if particle:
        # Dipping into the vowel makes the turn audible without a periodic warble.
        pivot=max(onset,end.before+.13*(end.after-end.before))
        curl=ramp(pivot-.04,end.after-.032)
        register+=depth*(rise*(.21*ramp(onset,pivot)+.79*curl)-.87*bell(pivot,.102))
        length+=depth*.14*bell(end.at,.14)
    else:
        # Shift the last lexical tone intact. Do not force e.g. a falling fourth
        # tone to reverse direction. Use the preceding rhyme for the approach.
        shape=ramp(onset,end.before+.04)
        register+=depth*(rise*shape-.64*bell(onset,.115))
    level+=depth*((1.42 if form!="wh" else .67)*ramp(onset,end.at)-.5*bell(onset,.086))
