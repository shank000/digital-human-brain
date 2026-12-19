"""Bounded appraisal, recovery toward a temperament, and goal competition.

Magnitudes are tunable character parameters. They are not probabilities, medical
assessments, or labels about the person on the other side of the screen.
"""
import math
import re

from . import affect,dialogue,experience,rapport,routine,engagement

BASE = {"pleasure": 0.13, "energy": 0.28, "control": 0.64, "trust": 0.35,
        "connection": 0.36, "curiosity": 0.52, "rest": 0.23}
TAU = dict(pleasure=360, energy=80, control=290, trust=86400 * 45,
           connection=1400, curiosity=880, rest=1600)
# Goal congruence, novelty/intensity, coping power, affiliation.
APPRAISAL = {
    "praise": (.31, .18, .06, .05),
    "good_news": (.36, .27, .05, .035),
    "hurt": (-.50, .39, .13, -.1),
    "puzzled": (0, .08, -.04, 0),
    "impatient": (-.18, .14, .05, 0),
    "limit": (-.30, .20, .08, 0),
    "loss": (-.44, -.05, -.24, .025),
    "strain": (-.24, .08, -.16, .012),
    "alarm": (-.24, .53, -.36, 0),
    "panic": (-.37, .63, -.48, 0),
    "fear": (-.41, .49, -.51, 0),
    "curious": (.08, .24, .04, .008),
    "soothe": (.21, -.16, .18, .035),
    "correction": (-.06, .06, -.08, .008),
    "rain": (.045, -.04, 0, 0),
    "failure": (-.18, .14, -.21, 0),
    "success": (.08, .03, .12, 0),
    "greeting": (.09, .08, .06, .02),
    "neutral": (0, 0, 0, 0),
}
CUES = [
    ("soothe", r"对不起|抱歉|别担心|我没事了|和好|原谅|误会你了|不(?:再|那么)?(?:紧张|担心|难过|害怕|焦虑|生气)了"),
    ("hurt", r"(?:你|数字人)(?:真是个|就是个|真是|真|就是|可真|太|是个|这个|好|很|这么|也太)?(?:蠢|笨蛋|废物|没用|讨厌(?!我|他|她|什么|谁|这种|这样)|白痴|垃圾|烦人|无聊透了)|我(?:真|很|最|真的)?讨厌你|我不喜欢你了|我不需要你了|滚开|闭嘴"),
    ("loss", r"难过|伤心|难受|沮丧|委屈|心碎|想哭|失恋|离世|去世|分手|失去|离开了我|孤独|好痛苦|哭了|抑郁|舍不得|失落|不(?:太|怎么)?(?:开心|高兴)|心情(?:很差|不好|很糟)|(?:没能?|未)(?:有)?(?:考过|考上|通过|成功|被录取|录取|被录用|录用)|落榜了|被拒绝了|(?:面试|考试|答辩|试镜)(?:还是|又|最终|彻底)?(?:失败了|没过)|(?:我|今天|刚才).{0,5}被.{0,6}骂了"),
    ("strain", r"好烦|很烦|有点烦|好慌|(?<!不)累了|(?:好|真|特别|太|有点|超|挺|很|这么|心|快|有些|有够)累|累(?:坏|死|瘫|趴|得|到|惨)|筋疲力尽|精疲力尽|怕失败|会失败|压力|疲惫|烦躁|焦虑|害怕|紧张|担心|生气|失眠|撑不住|睡不着|想静静"),
    ("praise", r"谢谢|喜欢你|爱你|真好|真棒|很棒|幸好有你|很贴心|好温柔|(?<![不没])想你(?:了|呀|。|！|$|[，,])"),
    ("good_news", r"开心|太棒了|好消息|高兴|成功了|考过|考上(?:了|啦|！|大学|研)|录取|被录用|(?:收到|拿到|等到|接到|获得)(?:了)?(?:.{0,10})(?:录用通知|[Oo][Ff][Ff][Ee][Rr])|通过了|刚通过|顺利通过|升职|晋升了|太好了|中奖|实现了|好兴奋"),
    ("correction", r"不对|说错|记错|改成|纠正|叫错"),
    ("greeting", r"回来啦|回来[了啊]|你好|早安|早上好|晚上好|久等了|晚安|嗨"),
    ("curious", r"好奇|猜猜|有个问题|为什么|你觉得|想知道"),
]
HURT_QUOTE=re.compile(dict(CUES)["hurt"]+r"|讨厌|废物|闭嘴|没用|蠢|烦人|垃圾|笨蛋|白痴")
EMOTION = {
    "平静": ("放松", "soft"), "亲近": ("柔和", "warm"), "欣喜": ("笑意", "joy"),
    "好奇": ("专注", "curious"), "担心": ("凝神", "concern"), "难过": ("低落", "sad"),
    "困惑": ("迟疑", "puzzled"), "不耐烦": ("短促", "impatient"),
    "生气": ("克制", "firm"), "惊讶": ("警觉", "surprise"), "不安": ("犹豫", "concern"),
    "疲倦": ("舒缓", "rest"), "慌张": ("急促", "startle"), "害怕": ("发颤", "fear"),
}


