"""Longer-lived feelings tied to actual events. This is a character model, not a user assessment.
A trace stores event types and references only. The original words stay in the episode table.
"""
from datetime import datetime,timedelta
import json
from . import affect, engagement
import math
import re

# channel, first-person cause, residual feeling, initial influence, decay seconds, signed valence
CAUSES={
    "pressed":("相处","我说想缓一缓，对方还想继续","不耐烦",.36,320,-.26),
    "overruled":("相处","刚表达过难处，又被催着马上做","生气",.62,410,-.48),
    "cornered":("相处","已经表达过不愿意，还被反复要求","生气",.83,560,-.67),
    "hurt":("相处","有句话让我受伤","难过",.87,3700,-.80),
    "marks":("相处","接连收到问号","不耐烦",.55,420,-.48),
    "echo":("相处","同一句话来回说了几遍","不耐烦",.54,490,-.48),
    "rush":("相处","接连被催着回应","不耐烦",.55,420,-.46),
    "repair":("相处","之前的不快缓和了","亲近",.49,1800,.46),
    "praise":("相处","听到一句暖心的话","亲近",.51,4800,.55),
    "loss":("相处","听到一件难过的事","难过",.59,3100,-.55),
    "strain":("相处","聊到让人在意的难处","担心",.44,1650,-.38),
    "good_news":("相处","听到了好消息","欣喜",.67,4200,.67),
    "discussion":("交流","一起琢磨过一件事","好奇",.29,1350,.23),
    "shower":("环境","听到窗外又有了雨声","平静",.26,1540,-.04),
    "clearing":("环境","窗外雨声慢慢停了","平静",.27,1220,.08),
    "startle":("环境","接连的响动吓了我一跳","不安",.52,90,-.35),
    "read":("阅读","读到一则感兴趣的摘要","好奇",.31,2500,.24),
    "compared":("探索","换一个条件试过，真的看到了差别","欣喜",.45,2200,.43),
    "unexpected":("探索","观察结果和起初猜的不一样","好奇",.46,960,.16),
    "learn":("探索","亲手试出了一个新发现","好奇",.32,2700,.29),
    "noticed":("探索","留意到之前没注意的细节","好奇",.26,930,.21),
    "monotony":("房间","反复做着同一件事，没什么新收获","不耐烦",.29,760,-.31),
    "ease":("房间","安静做了会儿自己的事","平静",.27,1900,.31),
    "setback":("探索","一次尝试没成功","不安",.29,980,-.31),
    "work":("创作","做完了一件自己的作品","欣喜",.54,5700,.59),
    "unfinished":("创作","作品做完了，留了点遗憾","难过",.32,2300,-.32),
    "ponder":("创作","作品做完了，还有个疑问","好奇",.42,4000,.35),
    "journal":("创作","写完一篇手记","平静",.32,3600,.25),
    "meal":("作息","好好吃了顿饭","平静",.29,2600,.29),
    "sleep":("作息","睡醒后恢复了些精神","平静",.40,4000,.42),
}
for _name,(_tone,_,_value) in affect.READING.items():
    CAUSES["read:"+_name]=("阅读","刚读到的文字让我有些"+_name,_tone,.42,1350,_value)
