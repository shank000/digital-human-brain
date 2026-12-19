"""DigitalHuman's simulated day. Time passes offline; only actual in-app activities are logged."""
from datetime import datetime, timedelta
import re

# The studio has a tea counter, no stove. These are the contents of the
# visible provision box, not recipes or evidence that DigitalHuman prepared food.
SLOTS = ((7.25,10,"早餐",("一份全麦面包","一个小贝果","一个红豆包")),
         (11.75,14,"午饭",("一份芝麻饭团","一份海苔饭团","一份紫米饭团")),
         (17.75,20.75,"晚饭",("一份蔬菜三明治","一份全麦卷饼","一份芝士三明治")))
SNACKS=("一小包杏仁饼","一包燕麦饼干","一小包坚果")


# Only an entire farewell can leave an already sleeping person undisturbed.
# A follow-up question, a new task or an explicit wake request still gets the floor.
GOODNIGHT=re.compile(r"(?:(?:好(?:啦|的|吧)?|嗯+|行(?:啦|吧)?|数字人|林夕|那|没事了?|知道了|对不起|抱歉|不好意思|不催了|刚才(?:我)?催(?:得)?太急了|我错了|明天再说|明天聊|我也睡了?)[\s，,.。！!…]*){0,5}(?:晚安|好梦|做个好梦|(?:你|那你)?(?:就|先|继续|安心|好好|快|赶紧|早点|接着){0,3}(?:睡(?:觉|一会儿?)?|休息|歇着)(?:去)?(?:吧|啦|呀|哦|啊|了|哈)?|不打扰你(?:了|睡觉了?))[\s，,.。！!…]*(?:(?:晚安|好梦|做个好梦|明天聊|明天再说|不打扰了|我也睡了|不用回(?:复)?)[\s，,.。！!…]*){0,2}")


def slot(now):
    date=datetime.fromtimestamp(now)
    hour=date.hour+date.minute/60
    for start,end,name,menu in SLOTS:
        if start<=hour<end:
            return name,menu[date.toordinal()%len(menu)]
    return "加餐",SNACKS[date.toordinal()%len(SNACKS)]


def provisions(life,now):
    """Daily simulated stock. Previewing or discussing a meal never refills the box."""
    day=datetime.fromtimestamp(now).toordinal()
    taken=life.get("taken",()) if life.get("box_day")==day else ()
    return {name:menu[day%len(menu)] for _,_,name,menu in (*SLOTS,(0,0,"加餐",SNACKS))
            if name not in taken}


def available(life,now):
    box=provisions(life,now)
    name=slot(now)[0]
    if name not in box:
        name="加餐" if "加餐" in box else next(iter(box),"")
    return box.get(name,"")


def initial(now):
    return dict(mode="awake",since=now,until=0,meal="",last_meal=0,woke=0,
                food="",last_sleep=0,last_wake=0,log=[])


def needs(life,now):
    date=datetime.fromtimestamp(now)
    h=date.hour+date.minute/60
    night=h>=23.25 or h<7
    age=max(0,now-(life["last_meal"] or life["since"]))
    hungry=min(1,age/19800 + (.22 if slot(now)[0]!="加餐" else .09))
    # Circadian phase and length of actual rest are distinct. Waking after
    # one sentence must not have the restorative effect of a night's sleep.
    hour=h+24 if h<7 else h
    evening=min(1.,max(0.,(hour-20.5)/3.5))
    tired=min(.94,.115+.029*max(0,hour-7)+.33*evening)
    if life.get("last_wake") and 0<=now-life["last_wake"]<3*3600:
        slept=life.get("rest_seconds",max(0,life["last_wake"]-life.get("last_sleep",life["last_wake"])))
        benefit=min(.82,.80*min(1,slept/21600)+.17*min(1,slept/1200))
        tired*=1-benefit*max(0,1-(now-life["last_wake"])/10800)
    if 7<=h<11 and not life.get("last_wake") and now-life["since"]>8*3600:
        tired=max(tired,.68)
    if life["mode"] in ("sleep","meal"):
        left=max(0,(life["until"]-now)/max(1,life["until"]-life["since"]))
        if life["mode"]=="sleep":
            tired*=left
        else:
            hungry*=left
    return dict(hungry=round(hungry,2),tired=round(tired,2),night=night)


def drowsiness(state,now):
    """A bodily overlay, distinct from a momentary reaction or mood."""
    life=state.get("life")
    if not life or not state.get("routine_on",True) or life["mode"]!="awake":
        return 0.
    x=min(1.,max(0.,(needs(life,now)["tired"]-.57)/.36))
    return round(x*x*(3.-2.*x),3)


