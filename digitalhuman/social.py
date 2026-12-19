"""Future concerns are optional opportunities, never evidence that an event happened."""
from datetime import datetime, timedelta
import re

from . import dialogue, experience, personality, rapport, turn_time
from .timing import CLOCK, DAY, day_offset, wall_clock

TOPICS = r"面试|答辩|考试|演讲|手术|复诊|搬家|比赛|演出|出差|汇报|试讲|路演|开庭|发布会|婚礼|毕业典礼"
# Only a direct request can mute a scheduled check-in. This has no say in
# whether or how DigitalHuman speaks and never trains a general conversation preference.
OPT_OUT = re.compile(r"^(?:(?:请|麻烦|以后|下次|今天|这次|现在|暂时|先|我|真的|还是|就|也|咱们|我们|关于(?:那次|我的)?(?:"+TOPICS+r")[，, ]*))*"
                     r"(?:(?:你(?:以后|下次|也|就|先)?)?(?:别再?(?:提|问|追问|聊)|不要再?(?:提|问|聊)|不用再?问)|不想再?(?:聊|说|谈|提))(?!的是|是因为)")


MOVE = r"改(?:期|在|为|到|成)|推迟|挪到|延期|延到|提前到|延后"
CANCEL = r"取消|不去|不参加|不用去|不打算|没(?:有)?安排"


def opportunity(text, now, previous="", proposed=""):
    topic = re.search(TOPICS, text)
    moved = re.search(MOVE,text)
    kind = topic[0] if topic else previous if moved else proposed
    if not kind or re.search(r"[？?]|如果|假如|比如|听说|你觉得|他|她|陪我练|提醒我|结束|已经|"+CANCEL, text):
        return None
    if not moved and not re.search(r"我.{0,22}(?:要|准备|打算|计划|参加|有[一场个次]|快|马上|得|去)|我(?:明天|后天|下周|今天|今晚|明晚)", text):
        return None
    schedule=text[moved.end():] if moved else text
    dt=datetime.fromtimestamp(now)
    day=re.search(DAY,schedule)
    event=None
    if day:
        target=dt+timedelta(days=day_offset(day[0],dt))
    elif "下周" in schedule:
        target=dt+timedelta(days=13-dt.weekday())
    elif moved:
        return None
    else:
        return kind, now+86400
    if clock:=CLOCK.search(schedule):
        try:
            event=wall_clock(clock,now)
            if not clock["day"]:
                event=target.replace(hour=event.hour,minute=event.minute,second=0,microsecond=0)
        except ValueError:
            return None
    evening = re.search("晚上|今晚|明晚|夜里|傍晚",schedule) or (event and event.hour>=17)
    if evening:
        due=(target+timedelta(days=1)).replace(hour=10,minute=0,second=0,microsecond=0)
    else:
        due=target.replace(hour=19,minute=30,second=0,microsecond=0)
    if event:
        due=max(due,event+timedelta(hours=2))
    return kind,max(now+7200,due.timestamp())


