"""What worked in this room? Evidence changes selection, never tool permissions or code."""
from collections import Counter
from dataclasses import dataclass,field
from datetime import datetime
import json
import re

from .store import compact

# Explicit feedback on the interaction. No inference from silence, compliance, or a bare interruption.
CORRECTIONS=(
    ("同在",r"(?:我喜欢|我希望|以后|平时|你可以|其实可以).{0,12}(?:一?边.{0,6}(?:刷|翻|玩|看).{0,7}一?边.{0,6}(?:聊|说)|看手机.{0,5}也.{0,5}聊|有一搭没一搭)|你怎么.{0,5}一.{0,5}说话.{0,4}就.{0,4}放下手机"),
    ("分心",r"你.{0,8}(?:总是|老是|怎么老|每次|又|只顾|光顾).{0,7}(?:看手机|刷手机|玩手机|刷视频).{0,10}(?:不听|没听|不理|没理|敷衍|分心)|我不喜欢你.{0,5}边.{0,5}(?:刷|玩|看).{0,5}边.{0,4}(?:聊|说)|以后.{0,8}(?:说话|聊天).{0,6}(?:放下手机|别看手机|专心听)"),
    ("讨好",r"(?:你|不要|别).{0,7}(?:迎合我|顺着我|讨好我|附和我|太迁就我|没主见|有点自己的主见)|别什么都答应"),
    ("太冲",r"你(?:怎么|说话|刚才|刚刚|语气|也)?(?:这么|那么|太|有点)(?:凶|冲|刻薄)|别冲我发火|你语气.{0,4}太重|你别凶我"),
    ("过平",r"你.{0,9}(?:没脾气|没点脾气|没点情绪|没有情绪|没什么情绪|情绪太平|反应太淡|不生气吗|没反应啊|怎么不生气)"),
    ("误读",r"你(?:又|好像|是不是)?(?:误会我|想多了|猜错了|理解错了|误解了我)|别.{0,4}(?:揣测我|猜我的|替我下结论|给我贴标签)|我(?:真|真的|其实)?没(?:有)?(?:生气|难过|伤心|心烦)[，,。！!… ]*(?:我)?(?:就|只|是)"),
    ("记忆",r"你.{0,6}(?:又忘|忘了|不记得|忘记|没记住|没听懂|没听明白)|我.{0,5}(刚才|之前|前面).{0,6}说过|没(?:有)?衔接|断片|搞混了|串了|记反了"),
    ("话题",r"怎么又(?:绕|回|提|说)|别.{0,4}重复|一直重复|又是这句|怎么老(?:是|说|提)|刚才说过一遍|别再提了|车轱辘"),
    ("兑现",r"光说不|你不是说|说了.{0,8}没(?:做|唱|哼|搜|看|查)|你(?:倒是|怎么还不|都没有).{0,5}(唱|哼|做|去|说|打开)|答应.{0,12}(没|呢)|只(?:是|在)?(?:念|读)歌词|听不到你[唱哼]|还不[唱哼]|怎么不[唱哼]"),
    ("追问",r"怎么(?:都|也)?不(?:多问|再问|问|追问|理我|接着)|你.{0,6}(?:不陪我|不理人|没问我)|不想听我说吗"),
    ("留白",r"别.{0,4}(?:总|老|一直|再)?(?:问我|追问|打岔|盘问)|问个没完|不要打断|问题太多|别再?问了|你(?:怎么)?(?:老是?|一直|总是?)(?:追问|问(?:什么|这|来问去))"),
    ("来源",r"你.{0,6}(?:瞎编|乱编|编的吧|编造|看错了|真的看了|又说没网)|根本没搜|哪来的消息|那个消息.{0,3}不实"),
    ("慢点",r"(?:你|语速|刚才).{0,6}(?:说太快|快了点|太快了|慢一点|慢点说|说慢些)|话说慢|说慢点"),
    ("快点",r"(?:你|语速|刚才).{0,6}(?:说太慢|太慢了|快点说|说快些)|说快点|别老停顿"),
    ("语气",r"(?:你的声音|你说话|声音|语气|语调).{0,10}(平淡|太平|没起伏|像念|机械|呆板|没感情|人机|像机器人)"),
    ("收敛",r"(?:你说话|语气|语调|声音|语气词).{0,7}(太多|太夸张|别拖|太做作|太嗲|太用力)"),
)
CONFIRM=re.compile(r"^(?:(?:嗯|哎|啊|对|就是)[，, 。!！…]*)?(?:我(?:刚刚|刚才)?就是这个意思|这回你听懂了|这样才像你|这样说才像你|有点自己的主见挺好|这就对了|对了就是这个|这样(?:说|讲|唱|哼|问|聊|回|回答)?(?:就)?(?:对了|好多了|挺好|好自然)|我喜欢你这样(?:说话|说|问|哼|唱)|这次(?:说对了|好听多了|真的唱了|终于对了|好多了)|这才对嘛)[啊嘛呀啦吧。！!… ]*$")
EXCLUDE=re.compile("比如|假如|假设|要是|听说|他说|她说|引用|「|“|故事里|用户说")
GROUPS=("phone-in-hand","sing","playback","agency","revision","intent","repair","repeat","overlap","company","reading","news","meme","discussion","unfinished","loss","hurt","recall","day","speech")
BIASES={
    "记忆":("restore-context","verify-latest-version","separate-memory","hear-correction"),
    "话题":("go-deeper","read-and-share","return-to-thread"),
    "兑现":("hold-a-promise","what-changed","heard-or-not","follow-an-intention","commit-or-decline"),
    "追问":("return-to-thread","go-deeper"),
    "留白":("make-space",),
    "来源":("read-and-share","correct-a-belief"),
    "语气":("perform-with-feeling","speak-in-mandarin"),
}
CHECKS={"记忆":"commitment_state","兑现":"action_result","来源":"reading_notes","语气":"mood_arc"}

