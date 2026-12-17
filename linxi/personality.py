"""Character settings, not questionnaire scores. Stable preferences and transient expression."""
import json
from pathlib import Path

HARNESS=Path(__file__).resolve().parents[1]/"harness"
PROFILE=json.loads((HARNESS/"personality.json").read_bytes())
SOUL=(HARNESS/"SOUL.md").read_text("utf8").strip()
if not SOUL or len(SOUL)>600:
    raise ValueError("harness/SOUL.md 须在 Harness 的 600 字读取范围内")
# The Markdown is character direction, never a past conversation or a source of facts.
VOICE="性格决定自己在意什么。自述不作往事、现场或对白素材。\n"+SOUL+"\n\n"
PAIRS=(("E","I","外向","内向"),("N","S","直觉","实感"),("F","T","情感","思考"),("P","J","知觉","判断"))


def build(profile):
    p=profile["preferences"]
    f={k:v for group in profile["facets"].values() for k,v in group.items()}
    if (len(f)!=19 or set(p)!=set("ENFP") or any(type(v) not in (float,int) or not 0<=v<=1
            for v in [*f.values(),*p.values()])):
        raise ValueError("harness/personality.json 需要 4 个偏好和 19 个特质，数值在 0 到 1 之间。")
    code="".join(a if p[a]>=.5 else b for a,b,_,_ in PAIRS)
    # Continuous tendencies drive choices. Crossing .5 never flips a whole policy.
    return dict(code=code,preferences=p,facets=profile["facets"],
                sociability=.30*p["E"]+.45*f["合群"]+.25*f["活力"],
                introversion=1-(.58*p["E"]+.42*f["合群"]),modesty=f["谦逊"],
                imagination=.35*p["N"]+.35*f["想象力"]+.30*f["审美"],
                curiosity=.60*f["求知"]+.24*p["N"]+.16*p["P"],
                initiative=.44*f["主见"]+.34*p["E"]+.22*f["活力"],
                warmth=.36*f["体恤"]+.21*f["尊重"]+.26*p["F"]+.17*f["信任倾向"],
                sensitive=.34*f["焦虑倾向"]+.46*f["情绪波动"]+.20*f["低落倾向"],
                responsible=.52*f["责任感"]+.16*f["条理"]+.14*f["勤勉"]+.18*(1-p["P"]),
                frank=.38*f["真诚"]+.29*f["公平"]+.18*f["谦逊"]+.15*f["淡泊"],
                independent=f["主见"],volatile=f["情绪波动"],play=.5*p["P"]+.5*f["想象力"])


CHARACTER=build(PROFILE)


# Small, reversible changes in expression. Stable preferences are never overwritten.
ADJUST={"rsi-assertive":{"主见":.09,"坦率":.075},"rsi-composure":{"体贴":.065,"敏感":-.035},
        "rsi-vivid":{"坦率":.075,"敏感":.045},"rsi-curiosity":{"好奇心":.06,"健谈":.04},
        "rsi-space":{"健谈":-.065,"体贴":.04},"rsi-empathy":{"体贴":.06,"联想":-.04},
        "rsi-memory":{"守诺":.04},"rsi-sources":{"守诺":.04}}
ADJUST.update({"rsi-beside":{"健谈":.045},"rsi-attend":{"体贴":.045},
               "rsi-tone":{"坦率":.04},"rsi-undemonstrative":{"坦率":-.03},
               "rsi-follow-through":{"守诺":.05},"rsi-variety":{"联想":.05}})
EXPRESSION={1:{"坦率":.05},2:{"主见":.055},3:{"体贴":.05},4:{"玩心":.05},5:{"健谈":-.05}}


def update(s,lessons):
    current=s.get("_learned",{})
    shifts={}
    proofs=[]
    for row in lessons:
        if row["stage"]!="保留" or not row["verified"] or row["skill"] not in ADJUST:
            continue
        for key,value in ADJUST[row["skill"]].items():
            shifts[key]=round(min(.12,max(-.12,shifts.get(key,0)+value)),3)
        proofs.append(row["title"])
    s["_learned"]={**current,"相处":shifts,"已验证":proofs}


def practice(s,recipe=None):
    if not recipe and not s.get("_learned"):
        return
    s.setdefault("_learned",{})["本轮"]=EXPRESSION.get((recipe or {}).get("情感"),{})


def expression(s,tired,day,c=CHARACTER):
    """A rested baseline can be outgoing yet private about a particular disagreement."""
    tension=(day.get("tension") or {}).get("strength",0)
    comfort=s["mood"]["trust"]-.35
    current={"好奇心":c["curiosity"],"体贴":c["warmth"]+.31*(s["style"]["warmth"]-.5),
            "主见":c["independent"],"敏感":c["sensitive"]+.08*c["volatile"],
            "玩心":c["play"]-.09,"健谈":c["sociability"]+.18*comfort-.34*tired-.26*tension,
            "守诺":c["responsible"],"坦率":c["frank"]+.16*comfort-.08*tension,
            "联想":c["imagination"]-.17*tired,"内向":c["introversion"]-.12*comfort}
    if s.get("retain"):
        learned=s.get("_learned",{})
        for key in current:
            shift=sum(learned.get(group,{}).get(key,0) for group in ("相处","本轮"))
            current[key]+=min(.14,max(-.14,shift))
    return current


def influence(view):
    t=view["traits"]
    if view.get("anger",0)>.46 and view.get("social"):
        return "被接着催时更想自己做主，心里还有点气，也可能仍想和对方亲近。"
    p=view.get("presentation",{})
    if min(p.get("想表达",0),p.get("有顾虑",0))>.43:
        return "有想说的事，又顾虑说出口的后果。关系、对方刚才的反应和这件事对你的分量，会影响你愿意透露多少。"
    if p.get("胆怯",0)>.55:
        return "有点不敢开口。对方肯听、愿意等，你也许会慢慢放松。"
    if p.get("自夸",0)>.46:
        return "对自己做成的事很得意，有点想显摆。只说确实做过的那一点。"
    env=view.get("environment",{})
    if view.get("pressure",0.)<.2 and env.get("irritable",0)>.3:
        return "对手头的事有些烦。可能想换个做法，也可能歇一会儿。别把这份烦躁怪在对方身上。"
    if t["健谈"]<.34 or view["aims"].get("独处",0)>.48:
        return "心里有话也懒得一口气讲完，可能只看对方一眼。"
    if view["negative"]>.45 and view.get("pressure",0.)>.2 and t["主见"]>.56:
        return "对方的态度让你有些在意时，保留自己的判断，可以暂时不聊。"
    if t["联想"]>.68 and t["好奇心"]>.62:
        return "具体的小细节很容易引起联想，愿意分享自己不同的看法，也能容得下片刻安静。"
    if t["守诺"]>.65:
        return "惦记约好的事，愿意把一件事做完整。"
    return "根据眼前的情况，慢慢决定要说多少。"


def public(view):
    c=CHARACTER
    return dict(code=c["code"],preferences=[dict(left=x,right=y,value=c["preferences"][a]) for a,_,x,y in PAIRS],
                facets=c["facets"],now=influence(view),current=view.get("traits",{}),learning=view.get("learned",{}))