class Concerns:
    def __init__(self, store):
        self.store = store
        self.db = store.db
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS concern(
               memory_id INTEGER PRIMARY KEY, due REAL NOT NULL, expires REAL NOT NULL,
               status TEXT NOT NULL);
            CREATE TRIGGER IF NOT EXISTS concern_forget AFTER DELETE ON memory
              BEGIN DELETE FROM concern WHERE memory_id=OLD.id; END;
        """)

    def track(self, text, origin, now, proposed=""):
        if proposed and (not re.fullmatch(r"[\u3400-\u9fff]{2,12}",proposed) or proposed not in text
                or re.search(TOPICS+"|别问|别提|别记|不想|不打算|不要问|如果|假设|你要|提醒",text)
                or not re.search(DAY,text) or not re.search("我.{0,14}(?:要|去|打算|准备|计划|参加)",text)):
            return False
        upcoming = self.pending()
        previous=upcoming[0]["slot"][5:] if len(upcoming)==1 else ""
        item = opportunity(text, now, previous, proposed)
        if not item or not origin:
            return False
        topic, due = item
        if topic in self.muted().values():
            return False
        slot = "life:" + topic
        self.store.memorize(now, "近况", slot, text[:150], text[:150], origin, .95)
        mid = self.db.execute("SELECT id FROM memory WHERE slot=?", (slot,)).fetchone()[0]
        self.db.execute("INSERT OR REPLACE INTO concern VALUES (?,?,?,'open')", (mid, due, due+5*86400))
        return True

    def pending(self):
        return self.store.rows("""SELECT c.memory_id,c.due,c.expires,c.status,m.slot,m.value
              FROM concern c JOIN memory m ON m.id=c.memory_id WHERE c.status='open'
              ORDER BY c.due""")

    def close(self, mid, status):
        self.db.execute("UPDATE concern SET status=? WHERE memory_id=?", (status,mid))

    def muted(self):
        rows = self.store.rows("""SELECT m.id,m.slot FROM memory m JOIN concern c ON m.id=c.memory_id
                               WHERE c.status='muted'""")
        return {r["id"]:r["slot"][5:] for r in rows}

    def find(self, now):
        for r in self.pending():
            if r["expires"] < now:
                self.close(r["memory_id"], "expired")
            elif r["due"] <= now:
                return r
        return None

    def resolve(self, text, origin, now, recent=""):
        if re.search(r"[?？]|担心|害怕|如果|希望|要是|万一|怕.{0,12}失败|提醒|他|她|听说|可能|要不要|还没结束",text):
            return False
        indefinite=bool(re.search(MOVE,text) and not re.search(DAY+"|下周",text))
        if not indefinite and not re.search(r"完了|结束|过了|通过了|没过|成功了|失败了|搞砸|告一段落|拿到了|考完|顺利完成|"+CANCEL,text):
            return False
        rows=self.store.rows("""SELECT m.id,m.slot,c.status FROM memory m JOIN concern c
            ON m.id=c.memory_id WHERE c.status IN ('open','asked')""")
        candidates=[row for row in rows if row["slot"][5:] in text]
        if not candidates and recent and re.match(r"^(?:嗯[，, ]*)?(?:这次|那场|刚才|刚刚|我)?(?:没过|过了|通过了|取消了|结束了|改期了)",text):
            candidates=[r for r in rows if r["slot"][5:]==recent]
        if len(candidates)!=1:
            return False
        row=candidates[0]
        self.store.memorize(now,"近况",row["slot"],text[:150],text[:150],origin,.95)
        self.close(row["id"],"undated" if indefinite else "resolved")
        return True

    def report(self,text):
        """An expired plan is not an outcome. Quote only a person's own update."""
        if (not re.search(r"结果|过了吗|通过了吗|取消了吗|怎么样|后来呢|成功了吗|考得如何",text)
                or re.search(r"他|她|妈妈|爸爸|同学|同事|姐姐|哥哥|弟弟|妹妹|朋友|为什么|原因|在哪|谁|几[分点]",text)):
            return ""
        rows=self.store.rows("""SELECT m.id,m.slot,m.value,c.status FROM concern c
            JOIN memory m ON m.id=c.memory_id WHERE c.status!='muted'""")
        hits=[m for m in rows if m["slot"][5:] in text]
        if len(hits)!=1:
            return ""
        row=hits[0]
        topic=row["slot"][5:]
        if row["status"] not in ("resolved","undated"):
            return (f"我记得你提过{topic}的安排，后来怎么样，我还不知道。",row["id"])
        quote=row["value"].strip("，。！？!? ")
        if not re.search(r"过了|通过|失败|成功|没过|录取|拿到了|取消|改期|不参加|推迟|延期|搞砸",quote):
            return (f"关于{topic}，你只说过「{quote}」。具体结果我还不知道。",row["id"])
        return (f"关于{topic}，你后来告诉我「{quote}」。",row["id"])

    def respect_request(self, text, recent):
        if not recent and not self.pending():
            return False
        clause=next((c.strip() for c in re.split(r"[。！？!?；;]",text)
                     if OPT_OUT.match(c.strip()) and not re.search("为什么|怎么就|是不是|不是说|如果|要是|假如",c)),None)
        if not clause:
            return False
        named=[r for r in self.store.rows("""SELECT m.id,m.slot FROM memory m JOIN concern c ON m.id=c.memory_id
                   WHERE c.status IN ('open','asked')""") if r["slot"][5:] in clause]
        if not named and recent and not re.search(TOPICS,clause):
            named=self.store.rows("SELECT id FROM memory WHERE slot=?", "life:"+recent)
        if len(named)!=1:
            return False
        self.close(named[0]["id"],"muted")
        return True