def feedback(text):
    if not text or EXCLUDE.search(text):
        return ""
    if CONFIRM.fullmatch(text.strip()):
        return "认可"
    from .enactment import NO_TOGETHER
    text=text[:220]
    if NO_TOGETHER.search(text):
        return "分心" if re.search("我不喜欢|我希望|我不希望|以后|平时|你可以|你能不能",text) else ""
    # An improvement such as “声音不机械了” is no fresh complaint.
    text=re.sub(r"(?:不|没(?:有)?)(?:再|那么|这么)?(?:机械|呆板|平淡|太平|像念|像机器人|太快|太慢|太夸张|太做作|太嗲|太用力)","",text)
    return next((label for label,pattern in CORRECTIONS if re.search(pattern,text)),"")


def applicable(label,turn):
    if label in ("同在","分心"):
        return turn["family"]=="phone-in-hand"
    if label in ("语气","收敛","慢点","快点"):
        return turn["response"]=="audio" and turn["delivery"]=="done"
    return True


@dataclass
class Policy:
    count:int=0
    window:int=10
    warmth:int=0
    pace:int=0
    curiosity:int=0
    company:int=0
    weights:dict=field(default_factory=dict)
    labels:list=field(default_factory=list)
    checks:list=field(default_factory=list)
    tools:dict=field(default_factory=dict)

    def visible(self):
        return dict(turns=self.count,window=self.window,pace=self.pace,expression=self.warmth,
                    follow=self.curiosity,company=self.company,reasons=self.labels[:4],checks=self.checks[:2])


def midnight(now):
    # Windows cannot turn a local date before its Unix epoch into a timestamp.
    stamp=datetime.fromtimestamp(now)
    return round(now-(stamp-datetime.combine(stamp.date(),datetime.min.time())).total_seconds())