def schedule(life,now):
    if life["mode"]!="awake":
        return None
    need=needs(life,now)
    if need["night"] and now-life["last_wake"]>(360 if life.get("rest_seconds",0)<1200 else 1800):
        return "sleep"
    name,_=slot(now)
    if name!="加餐" and name in provisions(life,now) and now-life["last_meal"]>3*3600 and need["hungry"]>.26:
        return "meal"
    return None


def record(life,at,label):
    life["log"]=(life["log"]+[dict(at=at,label=label)])[-12:]


def start(life,mode,now,nap=False):
    if mode=="sleep":
        date=datetime.fromtimestamp(now)
        morning=date.replace(hour=7,minute=0,second=0,microsecond=0)
        if morning<=date:
            morning+=timedelta(days=1)
        until=now+1200 if nap or not needs(life,now)["night"] else morning.timestamp()
        life.update(mode="sleep",since=now,until=until,last_sleep=now)
        label="睡一小会儿" if until-now<=1200 else "睡下了"
    else:
        food=available(life,now)
        if not food:
            return ""
        source=next(k for k,v in provisions(life,now).items() if v==food)
        day=datetime.fromtimestamp(now).toordinal()
        taken=life.get("taken",[]) if life.get("box_day")==day else []
        life.update(box_day=day,taken=[*taken,source])
        name=slot(now)[0]
        life.update(mode="meal",since=now,until=now+(240 if name=="加餐" else 720),meal=name,food=food)
        label=f"{name} · {food}"
    record(life,now,label)
    return label


def finish(life,now):
    if life["mode"]=="awake":
        return ""
    ended=life["until"]<=now
    at=min(life["until"],now)
    if life["mode"]=="sleep":
        life.update(last_wake=at,rest_seconds=max(0,at-life["since"]))
        label="睡醒了" if ended else "醒来听你说"
    elif ended:
        life.update(last_meal=at,last_food=life["food"])
        label="吃完了"+life["meal"]
    else:
        label="先把吃的放在一边"
    record(life,at,label)
    life.update(mode="awake",since=at,until=0)
    return label


def intent(text):
    if re.fullmatch(r"(?:数字人[，, ]*)?(?:你|你也|你先|你快|先|快|快去|该|可以|要不你|你该)?(?:去)?(?:睡觉|睡一(?:会儿?|觉)|小睡一会儿?|睡会儿?|休息一会儿?|午睡)(?:去|吧|啦|了|咯|了吧)?",text):
        return "sleep"
    if re.fullmatch(r"(?:数字人[，, ]*)?(?:你|你也|你先|先|你快|你该|快|该|快去|要不你)?(?:去)?(?:吃(?:早|中|午|晚)?(?:饭|餐)|吃点东西|吃个饭|用餐)(?:去|吧|啦|了|咯|了吧)?",text):
        return "meal"
    if re.fullmatch(r"(?:数字人[，, ]*)?(?:醒醒|起床|起床了|醒一醒|该起了|别睡了|你醒了吗)(?:啦|呀|吧|了)?",text):
        return "wake"
    if re.fullmatch(r"你(?:刚刚|刚才|现在|今天|这会儿|这会|最近)?(?:在|都在|正|忙着)?(?:做什么|干什么|干嘛|做啥|干啥|忙什么|忙啥|忙些什么)(?:呢|呀|啊|了)?",text):
        return "activity"
    if re.fullmatch(r"你(?:刚刚|刚才|现在|今天|这会儿|刚|也)?(?:在|有没有|还没|已经)?(?:吃什么|吃的什么|吃了什么|吃过|吃饭|吃过饭|吃了饭|吃完|吃饱|吃|饿|饿不饿|肚子饿)(?:了没|了吗|吗|了|没|呢|呀|啊|没有|了没有)?",text):
        return "food"
    if re.fullmatch(r"你(?:现在|刚才|今天|还)?(?:困|困不困|想睡觉|会睡觉|睡醒|睡着)(?:了没|了吗|吗|了|没|呢|呀|啊)?",text):
        return "tired"
    return ""


def describe(life,now):
    if life["mode"]=="meal":
        return "正吃现成的"+life["food"]
    if life["mode"]=="sleep":
        return "睡着了"
    tired=needs(life,now)["tired"]
    if life["last_wake"] and 0<=now-life["last_wake"]<120:
        return "才眯了一会儿就醒了，还有睡意" if tired>.63 else "刚醒，先缓一缓"
    if life.get("last_yawn") and 0<=now-life["last_yawn"]<75:
        return "困得打了个哈欠，还醒着"
    if tired>.79:
        return "困得眼皮有点沉，想睡了，兴头上也可能想再聊一小会儿"
    if tired>.64:
        return "开始犯困了"
    if life["last_meal"] and now-life["last_meal"]<1200:
        return "刚吃过"+life.get("last_food","饭")
    return "醒着"