def pause(s,moment,initiated,jitter):
    """Seconds *after* delivery. The two clocks for an exchange and a new visit differ."""
    m=s["mood"]
    energy=.5*m["curiosity"]+.25*m["energy"]+.25*s["style"]["initiative"]
    # The feeling attached to this question can outrun the slower mood.
    if moment and moment.feeling in ("好奇","惊讶","欣喜","不耐烦","困惑"):
        energy+=.88*(1-energy)*moment.strength
    elif moment and moment.feeling in ("担心","不安","难过","疲倦"):
        energy*=1-.6*moment.strength
    wait=(14-11*energy+5*m["rest"])*(1.4 if initiated else 1)
    return max(4,wait*jitter)


GREETING="隔了很久，想问声好"


def greeting_due(s,now,jitter):
    """Reconsider company after hours, independently of the short conversation budget."""
    last=max(s["last_user"],s["last_self"],s["last_spoke"])
    if not last or now-last<4*3600:
        return False
    local=datetime.fromtimestamp(now)
    if not 9*60<=local.hour*60+local.minute<21*60+30:
        return False
    # Asking for company is a separate occasion. Reopening a tab, doing a
    # chore or starting a new day does not count as hearing back.
    previous=s.get("_greeted_at",0)
    if previous and (local.date()==datetime.fromtimestamp(previous).date() or
                     previous>=s["last_user"] and now-previous<18*3600):
        return False
    wait=4+(1-s["mood"]["connection"]+s["mood"]["rest"])*jitter
    return now-last>=wait*3600


def contact_delay(s,base,first,jitter):
    """Conversation time is independent of object use, reading and creation."""
    need=s["mood"]["connection"]
    willingness=(1.5-s["style"]["initiative"])*(1+.45*(.60-personality.CHARACTER["initiative"]))
    factor=.25 if first else .26+.15*(1-need)
    day=experience.profile(s,s["updated"])
    if day.get("tension"):
        willingness*=1.22+.43*day["intensity"]
    elif day:
        willingness*=1-.14*day["balance"]
    # A long-gap greeting has its own clock. Never resume the old monologue.
    if s["topics"]:
        return float("inf")
    delay=max(18,base*factor*willingness*jitter)
    # A warm exchange may be complete. Leave a normal quiet interval before
    # a generic check-in. Specific events and unfinished topics have their own timers.
    if not first and s["last_cue"]=="praise":
        delay=max(delay,base*max(1,jitter))
    return delay


def invitation(s,now,first):
    """Give the model a social reason, without asking for a progress report."""
    feeling=s["last_cue"]
    if experience.profile(s,now).get("tension"):
        motive="先前有点不愉快，也要看后来发生了什么。你自己还在意什么，值得现在告诉他吗？不翻旧账，不求哄，也不用试探他有没有空。"
    elif feeling in ("limit","impatient") and now-s["cue_at"]<180:
        motive="刚才有些烦。留心自己现在的感觉，真有新的想法才提，不需要追究对方的动机。"
    elif s["mood"]["rest"]>.78:
        motive="你有些累了，想休息也完全可以。"
    elif first:
        motive="这一阵子还没听对方说过话。想知道人在不在，或者好奇对方此刻在忙什么。"
    elif feeling=="praise":
        motive="刚才那点亲近可以自己留着。没有别的事想跟他聊就安静，别补一段感想或追问。"
    elif s["mood"]["curiosity"]>.61:
        motive="回想两人刚才说的，有个细节想再多知道一点。没有线索时，你可能只是想找他聊两句。"
    else:
        motive="有一阵没听到他的声音，你想知道他这会儿怎么样、有没有空。也可能还惦记你们刚才说的事。"
    return (motive+"这段停顿不是请你继续讲。没等来新话，又没有值得现在问的事，就去过自己的生活。"
            "无需交代你刚做过什么。不汇报进度，不提手记或作品，不猜对方在做什么，不催回复。也可以留空。")