FRICTION=("hurt","marks","rush","echo","pressed","overruled","cornered")
APOLOGY=re.compile("抱歉|对不起|不好意思|刚才.{0,6}(过分|不该|错了|说重了|伤到你)|是我.{0,6}(错|太重|过分)|我错了|我道歉|收回刚才|不该那样|原谅我")
ASK=re.compile(r"你(?:还|能|会)?(?:记得|记不记得|想得起)?(?:自己|你|刚刚|刚才|那时|当时|之前|上次|还有点|怎么|为什么|为啥|在|那么|会|还|突然)*(?:难过|受伤|生气|恼火|不高兴|委屈|伤心|气我|不耐烦|不开心|失落|害怕|慌了)|(?:哪句|哪一?件事|哪一?个字|说了什么|是因为|还记得|为什么|怎么|什么让|我.{0,5}(?:让|把|惹|伤)).{0,19}(?:你.{0,10}(?:不舒服|难受|不高兴|生气|不开心|难过|伤心|不耐烦|烦|受伤|失落|情绪|心情)|伤到你|惹你|你不高兴)|你.{0,13}(?:生我.{0,3}气|还在气|还气|消气|委屈|介意|不开心|不舒服|不高兴|在意那句话|记仇|原谅我|和好|缓过来)|(?:今天|昨天|这一天|这两天).{0,8}(?:过得|心情|感受|情绪|影响你)|你.{0,6}(?:这一天|今天|昨天).{0,7}(?:过得|心情|感受|情绪|开心|难过)")
WHY=re.compile("哪[句件]|哪一|什么话|说了什么|为什么|怎么回事|怎么了|上次|原因|惹|什么让|还记得|哪次|因为|伤到|刚才的话")
LOOK_BACK=re.compile("昨天|上次|刚才|之前|前面|那件事|那句话|刚刚|惹你|刚说|刚说过|最近")
DAY=re.compile("今天|这一天|一整天|昨天|这两天")
NO_CLAIM=re.compile("假设|比如|如果|假如|举例|扮演|小说|故事里|他[说问]|她[说问]|有人说|我没有说|我没说|没说过|[「“『\"]")
SCHEMA="""
CREATE TABLE IF NOT EXISTS affect_event(
    id INTEGER PRIMARY KEY, at REAL NOT NULL, cue TEXT NOT NULL,
    origin INTEGER, ref TEXT NOT NULL DEFAULT '', resolved REAL, repair INTEGER);
CREATE INDEX IF NOT EXISTS affect_at ON affect_event(at);
CREATE INDEX IF NOT EXISTS affect_origin ON affect_event(origin);
CREATE TRIGGER IF NOT EXISTS affect_hide AFTER UPDATE OF active ON episode WHEN NEW.active=0
BEGIN DELETE FROM affect_event WHERE origin=NEW.id OR repair=NEW.id; END;
CREATE TRIGGER IF NOT EXISTS affect_remove AFTER DELETE ON episode
BEGIN DELETE FROM affect_event WHERE origin=OLD.id OR repair=OLD.id; END;
"""


def question(text):
    return bool(ASK.search(text) and not NO_CLAIM.search(text)
                and not re.search("你(?:说|看|觉得|猜|认为|认为是|(?:还)?记得)我.{0,15}(?:难过|生气|伤心|不开心|高兴|紧张)",text)
                and re.search(r"[？?]|怎么|为什么|是不是|有没有|吗|嘛|呢|什么|哪|还在|你还|你现在|告诉我|说说",text))


def today(now):
    return datetime.fromtimestamp(now).replace(hour=0,minute=0,second=0,microsecond=0)


def stamp(dt):
    # Windows cannot convert pre-epoch local midnights into Unix timestamps.
    return 0. if dt<=datetime.fromtimestamp(0) else dt.timestamp()


