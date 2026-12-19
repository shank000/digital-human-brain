"""Short intentions belong to the character, not to the person at the keyboard.

A choice can outlive a sentence. Only a committed action changes the world.
No dialogue, free-form model reasoning or device commands are stored here.
"""
import re
from datetime import datetime
from . import experience, home, mind, routine

ACTS=("tea","taste","plant","window","draw","read","music","listen","write")
ACTIVITIES={k:home.ACTIONS[k][0] for k in ACTS}
ACTIVITIES.update(meal="吃点东西",nap="小睡",phone="看自己的手机",let_go="改主意了")
WANTS=("亲近","独处","保留","求证","分享","玩闹","照料","创作","争辩","休息")
SPACE=("保留","独处","休息")


def immediate_options(text):
    """The later field schedules an activity within minutes, never on a future date."""
    for part in re.split(r"[。！？?!；;\n]",text):
        if not re.search(r"你.{0,6}(?:想做|想干|想去|要去|想吃|想睡|打算|想要|愿意去|接下来)|你忙你的",part):
            continue
        times=re.findall(r"现在|眼下|这会儿?|当下|明[天早晚日儿]|后天|下(?:周|星期|个月|次)|过几天|明年|将来",part)
        if not times or re.fullmatch("现在|眼下|这会儿?|当下",times[-1]):
            return True
    return False


def choices(s,now):
    if (not s.get("initiative") or not s.get("living_on") or not s.get("retain")
            or s["busy"] or s["quiet"] or s["life"]["mode"]!="awake"):
        return {}
    h=s["home"]
    acts=dict(ACTIVITIES)
    needs=routine.needs(s["life"],now)
    if not s["routine_on"] or needs["tired"]<.55 or 0<now-s["life"]["last_wake"]<1800:
        acts.pop("nap")
    if not s["routine_on"] or not routine.available(s["life"],now) or needs["hungry"]<.48 or 0<now-s["life"]["last_meal"]<3600:
        acts.pop("meal")
    if not s["phone_on"]:
        acts.pop("phone")
    if not h.get("tea"):
        acts.pop("taste")
    elif home.sensors(h,now)["degrees"]>=58:
        acts.pop("taste")
    if h.get("plan") or h.get("job"):
        return {}
    return acts


def stance(s,now):
    state=s.get("_inclination",{})
    return state if 0<=now-state.get("at",0) and now<state.get("until",0) else {}


def background(s,now,*,singing=False):
    """Return evidence and affordances. Never an instruction to agree or refuse."""
    if not s.get("life") or not s.get("home"):
        return {}
    prev=stance(s,now)
    feel=mind.emotion(s,now)
    need=routine.needs(s["life"],now)
    h=s["home"]
    data={}
    if prev:
        data["上一刻还想"]=prev["want"]
        if prev.get("op"):
            data["打算，尚未做"]=ACTIVITIES[prev["op"]]
    if s.get("_after_rest") and now<s["_after_rest"]["at"]+30*3600:
        data["醒来之后的打算"]="想看看自己的手机，还没拿起来。"
    if h.get("plan"):
        data["手头的事"]=h["plan"]["title"]
    if need["hungry"]>.65 or need["tired"]>.66:
        data["身体感觉"]=[word for word,v in (("饿",need["hungry"]),("困",need["tired"])) if v>.65]
    if singing:
        day=experience.profile(s,now)
        if prior:=s.get("_concert"):
            if 0<=now-prior["at"]<1200:
                data["最近的邀请"]={"次数":prior["count"],"上次选择":prior["decision"]}
        data["这会儿"]=feel["name"]
        if day.get("tension"):
            data["还没缓过来的事"]=day["tension"]["why"]
        if h["motif"]:
            data["最近在试音"]=True
    return data


def decide(s,now,choice,invitation=False):
    if not s["retain"]:
        return
    if invitation:
        last=s.get("_concert",{})
        count=last.get("count",0) if 0<=now-last.get("at",0)<300 else 0
        s["_concert"]=dict(at=now,count=count+1,decision="选了歌" if choice.track or choice.sing else "没选歌")
    if not s["initiative"]:
        return
    old=stance(s,now)
    want=choice.moment.want if choice.moment and choice.moment.want in WANTS else ""
    op=choice.later if choice.later in choices(s,now) else ""
    if op=="let_go":
        s.pop("_inclination",None)
        return
    if not (op or want):
        return
    # Updating a feeling doesn't retroactively complete or cancel an action.
    if not op and old.get("op") and now-old["at"]<180:
        op=old["op"]
    want=want or old.get("want") or "照料"
    strength=choice.moment.strength if choice.moment else .5
    s["_inclination"]=dict(want=want,op=op,at=now,due=now+5+7*(1-strength),
                           until=now+120+240*strength)