# A mundane scene needs an antecedent in this conversation, just as a
# quote does. Do not suppress talking about a room the person actually raised.
ROOM_REFERENTS=(r"窗外|窗台|窗户|窗边|窗玻璃|玻璃上|窗上",r"台灯|桌灯|灯光|灯下",r"房间里|画室里|我屋里|我的房间",
                r"手边|书桌|桌上|那盆|盆土|绿植|茶杯|水杯|杯里的|茶水台|沙发上",r"雨滴|雨声|下雨|雨停|雨点|下雪|落雨",
                r"画板|画布|调色|明信片|我的画|编曲|我写的|我画的|我试了段|那段旋律",
                r"颜料|调色|配色|混色|色彩|颜色.{0,5}(?:混|叠|加)|[红橙黄绿青蓝紫黑白灰]色.{0,9}[红橙黄绿青蓝紫黑白灰]色")


def scene_detour(line,subject):
    return any(re.search(pattern,line) and not re.search(pattern,subject) for pattern in ROOM_REFERENTS)


EXPECTATION=re.compile(r"好奇|吊[着起足了我]{0,4}胃口|心痒|等你说|忍不住猜|越想越|想知道|猜了[一半]|悬在半空")


def self_commentary(line):
    """An unsolicited review of one's previous phrasing belongs in private."""
    return bool(re.match(r"^[嗯唔啊…。， ]*(?:再说细一点|说得再细|再补充一[句点]|换个说法|我又想了?想|"
                         r"(?:刚才?|我刚才?|刚刚)(?:那|才|说完|一|这).{0,12}(?:话说|那句|句说|讲得|说得|言重|安慰|说快|不对劲|觉出)|"
                         r"(?:我)?刚(?:说完|才)(?:那|这)(?:半|一)?(?:句|话).{0,10}(?:说了一半|说了半句|卡住|没说完)|"
                         r"(?:我)?刚才?问得(?:太|有点|有些|也)?(?:轻巧|冒失|着急)|怎么问着问着|我这一通说下来|"
                         r"我(?:那|这).{0,6}(?:句|段).{0,10}(?:安慰|说得|多余|听着))",line))


def unprompted_continuation(history,line,*,contact=True):
    """Saying the same feeling more intensely does not advance an unanswered turn."""
    user=next((r["text"] for r in reversed(history) if r["role"]=="user" and not r.get("background")),"")
    if contact and rapport.COMPLIMENT.fullmatch(user):
        if not dialogue.question(line) and re.search(r"琢磨|想明白|想通|说白了|其实要|就得|得先|不然|要不然|关键在",line):
            return True
        if re.search(r"没影|不理我|没(?:了)?下文|没(?:回|答)|没声|交代|还欠|欠我|夸完|没说完|换个.{0,9}夸|再夸|夸法",line):
            return True
    tail=next((r for r in reversed(history) if not r.get("background")),None)
    if not tail or tail["role"]!="assistant":return False
    if (EXPECTATION.search(line) and EXPECTATION.search(tail["text"]) and not dialogue.question(line)):
        from .discovery import keywords
        if not keywords(user)&keywords(line) and not re.search(r"我猜.{1,4}[你他她它]|会不会|莫非|该不会",line):
            return True
    return contact and bool(re.match(r'^[嗯唔啊…。， ]*(?:我又想了?想|再说细一点|再补充一[句点]|说得再细|刚才没讲完|'
                         r'再说具体些|说得更准确|接着上面|我再解释一下|刚才那句我还想补|换个说法|补一句)',line))


