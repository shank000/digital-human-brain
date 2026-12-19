"""Calendar grounding for appointments, reminders and opportunistic follow-ups.

Relative intervals are elapsed seconds. Clock expressions use the host wall clock.
Reject ambiguity instead of silently dropping an unsupported qualifier.
"""
from datetime import datetime, timedelta
import re

ZH = "零一二三四五六七八九"
NUM = r"[0-9零〇一二三四五六七八九十百两]{1,9}"
DAY = r"今天|明天|后天|大后天|今早|今晚|明早|明晚|后天早上|后天晚上|(?:下下|下|本|这)?(?:个)?(?:周|星期|礼拜)[一二三四五六日天]"
PERIOD = r"凌晨|早上|早晨|早|上午|中午|下午|傍晚|晚上|夜里"
CLOCK = re.compile(rf"(?P<day>{DAY})?(?P<period>{PERIOD})?(?P<hour>{NUM})"
                   rf"(?:(?:点钟?|时)(?P<minute>一刻|三刻|半|{NUM}分?)?|[:：](?P<digital>\d{{1,2}}))")
INTERVAL = re.compile(rf"(?P<qty>{NUM}|半)(?P<half>个半|半|个)?(?P<unit>秒钟?|分钟?|小时|钟头|天)")
COMMAND = re.compile(r"(?:提醒我|叫我记得|喊我|记得叫我)")
AMBIGUOUS = r"昨天|前天|上周|上个星期|每天|每日|每周|每个|每隔|每晚|每年|每月|工作日|周末|月底|下月|下个月|如果|例如|比如|假如|假设|要是|没(?:有)?提醒|不要提醒|别提醒|取消|不必|不用|不想|不需要|拒绝|[~～至]"


def number(raw):
    raw = raw.replace("两","二").replace("〇","零")
    if not raw:
        return 0
    if raw.isdecimal():
        return int(raw)
    if not re.fullmatch(r"(?:[一二三四五六七八九]百)?(?:[一二三四五六七八九]?十|零)?[一二三四五六七八九]?|[零一二三四五六七八九]{1,3}",raw):
        raise ValueError("无效的口语数字")
    for scale, multiplier in (("百",100),("十",10)):
        if scale in raw:
            head,tail=raw.split(scale,1)
            return number(head or "一")*multiplier+number(tail)
    return int("".join(str(ZH.index(x)) for x in raw))


def day_offset(day,current):
    if not day:
        return 0
    if day in ("今天","今早","今晚"):
        return 0
    if day in ("明天","明早","明晚"):
        return 1
    if day.startswith("后天"):
        return 2
    if day=="大后天":
        return 3
    wd="一二三四五六日天".index(day[-1].replace("天","日"))
    delta=wd-current.weekday()
    if day.startswith("下"):
        return delta+(14 if day.startswith("下下") else 7)
    return delta if day.startswith(("本","这")) else delta%7


def wall_clock(m,now):
    day,period=m["day"],m["period"]
    if day and day.endswith(("晚","早")):
        period="晚上" if day.endswith("晚") else "早上"
    h=number(m["hour"])
    minute=m["minute"] or m["digital"] or ""
    minute={"一刻":15,"半":30,"三刻":45}[minute] if minute in ("一刻","半","三刻") else number(minute.rstrip("分"))
    if h>=24 or minute>=60 or period and h>12:
        raise ValueError("这个时间不存在")
    if period in ("下午","晚上","夜里","傍晚","中午") and h<12:
        if period!="中午" or h<6:
            h+=12
    elif period=="凌晨" and h==12:
        h=0
    current=datetime.fromtimestamp(now)
    stamp=current.replace(hour=h,minute=minute,second=0,microsecond=0)+timedelta(days=day_offset(day,current))
    if stamp<=current:
        if not day:
            stamp+=timedelta(days=1)
        elif day.startswith(("周","星期","礼拜")):
            stamp+=timedelta(days=7)
        else:
            raise ValueError("指定时间已经过去")
    return stamp