def enact(b,now):
    """Return True only after actually starting the voluntary activity."""
    s=b.s
    record=stance(s,now)
    op=record.get("op")
    h=s["home"]
    if (not op or b.rhythm.stay(b,now) or now<record["due"] or now-max(s["last_user"],s["last_spoke"])<5
            or b.phase!="idle" or b.thinking or b.speaking or b.floor_until>now or b.typing_until>now
            or b.followup or b.missing or b.pending_stimulus or b.attention.holding or b.store.due(now)
            or b.attention.public(now)["stance"]=="倾听" or b.attention.public(now)["asking"]
            or h.get("job") or h.get("plan") or s.get("project") or now<h["paused_until"]
            or (not b.listeners and not s["background"])):
        return False
    if op not in choices(s,now):
        record["op"]=""
        return False
    if op=="phone" and not b.pocket.ready(now,chosen=True):
        return False
    record["op"]=""
    if op=="phone":
        return b.pocket.start(now,chosen=True)
    if op in ("nap","meal"):
        if b.departure.consider(op,now,lambda t:b._begin_day_activity("sleep" if op=="nap" else "meal",t,nap=op=="nap")):
            return True
        b._begin_day_activity("sleep" if op=="nap" else "meal",now,nap=op=="nap")
        b.save()
    else:
        b.living.step(op,now,"self")
    return True


# A first-person plan to check her own phone can survive a real sleep interval.
# It cannot launch external apps, send a message, install software or buy anything.
ON_WAKE=re.compile(r"(?:我(?:明天|明早)?(?:等我)?(?:睡)?醒(?:了|来|后)|(?:明天|明早)(?:睡)?醒(?:了|来|后)我)(?:就|先|起来|再|要|去|会|第一件事|是|，| )*看(?:看|一眼|一下)?(?:我的|下)?手机")
NO_PLAN=re.compile(r"如果|要是|万一|说不定|可能|不一定|不保证|假设|她说|他说|不看|别看|你说|不想|装作|昨天|刚才|以前|原本|本来|再说吧|等你|上次|[“「？?\"‘]|安装|登录|发消息|加你")
CANCEL_PHONE=re.compile(r"(?:数字人[，, ]*)?(?:你|那你|那)?(?:明天|明早|睡醒了?|醒了)?(?:就|先|也)?(?:不用|别|不要)(?:再|去|急着)?(?:看|刷|翻)手机(?:了|啦|吧|啊|哦)*[。！!]*")


def after_speech(b,mid,now):
    s=b.s
    if (not mid or not b.continuity.available() or not s["initiative"] or not s["living_on"]
            or not s["phone_on"] or not s["routine_on"]):
        return
    row=b.store.db.execute("""SELECT text FROM episode WHERE id=? AND active=1 AND role='assistant'
          AND source IN ('model','attitude','grounded','contact','pursuit','checkin','care','followup','gap')""",(mid,)).fetchone()
    if not row:
        return
    if s.get("_after_rest") and re.search(r"(?:我|那我)(?:明天|醒了|明早)?(?:还是|就)?不(?:再|想|打算)?看手机了",row[0]):
        s.pop("_after_rest",None)
        return
    if not ON_WAKE.search(row[0]) or NO_PLAN.search(row[0]):
        return
    s["_after_rest"]=dict(message=mid,at=now,morning=bool(re.search("明天|明早",row[0])))
    b.notice("goal","打算醒来后看看自己的手机")


def after_rest(b,now):
    s=b.s
    plan=s.get("_after_rest")
    if not plan:
        return False
    if (not b.continuity.available() or not s["initiative"] or not s["living_on"] or not s["phone_on"]
            or not s["routine_on"] or now-plan["at"]>30*3600):
        s.pop("_after_rest",None)
        return False
    life=s["life"]
    if (b.enactment.plan or b.continuity.pending or b.rhythm.waiting
            or life["mode"]!="awake" or life["last_wake"]<=plan["at"] or now-life["last_wake"]<22
            or plan["morning"] and datetime.fromtimestamp(now).hour<6 or not b.pocket.ready(now,chosen=True)):
        return False
    if not b.store.db.execute("SELECT 1 FROM episode WHERE id=? AND active=1 AND role='assistant'",(plan["message"],)).fetchone():
        s.pop("_after_rest",None)
        return False
    if not b.pocket.start(now,chosen=True):
        return False
    s.pop("_after_rest",None)
    b.notice("action","醒来后拿起了手机")
    b.save()
    return True
