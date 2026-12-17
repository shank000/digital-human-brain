"""Private writing from new, checkable experiences. No raw chats, camera or feed text."""
from dataclasses import dataclass
import re

from . import affect, home, mind, phone, study, trends
from .store import compact, terms

# Episodes are made by home.apply. Other origins (including website text) are
# never interpolated into a writing request.
SUBJECTS={"pendulum":"铜坠的摆动","longswing":"铜坠的摆动","chime":"窗边的风铃","sand":"翻沙漏",
          "fan":"喝茶","taste":"喝茶","tea":"喝茶","mix":"调色","plant":"绿植","water":"绿植",
          "read":"翻速写本","music":"试旋律","open":"窗户开合","shut":"窗户开合","draw":"画桥","listen":"听雨"}
MOTIFS={
    "玻璃上的水":r"水珠|水滴|雨珠|雨滴|雨点|雨水|挂着.{0,3}水|玻璃.{0,4}水",
    "天气":r"雨|阵雨|细雨|雨歇|云散|阴天",
    "窗边":r"窗|玻璃",
    "灯光":r"台灯|灯亮|灯光|光晕|暖光|灯下|开灯|亮起",
    "桥":r"画桥|桥面|桥上|那座桥|桥边",
    "泡茶":r"茶水|热茶|茶温|泡茶|杯里|喝茶|茶杯|杯子",
    "调色":r"调色|颜料|画板|颜色|色块",
    "绿植":r"盆土|浇水|花盆|绿植|土壤",
    "音乐":r"旋律|拍子|音符|尾音|节拍",
}


def motifs(text):
    return {k for k,p in MOTIFS.items() if re.search(p,text)}


def repeated(text,previous):
    key=re.sub(r"\W","",text)
    features=motifs(text)
    words=terms(key)
    for i,row in enumerate(previous):
        old=re.sub(r"\W","",row["text"])
        if key==old or min(len(key),len(old))>=9 and (key in old or old in key):
            return True
        other=terms(old)
        common=len(words & other)
        if common>=5 and common>=.55*min(len(words),len(other)):
            return True
        if i<8:
            shared=motifs(old)&features
            if len(shared)>=3 or "玻璃上的水" in shared and len(shared)>=2:
                return True
    return False


@dataclass(frozen=True)
class Idea:
    subject:str
    event:str
    at:float
    reading:str=""
    exercise:int=0

    def current(self,b):
        if self.reading:
            item=b.discovery.find(self.reading)
            return bool(b.s["phone_on"] and item and item["at"]==self.at and trends.fresh(item,b.clock()))
        if self.exercise:
            return bool(b.store.db.execute("SELECT 1 FROM current_study WHERE id=? AND at=?",
                                           (self.exercise,self.at)).fetchone())
        return True


def describe(e):
    op=e["op"]
    if op=="tea":return "新泡了一杯茶，水还烫着。"
    if op=="fan" and e["ok"]:return "给杯里的茶扇了扇风，温度降了一些。"
    if op=="taste" and e["ok"]:return "茶已经凉了，我把它喝完了。" if e["before"]["degrees"]<33 else "不烫了，喝完这杯茶。"
    if op=="taste" and e["before"]["degrees"] is not None:return "茶还烫，没喝，先搁着。"
    if op=="plant":return "看了看盆土，"+("有些干了。" if e["before"]["wet"]<.36 else "还不用浇水。")
    if op=="water":return "给绿植浇了水，土湿润了。" if e["ok"] else "土还很湿，水壶又被我放回去了。"
    return home.spoken(e["effect"])[:100]


def materials(b,now,previous):
    """Prefer a new experience and a different subject over another weather caption."""
    s=b.s
    since=max(now-24*3600,previous[0]["at"] if previous else 0)
    options=[]
    sequences={}
    for event in reversed(s["home"]["episodes"]):
        what=SUBJECTS.get(event["op"])
        if not what or not since<event["at"]<=now:
            continue
        if event["op"]=="tea" or what not in sequences:
            sequences[what]=[]
        sequences[what].append(event)
    for what,events in sequences.items():
        options.append(Idea("画室 · "+what,"".join(describe(e) for e in events[-3:]),events[-1]["at"]))
    for row in b.living.desk.public().get("items",[]):
        if not since<row["at"]<=now:
            continue
        subject=row["topic"]
        if (not study.TOPIC.fullmatch(subject) or study.PRIVATE.search(subject) or trends.RISK.search(subject)
                or row.get("reading") and not s["phone_on"]):
            continue
        options.append(Idea("自学 · "+subject,"练习进展："+subject+"，"+row["status"]+"。",row["at"],exercise=row["id"]))
    if s["phone_on"]:
        for note in s["phone"]["notes"][:12]:
            if (note.get("status")!="read" or note.get("title_only") or note.get("topic") not in phone.TOPICS
                    or not since<note["at"]<=now or not trends.fresh(note,now)):
                continue
            reaction=[x for x in note.get("reaction",()) if x in affect.READING]
            subject=note["topic"]
            detail="阅读了关于"+subject+"的一小段公开文字。"
            if reaction:
                detail+="当时有点"+"、".join(reaction[:2])+"。"
            options.append(Idea("阅读 · "+subject,detail,note["at"],reading=note["id"]))
    # A continuing state is not a transition. An unchanged lamp or an
    # unchanged sky cannot generate a fresh entry every six hours.
    sky=s.get("climate") or {}
    if s["world"]["rain"]["source"]=="room":
        at=sky.get("at",s["world"]["rain"]["at"])
        if (not previous or since<at<=now) and not any("天气" in motifs(r["scene"]+r["text"]) for r in previous[:3]):
            label=sky.get("label") or ("有雨" if s["world"]["rain"]["value"]=="on" else "无雨")
            options.append(Idea("窗外 · "+label,"此刻虚拟画室窗外"+label+"。",at))
    blocked={r["scene"] for r in previous[:3]}
    used=[r["scene"].split(" · ")[0] for r in previous[:6]]
    seen=set()
    def priority(idea):
        family=idea.subject.split(" · ")[0]
        return (family!="窗外",family not in used[:1],-used.count(family),idea.at)
    for seed in sorted(options,key=priority,reverse=True):
        if seed.subject in seen or seed.subject in blocked or not seed.current(b):
            continue
        if repeated(seed.event,previous):
            continue
        seen.add(seed.subject)
        yield seed


def prompt(s,now,idea,previous,*,retry=False):
    # Give the writer the motifs to leave alone, never entire earlier paragraphs.
    old=sorted(set().union(*(motifs(r["scene"]+r["text"]) for r in previous[:6])))
    current=mind.feelings(s,now)
    return compact({"经历":idea.event,"同时有的感受":list(current["feelings"])[:3],
                    "此刻想做":list(current["aims"])[:2],"最近反复写过的意象":old,
                    "换个角度":retry})
