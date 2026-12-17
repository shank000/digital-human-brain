"""Small, replayable reading curriculum. All grades come from the source text.

A correction with the book open is not recall. A technique earns a trial on
another source only after a subsequent closed-book pass. A failed trial or a
withdrawn source removes the recommendation. No raw model text becomes policy.
"""
from datetime import datetime, timedelta, timezone
from hashlib import blake2b
import json
import random
from urllib.parse import urldefrag

from fsrs import Card, Rating, Scheduler

from . import phone

_HALF_HOUR=(timedelta(minutes=30),)
_REVIEW=Scheduler(learning_steps=_HALF_HOUR,relearning_steps=_HALF_HOUR,
                  maximum_interval=30,enable_fuzzing=False)


def schedule(info,passed,now):
    """FSRS uses only independent, objectively marked reading attempts."""
    when=datetime.fromtimestamp(now,timezone.utc)
    if "fsrs" in info:
        card=Card.from_dict(info["fsrs"])
    else:
        identity=(info["url"]+"\n"+info["target"]).encode()
        card=Card(card_id=int.from_bytes(blake2b(identity,digest_size=7).digest(),"big"),due=when)
    card,_=_REVIEW.review_card(card,Rating.Good if passed else Rating.Again,when)
    info["fsrs"]=card.to_dict()
    return (card.due-when).total_seconds()

METHODS={
    "对象":"辨清空缺指的对象。检查词性，别把修饰语当成对象。",
    "关系":"顺着句中前因和后果，核对主语、动作和受影响的对象。",
    "限定":"先看单位、时间、范围和例外，辨清缺的是条件还是结论。",
    "代回":"在心里把候选词放回每处空缺，检查有没有重复、多余或缺失。",
}
MODES={"recall":"独立自测","compare":"对照原文纠错","retest":"合上原文复测","transfer":"换一篇试用"}
STAGES={"try":"待换题验证","kept":"换题通过","retired":"换题未过，已停用"}


def candidate(old,selection=""):
    used={e["method"] for e in old.get("checks",[])[-6:]
          if e.get("method") and not e["ok"]}
    if selection in METHODS and selection not in used:return selection
    preferred="限定" if any(c.isdigit() for c in old["problem"]) else "对象"
    return next((m for m in [preferred,*METHODS] if m not in used),"代回")


def review(rows):
    """Rebuild from current_study only. No orphaned approval after a dispute."""
    playbook={}
    events=[]
    active={}
    for row in rows:
        info=json.loads(row["info"])
        if not info.get("target") or not info.get("url"):continue
        active[row["id"]]=(info["url"],info["target"].casefold(),info.get("excerpt",""))
        for e in info.get("checks",[]):
            if e.get("method") in METHODS or e.get("mode")=="recall":events.append((e["at"],row["id"],e))
    for _,ident,e in sorted(events,key=lambda row:row[:2]):
        method=e["method"]
        if e["mode"]=="retest":
            if e["ok"]:
                playbook[ident]=dict(method=method,basis=ident,stage="try",tested=set(),at=e["at"])
            else:playbook.pop(ident,None)
        elif e["mode"]=="transfer":
            ref=playbook.get(e.get("basis"))
            if not ref or ref["method"]!=method or ref["stage"]=="retired":continue
            if not independent(active[ref["basis"]],active[ident]):continue
            ref["tested"].add(ident)
            ref.update(stage="kept" if e["ok"] else "retired",at=e["at"])
            if not e["ok"]:
                # Another basis for the same instruction can't bring it back.
                # A *later* successful blind retest can start a new trial.
                for old in playbook.values():
                    if old["method"]==method:old["stage"]="retired"
        elif not e["ok"]:
            playbook.pop(ident,None)
    return playbook,active


def independent(a,b):
    if urldefrag(a[0]).url==urldefrag(b[0]).url:return False
    return all(x and y and x!=y for x,y in zip(a,b))


