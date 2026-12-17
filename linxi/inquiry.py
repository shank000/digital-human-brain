"""Small experiments with visible, repeatable results, in simulated room time.

Only the room executor can add evidence. An initial guess is kept separate
from the measurements and never completes a task or speaks for the visitor.
"""
import math

LENGTH={"pendulum":.16,"longswing":.36}
CYCLES=30
SAND_SECONDS=30.
ACTIONS={
    "pendulum":("数短摆的三十次往返","desk",0.),
    "longswing":("数长摆的三十次往返","desk",0.),
    "sand":("把沙漏翻过来","shelf",2.4),
    "chime":("凑近听听风铃","window",4.2),
}
QUESTIONS={
    "pendulum":"短线上的小铜坠摆三十个来回，要多久？",
    "longswing":"把线放长，同样三十个来回会花多久？",
    "fan":"扇风能带走多少热气？",
    "water":"这盆土还能吸进多少水？",
    "open":"开一条缝，挂在窗边的风铃会响吗？",
    "shut":"合上窗户以后，风铃还会响吗？",
    "chime":"这个开度能让风铃响起来吗？",
}
UNITS={"pendulum":"秒","longswing":"秒","fan":"度","water":"个百分点"}
OTHER={"pendulum":"longswing","longswing":"pendulum"}


def period(op):
    # Small oscillations, pivot to centre of mass. The same period drives the miniature.
    return 2*math.pi*math.sqrt(LENGTH[op]/9.81)


def sand_left(h,now):
    return max(0.,SAND_SECONDS-max(0,now-h["sand_at"])) if h.get("sand_at") is not None else 0.


def instruments(h,now):
    job=h.get("job") or {}
    run=job.get("swing") or h.get("last_swing")
    sand=sand_left(h,now)
    return dict(swing=run,sand_at=h.get("sand_at"),sand_seconds=SAND_SECONDS,
                sand_left=round(sand,1),chime=bool(h["ajar"]))


def key(op,before):
    if op in ("open","shut","chime"):
        return "breeze" if op=="open" or op=="chime" and before["ajar"] else "closed"
    return op


def start(h,job,arrive,reading):
    op=job["op"]
    if op in LENGTH:
        run=dict(length=LENGTH[op],period=period(op),start=arrive+.85,cycles=CYCLES)
        job.update(swing=run,until=run["start"]+run["period"]*CYCLES)
    if op not in QUESTIONS:return
    learned=h.get("findings",{})
    condition=key(op,reading)
    prev=learned.get(condition)
    if op=="fan" and reading["degrees"] is None:return
    # An untested model makes a simple prediction, then changes with what happened.
    if op in LENGTH:
        comparison=learned.get(OTHER[op])
        guess=(comparison or {}).get("mean",float(CYCLES))
    elif op=="water":
        guess=25.
    elif op=="fan":
        guess=.12
    else:
        guess=.5
    expected=prev["mean"] if prev else guess
    job["prediction"]=dict(condition=condition,question=QUESTIONS[op],guess=round(expected,4),
                           prior=prev["count"] if prev else 0)


def execute(h,job,now):
    """Called after arrival and the entire observation interval have elapsed."""
    op=job["op"]
    if op in LENGTH:
        run=job["swing"]
        h["last_swing"]=run
        elapsed=round(job["until"]-run["start"],2)
        result=f'{round(run["length"]*100)} 厘米的线，铜坠摆了 {CYCLES} 个来回，用了 {elapsed} 秒。'
        return result,True,"同一摆长下三十次往返的时间"
    if op=="sand":
        if sand_left(h,now)>0:
            return "沙漏还在流，我没再翻。",False,""
        h["sand_at"]=now
        return "我把沙漏翻了个面，沙子刚开始往下漏。",True,""
    if op=="chime":
        if h["ajar"]:return "窗开着一条缝，风铃有点响。",True,"开窗能让画室里的风铃响起来"
        return "窗户关着。我凑近听了一阵，风铃没响。",True,"合窗时风铃安静"
    raise ValueError("未知的观察动作")


