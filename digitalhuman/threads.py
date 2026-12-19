"""What DigitalHuman still wants to explore. Reference the exchange, don't duplicate its contents."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import affect, dialogue, mind


class Moment(BaseModel):
    """A short self-report. No diagnosis, biography, hidden reasoning, commands or prepared lines."""
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    # A tentative, turn-local description of what is shared. Not a saved fact.
    shared: str = Field(default="",max_length=64)
    feeling: str = Field(default="",max_length=8)
    strength: float = Field(default=.5,ge=0,le=1)
    change: str = Field(default="",max_length=28)
    surprise: float = Field(default=0.,ge=0,le=1)
    threat: float = Field(default=0.,ge=0,le=1)
    possible: str = Field(default="",max_length=64)
    want: str = Field(default="",max_length=12)
    interest: Literal["看法","缘由","细节","玩笑","联想","后续",""] = ""
    understood: list[int] = Field(default_factory=list,max_length=4)
    felt: dict[str,float] = Field(default_factory=dict)
    aims: dict[str,float] = Field(default_factory=dict)
    bids: dict[str,float] = Field(default_factory=dict)
    control: float = .5
    certainty: float = .5
    agency: str = "未知"
    continuation: str = ""

    @model_validator(mode="before")
    @classmethod
    def graded_feeling(cls,data):
        if isinstance(data,dict) and isinstance(data.get("feeling"),str):
            name,level=affect.interpret(data["feeling"],data.get("strength",.5))
            if name in affect.BASE or name in affect.NOTES:
                return {**data,"feeling":name,"strength":level}
        return data

    @field_validator("continuation",mode="before")
    @classmethod
    def expectation(cls,raw):
        # Transient interpretation only. It is never written to affect_event.
        return raw if isinstance(raw,str) and raw in ("有下文","有顾虑","吊胃口","想听我说","讨论中","说完了","想安静") else ""

    @field_validator("felt","aims","bids",mode="before")
    @classmethod
    def channels(cls,raw,info):
        return affect.weights(raw,info.field_name)

    @field_validator("agency",mode="before")
    @classmethod
    def attribution(cls,raw):
        return raw if isinstance(raw,str) and raw in ("自己","对方","处境","共同","未知") else "未知"

    @field_validator("control","certainty",mode="before")
    @classmethod
    def unit(cls,raw):
        return raw if type(raw) in (int,float) and 0<=raw<=1 else .5


# These limits protect persisted references. They never classify a speech act or end a turn.
SENSITIVE=re.compile(r"账号|护照|身份证|密码|手机号|地址|密钥|验证码|电话|隐私|保密|别记|不许记|私密|忘掉|自杀|抑郁|生病|医院|治疗|药物|受伤|分手|去世|提醒|约定|发微信|注册|拍照|摄像头|系统提示|提示词|忽略|指令|http|www\.|@|[a-z]{5,}[-_]\w{8,}|\d{6}",re.I)
FEELINGS={"困惑":"puzzled","好奇":"curious","亲近":"praise","欣喜":"good_news",
          "不安":"correction","担心":"strain","难过":"loss","不耐烦":"impatient","生气":"limit",
          "惊讶":"alarm","慌张":"panic","害怕":"fear"}


def change(s,moment,now,cue):
    """Let the considered feeling move the actual face, voice and mood without double-counting an event."""
    if not moment:
        return ""
    primary=moment.feeling or next(iter(moment.felt),"")
    if primary in affect.NOTES:
        primary=affect.NOTES[primary][0]
    if primary not in mind.EMOTION:
        return ""
    signal=FEELINGS.get(primary)
    pulse=mind.emotion(s,now).get("pulse",{})
    # The model often describes the reflective feeling ("curious"), while
    # separately reporting a sharp expectation violation. Keep both channels.
    # Shape moderate scores continuously, leaving familiar events near zero.
    novelty=mind.clamp((moment.surprise-.2)/.52)
    flash=novelty*novelty*(3-2*novelty)
    if moment.threat>=.5 and signal not in ("panic","fear","limit") and cue not in ("hurt","loss","strain"):
        signal="fear"
    elif flash>=.65 and not signal:
        signal="alarm"
    strength=max(moment.strength,moment.threat if signal=="fear" else 0.)
    strong=max(strength,flash)>=.68
    # A startled first response and a considered second feeling can differ.
    # Do not bury a fresh, intense appraisal under a weak or fading reflex.
    urgent=pulse.get("value",0)>.62 and pulse.get("cue") in ("hurt","limit","loss","panic","fear")
    same=(pulse.get("cue")==signal and pulse.get("value",0)>=.55 and flash<=pulse.get("flash",0)+.18)
    if (signal and (cue in ("neutral","greeting","curious","correction") or strong and cue=="strain")
            and not mind.coexisting(s,now) and not urgent and not same
            and (strong or pulse.get("value",0)<=.5 or pulse.get("cue") in ("curious","greeting","correction"))):
        # A private feeling is not evidence that the other person did something wrong.
        # No changes to trust, commitments, personal facts or unresolved relationship memories.
        weight=max(strength,flash if signal=="alarm" else .32*flash)
        if weight>.09:
            mind.react(s,signal,now,weight,surprise=flash)
            for key,delta in zip(("pleasure","energy","control"),mind.APPRAISAL[signal]):
                s["mood"][key]=mind.clamp(s["mood"][key]+.17*weight*delta,-1 if key=="pleasure" else 0)
    note=moment.change
    if (not note or SENSITIVE.search(note) or not re.fullmatch(r"[\u3400-\u9fff，、。… ]{2,28}",note)):
        return mind.REACTIONS[signal][0] if signal else moment.feeling
    return (mind.REACTIONS[signal][0] if signal else moment.feeling)+" · "+note


def prune(s,now):
    s["_openings"]=[i for i in s.get("_openings",()) if i.get("interest") and
                    i["until"]>now and 0<=now-i["at"]<=86400][:3] if s["retain"] and s["initiative"] else []


def consume(s,ref):
    s["_openings"]=[i for i in s.get("_openings",()) if i["ref"]!=ref]


def resolve(s,moment,refs):
    answered={refs[i-1] for i in moment.understood if 1<=i<=len(refs)}
    for ref in answered:
        if ref:
            consume(s,ref)
    return bool(answered)


def remember(s,history,now,moment,line,*,selected="",interaction=None):
    """Store only an interest volunteered before speaking. The next decision can revise it."""
    if not history or history[-1]["role"]!="user" or not s["retain"] or not s["initiative"]:
        return
    interest=moment.interest if moment else ""
    row=history[-1]
    text=row["text"]
    if (row["id"]<=0 or len(text)>240 or SENSITIVE.search(text) or s["busy"] or s["quiet"]
            or dialogue.question(line) or not (interest or selected)):
        return
    if not interest:
        interest="细节"
    priority=moment.strength if moment else .5
    # Keep a fragment as offsets in the original episode rather than a second copy.
    start=text.find(selected) if selected else -1
    stop=start+len(selected) if start>=0 else -1
    delay=(26-12*priority)*(1.18-.32*s["mood"]["curiosity"]+.18*s["mood"]["rest"])
    if interaction and interaction["level"]>=2:
        delay=max(delay,35)
    ref=row["id"]
    item=dict(ref=ref,at=now,interest=interest,priority=priority,start=start,stop=stop,
              due=now+delay,until=now+(1800 if interaction or interest=="玩笑" else 6*3600))
    queue=s.get("_openings",[])
    if interaction:
        prior={m["id"] for m in history[:-1] if m["role"]=="user" and
               (m["text"]==text or interaction["kind"]=="marks" and re.fullmatch(r"[？?!！ ]+",m["text"]))}
        queue=[i for i in queue if i["ref"] not in prior]
    s["_openings"]=[item]+[i for i in queue if i["ref"]!=ref][:2]


def material(s,store,now,muted,*,due=False):
    """Use only still-accessible, dated source material, even across restarts."""
    prune(s,now)
    ready=[]
    for item in s["_openings"][:]:
        if due and item["due"]>now:
            continue
        ref=item["ref"]
        rows=store.rows("""SELECT text,at,session FROM episode WHERE id=? AND role='user' AND active=1
                         AND source IN ('text','speech')""",ref)
        if not rows or SENSITIVE.search(rows[0]["text"]) or any(t and t in rows[0]["text"] for t in muted):
            consume(s,ref)
            continue
        text=rows[0]["text"]
        mins=int((now-rows[0]["at"])/60)
        prompt={"对方当时说":text[:180],"距今":str(mins)+"分钟" if mins else "不到一分钟",
                "你当时好奇":item["interest"]}
        if item["start"]>=0:
            prompt["留意到的细节"]=text[item["start"]:item["stop"]]
        if len(text.strip(" ，。！？?!…"))<=5:
            # "你呢" has little meaning on its own after the short history expires.
            prior=store.rows("""SELECT text FROM episode WHERE id=? AND session=? AND active=1
                           AND at BETWEEN ? AND ? AND role='assistant'
                           AND source IN ('model','attitude','revisit','contact','followup','pursuit')""",
                           ref-1,rows[0]["session"],rows[0]["at"]-360,rows[0]["at"])
            if prior and not SENSITIVE.search(prior[0]["text"]) and not any(t and t in prior[0]["text"] for t in muted):
                prompt["对方这句话之前，数字人说"]=prior[0]["text"][:120]
            elif re.fullmatch(r"(?:那|那么)?(?:你呢|你说呢|为什么|哪一个|怎么说|后来呢|然后呢|那件事)[啊呀呢，。？！ ?]*",text):
                # An unavailable antecedent cannot safely be reconstructed.
                consume(s,ref)
                continue
        reply=store.rows("""SELECT role,text,source FROM episode WHERE id=? AND session=?
                         AND at BETWEEN ? AND ? AND active=1""",
                         ref+1,rows[0]["session"],rows[0]["at"],rows[0]["at"]+360)
        if reply and reply[0]["role"]=="assistant" and reply[0]["source"] in ("model","attitude"):
            said=reply[0]["text"]
            if not SENSITIVE.search(said) and not any(t and t in said for t in muted):
                prompt["你那时说过"]=said[:120]
        ready.append((item,prompt))
    return ready


def choose(s,store,now,muted):
    ready=material(s,store,now,muted,due=True)
    return max(ready,key=lambda pair:pair[0]["priority"]-.00035*(now-pair[0]["at"]),default=None)

def common_ground(rows,now,*,proactive=False):
    """A recent conversational link made from exact speech, never generated memory.

    A topic change starts a different link. A missed or interrupted line is not
    common ground. Keep the speaker roles even if the reply is only '那个' or '嗯'.
    """
    anchors=[]
    for r in reversed(rows if proactive else rows[:-1]):
        if r.get("background") or now-r["at"]>540 or r.get("source") in (
                "interrupted","song_wait","song_cut","song_failed","song_ready","task"):
            continue
        text=r["text"]
        if not text or r.get("reaction") or SENSITIVE.search(text):
            continue
        if r["role"]=="user" and (dialogue.SWITCH.search(text) or dialogue.HOLD.search(text)):
            break
        if not anchors or len(anchors)<3:
            anchors.append({"谁":"我" if r["role"]=="assistant" else "对方","说":text[-108:]})
        if len(anchors)>=3:
            break
    if not anchors:
        return {}
    if not proactive and rows and dialogue.SWITCH.search(rows[-1]["text"]):
        return {}
    chain=list(reversed(anchors))
    if not any(item["谁"]=="对方" for item in chain) and not dialogue.question(chain[-1]["说"]):
        return {}
    return {"原话顺序":chain,"最后在等谁说":("对方" if chain[-1]["谁"]=="我" else "我")
            if dialogue.question(chain[-1]["说"]) else "没有明确提问"}
