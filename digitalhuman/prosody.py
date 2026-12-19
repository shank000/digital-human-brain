"""Pitch-synchronous duration and intonation control for Mandarin speech.

All figures below are performance settings. They are not psychological norms.
The signal itself supplies pulse times. Unvoiced initials remain close to the
original duration. There is no local speech or language model.
"""
import re
import threading

_LOCK=threading.Lock()  # The Praat command interface shares an object list.
PATTERNS={
    "一字一顿":(.88,.95,.90,1.04,1.01,.91),
    "先快后慢":(1.11,1.20,1.14,1.04,.91,.81),
    "先慢后快":(.82,.89,1.02,1.17,1.18,1.04),
    "中间快":(.85,.99,1.18,1.21,1.03,.82),
    "犹豫":(.85,1.06,.83,.92,1.14,.86),
    "咬重":(1.06,.94,1.13,1.15,1.,.89)
}
STARTLED=re.compile(r"^(啊|欸|哎|咦|什么|真[的假]|不会吧|等等|等一下|怎么会)")
REVISION=re.compile(r"^([嗯唔呃]|我是说|其实|说起来|怎么说|我想想|本来|大概|我以为|我还以为|我本来|可是)")


def profile(line,mood,index,requested):
    if requested in PATTERNS and index==0:
        return requested
    if STARTLED.search(line):
        return "先慢后快"
    if mood in ("害怕","不安","困惑") and not index:
        return "犹豫"
    if REVISION.search(line) or mood in ("难过","亲近","担心") and index==0:
        return "中间快"
    if mood in ("生气","不耐烦"):
        return "咬重" if index else "先快后慢"
    if re.search(r"吗|呢|[？?]",line):
        return "中间快" if index else "先快后慢"
    if mood=="欣喜" and not index:
        return "先慢后快"
    return "先快后慢" if index else "中间快"


def curve(seconds,line,mood,focus,pace,weight,scale,index,requested="",*,focused=True):
    """Relative speaking rate over input time. Anchor duration to the intended focus."""
    import numpy as np
    u=np.linspace(0,1,max(16,round(seconds*65)))
    key=profile(line,mood,index,requested)
    points=PATTERNS[key]
    strength=min(1.36,(.67+.5*weight)*scale)*min(1.,max(.12,(seconds-.24)/.62))
    # Stretch an emphatic vowel, recover tempo in its wake. Slow the final
    # syllable of a reflective answer without slowing all preceding words.
    width=min(.22,.106/max(seconds,.31))
    gesture=np.interp(u,np.linspace(0,1,len(points)),points)
    emphasis=np.exp(-((u-focus)/width)**2)
    recovery=np.exp(-((u-focus-1.48*width)/(1.18*width))**2)
    if focused:
        gesture-=emphasis*(.2 if key=="咬重" else .124)
        gesture+=.066*recovery
    if line.endswith(("…","。")) and mood not in ("慌张","生气"):
        gesture-=.068*np.exp(-((u-.91)/.102)**2)
    if "？" in line and mood in ("好奇","欣喜"):
        gesture+=.052*np.exp(-((u-.75)/.13)**2)
    raw=1+strength*(gesture-1)
    raw*=np.mean(1/raw)*pace
    return np.clip(raw,.70,1.41)


def slow_release(pitch,db,tempo,treble,amount,mood,index,final):
    """Audible fatigue separate from emotion. Move the phrase, retain lexical tones."""
    import numpy as np
    depth=amount*(.78 if mood=="疲倦" else 1.)
    x=np.linspace(0.,1.,len(pitch))
    fall=np.clip((x-.55)/.45,0.,1.)**1.42
    fade=fall*(1. if final else .61)
    # One low, airy attack, briefly regaining energy in the middle of a phrase.
    pitch=pitch*(1.-.31*depth)-depth*(1.55+.51*index/(index+1)+1.06*fade+.18*np.cos(x*7.4))
    level=np.linspace(0.,1.,len(db))
    db=db-depth*(2.45+.8*(index>0)+1.4*level+np.interp(level,x,fade)*3.65)
    t=np.linspace(0.,1.,len(tempo))
    settle=.155-.07*np.exp(-((t-.51)/.16)**2)+.112*t*t+.054*np.sin(7.9*t+index)
    tempo=np.clip(tempo*(1-depth*settle),.60,1.37)
    return pitch,db,tempo,treble*(1.-.34*depth)-4.3*depth