def revise(h,job,row):
    expected=job.get("prediction")
    if not expected or not row["ok"]:return
    op=row["op"]
    a,b=row["before"],row["after"]
    condition=expected["condition"]
    guess=expected["guess"]
    if op in LENGTH:
        value=round(job["until"]-job["swing"]["start"],2)
        scale=10.
        predicted,observed=round(guess,2),value
    elif op=="fan":
        if a["degrees"] is None or a["degrees"]<24:return
        value=(a["degrees"]-b["degrees"])/(a["degrees"]-23)
        scale=.40
        predicted=round(guess*(a["degrees"]-23),1)
        observed=round(a["degrees"]-b["degrees"],1)
    elif op=="water":
        value=round((b["wet"]-a["wet"])*100,1)
        scale=30.
        predicted,observed=round(guess,1),value
    else:
        value=float(b["ajar"])
        scale=1.
        predicted="还拿不准" if guess==.5 else "会响" if guess>.5 else "不会响"
        observed="响了" if value else "没响"
    n=expected["prior"]
    # Retain some plasticity after a long run of similar outcomes.
    discrepancy=min(1.,abs(value-guess)/scale)
    mean=guess+(value-guess)/(min(n,7)+1)
    learned=h.setdefault("findings",{})
    learned[condition]=dict(mean=round(mean,5),count=n+1,at=row["at"])
    certainty=round((n+1)/(n+3)*(1-.52*discrepancy),2)
    test=dict(question=expected["question"],expected=predicted,measured=observed,unit=UNITS.get(op,""),
              surprise=round(discrepancy,2),confidence=certainty,observations=n+1)
    if op in LENGTH:
        if OTHER[op] in learned:
            delta=learned["longswing"]["mean"]-learned["pendulum"]["mean"]
            test["comparison"]=f"同样数三十次，长线比短线多用了 {delta:.2f} 秒。"
            row["lesson"]="在画室这两种摆长下，线长的摆得慢"
        else:
            test["next"]=OTHER[op]
    elif condition in ("breeze","closed"):
        if "closed" in learned and "breeze" in learned:
            test["comparison"]="同一扇窗，开一条缝能听到风铃，合上以后安静了。"
        elif not n:
            test["next"]="shut" if b["ajar"] else "open"
    row["test"]=test


def next_test(h,now):
    for row in h.get("episodes",())[:5]:
        if not 0<=now-row["at"]<7200:continue
        result=row.get("test",{})
        if result.get("comparison"):break
        op=result.get("next")
        if op and key(op,{"ajar":h["ajar"]}) not in h.get("findings",{}):
            return op
    return ""


def weights(h,now):
    learned=h.get("findings",{})
    weights={name:1.65/(1.+learned.get(name,{}).get("count",0)) for name in LENGTH}
    weights.update(sand=0 if sand_left(h,now)>0 else .74,chime=.65 if h["ajar"] else .32)
    return weights


def tell(h,now):
    result={"风铃":"轻响" if h["ajar"] else "静止",
            "沙漏":f"还剩约 {sand_left(h,now):.0f} 秒" if sand_left(h,now)>0 else
                   "已流完" if h.get("sand_at") is not None else "还没翻面"}
    job=h.get("job") or {}
    if job.get("prediction"):
        result["还在试，没有结论"]=job["prediction"]["question"]
    if run:=job.get("swing"):
        result["已经数完的来回"]=max(0,min(run["cycles"],int((now-run["start"])/run["period"])))
    if last:=next((row for row in h["episodes"] if row.get("test")),None):
        result["上次观察"]=last["effect"]
        if comparison:=last["test"].get("comparison"):result["对照结果"]=comparison
    if desired:=next_test(h,now):result["想再试试，尚未做"]=QUESTIONS[desired]
    return result