def initial(now):
    return dict(session=1, mood=BASE.copy(), updated=now, last_user=0, last_spoke=0,
                last_self=0, last_activity=now, last_cue="neutral", cue_at=now, last_topic="",
                focus="窗外的雨", target="window", activity="听雨", quiet=False, busy=False,
                presence="here", initiative=True, retain=True, report_camera=False,
                name="", topics=0, goal="看看窗外", relationship_turns=0,
                style={"initiative": .54, "brevity": .46, "warmth": .66},
                world={"rain": dict(value="on", source="room", at=now, confidence=1),
                       "light": dict(value="bright", source="room", at=now, confidence=1)},
                history=[[now, BASE["pleasure"], BASE["energy"]]])


def clamp(x, low=0.0, high=1.0):
    return min(high, max(low, x))


def settle(state, now):
    elapsed = max(0, now - state["updated"])
    mood = state["mood"]
    for k, baseline in BASE.items():
        if k == "connection" and state["presence"] == "here" and not state["quiet"]:
            baseline = .91
        elif k == "curiosity":
            baseline = .81
        elif k == "rest":
            baseline = .08 if state["activity"] in ("听雨", "小憩", "安静陪伴") else .59
        mood[k] = round(baseline + (mood[k] - baseline) * math.exp(-elapsed / TAU[k]), 7)
    state["updated"] = now


def asks_about_mood(text):
    return experience.question(text) or bool(re.search(
        r"你.{0,17}(?:会不会|不觉得|不会|会觉得|不|有点|觉得|是不是|真有点)(?:很|有点)?(?:闷|烦|腻|没意思|无聊)(?:了|吗|啊|吧|[？?]|$)",text)
        or re.search(
        r"你(?:现在|这时|此刻|刚才|今天|自己|的|还|在|怎么|为什么|是不是|感觉|什么|会不会|是|有点|觉得我|是不是嫌我|嫌我|真|会|没|都)*"
        r"(?:心情|情绪|感受|生气|难过|开心|担心|高兴|不安|好奇|累不累|伤心|不耐烦|烦不烦|烦|烦躁|无不无聊|无聊|闷不闷|待腻|没劲|骄傲|得意|胆怯|害羞|别扭|恼火|火大|困惑|紧张|害怕|慌张|慌|吓到|被吓到)"
        r"(?:怎么样|如何|几分|好吗|怎样|是什么|什么样|好不好|好|吗|了|呢|呀|嘛|啊|么|[?？。！! ]|$)",text))