def soften_sibilants(samples,rate):
    """Reduce isolated, very bright consonants after emphasis. No gain on vowels."""
    import numpy as np
    # Symmetric 1 ms high-pass at 8.2 kHz on the 24 kHz dialogue path.
    window=np.hanning(2*round(.006*rate)+1)
    if rate<=16400 or len(samples)<len(window):
        return samples
    t=np.arange(-12,13)
    cutoff=2*8200/rate
    low=np.sinc(cutoff*t)*np.hanning(len(t))
    band=samples-np.convolve(samples,low/low.sum(),"same")
    # Smooth power across 12 ms including the onset. A quiet breath passes intact.
    power=np.convolve(band*band,window/window.sum(),"same")
    if not np.any(power>.075**2):
        return samples
    attenuation=np.maximum(.35,np.maximum(1.,power/.075**2)**(-.34))
    return samples-(1-attenuation)*band


def reshape(samples,rate,pitch,db,tempo,treble,*,speech=None):
    """One overlap-add resynthesis, not repeated time warps of short cuts."""
    import numpy as np
    try:
        import parselmouth as pm
    except (ImportError,OSError):
        raise RuntimeError("语气引擎加载失败。请检查 praat-parselmouth 依赖和电脑可用内存。") from None
    call=pm.praat.call
    duration=len(samples)/rate
    with _LOCK:
        source=pm.Sound(samples,sampling_frequency=rate)
        model=call(source,"To Manipulation",.008,70,595)
        fundamental=call(model,"Extract pitch tier")
        count=call(fundamental,"Get number of points")
        if count<4:
            return None
        points=call(call(fundamental,"Down to TableOfReal","Hertz"),"To Matrix").values
        t=points[:,0]
        changes=np.interp(t/duration,np.linspace(0,1,len(pitch)),pitch)
        detail=None
        if speech:
            from .syllables import articulation
            detail=articulation(samples,rate,t,hz=points[:,1]*2.**(changes/12),**speech)
            if detail:
                clock,length,level,drift=detail
                changes+=np.interp(t,clock,drift)
        sleepy=speech.get("drowsiness",0.) if speech else 0.
        if sleepy:
            # Reduce large register excursions a little without flattening tones.
            relative=12*np.log2(points[:,1]/np.median(points[:,1]))
            changes-=sleepy*.19*np.clip(relative,-6.,6.)
        # Bound the combined mood, lexical accent and intonation at the pitch marks.
        changes=np.clip(changes,-5.4,5.7)
        call(fundamental,"Remove points between",0.,duration)
        for center,freq in zip(t,points[:,1]*2.**(changes/12)):
            call(fundamental,"Add point",float(center),float(freq))
        call([fundamental,model],"Replace pitch tier")
        timing=call(model,"Extract duration tier")
        marks=np.linspace(0,duration,len(tempo))
        if detail:
            tempo=np.interp(clock,marks,tempo)
            marks=clock
        near=t.searchsorted(marks)
        distance=np.minimum(abs(marks-t[np.maximum(0,near-1)]),abs(marks-t[np.minimum(count-1,near)]))
        voiced=np.clip(1.25-distance/.072,.13,1)
        stretch=1+voiced*(1/tempo-1)
        if detail:
            # Preserve the transient of an unvoiced initial irrespective of
            # how long the model asked the following vowel to linger.
            weight=np.clip(1.26-distance/.028,0,1)
            stretch=np.clip(stretch*(1+weight*(length-1)),.59,2.14)
        for stamp,d in zip(marks,stretch):
            call(timing,"Add point",float(stamp),float(d))
        call([timing,model],"Replace duration tier")
        result=call(model,"Get resynthesis (overlap-add)").values[0].copy()
    # Map intensity on the same (non-uniform) clock as pitch.
    ends=np.r_[0,np.cumsum((stretch[1:]+stretch[:-1])*.5)]
    if speech and (points:=speech.get("landmarks")):
        # The same integral that warps audio also maps acoustic boundaries.
        # Never project characters onto the wall clock at a uniform rate.
        def sample(t):
            return int(round(np.interp(t,marks,ends)/ends[-1]*len(result)))
        points[:]=[(sample(left),sample(safe),offset,pause) for left,safe,offset,pause in points]
    gain=np.interp(np.linspace(0,ends[-1],len(result)),ends,
                   np.interp(marks/duration,np.linspace(0,1,len(db)),db))
    if detail:
        gain+=np.interp(np.linspace(0,ends[-1],len(result)),ends,level)
    if abs(treble)>.01:
        # Gentle high shelf around 2.5 kHz, preserving low-frequency energy.
        smooth=np.convolve(result,[.0625,.25,.375,.25,.0625],"same")
        result+=(10.**(treble/20.)-1.)*(result-smooth)
    if sleepy:
        # Reduce the edge of sibilants more than the voiced core. Filtering a
        # signal once here avoids resampling a whole phrase at the wrong pitch.
        lowpass=np.hanning(11)
        mellow=np.convolve(result,lowpass/lowpass.sum(),"same")
        edges=np.interp(np.linspace(0,ends[-1],len(result)),ends,1-voiced)
        result+=(mellow-result)*sleepy*(.23+.24*edges)
    return result*10.**(gain/20)