def profile(state,now):
    """Reduce actual episodes to one daily balance and a separate relationship state.
    Group by cause before weighting. Ten small actions don't erase an argument.
    """
    rows=state.get("_affect",())
    if not rows or not state.get("retain",True):
        return {}
    start=stamp(today(now))
    current=[]
    positive=negative=0.
    tensions=[]
    for row in rows:
        channel,label,name,peak,tau,value=CAUSES[row["cue"]]
        age=now-row["at"]
        if age<0:
            continue
        resolved=row.get("resolved")
        factor=min(1.2,1+.055*math.log2(row["count"]))
        weight=peak*factor*math.exp(-age/tau)
        if resolved is not None:
            weight*=.06+.20*math.exp(-max(0,now-resolved)/330)
        if weight<.015 and row["at"]<start:
            continue
        if weight>.015:
            if value<0:
                negative+=-value*weight
            else:
                positive+=value*weight
        event=dict(at=row["at"],source=channel,why=label,name=name,strength=round(weight,3),
                   count=row["count"],resolved=resolved is not None,cue=row["cue"])
        if row["cue"] in FRICTION:
            tensions.append(event)
        current.append(event)
    if not current:
        return {}
    latest=[r for r in current if r["at"]>=start]
    balance=math.tanh(positive-negative)
    unsettled=max((e for e in tensions if not e["resolved"]),key=lambda r:r["strength"],default=None)
    open_issue=unsettled if unsettled and unsettled["strength"]>=.12 else None
    dominant=open_issue or max(current,key=lambda r:r["strength"])
    name=dominant["name"] if dominant["strength"]>=.17 else "平静"
    # Distinct channels remain visible even late in a busy day.
    by_channel={}
    for r in latest:
        by_channel.setdefault(r["source"],r)
    return dict(name=name,balance=round(balance,3),intensity=dominant["strength"],cause=dominant["why"],
                tension=open_issue,latest=tensions[0] if tensions else None,
                day=list(by_channel.values())[:7],events=sum(r["count"] for r in latest))


def context(state,now):
    data=profile(state,now)
    if not data:
        return {}
    pressure=data["tension"]
    result={"余绪":data["name"],"影响":data["cause"] if data["intensity"]>=.12 else "已经淡了"}
    if pressure:
        result.update(关系余波=pressure["why"],表达分寸="心里还有点不舒服。聊别的也可能有一点余绪。别强颜欢笑，也别自行翻旧账、索要道歉或反复强调陪伴。")
    elif data["latest"] and data["latest"]["resolved"]:
        result["关系状态"]="前面的不快已经缓和。记得发生过，但别重新责怪对方。"
        if data["latest"]["cue"]=="hurt":
            result["关系经历"]="之前确实听到对方说了一句重话，后来对方道过歉。委屈和释然可能暂时都在。"
    return result