def mood_report(state):
    if state["last_cue"]=="panic" and state["updated"]-state["cue_at"]<55:
        return ("嗯，刚才接连响了几下，我有点慌。" if state["updated"]-state["cue_at"]<12 else
                "刚才吓了一跳。这会儿缓过来了。")
    exchange=rapport.recent(state,state["updated"])
    if exchange and exchange["level"]>=2:
        if state["updated"]-exchange["at"]>36:
            return "刚才有点烦。过了这会儿，已经好多了。"
        action={"marks":"连着几个问号","echo":"同一句话来来回回"}.get(exchange["kind"],"一直催着我回话")
        return ("说实话，是有点生气。" if exchange["level"]==3 else "嗯，有点不耐烦。")+action+"，我不太喜欢这样。"
    if 0<=state["updated"]-state.get("eased_at",-1e9)<90 and state["last_cue"]=="soothe":
        return "这会儿不气了。刚才我以为你在催我，听你解释才知道。"
    day=experience.profile(state,state["updated"])
    if day.get("tension"):
        return ("那句话有点伤我，还没完全过去。" if day["tension"]["cue"]=="hurt"
                else "那会儿有点烦。现在气消了些，还想慢慢来。")
    blend=coexisting(state,remember=True)
    if blend and blend[0]=="欣喜":
        if state["blend"].get("parting"):
            return "有点复杂。替你高兴，也听得出那份舍不得，我想多陪你待一会儿。"
        return "这会儿有两种感觉。" + ("替你高兴，也有些挂心。" if "担心" in blend else "替你高兴，心里也有点难过。")
    name = emotion(state)["name"]
    if day and day["intensity"]>.19 and state["updated"]-state["cue_at"]>70:
        return "这会儿有点"+name+"。"+day["cause"]+"。"
    if state["updated"]-state["cue_at"] < 65:
        reason = {"hurt":"刚才那句话有点刺耳，我想缓一缓。","loss":"听你说起这件事，我也有些难过。",
                  "strain":"听你刚才那么说，我有点挂心。","good_news":"刚才听到了一个好消息。",
                  "praise":"你刚才说的那句话，我挺喜欢。","soothe":"刚才那些话让我松了口气。",
                  "alarm":"刚才那阵动静，让我一下子警觉起来。"}.get(state["last_cue"])
        if reason:
            return f"现在有点{name}。{reason}"
    return {"平静":"挺平静的。嗯，喜欢这样慢慢说话。","疲倦":"有点疲倦，想安静一会儿。",
            "亲近":"这会儿觉得和你更亲近了一点。"}.get(name, f"现在有点{name}，让我理一理。")


def signal(text):
    if rapport.COMPLIMENT.fullmatch(text):
        return "praise"
    if REBUKE.fullmatch(text):
        return "correction"
    if asks_about_mood(text) or re.search(r"你(?:还)?(?:记得|记不记得)我.{0,20}(?:吗|么|哪|为什么|什么|怎么|[？?])",text):
        return "neutral"
    text=rapport.visitor_feelings(text)
    # Corrected attributions are stronger evidence than the rejected wording.
    text=re.sub(r"(?:我)?(?:并|倒|其实)?(?:没(?:有)?|不(?:是|觉得|怎么|太|再)?)(?:很|特别|真的|有点|那么)?(?:累|难过|伤心|生气|害怕|紧张|担心|委屈|失落|焦虑|烦躁|不安)(?!了)", "", text)
    if re.match(r"^(?:数字人[，, ]*)?你(?:是|是不是|也|累|有点|还|怎么|为什么|今天|现在|是不是也).{0,8}累",text) and not re.search("我.{0,7}累|[，。！, ]我",text):
        return "curious"
    # Affect felt by a fictional speaker doesn't by itself describe the visitor.
    # Keep explicit first-person reactions after a shift back to the narrator.
    if re.search(r"(?:我(?:笔下|写的|构思的)|剧本里|故事里|小说里|我在写|我写了个)(?:的|那个|这个|一位|一个|一个叫|那个叫)?(?:人|主角|角色|故事|小说|男孩|女孩|主人公)",text):
        text="，".join(c for c in re.split("[，,。！？；;]",text) if re.search(
            r"(?:^|但是|可是|不过|看完|听完|写完|后来|搞得|害得|让我|其实)我(?:自己|也|就|有点|真的|特别|好|很|挺|却|才|现在|都|还|感觉)",c))
    for name,pattern in CUES:
        if not re.search(pattern,text):
            continue
        if name=="hurt" and (experience.NO_CLAIM.search(text) or re.search("不讨厌|不是说你|不是|不会|不觉得|别觉得|[？?]|吗$|我说的那句|说你.{0,5}不对",text)):
            continue
        if name=="good_news":
            speculative=r"假设|假如|如果|要是|万一|希望能|能不能|会不会|还没|没有?(?:收到|拿到|接到|等到|获得)|不确定|不知道能否|有没有|是不是|会被|能被|想被|还在等|能考上|想考上|没考上|吗[？?。]?$"
            clauses=re.split(r"[，,。！!；;]",text)
            if not any(re.search(pattern,c) and not re.search(speculative,c) for c in clauses):
                continue
        return name
    return "neutral"