# Relative lead-in, focus, release and end in semitones, emphasis in dB.
# A teasing question and an earnest question can share the same mood.
TONES={"骄傲":"得意","自信":"得意","自夸":"得意","羞怯":"试探","胆怯":"试探","阴阳怪气":"反讽","阴阳怪调":"反讽","讽刺":"反讽","挖苦":"反讽","极度认真":"严肃","郑重":"严肃",
       "惊恐":"惊惧","恐惧":"惊惧","极度惊恐":"惊惧","绝望":"无力","颤抖":"颤声"}
COLOR={
    "试探":(-.75,1.20,-.57,1.12,-.5),
    "得意":(.40,1.63,.18,-.69,.94),
    "打趣":(1.32,1.65,-1.75,1.44,.73),
    "反问":(-.56,2.03,-1.82,1.43,1.14),
    "不服":(.58,1.26,-1.21,-1.13,1.74),
    "惊住":(-.56,1.7,-1.36,.69,1.3),
    "轻声":(.22,.84,-.21,-.69,-1.12),
    "释然":(.74,1.14,-.52,-1.12,-.5),
    "认真":(-.72,.99,-.68,-.57,.63),
    "严肃":(-.32,.73,-.49,-1.09,1.04),
    "反讽":(-.59,1.93,-1.16,-.78,.33),
    "冷幽默":(-.21,.27,-.2,-.68,-.36),
    "惊惧":(1.25,1.55,-1.08,.68,.16),
    "颤声":(.26,1.1,-.66,.25,-.52),
    "僵住":(.57,.48,-1.33,-.91,-1.13),
    "无力":(-.61,.31,-.49,-.93,-1.41),
    "雀跃":(.74,1.76,-.93,1.15,1.07),
}


def bearing(seconds,focus,color,nuance,amount,index):
    """Local envelope over the native Mandarin syllables. Return semitones,
    dB and relative length. One affect can have several outward strategies.
    """
    import numpy as np
    t=np.linspace(0,seconds,max(18,round(seconds*100)))
    u=t/max(.01,seconds)
    pitch,energy,length=(np.zeros_like(t) for _ in range(3))
    if seconds<.18 or not amount:
        return pitch,energy,length
    control=nuance.get("control",.5)
    fear=nuance.get("alarm",0.)
    hollow=nuance.get("hollow",0.)
    weight=amount*min(1.,seconds/.62)
    local=focus*seconds
    def bump(x,width):
        return np.exp(-((t-x)/width)**2)
    width=min(.22,max(.095,seconds*.095))
    hit=bump(local,width)
    after=bump(local+width*1.18,width)
    end=np.clip((u-.68)/.32,0,1)
    if color=="反讽":
        # Dwell on the ostensible compliment, then flatten the afterthought.
        pitch+=-.92+1.97*hit-1.22*after-.71*end
        energy+=-1.28-1.05*after-.77*end
        length+=.055+.39*hit-.095*after+.12*end
    elif color=="冷幽默":
        pitch-=.62+.56*end
        energy-=.84+.46*end
        length+=.05+.107*end
    elif color=="严肃":
        pitch-=.93+.48*end
        energy+=.52+1.16*hit-.91*end
        length+=.07+.127*hit+.08*end
    elif color=="雀跃":
        pitch+=.35+.79*bump(.14,.15)+.45*after
        energy+=.51*hit
        length-=.085*(1-end)
    if color in ("颤声","惊惧","僵住"):
        fear=max(fear,.32 if color=="颤声" else .72)
    if color=="无力":
        hollow=max(hollow,.63)
    if fear:
        # Low agency can stall speech. Urgency speeds the middle while the
        # same activation with restraint produces a breath catch instead.
        stall=1. if color=="僵住" else (1-control)*.39
        rush=max(0.,fear-.24)*(1-stall)
        onset=bump(.14,.25)
        catch=bump(min(.33,seconds*.41),.092)
        phase=2*np.pi*(t*(3.7+1.5*fear)+.062*np.sin(12*t+index))
        quiver=fear**1.65*(.45+.45*onset)*(1-.6*end)
        pitch+=quiver*np.sin(phase)+rush*(1.02*onset+.48*hit)-.98*stall*fear*end
        energy+=quiver*1.69*np.sin(phase+.86)-fear*(2.1*catch+stall*(1.6+1.8*end))
        length+=fear*(.19*catch+.23*stall)-.19*rush*(1-end)
        if color=="颤声":
            # A brief catch and a recovery, with the strongest change near
            # the first vowel. Don't keep oscillating during the entire line.
            fracture=fear*bump(min(.30,seconds*.37),.065)
            flutter=fear*bump(.34,.40)*np.sin(phase+.36*np.sin(t*14.))
            pitch+=1.12*flutter-1.5*fracture
            energy+=2.3*flutter-3.15*fracture
            length+=.30*fracture+.10*fear*onset
    if hollow:
        pitch-=hollow*(.78+.66*end)
        energy-=hollow*(1.25+2.7*u)
        length+=hollow*(.09+.14*u)
    return weight*pitch,weight*energy,weight*length