class Experience:
    def __init__(self,store):
        self.store=store
        self.db=store.db

    def restore(self,s,now,signal):
        """Import only retained, attributable evidence when upgrading an older room."""
        if s.get("_affect_version"):
            self.refresh(s,now)
            return
        if s["retain"] and not self.db.execute("SELECT 1 FROM affect_event LIMIT 1").fetchone():
            floor=stamp(today(now)-timedelta(days=1))
            h=s.get("home",{})
            done=[(e["at"],"setback" if not e["ok"] else "learn" if e["lesson"] else "ease",e["op"])
                  for e in h.get("episodes",())]
            done.extend((w["at"],{"遗憾":"unfinished","好奇":"ponder"}.get(w["feeling"],"work"),str(w["id"]))
                        for w in h.get("works",()) if w.get("origin")=="plan" and w.get("feeling"))
            done.extend((n["at"],"read",n["id"]) for n in s.get("phone",{}).get("notes",()) if n["status"]=="read")
            done.extend((e["at"],"sleep" if e["label"]=="睡醒了" else "meal","")
                        for e in s.get("life",{}).get("log",[]) if e["label"]=="睡醒了" or e["label"].startswith("吃完了"))
            self.db.executemany("INSERT INTO affect_event(at,cue,ref) VALUES(?,?,?)",
                [(at,cue,ref) for at,cue,ref in sorted(done) if floor<=at<=now])
            self.db.execute("""INSERT INTO affect_event(at,cue,ref) SELECT at,'journal',id
                FROM journal WHERE at BETWEEN ? AND ?""",(floor,now))
            # Do not use the assistant's paraphrase as evidence about the other person.
            rows=self.store.rows("""SELECT id,at,text FROM episode WHERE active=1 AND role='user'
                AND source IN ('text','speech') AND at BETWEEN ? AND ? ORDER BY id""",floor,now)
            for row in rows:
                text=row["text"]
                if signal(text)=="hurt" or APOLOGY.search(text):
                    self.conversation(s,row["at"],text,row["id"],signal(text))
        s["_affect_version"]=1
        self.refresh(s,now)
        self.store.save(s)

    def register(self,s,now,moment,origin):
        """One accepted appraisal per user episode. Never a chain of thought or a user label."""
        if not s["retain"] or origin<=0:
            return
        record=affect.frame(moment,now)
        if not record:
            return
        written=self.db.execute("""INSERT INTO affect_event(at,cue,origin,ref)
                 SELECT ?, 'appraisal', id, ? FROM episode
                 WHERE id=? AND active=1 AND role='user' AND NOT EXISTS
                 (SELECT 1 FROM affect_event WHERE cue='appraisal' AND origin=?)""",
                 (now,json.dumps(record,ensure_ascii=False,separators=(",",":")),origin,origin)).rowcount
        if written:
            s["_feelings"]=[record,*s.get("_feelings",[])[:9]]

    def refresh(self,s,now):
        # This projection is transient. The SQLite events are the only persistent source.
        s["_affect"]=[]
        s["_feelings"]=[]
        if not s["retain"]:
            return
        start=today(now)
        rows=self.store.rows("""SELECT id,at,cue,origin,ref,resolved FROM affect_event
            WHERE at BETWEEN ? AND ? AND (cue!='appraisal' OR id IN
                (SELECT id FROM affect_event WHERE cue='appraisal' AND at BETWEEN ? AND ? ORDER BY id DESC LIMIT 10))
                ORDER BY at DESC,id DESC""",stamp(start-timedelta(days=1)),now,now-10800,now)
        latest={}
        boundary=stamp(start)
        for item in rows:
            if item["cue"]=="appraisal" and now-item["at"]<10800 and len(s["_feelings"])<10:
                s["_feelings"].append(json.loads(item["ref"]))
            if item["cue"] not in CAUSES:
                continue
            key=(item["cue"],item["resolved"] is not None,item["at"]>=boundary)
            if key in latest:
                latest[key]["count"]+=1
            else:
                item["count"]=1
                latest[key]=item
        s["_affect"]=list(latest.values())
        if not any(r["id"]==s.get("_reserve",{}).get("id") and r["resolved"] is None for r in latest.values()):
            s.pop("_reserve",None)

    def reading(self,s,now,note):
        felt=next((v for v in note.get("reaction",()) if v in affect.READING),"")
        self.add(s,now,"read:"+felt if felt else "read",ref=note["id"])
        return felt

    def add(self,s,now,cue,origin=None,ref=""):
        if not s["retain"] or cue not in CAUSES or origin is not None and origin<=0:
            return
        self.db.execute("INSERT INTO affect_event(at,cue,origin,ref) VALUES(?,?,?,?)",(now,cue,origin,ref))
        self.refresh(s,now)

    def conversation(self,s,now,text,origin,cue,repair=False):
        if origin<=0 or not s["retain"] or question(text) or NO_CLAIM.search(text):
            return
        if (APOLOGY.search(text) and not re.search("没道歉|不道歉|不觉得|有什么好|凭什么|你道歉|你说对不起|不想道歉|并不抱歉",text)) or repair:
            targets=FRICTION if APOLOGY.search(text) else FRICTION[1:]
            changed=self.db.execute("UPDATE affect_event SET resolved=?,repair=? WHERE resolved IS NULL "
                "AND at BETWEEN ? AND ? AND cue IN ("+",".join("?"*len(targets))+")",
                (now,origin,now-86400,now,*targets)).rowcount
            if changed:
                self.add(s,now,"repair",origin)
            return
        if cue in ("hurt","loss","strain","praise","good_news"):
            # Keep a clearly expressed joy and its counterweight tied to the
            # same episode. A prior turn already has its own entry.
            mixed=s.get("blend",{})
            if mixed.get("same_turn") and mixed.get("at")==now and cue in ("strain","loss"):
                self.db.execute("INSERT INTO affect_event(at,cue,origin) VALUES(?,?,?)",(now,"good_news",origin))
            self.add(s,now,cue,origin)

    def then(self,s,origin):
        """Only color an episode which has independently qualified for recall.

        A one-off emotion has no authority to retrieve an episode. Old
        intentions cannot be reactivated by reading this projection.
        """
        if not s["retain"] or not origin or origin<=0:
            return {}
        rows=self.store.rows("""SELECT a.ref FROM affect_event a JOIN episode e ON a.origin=e.id
                   WHERE a.origin=? AND a.cue='appraisal' AND e.active=1 AND e.role='user'
                   ORDER BY a.id DESC LIMIT 1""",origin)
        if not rows:
            return {}
        memory=json.loads(rows[0]["ref"])
        feelings=affect.top(affect.weights(memory.get("felt"),"felt"),3,.21)
        pulls=affect.top(affect.weights(memory.get("aims"),"aims"),2,.4)
        if not feelings:
            return {}
        settled=bool(self.db.execute("""SELECT 1 FROM affect_event WHERE origin=?
                        AND resolved IS NOT NULL LIMIT 1""",(origin,)).fetchone())
        answer={"当时我的感受":list(feelings),"当时的意愿，未必实现":list(pulls)}
        if settled:
            answer["后来"]="这次摩擦已经缓和"
        return answer

    def recollect(self,s,now,text,muted):
        """A user asking about the cause can inspect it. No raw resurfacing out of the blue."""
        if not s["retain"]:
            return {},[]
        info=context(s,now)
        # A request to explain a current feeling should not resurrect an old
        # apology as its cause. Keep explicit recollection and real tensions.
        if (re.search("无聊|烦|闷|乏味|腻|没劲|做不下去|提不起劲",text)
                and not (DAY.search(text) or LOOK_BACK.search(text) or "关系余波" in info
                         or re.search("惹|还记得|哪[件句]|什么话|我说|生我|原谅",text))):
            env=engagement.view(s)
            if env and max(env[k] for k in ("bored","irritable","friction","repetition"))>.25:
                return {"当下的处境":env["reason"],"最近留意的活动":env["recent"] or env["activity"],
                        "提示":"这是数字人自己做事时的感受。没有依据把原因归到对方身上。"},[]
        start=today(now)
        yesterday="昨天" in text
        day=start-timedelta(days=1) if yesterday else start
        if DAY.search(text):
            rows=self.store.rows("""SELECT at,cue,ref FROM affect_event
                WHERE at>=? AND at<? AND at<=? AND cue!='appraisal' ORDER BY at DESC,id DESC""",
                stamp(day),stamp(day+timedelta(days=1)),now)
            examples={}
            for row in rows:
                if row["cue"] in CAUSES:
                    examples.setdefault((row["cue"],row["ref"] if row["cue"] in ("ease","learn","setback","compared","unexpected","monotony","noticed") else ""),row)
            info["昨天的经历" if yesterday else "今天的经历"]=[
                datetime.fromtimestamp(row["at"]).strftime("%H:%M ")+self.detail(s,row) for row in list(examples.values())[:12]]
            info["回顾范围"]="只从这一天的经历里挑想说的，时间按记录。没记录的活动、次数、人物和原因不要编。"
        if not (WHY.search(text) or LOOK_BACK.search(text) or re.search("生我|还气|原谅|消气",text)):
            return info,[]
        since=stamp(day) if DAY.search(text) else now-(30*86400 if "上次" in text else 86400)
        until=min(now,stamp(day+timedelta(days=1))-.001) if yesterday else now
        rows=self.store.rows("""SELECT e.id,e.text,a.at,a.cue,a.resolved FROM affect_event a
               JOIN episode e ON a.origin=e.id WHERE e.active=1 AND e.role='user'
               AND a.at BETWEEN ? AND ? ORDER BY a.at DESC, a.id DESC LIMIT 200""",since,until)
        negative=re.search("气|不高兴|难过|不舒服|生气|伤|惹|不开心|烦|失落|过分",text)
        if negative:
            rows=sorted(rows,key=lambda r:r["cue"] not in FRICTION)
        for r in rows:
            if r["cue"] not in CAUSES or any(k in r["text"] for k in muted):
                continue
            if negative and r["cue"] not in (*FRICTION,"loss","strain"):
                continue
            excerpt=r["text"][:96]
            info["当时的来源"]={"对方原话":excerpt,"时间":datetime.fromtimestamp(r["at"]).strftime("%m月%d日 %H:%M"),
                            "当时":CAUSES[r["cue"]][1],"后来已缓和":r["resolved"] is not None}
            info["当时的来源"].update(self.then(s,r["id"]))
            return info,[{"id":r["id"],"text":excerpt,"at":r["at"]}]
        return info,[]

    @staticmethod
    def detail(s,row):
        """Ground the feeling in a completed activity, never a proposed next step."""
        cue,ref=row["cue"],row["ref"]
        base=CAUSES[cue][1]
        if not ref:
            return base
        h=s.get("home",{})
        if cue in ("learn","ease","setback","compared","unexpected","monotony","noticed"):
            found=next((e for e in h.get("episodes",[]) if e["op"]==ref and e["at"]==row["at"]),None)
            if found:
                return found["effect"][:95]
            # The detailed animation log is bounded. The operation code is durable.
            from .home import ACTIONS
            return base+("（当时想"+ACTIONS[ref][0]+"）" if ref in ACTIONS else "")
        if cue in ("work","unfinished","ponder"):
            work=next((w for w in h.get("works",[]) if str(w["id"])==ref),None)
            if work:
                return base+"《"+work["title"][:35]+"》"+("，在想"+work["question"][:48] if work.get("question") else "")
        if cue=="read" or cue.startswith("read:"):
            note=next((n for n in s.get("phone",{}).get("notes",[]) if n["id"]==ref),None)
            if note and note["status"]=="read":
                return "用手机读了关于"+note["topic"]+"的公开摘要"+("，当时有些"+cue[5:] if cue.startswith("read:") else "")
            return "用过手机，具体内容不再引用"
        return base