REBUKE=re.compile(r"(?:你|数字人)(?:刚才|这么|怎么|干嘛|为什么|还|又|在|竟然|是不是){0,3}(?:凶我|冲我发火|生我气|吼我|嫌我烦|对我这么凶)[呢呀啦吗啊了。！？!?… ]*")


def coexisting(state,now=None,*,remember=False):
    # Answering a later question about the moment is different from performing
    # both emotions in every following sentence.
    item=state.get("blend")
    at=state["updated"] if now is None else now
    if item and 0<=at-item["at"]<(180 if remember else 18):
        return item["feelings"]
    return []


# Intensity changes the immediate response to a disclosure, not whose experience it was.
MILD=re.compile(r"(?:有点儿?|有一点儿?|一点点|稍微|有些|有那么点|略微)(?:儿|小|不太)?(?:难过|伤心|失落|沮丧|委屈|难受|不开心|紧张|累|烦|焦虑|担心|害怕)")
ACUTE=re.compile(r"离世|去世|心碎|痛苦|崩溃|受不了|撑不住|极度|特别|非常|真的很")


def contact(state, text, now):
    """Count one social interaction, even if distinct clauses elicit different feelings."""
    cue=signal(text)
    if asks_about_mood(text):
        appraise(state,"neutral",now,contact=True)
        return
    parts=re.split(r"但(?:是)?|可是|不过|同时|却|[，,。！!；;]",rapport.visitor_feelings(text))
    signals={signal(part) for part in parts}
    negative="loss" if "loss" in signals else "strain" if "strain" in signals else ""
    if "good_news" in signals and negative and not re.search(r"[?？]|如果|比如|假如",text):
        appraise(state,"good_news",now,.74)
        appraise(state,negative,now,.72,contact=True)
        state["blend"]={"at":now,"feelings":["欣喜","难过" if negative=="loss" else "担心"],
                        "parting":"舍不得" in text,"same_turn":True}
    else:
        prior=state["last_cue"]
        recent=now-state["cue_at"]<100
        sharing=(cue in ("loss","strain") and dialogue.PERSONAL.search(text)
                 and not dialogue.REPORTED.search(text) and not experience.NO_CLAIM.search(text))
        strength=1.
        if sharing:
            before=emotion(state,now)
            earlier=feelings(state,now)["feelings"]
            strength=.18 if MILD.search(text) and not ACUTE.search(text) else 1. if ACUTE.search(text) else .65
        appraise(state,cue,now,strength,contact=True)
        if sharing:
            state["response"]["heard"]={"先前":before["name"],"原有余绪":before["background"],
                                        "并存":list(earlier)[:4]}
        if prior=="good_news" and recent and cue in ("loss","strain") and re.search("但是|也有点|矛盾|舍不得|又有点",text):
            state["blend"]={"at":now,"feelings":["欣喜","难过" if cue=="loss" else "担心"],
                            "parting":"舍不得" in text,"same_turn":False}
        elif cue!="neutral" or not coexisting(state):
            state.pop("blend",None)


def sound_reaction(state, event, now):
    """Only separate, credible onsets can escalate a startle. A quiet cue disarms it."""
    if event.kind=="noise" and event.value=="calm":
        state.pop("alarm_at",None)
        return "soothe"
    at=event.observed_at if event.observed_at is not None else now
    age=at-state.get("alarm_at",-1e9)
    if event.confidence>=.75 and age>=.3 and 0<=now-at<=4:
        state["alarm_at"]=at
        if age<=7:
            return "panic"
    return "alarm"