class Learning:
    """Per-turn event journal without a second copy of dialogue or external prose."""
    def __init__(self,brain):
        self.b=brain
        self.db=brain.store.db
        self.cached={}
        self.active=None
        self.last_ping=None
        self.last_report=None

    def permitted(self):
        return self.b.s.get("retain") and self.b.correspondence.route=="room"

    def clear(self):
        self.active=None
        self.last_ping=None
        self.last_report=None
        self.cached.clear()

    def changed(self):
        self.cached.clear()
        self.last_report=None

    def begin(self,origin,text,now,medium):
        self.active=None
        self.last_ping=None
        if not self.permitted() or origin<=0:
            return
        self.active=origin
        signal=feedback(text)
        # Feedback is attributed only to an adjacent, confirmed room output.
        # The current turn can still express a preference without attributing it.
        previous=self.db.execute("""SELECT l.origin,l.at,l.family,l.response,l.delivery FROM turn_learning l JOIN episode e ON e.id=l.reply
            WHERE e.id=? AND e.active=1 AND l.delivery IN ('done','displayed') AND l.session=?""",
            (origin-1,self.b.s["session"])).fetchone() if signal else None
        target=previous[0] if previous and 0<=now-previous[1]<240 else 0
        if target and not applicable(signal,previous):
            target=0
        if signal=="认可" and not target:
            signal=""
        self.db.execute("""INSERT OR IGNORE INTO turn_learning(origin,session,at,medium,signal,target)
             VALUES(?,?,?,?,?,?)""",(origin,self.b.s["session"],now,medium,signal,target))
        self.changed()

    def policy(self,now,family=""):
        if not self.permitted():
            return Policy()
        day=datetime.fromtimestamp(now).date()
        cache_key=(day,family)
        if cache_key in self.cached:
            return self.cached[cache_key]
        # Recent events carry the detail. Earlier days contribute less than today's rehearsal.
        window=max(0.,midnight(now)-13*86400)
        rows=self.db.execute("""SELECT l.* FROM turn_learning l JOIN episode e ON l.origin=e.id
                WHERE e.active=1 AND l.at BETWEEN ? AND ? ORDER BY l.origin DESC LIMIT 240""",(window,now)).fetchall()
        policy=Policy(count=len(rows))
        labels=Counter()
        ratings={r["target"]:r["signal"] for r in rows if r["target"]}
        tools=Counter()
        weights=Counter()
        for i,r in enumerate(rows):
            age=(day-datetime.fromtimestamp(r["at"]).date()).days
            strength=(.81**age)*(.971**i)
            label=r["signal"]
            if label and label!="认可":
                labels[label]+=strength
            if family and r["family"]==family:
                outcome=ratings.get(r["origin"])
                if outcome:
                    for key in json.loads(r["skills"]):
                        weights[key]+=(2.4 if outcome=="认可" else -1.2)*strength
                for key,ok in json.loads(r["tools"]).items():
                    tools[key]+=(.8 if ok else -1.65)*strength
        policy.labels=[k for k,val in labels.most_common() if val>.15]
        policy.window=10+min(8,round(5*labels["记忆"]))
        def adjust(more,less):
            return int(min(2,max(-2,round(1.45*(labels[more]-labels[less])))))
        policy.pace=adjust("快点","慢点")
        policy.warmth=adjust("语气","收敛")
        policy.curiosity=adjust("追问","留白")
        policy.company=adjust("同在","分心")
        for k in policy.labels:
            if k in CHECKS:
                policy.checks.append(CHECKS[k])
            for key in BIASES.get(k,()):
                weights[key]+=min(3.2,2.55*labels[k])
        policy.weights={k:round(max(-3.,min(v,4.)),2) for k,v in weights.items()}
        policy.tools={k:round(max(-3.,min(v,2.)),2) for k,v in tools.items()}
        self.cached[cache_key]=policy
        return policy

    def select(self,tags):
        family=next((t for t in GROUPS if t in tags),"chat")
        return family,self.policy(self.b.clock(),family)

    def selected(self,origin,family,cards,window):
        if not self.permitted() or not origin or self.active!=origin:
            return
        self.db.execute("UPDATE turn_learning SET family=?,skills=?,span=? WHERE origin=?",
            (family,compact([c.name for c in cards]),window,origin))
        self.changed()

    def observed(self,trace):
        if not self.permitted() or not trace.get("origin"):
            return
        tools={x["name"]:bool(x.get("ok")) for x in trace["tools"]}
        if tools:
            self.db.execute("UPDATE turn_learning SET tools=? WHERE origin=?",(compact(tools),trace["origin"]))
            self.changed()

    def waiting_ping(self,mid):
        # Only adjacent, explicitly classified live pings can extend this turn.
        if self.permitted() and self.active and mid==(self.last_ping or self.active)+1:
            self.last_ping=mid

    def dispatched(self,mid,action,kind,proactive):
        if not self.active or proactive or not self.permitted():
            return
        previous=self.last_ping or self.active
        if mid!=previous+1:
            # A MAX opening has its own message ID. Bridge exactly one delivered
            # opening, never an unrelated remark or an unplayed response.
            if mid!=previous+2 or not self.db.execute("""SELECT 1 FROM episode e
                    JOIN action a ON a.kind='speak' AND a.status='done' AND json_extract(a.args,'$.message')=e.id
                    WHERE e.id=? AND e.session=? AND e.role='assistant' AND e.source='opening' AND e.active=1
                    AND a.id<? ORDER BY a.id DESC LIMIT 1""",(mid-1,self.b.s["session"],action)).fetchone():
                return
        self.db.execute("UPDATE turn_learning SET action=?,reply=?,response=?,delivery='pending' WHERE origin=?",
                        (action,mid,kind,self.active))
        self.changed()

    def outcome(self,action,status):
        # Keep confirmed playback when the short-lived action log rotates.
        if action and self.db.execute("""UPDATE turn_learning SET delivery=?,
                response=CASE WHEN EXISTS (SELECT 1 FROM action a WHERE a.id=turn_learning.action
                    AND a.kind='speak' AND a.status='done' AND a.detail='web') THEN 'audio' ELSE response END
                WHERE action=?
                AND delivery='pending'""",(status,action)).rowcount:
            self.changed()

    def summary(self,now):
        if not self.permitted():
            return None
        start=midnight(now)
        if self.last_report and self.last_report[0]==start:
            return self.last_report[1]
        counts=self.db.execute("""SELECT count(*),count(CASE WHEN delivery='done' THEN 1 END),
               count(CASE WHEN signal<>'' THEN 1 END),count(CASE WHEN tools<>'{}' THEN 1 END)
               FROM turn_learning WHERE at>=?""",(start,)).fetchone()
        data=dict(today=counts[0],delivered=counts[1],feedback=counts[2],observed=counts[3],active=self.policy(now).visible())
        self.last_report=start,data
        return data