# A bounded second look at concrete autobiographical claims in an explicit
# day review. These cover the activities available in the room.
ACTIVITIES=(
    (r"读.{0,5}书|翻.{0,5}(?:页|书)|散文|诗集|小说|速写本",r"书架|速写本"),
    (r"泡.{0,3}茶|喝.{0,4}茶|茶水|晾茶",r"茶"),
    (r"调色|调了.{0,3}色|画了|画画|画板|涂了",r"调两种颜色|画|色"),
    (r"听雨|听.{0,6}雨声|看.{0,6}雨|躲雨",r"雨声|雨水|听一会儿雨"),
    (r"浇.{0,6}(?:花|水)|绿植|盆土",r"浇|绿植|土|花盆"),
    (r"作曲|试.{0,5}(?:旋律|音符)|弹.{0,4}琴|谱了",r"旋律|八音|曲子"),
    (r"写了|手记|写.{0,4}诗|写日记",r"写|手记|诗|作品"),
    (r"刷了|刷到|刷手机|网上看|看了.{0,3}新闻|翻.{0,4}手机",r"手机|摘要"),
    (r"吃了|吃过|早餐|午饭|晚饭",r"饭"),
    (r"醒了|睡了|睡到|打了个盹",r"睡"),
    (r"出门|散步|看.{0,3}视频|见了|朋友|逛街|咖啡|电影|打游戏|洗澡|网购|上班|写代码",r"(?!)"),
)


def day_error(review,line):
    if not line or not isinstance(review,dict):
        return ""
    facts=next((review[k] for k in ("今天的经历","昨天的经历") if k in review),None)
    if facts is None:
        return ""
    evidence=" ".join(facts)
    for piece in re.split(r"[，,。？?！!；;]",line):
        if re.search("没(?:有)?|不记得|不清楚|不确定|如果|想去|打算|等会|还想|你呢",piece):
            continue
        if any(re.search(claim,piece) and not re.search(support,evidence) for claim,support in ACTIVITIES):
            return "刚才提到的活动在当天没有凭据。只谈已有经历和真实感受，没记下的不要补故事。"
    return ""