def appraise(state, cue, now, strength=1.0, contact=False,*,external=False):
    settle(state, now)
    mood = state["mood"]
    if cue == state["last_cue"] and now-state["cue_at"] < 90:
        strength *= .45  # habituation
    for k, delta in zip(("pleasure", "energy", "control", "trust"), APPRAISAL[cue]):
        if external and k=="trust":continue
        mood[k] = clamp(mood[k] + strength * delta * (1. if k=="trust" else .62), -1 if k == "pleasure" else .0)
    if contact:
        mood["connection"] = clamp(mood["connection"] - .16)
        mood["rest"] = clamp(mood["rest"] + .031)
        state["relationship_turns"] += 1
    if cue in ("alarm", "curious"):
        mood["curiosity"] = clamp(mood["curiosity"] + .14)
    if cue != "neutral":
        react(state,cue,now,strength,external=external)
        state.update(last_cue=cue, cue_at=now)
    state["history"] = (state["history"] + [[now, mood["pleasure"], mood["energy"]]])[-32:]


# Seconds are tuning values for this character. The event, visible performance,
# background mood and relationship have deliberately different lifetimes.
# name, peak, visible hold, time constant of the release
REACTIONS = {
    "good_news": ("欣喜", .99, 1.6, 4.2),
    "praise": ("亲近", .85, 1.2, 2.8),
    "hurt": ("生气", 1., 1.2, 5.1),
    "puzzled": ("困惑", .79, 1.16, 2.45),
    "impatient": ("不耐烦", .88, 1.44, 3.92),
    "limit": ("生气", .96, 1.96, 5.3),
    "loss": ("难过", .96, 1.9, 6.2),
    "strain": ("担心", .88, 1.25, 4.7),
    "alarm": ("惊讶", 1., .52, 1.32),
    "fear": ("害怕", 1., 1.52, 4.14),
    "panic": ("慌张", .99, 1.72, 4.35),
    "curious": ("好奇", .77, .95, 2.65),
    "soothe": ("亲近", .73, 1.3, 3.6),
    "correction": ("不安", .60, .67, 1.55),
    "rain": ("平静", .37, .74, 1.9),
    "success": ("亲近", .68, .72, 1.9),
    "failure": ("担心", .74, .8, 2.7),
    "greeting": ("亲近", .61, .92, 2.4),
}


def react(state, cue, now, strength, *, surprise=0.,external=False):
    """One new appraisal replaces the foreground, without erasing the previous mood."""
    name, peak, hold, decay = REACTIONS[cue]
    weight = clamp(math.sqrt(strength), .18, 1.)
    impact = .58 + .42*weight
    state["response"] = dict(seq=state.get("response",{}).get("seq",0)+1, at=now, cue=cue, name=name,
        peak=round(peak*weight,3), hold=round(hold*impact,3), decay=round(decay*impact,3))
    if external:
        state["response"]["external"]=True
    if surprise>.12 and cue not in ("alarm","panic","fear"):
        # A short expectation violation can precede a quite different feeling.
        state["response"]["flash"]=round(clamp(surprise),3)


def heard_correction(state,event,now):
    """A confirmed first repair explains its own acoustic startle, not unrelated feelings."""
    startle=state.get("response") or {}
    cut=event.get("overlap",{})
    if (startle.get("cue")=="alarm" and cut.get("近期第几次")==1
            and startle.get("at")==event.get("at") and now>=startle["at"]):
        # Keep the original hit in the voice event. The appraised residue is
        # small enough for the pre-existing mood to matter immediately.
        startle["peak"]=min(startle["peak"],.12)