def acting_request(heard):
    """A request to perform a line, distinct from talking about someone's tone."""
    if re.search(r"(?:别|不要|不用|不想让你|不许|停止).{0,8}(?:演|说反话|语气|口气|模仿)",heard):
        return False
    return bool(re.search(
        r"(?:演|表演)(?:一[下句段]|给我听|出来)|(?:脱口而出|脱口说).{0,6}(?:哪句|第一句|什么)"
        r"|(?:用|换成|换个|来个)(?!这种|那种)[^，。！？]{1,15}(?:语气|口气|腔调)(?:来|跟我|对我|给我|再|直接|试着|就){0,3}(?:说|讲|来|读|喊|演|念)",heard))


def intent(heard,line,color,force):
    """Don't read a sincere compliment as irony on the strength of a word.
    Look for incongruity both in the situation and in what she chose to say.
    """
    color=TONES.get(color,color)
    if color in ("","打趣","反问","不服","试探") and not re.search(
            "(?:别|不要|不用).{0,6}(?:笑|逗|讽刺|阴阳|反讽|反话)|难受|伤心|难过|害怕|住院|对不起|我错了",heard):
        pressure=re.search("讽刺|说反话|阴阳怪|替你.{0,4}决定|尊重.{0,12}(?:但|所以|可是)|迟到|放鸽子|又忘了",heard)
        if acting_request(heard) and re.search("反讽|反话|阴阳",heard):
            pressure=True
        ironic=re.search(r"可真|还叫|还真是|掐得真准|真是辛苦|这就是.{0,6}(?:所谓|尊重)|倒是.{1,5}(?:准时|体贴)|那我.{0,12}(?:签字|签个字|鼓掌|谢谢)",line)
        if pressure and ironic:
            return "反讽",force if force is not None else .74
    if color in ("","认真","严肃") and re.search("极度认真|非常认真|严肃一点|郑重|说真的.{0,15}(?:重要|认真)",heard):
        if re.search("说实话|认真|同意|在乎|介意|重要|敷衍|态度|负责|慎重|不愿意",line):
            return "严肃",force if force is not None else .83
    return color,force


def attitude(line,mood,chosen):
    if chosen in COLOR:
        return chosen
    if re.search("逗我|故意|看我急|捉弄|哈哈|嘿嘿|骗我|好啊你",line):
        return "打趣" if mood not in ("生气","难过") else "反问"
    if re.search("凭什么|谁说|难道|还是你|怎么可能|不是说",line):
        return "反问"
    if mood=="惊讶":
        return "惊住"
    if mood in ("慌张","害怕","不安","困惑","担心"):
        return "试探"
    if mood in ("生气","不耐烦"):
        return "不服"
    if mood in ("亲近","难过","疲倦"):
        return "轻声"
    if mood=="欣喜":
        return "打趣" if "？" in line else "释然"
    if mood=="好奇" or "？" in line:
        return "试探"
    return ""


def contour(seconds,mood,line,focus,amount,chosen,index,*,focused=True):
    import numpy as np
    key=attitude(line,mood,chosen)
    t=np.linspace(0,seconds,max(18,round(seconds*100)))
    if not key or seconds<.18:
        return np.zeros_like(t),np.zeros_like(t)
    lead,emph,dip,ending,boost=COLOR[key]
    p=focus*seconds
    def bell(where,width):
        return np.exp(-((t-where)/width)**2)
    # Local accents can overlap on short words. Shorten both the approach and
    # release rather than stretching them across every remaining syllable.
    window=min(.205,max(.07,seconds*.132))
    before=bell(p-window*1.2,window*1.29)
    hit=bell(p,window*.97)
    after=bell(p+window*1.26,window*1.17)
    if not focused:
        before=hit=after=0.
    end=np.clip((t-seconds+.28)/.21,0.,1.)
    start=bell(.14,.24)
    weight=amount*min(1.,seconds/.59)
    if index and key=="惊住":
        weight*=.6
    pitch=lead*(.91*start-.44*before)+emph*hit+dip*after+ending*end
    energy=(2.05+boost)*hit-.96*before-1.28*after+boost+.5*lead*start-1.09*end
    if key=="打趣":
        pitch+=.91*bell(max(.21,seconds-.34),.17)
        energy-=.89*bell(seconds-.31,.185)
    elif key=="反问":
        pitch-=1.27*bell(seconds-.27,.145)
    elif key in ("试探","轻声"):
        energy-=1.21*end
    elif key=="不服":
        energy+=.9*start
    return weight*pitch,weight*energy