def duration(text):
    pos,total,previous=0,0,10**9
    while part:=INTERVAL.match(text,pos):
        unit={"天":86400,"小":3600,"钟":3600,"分":60,"秒":1}[part["unit"][0]]
        if unit>=previous or part["half"] and unit!=3600:
            raise ValueError("间隔单位矛盾")
        count=.5 if part["qty"]=="半" else number(part["qty"])
        if part["half"] and "半" in part["half"]:
            count+=.5
        total+=count*unit
        previous,pos=unit,part.end()
    if not 1<=total<=365*86400 or int(total)!=total:
        raise ValueError("间隔超出范围")
    return int(total),pos


def spoken_clock(dt,now):
    """Confirm the actual resolved date aloud, including tomorrow after a midnight roll."""
    days=(dt.date()-datetime.fromtimestamp(now).date()).days
    day={0:"今天",1:"明天",2:"后天"}.get(days,f"{dt.month}月{dt.day}号")
    h,m=dt.hour,dt.minute
    period=("凌晨" if h<6 else "早上" if h<10 else "上午" if h<12 else
            "中午" if h==12 else "下午" if h<18 else "晚上")
    def natural(n):
        if n<10:
            return ZH[n]
        return (ZH[n//10] if n>=20 else "")+"十"+(ZH[n%10] if n%10 else "")
    hour=h if h<=12 else h-12
    hours="两" if hour==2 else natural(hour)
    minutes={0:"",15:"一刻",30:"半",45:"三刻"}.get(m,("零" if m<10 else "")+natural(m)+"分")
    return day+period+hours+"点"+minutes


def deadline(raw, now):
    """Return deadline, spoken label and unconsumed suffix. Parse only at the start."""
    s=re.sub(r"^(?:请你|请|帮我|在|等到|等|到|过|再过|麻烦你|能不能|能否|麻烦|记得|于|设置一个|再)+","",raw.strip())
    if re.search(AMBIGUOUS,s):
        return None
    try:
        if m:=CLOCK.match(s):
            dt=wall_clock(m,now)
            end=m.end()
            due,label=dt.timestamp(),spoken_clock(dt,now)
        else:
            seconds,end=duration(s)
            due,label=now+seconds,s[:end]+"后"
        if re.match(r"[\d零一二三四五六七八九十百两]|刻|半|[:：]|个小时",s[end:]):
            return None
        rest=re.sub(r"^(?:之后|以后|后|到了|再|的时候|的时候再|时|请|帮我|麻烦你|记得|[，, ])+","",s[end:])
        return due,label,rest
    except (ValueError,OverflowError):
        return None


def parse_task(text,now):
    """Returns (message, deadline, event, human-readable schedule) or None."""
    if not COMMAND.search(text) or re.search(AMBIGUOUS,text) or len(COMMAND.findall(text))!=1:
        return None
    prefix,content=COMMAND.split(text,maxsplit=1)
    prefix=prefix.strip(" ，,。！!；;")
    schedule=re.split(r"[，,。！!；;]",prefix)[-1].strip()
    content=content.strip(" \t。！？?!，、,：:「」“”\"'")
    if not re.sub(r"请你|请|帮我|麻烦你|能不能|能否|麻烦|记得|你能|能|你|再|可以|一下|给我|数字人","",schedule):
        schedule,content=content,""
    if found:=deadline(schedule,now):
        due,label,rest=found
        if content and rest:
            return None
        content=content or rest
        trigger=None
    else:
        due,trigger,label=None,None,""
        for hint,event,title in (("回来|回家|回到","return","你回来时"),("下雨|落雨","rain","下次下雨时"),
                                ("忙完|空闲|有空|结束专注","free","你忙完时"),("敲门","knock","有人敲门时")):
            if re.search(hint,prefix) and not re.search("没|不|如果",prefix):
                trigger,label=event,title
                break
    if not label or not content or len(content)>140 or re.search(r"^[和或]|^再提醒|提醒我",content):
        return None
    return content,due,trigger,label


def revision(text, now, pending):
    """Resolve an explicit reference. Never guess among several possible reminders."""
    s=text.strip(" \t。！？?!，、,：:「」“”\"'")
    if "提醒" not in s or re.search(r"别取消|不用取消|不要取消|不取消|如果|比如|假设|是否|取消了吗|为什么",s):
        return None
    change=re.search(r"(?:改到|改成|改为|推迟到|挪到|延后到|提前到)(.+)$",s)
    if change and ("提醒" not in s[:change.start()] or "提醒我" in s[change.end():]):
        return None
    cancel=re.match(r"^(?:请你|请|麻烦你|帮我|把|请帮我)?(?:取消|删掉|撤销|不用|不必|别再?|不要再?|不需要)",s)
    if not change and not cancel and not re.search(r"提醒(?:取消|撤销|删掉)(?:了|吧)?$",s):
        return None
    target=s[:change.start()] if change else s
    if cancel:
        target=target[cancel.end():]
    all_items=bool(re.search("全部|所有",target))
    last=bool(re.search("刚才|刚刚|上一个|上个|上一条|最后一|最新|这条|这个",target))
    target=re.sub(r"^(?:把|一下|掉)|提醒我?|取消|撤销|删掉|关于|刚才|刚刚|上一个|上个|上一条|最后一条|最后一个|最新|这条|这个|我的|那条|所有|全部","",target).strip("的了吧啊啦呀 ，,")
    exact=[p for p in pending if p["text"]==target]
    matches=exact or [p for p in pending if not target or target in p["text"]]
    if last and matches:
        matches=[max(matches,key=lambda r:r["id"])]
    if not matches:
        return [],None,"没找到这条提醒，原来的约定都没动。" if pending else "目前没有等着提醒你的事。"
    if len(matches)>1 and (change or not all_items):
        return [],None,"我不确定是哪一条。请说具体的事，或者在「约定」里选一下。"
    if not change:
        return matches,None,"好，取消了。"
    result=deadline(change[1],now)
    if not result or result[2]:
        return [],None,"这个时间我没听准，先保留原来的提醒。"
    due,label,_=result
    return matches,due,f"好，改到{label}提醒你{matches[0]['text']}。"



class Missing:
    """Hold one missing slot in RAM for the immediately following utterance."""
    def __init__(self,now,*,what="",when=None,lead=""):
        self.until=now+120
        self.what=what
        self.when=when
        self.lead=lead

    @property
    def prompt(self):
        return (f"什么时候提醒你{self.what}？" if self.what else
                f"{self.when[2]}，要提醒你什么？")

    def fill(self,text,now):
        answer=re.sub(r"^(?:那就|就|定在|我想在|是|请在|在)+","",text.strip(" ，,。！？!?吧啊呀啦"))
        if (now>self.until or not answer or re.search(r"换个|算了|别|不要|不必|不用|取消|不需要|[?？]|提醒|如果|要是|给我|你|记住|再说|^(?:暂停|停下|停$|打住|换话题|看看|接着聊|不想|接着说|说说|聊聊)",text)):
            return None
        if self.what:
            if self.lead and not re.match(DAY,answer):
                answer=self.lead+answer
            return parse_task(answer+"提醒我"+self.what,now)
        if self.when[0] is not None and self.when[0]<=now:
            return None
        if len(answer)>50 or re.search(r"[，、。；]|^我(?:叫|想|有|要去|要忙|喜欢|很|还|正在|回|走)|^(?:好|行|可以|嗯|谢谢|再见|说吧)$",answer):
            return None
        if deadline(answer,now):
            return None
        return answer,*self.when


def partial_task(text,now):
    if (re.search(AMBIGUOUS,text) or re.search(r"[?？]|能不能不|没有|才提醒",text)
            or len(COMMAND.findall(text))!=1):
        return None
    left,right=COMMAND.split(text)
    left,right=left.strip(" 。！？!?,，"),right.strip(" 。！？!?,，")
    if not right:
        found=parse_task(left+"提醒我待补充",now)
        if found:
            return Missing(now,when=found[1:])
        return None
    left=re.sub(r"^(?:请你|请|帮我|麻烦你|能不能|麻烦|可不可以|数字人|在)+","",left)
    schedule=deadline(right,now)
    if not left and schedule and not schedule[2]:
        return Missing(now,when=(schedule[0],None,schedule[1]))
    if not left:
        if prefix:=re.match(rf"(?:{DAY})(?:{PERIOD})?",right):
            left,right=prefix[0],right[prefix.end():]
    if left and not re.fullmatch(rf"(?:{DAY})(?:{PERIOD})?",left):
        return None
    if not right or len(right)>140 or re.search(r"几|哪|什么|.{0,4}(?:点|分钟后|小时后)|^.{0,4}秒后|^[\d零一二三四五六七八九十百两]",right):
        return None
    return Missing(now,what=right,lead=left)