def emotion(state, now=None):
    now = state["updated"] if now is None else now
    m = state["mood"]
    v, a, c = m["pleasure"], m["energy"], m["control"]
    background = ("不安" if c < .38 or a > .57 else "难过") if v < -.09 else (
        "欣喜" if v>.50 and a>.43 else "亲近" if v>.25 else "好奇" if a>.51 else
        "疲倦" if m["rest"]>.64 else "平静")
    day=experience.profile(state,now)
    tension=day.get("tension")
    if tension:
        background=tension["name"]
    elif day and day["intensity"]>.24 and (day["balance"]>.055 or day["balance"]<-.09):
        background=day["name"]
    exchange=rapport.recent(state,now)
    if exchange and exchange["level"]>=2 and now-exchange["at"]<30 and state["last_cue"] in ("impatient","limit"):
        background="不耐烦"
    floor = clamp(.155 + abs(v-BASE["pleasure"])*.32+abs(a-BASE["energy"])*.22,.15,.49)
    if day:
        floor=max(floor,min(.68,.12+.61*day["intensity"]))
    if state.get("routine_on") and state.get("life",{}).get("mode")=="awake":
        sleepy=routine.needs(state["life"],now)["tired"]
        if not tension and sleepy>.67 and background in ("平静","好奇","亲近","疲倦"):
            background="疲倦"
            floor=max(floor,min(.73,2*(sleepy-.50)))
    surrounding=engagement.view(state)
    if not tension and surrounding and surrounding["irritable"]>max(.34,floor):
        background="不耐烦"
        floor=surrounding["irritable"]
    response=state.get("response")
    transient=0.
    if response:
        age=max(0.,now-response["at"])
        transient=response["peak"]*math.exp(-max(0.,age-response["hold"])/response["decay"])
    damping=.53 if tension and response and response["cue"] in ("greeting","curious","success","rain","soothe","praise") else 1.
    transient*=damping
    name=response["name"] if transient>.14 else background
    if response and response.get("flash",0)>=.65 and age<.74:
        name="惊讶"
        transient=max(transient,response["flash"])
    mixed=coexisting(state,now)
    if not mixed and tension and name!=background:
        mixed=[name,background]
    e={"name":name,"tone":EMOTION[name][0],"expression":EMOTION[name][1],
       "coexisting":mixed, "intensity":round(max(floor,transient),3),
       "background":background,"baseline":EMOTION[background][1],"floor":round(floor,3)}
    if transient>.014:
        peak=response["peak"]*damping
        e["pulse"]={**{k:v for k,v in response.items() if k not in ("heard","external")},"peak":round(peak,3),"age":round(age,3),"value":round(transient,3),
                    "expression":EMOTION[response["name"]][1]}
    return e


def feelings(state,now):
    return affect.profile(state,now,experience.profile(state,now))


def outward(state,now,view=None):
    e=emotion(state,now)
    layer=affect.performance(view or feelings(state,now))
    if layer:
        e.update(layer)
        e["expressions"]={EMOTION[k][1]:round(sum(v for name,v in e["blend"].items()
                               if EMOTION[name][1]==EMOTION[k][1]),3) for k in e["blend"]}
    return e


def delivery(state,now,onset=None):
    """Keep prosody tied to the eliciting event, even while waiting for the cloud.
    A new appraisal always wins. Do not replay a feeling from an unrelated turn.
    """
    current=emotion(state,now)
    pulse=(onset or {}).get("pulse",{})
    if (pulse and pulse["age"]<3 and pulse["seq"]==state.get("response",{}).get("seq")
            and now-pulse["at"]<24 and pulse["value"]>.42):
        current={**onset,"intensity":max(current["intensity"],.9*pulse["value"])}
    day=experience.profile(state,now)
    if (day.get("tension") and current["name"] in ("好奇","平静","亲近") and
            day["intensity"]>.31):
        tone=day["name"]
        current={**current,"name":tone,"tone":EMOTION[tone][0],"expression":EMOTION[tone][1],
                 "intensity":min(.74,day["intensity"]*.82)}
    delivery={key:current[key] for key in ("name","tone","expression","intensity","coexisting")}
    if "pulse" in current:
        delivery["seq"]=current["pulse"]["seq"]
        if current["pulse"].get("flash") and current["name"]=="惊讶":
            delivery["settle"]=current["pulse"]["name"]
    view=feelings(state,now)
    delivery.update(affect.performance(view))
    if view.get("anger",0)>.47 and view.get("social") and current["name"] not in ("惊讶","慌张","害怕"):
        delivery.update(name="生气",tone=EMOTION["生气"][0],expression=EMOTION["生气"][1],
                        intensity=max(delivery["intensity"],view["anger"]))
    if sleep:=routine.drowsiness(state,now):
        delivery["drowsiness"]=sleep
    shade=delivery.get("shade")
    if shade in affect.NOTES and view["feelings"][shade]>.28:
        delivery["color"]=affect.NOTES[shade][4]
    if sound:=affect.affect_color(view,delivery):
        delivery["color"]=sound
    elif delivery["name"]=="生气" and view.get("social"):
        delivery["color"]="严肃" if view["anger"]>.68 else "认真"
    if view["conflict"] and max(view["aims"].values(),default=0)>.38 or delivery.get("hesitation",0)>.4:
        delivery["rhythm"]="犹豫"
        if not sound and not view.get("social") and delivery.get("hesitation",0)>.48:
            delivery["color"]="试探"
    return delivery