def is_report(line,*,reading=False):
    if re.search("我.{0,9}(?:手记|作品|笔记|写了|查了|完成了)|要不要听|想听听吗|给你汇报|刚才做了",line):
        return True
    return not reading and bool(re.search("我(?:刚才?|方才|今天|已经|又|刚刚|才).{0,12}(?:读|写|画|做|翻|试|看|整理|学|完成|调|泡|听)",line))

# Strong linguistic evidence can survive ASR trimming a trailing pause. A
# sentence ending, a general greeting or silence alone is not such evidence.
TRAILING=re.compile(r"(?:可是|然后|结果|没想到|但其实|说起来|关键是|问题是|最奇怪的是|最离谱的是|"
                    r"我(?:本来|其实|刚想|还是想|就是想|不知道该怎么说)|我想(?:跟|和)你说(?:个|一件)?事|"
                    r"有(?:个|一件)事(?:儿)?(?:想(?:跟|和)你说)?|说到一半|你(?:再)?猜(?:猜)?(?:怎么着|怎么了|后来呢)?)"
                    r"[呢呀啊哦嘛…—。.，,！!？? ]*$")
PAUSE_REQUEST=re.compile(r"让我(?:先)?(?:缓缓|想想|想一想|静静|想一下|想一会)|(?:^|[，。！, ]|你先|请你|你)(?:稍?等我?(?:一下|会儿?|一会儿?|一等|几分钟|[一二三两五十0-9]+分钟)|等我(?=$|[呀啊，。!！ ]))|"
                         r"(?:一会儿?|待会儿?|明天|等下|稍后|改天|回头)(?:再)?(?:聊|说|告诉你|讲|回来)|"
                         r"(?:别|不用|不想|不要)(?:再|着急|急着)?(?:催|打扰|聊|理我|猜|问|说了|继续|追问)|"
                         r"(?:^|[，,。！ ])(?:你|请|先|你先)?(?:别|不要|不用)(?:再)?找我(?=[啦啊呀了吧，,。！! ]|$)|"
                         r"先(?:去忙|忙|走|走了|不聊|这样)|先到这|我去(?:忙|睡|开会)|就这样吧|晚安|再见|拜拜")


# Hold her to an explicit promise to give time. This is checked only on
# playback/visible receipt, not on proposed or interrupted words.
GIVES_TIME=re.compile(r"我(?:也|就|都|先)?不(?:会|再)?(?:催|追问|逼)你|不催你|等你(?:想好|愿意|准备好|方便|想说)(?:了?再|[^。！？?!\n]{0,12}(?:再[说聊讲]|的时候))|"
                      r"你(?:就|先)?慢慢(?:想|来)[呀吧啊，,。… ]*(?:我(?:可以)?等|不着急|我不急)")


def space_wanted(moment):
    """The same evidence matters even if she happened to end on a question."""
    if not moment:
        return False
    return (moment.continuation=="想安静" or
            max(moment.bids.get(k,0) for k in ("拒绝","希望安静","换话题","告别","暂不细说"))>=.54 or
            max(moment.aims.get(k,0) for k in ("休息","设限","独处"))>=.74)