# Prosodic particles are already present in the spoken words. Never add a
# suffix to a sentence or substitute a different word for it in synthesis.
CALL=re.compile(r"^[，。？！…“‘ \t]*(哎呀|哎哟|诶|欸|哎|啊|唉|咦|哦|噢|嗯|唔|呃|嘿|哈|嚯|嘶|哇)(?=[，,。！？!?…—、~～\s]|$)")
FINAL=re.compile(r"([吗呀啊嘛吧呢呗咯噢哦啦哟诶欸呐哇喽])[\s”’！？!?。，,…—~～]*$")


def voice_memory(lines):
    """Describe recent repetitions to the speaker, without forcing a rewrite."""
    from collections import Counter
    recent=lines[-5:]
    starts=Counter(m[1] for line in recent if (m:=CALL.search(line)))
    ends=Counter(m[1] for line in recent if (m:=FINAL.search(line)))
    habits=[label+"用过“"+v+"”" for label,words in (("开头",starts),("收尾",ends))
            for v,n in words.items() if n>=2 or label=="开头" and recent[-1].lstrip("… ").startswith(v)]
    if sum(bool(re.search("…|——",v)) for v in recent[-3:])>=2:
        habits.append("刚才已经好几次说到一半停很久")
    if any("还是" in s and "？" in s for s in recent[-2:]):
        habits.append("自己刚才已经替他猜过答案，这回更想听他的原话")
    if len(recent)>=2 and all("？" in v or "?" in v for v in recent[-2:]):
        habits.append("连着两回都在问他，自己在意的看法还没说多少")
    if len(recent)>=2 and all(len(v)>36 for v in recent[-2:]):
        habits.append("已经连着讲了两大段")
    return habits


def inflections(line,seconds,mood,color,amount,n):
    import numpy as np
    pitch,db,stretch=np.zeros((3,n))
    t=np.linspace(0.,seconds,n)
    start=CALL.search(line)
    final=FINAL.search(line)
    if start:
        word=start[1]
        width=min(seconds,.27*len(word)+.043)
        phase=t/width
        early=np.exp(-((phase-.23)/.27)**2)
        late=np.exp(-((phase-.78)/.29)**2)
        if word in ("嗯","呃","唔","唉"):
            pitch+=(-.52*early+1.5*late) if "？" in line[:5] else -.67*early-.99*late
            db-=1.52*early+.52*late
            stretch+=.16*(early+late)
        elif word in ("咦","欸","诶","啊") and re.search("[？?]",line[:4]):
            pitch+=-1.23*early+1.96*late
            db+=1.16*late
            stretch+=.19*late
        elif word in ("哦","噢") and mood not in ("惊讶","欣喜"):
            pitch+=.48*early-1.52*late
            db-=1.36*late
            stretch+=.17*(early+late)
        else:
            pitch+=1.6*early-.92*late
            db+=1.02*early-1.34*late
            stretch+=.085*early
    if final and (not start or final.start()>=start.end()):
        word=final[1]
        sigma=min(.17,.32*seconds)
        weak=np.exp(-((seconds-t-.091)/sigma)**2)
        fade=np.clip(1-(seconds-t)/max(.17,sigma*1.8),0,1)
        rising=bool(re.search("[?？]",line[final.end(1):]))
        if word in "嘛呗咯" or color=="不服":
            pitch-=.74*fade
            stretch+=.09*weak
        elif word in "呀啦诶欸哇哟":
            pitch+=.95*weak-(.18 if rising else 1.04)*fade
            db+=.5*weak
            stretch+=.076*weak
        elif rising or color in ("试探","反问"):
            pitch+=1.07*fade-.42*weak
            stretch+=.086*weak
        else:
            pitch-=.72*fade
            stretch+=.10*weak
        db-=(1.22 if rising else 1.93)*fade
    return pitch*amount,db*amount,stretch*amount