def intonation(delivery,color,force):
    """Align just this performance with what she wants the listener to hear.
    Never write a performed emotion into the room, memory or the next turn.
    """
    if force is not None:
        delivery.setdefault("nuance",{})["force"]=force
    sound={"惊惧":"慌张","颤声":"害怕","僵住":"害怕","无力":"难过"}.get(color)
    if not sound:
        return
    nuance=delivery.setdefault("nuance",{})
    power=force if force is not None else max(nuance.get("depth",0.),delivery["intensity"])
    if power<.2:
        return
    channel="hollow" if color=="无力" else "alarm"
    nuance[channel]=max(nuance.get(channel,0.),power)
    delivery.update(name=sound,tone=EMOTION[sound][0],expression=EMOTION[sound][1],intensity=power)
    delivery.pop("settle",None)


def goals(state, now, due=False):
    """Competing actions scored from current drives, perceived cost and commitments."""
    m, style = state["mood"], state["style"]
    idle = max(0, now - max(state["last_user"], state["last_spoke"]))
    refrain = state["busy"] or state["quiet"] or state["presence"] == "away"
    scores = {
        "履行约定": 1.5 if due else 0,
        "安静陪伴": 1.8 if refrain else .16 + .33 * m["rest"],
        "主动聊聊": (m["connection"] + .4*m["trust"] + .32*style["initiative"]
                     + .16 * min(1, idle/200) - .35*m["rest"]) if state["initiative"] else 0,
        "观察环境": .24 + .64*m["curiosity"],
        "整理心情": (1.4 if state.get("exchange",{}).get("space_until",0)>now else .17 + .54*m["rest"] + .4*max(0, -m["pleasure"])),
    }
    if state["initiative"] and not refrain and (env:=engagement.view(state)):
        scores["观察环境"]+=.85*env["explore"]
    if state["initiative"] and not refrain and state.get("_feelings"):
        pulls=feelings(state,now)["aims"]
        for aim,target in (("亲近","主动聊聊"),("分享","主动聊聊"),("陪伴","安静陪伴"),
                           ("表达","主动聊聊"),("探索","观察环境"),("保留","整理心情"),("休息","安静陪伴")):
            scores[target]=min(1.42,scores[target]+.2*pulls.get(aim,0.))
    return sorted([{"name": k, "score": round(v, 3)} for k, v in scores.items()],
                  key=lambda item: -item["score"])


def learn(state, rating):
    style = state["style"]
    changes = {"like": ("initiative", .08), "less": ("initiative", -.21),
               "shorter": ("brevity", .19), "warmer": ("warmth", .14)}
    if rating == "reset":
        state["style"] = initial(0)["style"]
    else:
        k, change = changes[rating]
        style[k] = round(clamp(style[k] + change, .04, .98), 2)
    return state["style"]