def transfer_choice(options,active,task):
    """Use GEPA's selector on observed independent passes, not model self-ratings.

    One candidate per distinct prompt. A method can be strong overall or
    strong on questions like this one. Incomparable winners keep a chance.
    """
    if len(options)==1:return options[0]
    from gepa.gepa_utils import select_program_candidate_from_pareto_front

    def shape(example):
        text=example[2].replace(example[1],"____")
        return (any(c.isdigit() for c in text),text.count("____")>1)
    cases=[{active[k] for k in item["tested"]} for item in options]
    objectives=[[len(seen) for seen in cases],
                [sum(shape(x)==shape(task) for x in seen) for seen in cases]]
    front={i:{k for k,v in enumerate(scores) if v==max(scores)}
           for i,scores in enumerate(objectives)}
    # The order is most recent first. Reopening the same case gives the same
    # decision and consumes none of the character's behavioural randomness.
    weights=[a+b+(1/(i+2)) for i,(a,b) in enumerate(zip(*objectives))]
    idx=select_program_candidate_from_pareto_front(front,weights,random.Random(task[0]+task[1]))
    return options[idx]


def route(row,info,book,selection=""):
    if row["tries"] and not row["streak"]:
        if info.get("guided") and info.get("matched"):
            return "retest",info["method"],0
        return "compare",candidate(info,selection),0
    if not row["tries"]:
        methods,active=book
        task=info.get("url",""),info["target"].casefold(),info.get("excerpt","")
        choices={}
        for item in sorted(methods.values(),key=lambda x:(len(x["tested"]),x["at"]),reverse=True):
            if (item["stage"]!="retired" and row.get("id") not in item["tested"]
                    and independent(active[item["basis"]],task)
                    and all(independent(active[k],task) for k in item["tested"])
                    and task[1] not in METHODS[item["method"]].casefold()):
                choices.setdefault(item["method"],item)
        if choices:
            item=transfer_choice(list(choices.values()),active,task)
            return "transfer",item["method"],item["basis"]
    return "recall","",0


def clue(old):
    # A previous model answer is data, never a new instruction.
    from .ambition import INVALID
    from .trends import RISK
    last=old.get("answer","")
    return last[:40] if not (phone.UNSAFE.search(last) or INVALID.search(last) or RISK.search(last)) else "未采用"


def exercise(old,mode,method):
    if mode=="compare":
        # This example is deliberately open-book. It is never scored as
        # mastery, and cannot enter the blind test in a later request.
        return ("对照原句修正上次的填空，逐字写出原句中应该填的词，不要解释。",
                {"原句":old["excerpt"],"填空":old["problem"],"上次作答":clue(old),
                 "换个方法":METHODS[method]})
    data={"填空":old["problem"]}
    # Do not give the judge the old guess, title, exemplar or target. Avoid a
    # strategy hint if it happens to contain the actual word being tested.
    if method and old["target"].casefold() not in METHODS[method].casefold():
        data["思路"]=METHODS[method]
    return "独立回想公开资料里的空缺。所有空缺填同一个词，不清楚就写不确定。",data


def report(old,attempt,mode,method,basis,now):
    guided=mode=="compare"
    matched=attempt.casefold()==old["target"].casefold()
    if guided:
        feedback="已对照原文改正，合上资料再测。" if matched else "对照时仍没找准原词，下次换个方法。"
    elif mode=="transfer":
        feedback="换篇后与原文相符。" if matched else "换篇后与原词不符，先停用这个方法。"
    else:
        feedback="与原文相符。" if matched else "跟原文不一致，下次先对照错处。"
    checks=old.get("checks",[])[-11:]+[dict(mode=mode,method=method,basis=basis,ok=matched,at=now)]
    return dict(old,answer=attempt,feedback=feedback,matched=matched,guided=guided,method=method,
                exercise=MODES[mode],checks=checks),bool(matched and not guided)


def coverage(rows,book):
    methods,_=book
    checked=passed=assisted=corrected=0
    for row in rows:
        info=json.loads(row["info"])
        checked+=int(row["tries"]>0)
        passed+=int(row["streak"]>0)
        assisted+=int(bool(info.get("guided")))
        corrected+=int(any(x["mode"]=="retest" and x["ok"] for x in info.get("checks",[])))
    items=[dict(name=v["method"],stage=STAGES[v["stage"]],trials=len(v["tested"]))
           for v in sorted(methods.values(),key=lambda v:v["at"],reverse=True)]
    return dict(checked=checked,passed=passed,assisted=assisted,corrected=corrected,methods=items[:4],
                transfers=sum(v["stage"]=="kept" for v in methods.values()))
