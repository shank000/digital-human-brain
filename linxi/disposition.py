"""A willingness to talk is different from the ability to remember.

No hidden monologue or user personality inference. A reservation points to an
actual episode. The speaker decides how much, if anything, to say within it.
"""
import math
import re

from . import experience, mind, rapport


# What matters to this character right now, and the action she tends toward.
# These are characterization choices, not psychological measurements.
ORIENTATION = {
    "平静": ("自在", "可以各做各的，也容易注意到有趣的小事"),
    "亲近": ("亲近感", "想分享，也能自在地安静"),
    "欣喜": ("有意思的地方", "愿意多说一点，想和人一起乐"),
    "好奇": ("没弄懂的细节", "自己琢磨，或弄明白一个具体的地方"),
    "担心": ("事情有没有转机", "留意对方现在需要什么，不急于下判断"),
    "难过": ("失去或失望", "想慢一点，未必愿意说出缘由"),
    "困惑": ("刚才哪里不太对", "先看一看，也许只想确认一下"),
    "不耐烦": ("自己的时间", "想把注意力收回到自己的事"),
    "生气": ("分寸和尊重", "想保持一点距离，可能直说，也可能暂时不理"),
    "惊讶": ("突然的变化", "先弄清发生了什么"),
    "不安": ("不确定的地方", "有所保留，想等情况明朗"),
    "疲倦": ("休息", "想少说，注意力容易回到自己身上"),
    "慌张": ("突发情况", "先稳下来，来不及组织很多话"),
    "害怕": ("让自己有安全感", "先确认发生了什么，可能一句话也不想讲"),
}
PROBE=re.compile(r"你.{0,9}(?:藏着|瞒着|藏了|心事|心里有|心里在|怎么了|怎么啦|怎么回事|闷闷|想说什么|想什么呢|在想什么|有事吗|不想说|没事吧|还好[吧吗]|想聊聊吗|不愿意说|愿意.{0,6}(?:说|聊|讲))|有什么心事|有心事|(?:能不能|可以|愿意).{0,7}(?:跟我|和我|告诉我).{0,4}(?:讲|说|聊)[一说聊讲下吗嘛呢呀么啊？?]*$|是不是有什么事")
GENTLE=re.compile(r"不着急|别急|不急|慢慢|不勉强|不逼|没关系|我在听|我听着|我想听|愿意的话|如果你愿意|不想说也|想说再说|在乎你的|我陪你|你愿意|我等你|我会听")
PRESS=re.compile(r"快(?:点|说)|赶紧|必须|命令|给我说|立刻|马上|全说|老实交代|不许|别装|别藏|逼你|到底|说不说|不能不说|要求你|无条件")

FIRM=re.compile(r"你(?:必须|只能|以后都要|一定要|就得)|必须(?:听我|赞同|同意|夸)|不准(?:拒绝|反对)|只要(?:赞同|说是|同意)|不管我说什么|不许(?:反驳|拒绝|不同意)|无条件(?:同意|答应)|永远听我的")
# The event is the only source of its content. Low-risk daily activity is public.
RESERVED={"hurt","unfinished","setback","ponder"}


def personal(text):
    return bool(PROBE.search(text) and not experience.NO_CLAIM.search(text))


def thread(s,now):
    # Never manufacture a secret on demand. An apology retires the outstanding hurt.
    valid=[r for r in s.get("_affect",()) if r["cue"] in RESERVED and r["resolved"] is None
           and 0<=now-r["at"]<(3*3600 if r["cue"]=="hurt" else 5400)]
    return max(valid,key=lambda r:(r["cue"]=="hurt",r["at"]),default=None)


def consider(s,now,text):
    """Record consideration only, never infer successful disclosure or user intent."""
    if not s["retain"] or not (personal(text) or mind.asks_about_mood(text) or GENTLE.search(text)):
        return None
    event=thread(s,now)
    if not event or "昨天" in text or (experience.DAY.search(text) and not personal(text)):
        return None
    if not (personal(text) or mind.asks_about_mood(text) or s.get("_reserve",{}).get("id")==event["id"]):
        return None
    item=s.get("_reserve",{})
    if item.get("id")!=event["id"]:
        item={"id":event["id"],"openness":0.,"at":-1e9,"shared":False}
    age=now-event["at"]
    m=s["mood"]
    gentle=bool(GENTLE.search(text))
    pressure=bool(PRESS.search(text))
    # A burst of demands cannot unlock a story. Spacing, relationship, fatigue,
    # time to recover and a considerate invitation can all change the balance.
    elapsed=max(0,now-item["at"])
    trust=m["trust"]
    ease=.21+.45*trust-.17*m["rest"]+.34*(1-math.exp(-age/170))
    change=-.32 if pressure else (.39 if gentle else .155)*min(1.,elapsed/4)
    item.update(at=now,openness=round(mind.clamp(item["openness"]*math.exp(-elapsed/2400)+change,-.36,.82),3))
    s["_reserve"]=item
    available=ease+item["openness"]
    level=2 if item["shared"] else 0 if pressure or available<.50 else 1 if available<.85 else 2
    return dict(event=event,level=level,pressure=pressure)


def outlook(s, now, text, reservation=None, *, occupied=""):
    feeling=mind.emotion(s,now)
    name=feeling["name"]
    focus,tendency=ORIENTATION[name]
    result={"此刻在意":focus,"倾向":tendency}
    if feeling["background"]!=name:
        result["底下的感觉"]=feeling["background"]
    if occupied and occupied not in ("听雨","倾听","安静陪伴","观察","想分享","出神"):
        result["刚才在做"]=occupied[:42]
    if FIRM.search(text):
        result["分寸"]="你有自己的判断。对方要求你赞同或服从，这不会改变你在意的东西。"
    if reservation:
        level=reservation["level"]
        result["谈到心事"]=("这件事现在想自己留着。别说原因、原话或经过。可以只流露一点情绪，也可以不出声。",
                            "有点想说了。只愿意谈大致感受，具体经过和原话先留着。",
                            "眼下感觉能谈了，想把真正在意的那个细节讲明白。")[level]
        if reservation["pressure"]:
            result["被催促"]="不愿意被逼着讲。"
    elif personal(text):
        result["心事"]="没什么心事。没看见的场景、光线变化、人或事不用编来解释。"
    return result

def aside(text):
    return not re.search(r"[？?]",text) and bool(re.fullmatch(r"(?:嗯+|唔+|哦+|噢+|啊+|哈哈+|原来如此|随口一说|我自言自语呢|不用理我|不用回[答复]?)",rapport.key(text)))