def silence_reason(state, now, *, task=False, event=None, conversation=False, after_question=False):
    if state["quiet"]:
        return "已约好保持安静"
    if state["busy"]:
        return "对方正在专注，留到空闲时"
    if state["presence"] != "here":
        return "等待对方回来"
    if not task:
        if state.get("exchange",{}).get("space_until",0)>now:
            return "数字人想先做点自己的事"
        if not state["initiative"]:
            return "自主发言已关闭"
        if after_question:
            # This opportunity exists only after a completed, acknowledged utterance.
            if now-state["last_spoke"]<4:
                return "保留对方的话轮"
            return ""
        if state["topics"] >= 2 and not conversation:
            return "对方没有接话，先各自做点事"
        gap = 35 + (1-state["style"]["initiative"]) * 85
        if conversation and state["last_user"]>state["last_self"]:
            # They joined us. This is now an exchange, not another unsolicited interruption.
            gap=11+(1-state["style"]["initiative"])*9
        if event and event.kind != state.get("last_event_kind"):
            # A genuinely different event may need acknowledgement sooner than idle chatter.
            gap = 7 + (1-state["style"]["initiative"])*12
        if now - state["last_self"] < gap:
            return "刚刚说过话，先等一等"
        if now - max(state["last_user"], state["last_spoke"]) < 6:
            return "保留对方的话轮"
    return ""


def explore(state,row,now):
    """A discrepancy can be exciting or frustrating. It is never social evidence."""
    h=state["home"]
    recent=[e for e in h["episodes"] if e["op"]==row["op"] and 0<=now-e["at"]<3600]
    test=row.get("test",{})
    traits=feelings(state,now)["traits"]
    sensitivity=traits["敏感"]
    surprise=test.get("surprise",0.)*(.7+.35*sensitivity)
    # Same operation, different evidence. A new paint combination or page
    # stays interesting even when the hand motion has become familiar.
    lesson=row["lesson"]
    count=h.get("skills",{}).get(lesson,{}).get("count",0)
    prior=[r for r in recent if r is not row and r["ok"]]
    compares=row["op"] in ("listen","window","read","draw","plant") and row.get("effect")
    different=bool(compares and (prior or row["op"]=="read")
                   and all(r.get("effect")!=row["effect"] for r in prior))
    repetition=max(1,test.get("observations",0) or (count if lesson else len(prior)+1))
    novel=1/math.sqrt(repetition)
    interest=traits["好奇心"]*novel
    changed=bool(test.get("comparison")) and test["observations"]==1
    learning=bool(changed or surprise>.45 or (lesson and count<=1 and repetition==1))
    again=not (learning or different) and repetition>1
    engagement.result(state,now,row["op"],new=learning or different,repeat=again,
                      blocked=not row["ok"],meaningful=changed or surprise>.45)
    if not row["ok"]:
        repeated=sum(not e["ok"] for e in recent)>1
        name,cue=("不耐烦","impatient") if repeated else ("困惑","puzzled")
        strength=.3+.27*sensitivity+(.21 if repeated else 0.)
        valence,control=-.12,-.09
    elif changed or surprise>.45:
        name,cue=("惊喜","good_news") if changed else ("惊讶","curious")
        strength=min(1.,.24+.41*interest+.43*surprise+.15*changed)
        valence,control=(.21,.17) if changed else (.065,.04)
    elif again and (repetition>=3 or engagement.view(state).get("repetition",0)>.6):
        name,cue="无聊","neutral"
        strength=min(.83,.21+.1*repetition)
        valence,control=-.10,-.03
    elif learning or different:
        name,cue="好奇","curious"
        strength=.18+.6*(traits["好奇心"] if different else interest)
        valence,control=.11,.08
    else:
        name,cue="满足","success"
        strength=.13+.24*novel
        valence,control=.08,.055
    row["response"]=dict(feeling=name,strength=round(strength,3))
    m=state["mood"]
    m["pleasure"]=clamp(m["pleasure"]+valence*strength,-1)
    m["energy"]=clamp(m["energy"]+(.22*surprise+.09*strength if name!="满足" else -.02))
    m["control"]=clamp(m["control"]+control*strength)
    m["curiosity"]=clamp(m["curiosity"]+(.19*surprise+.1*interest if test.get("next") else -.06*strength if row["ok"] else .04))
    # Elicited feelings can coexist. Don't replace a fresh personal exchange.
    if now-state["cue_at"]>12 and name!="无聊":
        react(state,cue,now,strength,surprise=surprise,external=True)
    if not row["ok"]:return "setback"
    if changed:return "compared"
    if surprise>.45:return "unexpected"
    if name=="无聊":return "monotony"
    if learning:return "learn"
    if different:return "noticed"
    return "ease"