class Rhythm:
    """Keep the conversational floor distinct from being free to start a new activity.

    Each timestamp is local to the live session. The only persistent times
    are the ordinary message and delivery times. Never save draft text.
    """
    def __init__(self):
        self.exchange=turn_time.Exchange()
        self.turns=0
        self.reply_gap=None
        self.delivered=None
        self.last=-1e9
        self.until=-1e9
        self.question=False
        self.waiting=None
        self.departing=False
        self.window=0.
        self.noticed=None
        self.returned=None
        self.recent_gaps=[]
        self.unanswered=[]

    def receive(self,now,text,jitter):
        # Consecutive short exchanges usually mean someone will say more.
        # Explicit leave-taking frees the room, not the right to keep calling.
        self.returned=None
        if self.noticed and 0<=now-self.noticed["at"]<=(540 if "reaction" in self.noticed else 180):
            self.returned=dict(self.noticed,seconds=round(now-self.noticed["at"]))
        self.noticed=None
        if not self.returned and self.delivered is not None and 1<=now-self.delivered<105:
            gap=now-self.delivered
            self.reply_gap=gap if self.reply_gap is None else .68*self.reply_gap+.32*gap
        self.delivered=None
        self.turns=min(5,self.turns+1) if 0<=now-self.last<105 and not self.departing else 1
        self.departing=bool(re.fullmatch(
            r"(?:好[的吧啦]?[了，, ]*)?(?:晚安|拜拜|再见|回头聊|先这样|我先去忙了?|我先走了?|我去睡了|你忙你的[吧啊]?)[。！~～\s]*",text))
        # An interrupted speaker can use a pause marker to take the floor
        # and immediately finish a correction. A genuine later pause still wins.
        pause_text=text
        if dialogue.clarification(text):
            pause_text=re.sub(r"^(?:哎|欸|诶)?[，, ]*(?:等一下|等一等|等下|等等)[，,。…！! ]*","",text)
        self.departing=self.departing or bool(PAUSE_REQUEST.search(pause_text) and not dialogue.REPORTED.search(text)
                 and not re.search(r"你.{0,8}(?:不想|不要|为什么|怎么)|我(?:刚才)?说错了|没说|不是(?:不想|让你|说)",text))
        if dialogue.redirect(text):
            self.departing=False
        if self.departing or dialogue.SWITCH.search(text):
            self.recent_gaps.clear()
            self.returned=None
        if self.departing or re.search(r"刚.{0,6}(?:忙|去了|拿|电话|有人|有事|没听|走开|离开|断网|没看到)|在想怎么|对不起|不好意思|抱歉",text):
            self.unanswered.clear()
            if self.returned:
                self.returned.pop("reaction",None)
        self.waiting=None
        self.question=False
        self.window=(10 if self.departing else 47+16*(self.turns-1))*(.8+.2*jitter)
        self.last=now
        self.until=now+self.window

    def finish(self,now,*,question=False,sensitive=False,singing=False,initiated=False):
        self.last=now
        self.delivered=now
        self.question=question
        hold=self.window or 38
        if self.departing and not initiated:
            self.until=now+hold
            return
        if question:
            hold=max(86,hold+24)
        if sensitive:
            hold=max(139,hold)
        if singing:
            hold=max(74,hold)
        self.until=now+hold

    def stay(self,b,now):
        s=b.s
        if not b.listeners or s["presence"]=="away":
            return False
        if (b.floor_until>now or b.typing_until>now or b.attention.holding or b.missing or
                b.followup and now<=b.followup.get("until",now)):
            return True
        # Resuming a directly agreed activity isn't a random change of subject.
        plan=s["home"]["plan"]
        if plan and plan.get("asked") and s["last_user"]<=plan["started"]:
            return False
        if s.get("exchange",{}).get("space_until",0)>now:
            return False
        return now<self.until or bool(self.waiting and now<self.waiting["due"]+5)

    def expectation(self,text,line,moment,*,speech,jitter):
        """Decide whether there is still a conversational turn in flight."""
        if self.departing or space_wanted(moment):
            return None
        kind=moment.continuation if moment else ""
        bids=moment.bids if moment else {}
        aims=moment.aims if moment else {}
        if dialogue.HESITATE.search(text):
            kind="有顾虑"
        elif re.search(r"(?:你|数字人)(?:先|再)?(?:接着|继续|多)(?:讲|说|聊)",text):
            kind="想听我说"
        elif TRAILING.search(text):
            kind="有下文" if kind not in ("有顾虑","吊胃口") else kind
        elif kind=="说完了":
            return None
        elif not kind:
            if max(bids.get(k,0) for k in ("想被问","求关注"))>=.67:
                kind="有下文"
            elif (self.turns>=2 and max(bids.get(k,0) for k in ("试探","逗趣"))>=.67
                  and max(aims.get(k,0) for k in ("了解","玩闹","求证"))>=.45):
                kind="吊胃口"
            elif (self.turns>=2 and max(bids.get(k,0) for k in ("倾诉","讨论"))>=.66
                  and max(aims.get(k,0) for k in ("倾听","了解","表达"))>=.56):
                kind="讨论中"
        if not kind or (kind=="讨论中" and self.turns<2):
            return None
        if kind=="讨论中" and len(line)>64 and not (moment and moment.interest):
            return None
        if kind=="想听我说" and len(line)>26:
            return None
        # The usual pace is estimated from completed exchanges in this visit,
        # excluding earlier extended silences and her own playback duration.
        pace=self.reply_gap if self.reply_gap is not None else (3.5 if speech else 8)
        baseline=max(3,min(13,.65*pace+2))
        consideration={"吊胃口":.78,"有下文":1.,"有顾虑":1.52,"想听我说":.92,"讨论中":1.48}[kind]
        return dict(gap=kind,wait=min(20,max(4.3,baseline*consideration*jitter)),
                    again=kind in ("有下文","吊胃口"))

    def notice_gap(self,item,now):
        # Counts only pauses in an open exchange. No transcript or inferred
        # reason is saved. An ended visit or a request for space clears it.
        if not self.noticed or self.noticed["at"]!=item["start"]:
            self.recent_gaps=[t for t in self.recent_gaps if 0<=now-t<=600][-3:]+[now]
            kind=item.get("gap") or item.get("impression") or "问过后"
            self.noticed={"at":item["start"],"kind":kind,"count":len(self.recent_gaps)}

    def withdraw(self,item,now,view,*,alone=False):
        """Appraise her expectation once per delivered, unanswered turn. Never assign blame."""
        from .threads import Moment
        self.notice_gap(item,now)
        self.waiting=None
        self.until=min(self.until,now+9)
        self.unanswered=[t for t in self.unanswered if 0<=now-t<1200][-2:]
        misses=len(self.unanswered)
        if not alone:
            self.unanswered.append(now)
        feelings,aims=view["feelings"],view["aims"]
        tension=max(feelings.get(k,0) for k in ("生气","气恼","委屈","不耐烦","烦躁","别扭"))
        attached=max(aims.get("亲近",0),feelings.get("期待",0),min(1,self.turns/4))
        letdown=min(.86,.20+.17*misses+.19*attached+.17*view["traits"]["敏感"])
        if alone:
            felt={"好奇":.16}
        elif misses and (tension>.25 or misses>=2):
            felt={"生气":min(.78,.25+.15*misses+.36*tension),"失落":letdown*.74,"别扭":.43}
        elif misses or attached>.63:
            felt={"难过":letdown*.76,"失落":letdown,"委屈":letdown*.55}
        else:
            felt={"失落":letdown,"好奇":.24}
        self.noticed["reaction"]=max(felt,key=felt.get)
        return Moment(felt=felt,aims={"独处":min(.86,.45+.18*misses),"保留":.5,
                                      "了解":.20 if attached else .1},certainty=.08,agency="未知")

    def impression(self,notice,seconds):
        """Share perceived tempo, not a stopwatch or a claim about a visitor."""
        if self.reply_gap is not None and seconds>max(9,self.reply_gap*2):
            pace="比刚才彼此接话慢了不少"
        elif seconds>=32:
            pace="已经等了好一会儿"
        elif self.reply_gap is not None and seconds<=self.reply_gap*1.18:
            pace="还跟平常的节奏差不多"
        else:
            pace="话音刚落" if seconds<8 else "停了一阵"
        return {"停顿的感觉":pace,"当时的印象":notice["kind"],"沉默的原因":"不知道",
                "刚才聊得连贯":self.turns>=2,"最近也有话停在半途":notice["count"]>1}

    def wait_for_answer(self,short,jitter):
        # A new visitor gets more time. Once there is a shared tempo, the
        # second opportunity should still depend on patience and that tempo.
        habitual=self.reply_gap if self.reply_gap is not None else 12.
        elapsed=26+2.35*short+min(34,habitual*1.55)
        floor=50 if self.reply_gap is None else 30
        return min(100,max(floor,27+short,23+(elapsed-23)*jitter))

    def fresh_subject(self,now):
        if self.exchange.relevant(now):return False
        if self.departing:
            return now-self.last>=900
        # This does not delay an actual reply, a follow-up or a new observation.
        return now-self.last>=max(28,min(84,self.window*.76),62 if self.question else 0)
