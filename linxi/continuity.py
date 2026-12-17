"""A small index over intentions and their outcomes, independent of the chat window.

Only an utterance from the room may open a request. Recalled words are evidence,
not a new command. One in-memory continuation can survive a pause, never a visit.
"""
from datetime import datetime
import re

from . import browse, dialogue, scores, song, threads

STOP=re.compile(r"算了|先不(?:用|要|听|唱|查|做)|取消|停一下|打住|不用了|别再提|到此为止|不要继续|别继续|先放一放|^停[啊吧了。！ ]*$")
BACK=re.compile(r"回到|回去说|回过头|接着|上次|上回|先前|之前|上一个|前面|原来那个|原先|刚才|刚刚|没(?:有)?(?:讲|说|做|答|查|聊|唱)完|上个话题|本来让你|最开始|最初|(?:别|不要|怎么又).{0,3}(?:岔开|跑题|扯远)|说到哪|聊到哪|你答应|你说好|说好的|接下来呢|然后呢|继续")
PAST=re.compile(r"上次|上回|昨天|前天|那天|以前|之前|上周|最初|最开始|前几天")
MUSIC=re.compile(r"唱|哼|那首|那支曲|那段曲|点的歌|旋律|歌词|曲调|副歌")
LOOKUP=re.compile(r"查到|查的|搜到|搜的|找的|查得|搜索|搜一下|查一下|查完|找到|查了|那篇|那条帖子")
QUESTION=re.compile(r"哪首|什么歌|哪一首|叫什么|还记得|了吗|有没|怎么回事|为什么|当时|说过什么|说了什么|刚才让你干嘛|在说什么|在聊什么")
AGAIN=re.compile(r"再来一次|重来一遍|再说一遍|重头来|从头来|说完吧|继续吧|说下去|接下来呢|后来呢|做完了吗|你接着|然后呢|倒是(?:说|做)|说好的呢")
REQUEST=re.compile(r"你(?:能|帮|给|来|说|讲|猜|分析|怎么看|能不能|觉得|想想)|帮我|请你|能不能|可不可以|想听你|希望你|能给我|给我|讲一[下讲]|说一下|想知道|分析一下|有件事|讨论一下|我想听|怎么(?:办|看|想)|[？?]$")
DENIED=re.compile(r"(?:我|今天|现在|这会儿).{0,7}(?:不想|不愿|不能|不太想|不打算|不唱|没心情|算了|不哼|唱不|不会唱|哼不|没兴致)|改天|下次|以后再|明天再|不行|拒绝")
DEFER=re.compile(r"我(?:再|先|来)?(?:想一想|想想|捋一捋|捋捋|琢磨|理一理|回忆|组织一下|找一下|找找调)|等我(?:一下|一会|想|理|找)|让我(?:想|捋|找|理)|我接着说")
# An explicit choice about the proposed phone action, not inability, a
# conditional, a question, a quote, or the visitor's preference.
PHONE_REFUSAL=re.compile(r"(?:^|[，。！？!、…,\s])(?:那|嗯|唔)?(?:我|今晚|今天|现在|这会儿|暂时){0,2}(?:就|先|还是|真)?不(?:去|打开|开|装|下载|安装|拿|弄|点|看|刷|玩|碰|搜|登录|操作)(?:了|啦|啊|吧|呀|呢|咯|手机|应用市场|应用商店|QQ|微信|那个|这个){0,3}(?=$|[，。！!,…])",re.I)
RECONSIDER=re.compile(r"(?:算了|好吧|行吧|还是|我改主意了).{0,7}(?:我去|去装|去看|我来|打开|试试|装吧|我装)")


def declines_phone(line):
    if not line or re.search(r"[“「‘]|举例|比方说|假如|如果|要是|[他她你]说|我说过|我刚才说",line):
        return False
    match=PHONE_REFUSAL.search(line)
    return bool(match and not RECONSIDER.search(line[match.end():]))


END_STATES={"已到商店，未安装","已看官网，未安装","已记录","已取消","已谢绝","条件不足","已播完","已回应","已完成","已读到","未匹配","已吃完","已暂停","失败","没播出","中断"}
MODES={"带歌词":"带歌词","无词哼唱":"无词哼唱"}


def allowed(row):
    return bool(row and row["role"]=="user" and row["source"] in ("text","speech") and
                row["id"]>0 and not row.get("background") and not threads.SENSITIVE.search(row["text"]))


def ended(text):
    raw=song.intent_words(text)
    if song.CORRECT_HUM.search(raw) or song.CORRECT_WORDS.search(raw):
        return False
    return bool(STOP.search(raw) or dialogue.SWITCH.search(text) or song.NO_MUSIC.search(raw)
                or song.DECLINE.search(raw) and not song.REPAIR.search(raw))


def musical_continuation(text):
    raw=song.intent_words(text)
    return bool(song.REDO.fullmatch(raw) or song.CORRECT_WORDS.search(raw) or
                song.CORRECT_HUM.search(raw) or song.REPAIR.search(raw) or song.REPLAY.search(raw)
                or scores.QUICK.search(raw) or song.requested_mode(raw) and song.VERSION_ONLY.fullmatch(raw)
                or MUSIC.search(raw) and BACK.search(raw) and not QUESTION.search(raw))


class Continuity:
    def __init__(self,brain):
        self.b=brain
        self.db=brain.store.db
        self.clear()

    def clear(self):
        self.pending=None
        self.reviewing=0
        self.current=0
        self.focus=None
        self.packet={}
        self.details={}
        self.evidence=[]

    def available(self):
        return self.b.learning.permitted() and not self.b.correspondence.on_phone

    def begin(self,ref,text,now):
        self.clear()
        if not self.available() or ref<=0:
            return
        self.current=ref
        if ended(text):
            # A cancellation is a boundary even if the previous task was completed.
            # This prevents "再来" from reviving an older request through it.
            row=self._recent("",False)
            if row:
                self.db.execute("UPDATE intention SET state='已取消' WHERE root=? AND state NOT IN ('已完成','已播完','已回应','已读到','已吃完')",(row["root"],))
            self.record(ref,"中止",now,"已取消")

    def _recent(self,domain,past):
        clauses=["latest<?"]
        params=[self.current]
        if not past:
            clauses.append("session=?")
            params.append(self.b.s["session"])
        if domain:
            clauses.append("domain IN (?, '中止')")
            params.append(domain)
        row=self.db.execute("SELECT * FROM intention WHERE "+" AND ".join(clauses)+" ORDER BY latest DESC LIMIT 1",params).fetchone()
        return dict(row) if row else None

    def raw(self,i):
        if not i:
            return None
        row=self.db.execute("SELECT id,at,role,text,source,session FROM episode WHERE id=? AND active=1",(i,)).fetchone()
        return dict(row) if row else None

    def record(self,ref,domain,now,state,*,subject=None,form="",prior=None):
        # Every version points at raw evidence and the latest correction. Only
        # the most recent version is active, so stale replies cannot close it.
        if not self.available() or not ref or ref<1:
            return
        root=prior["root"] if prior and prior["session"]==self.b.s["session"] else ref
        subject=subject or (prior and prior["subject"]) or ref
        self.db.execute("""INSERT INTO intention(root,latest,subject,session,at,domain,form,state)
                VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(root) DO UPDATE SET
                latest=excluded.latest, subject=excluded.subject, at=excluded.at, domain=excluded.domain,
                form=excluded.form, state=excluded.state, reply=NULL,action=NULL,track=''""",
                (root,ref,subject,self.b.s["session"],now,domain,form,state))

    def restore(self,text,history,now,muted,*,review=False):
        """Find the last *user* goal even when it left the prompt. No actions here."""
        if not self.current or not self.available() or not history or self.current!=history[-1]["id"]:
            return
        if not allowed(history[-1]) or ended(text):
            return
        past=bool(PAST.search(text))
        raw=song.intent_words(text)
        musical=musical_continuation(text)
        if song.open_selection(text,"先前邀歌") and (song.open_selection(text) or song.in_scope(history[:-1],now)):
            prior=self._recent("",False)
            if (prior and prior["domain"]=="演唱" and prior["state"] not in ("已取消","已谢绝","已暂停")
                    and 0<=now-prior["at"]<=900 and allowed(self.raw(prior["latest"]))
                    and not any(m["role"]=="user" and prior["latest"]<m["id"]<self.current and
                                not song.SHORT_PICK.fullmatch(m["text"]) for m in history)):
                # The former title is explicitly released. Keep only the requested form.
                return (prior["form"] or self.raw(prior["latest"])["text"],[])
        if not (review or musical or BACK.search(raw) or AGAIN.search(raw) or
                dialogue.RESUME.search(text) or past or song.CONTINUE.fullmatch(raw)):
            return
        desired=("演唱" if MUSIC.search(raw) else "翻手机" if re.search("刷(?:的|过|了|手|完|没|到)|翻(?:的|了|过)手机",raw)
                 else "查阅" if LOOKUP.search(raw) else "画室" if re.search("泡茶|浇水|调色|开窗|合窗",raw) else "")
        if not review and not (musical or desired or AGAIN.search(raw) or dialogue.RESUME.search(text) or
                re.search(r"答应|约定|让你|请你|做到哪|之前提的|上次聊|没.+完|说好的|岔开|跑题|继续|这个问题|那件事|你刚说|然后呢",text)):
            return
        if review:
            r=self.db.execute("SELECT * FROM intention WHERE latest=?",(self.current,)).fetchone()
            row=dict(r) if r else None
        else:
            row=self._recent(desired,past)
        if not row or row["domain"]=="中止" or row["state"]=="已取消":
            return
        age=now-row["at"]
        if age<0 or (age>1800 and not past):
            return
        # A plain acknowledgement does not request a new performance.
        if not review and not (musical or BACK.search(raw) or AGAIN.search(raw) or past or dialogue.RESUME.search(text)):
            if row["state"] in END_STATES or age>150 or row["domain"]!="演唱":
                return
        # A passing aside may separate the turns. A vague "continue" after
        # a substantive new topic must not revive an old action.
        between=[m for m in history if row["latest"]<m["id"]<self.current and m["role"]=="user"]
        if not review and not desired and between and not (past or re.search(r"刚才|前面|最先|之前|答应|说好的|岔开|跑题",text)):
            if any(len(m["text"])>12 or m.get("background") or ended(m["text"]) for m in between):
                return
        if (not review and row["domain"]=="演唱" and
                (song.named(text) or scores.ANY.search(text) or scores.POP.search(text)) and not QUESTION.search(raw)):
            return
        if not review and row["domain"]=="演唱" and row["state"] in END_STATES and song.CONTINUE.fullmatch(raw) and not musical:
            return
        ids=list(dict.fromkeys([row["root"],row["subject"],row["latest"]]))
        rows=[self.raw(i) for i in ids]
        if not all(allowed(r) and not any(m and m in r["text"] for m in muted) for r in rows):
            return
        # Never fetch another participant's text, a deleted turn or an assistant guess.
        self.focus=row
        self.evidence=rows
        names=song.named(next(x["text"] for x in rows if x["id"]==row["subject"])) if row["domain"]=="演唱" else []
        previous=scores.metadata(row["track"]) or self.b.repertoire().get(row["track"]) if row["track"] else {}
        if not names and previous:
            names=[previous["title"]]
        self.packet={"原意":rows[0]["text"][:120],"进展":row["state"],"类别":row["domain"],
                     "当时":datetime.fromtimestamp(row["at"]).strftime("%m月%d日 %H:%M")}
        if len(rows)>1:
            self.packet["后续原话"]=[x["text"][:95] for x in rows[1:]]
        if row["form"]:
            self.packet["要求"]=row["form"]
        if names:
            self.packet["点名"]=names
        if previous:
            self.packet["实际选择"]=previous["title"]+" · "+previous["version"]
        if row["domain"]=="演唱" and (review or musical or
                row["state"] not in END_STATES and song.CONTINUE.fullmatch(raw)):
            return (row["form"] or rows[0]["text"],names)

    def prepare(self,turn,history,now,req,*,review=False):
        if not self.current or not self.available() or not history or self.current!=history[-1]["id"]:
            return
        item=history[-1]
        text=item["text"]
        if not allowed(item) or ended(text):
            return
        if self.packet:
            turn["对方原先想做的事"]=self.packet
        if review:
            turn["停顿后继续"]="没有新的用户发言。看过原话和结果后，接着自己尚未兑现的部分，不重复上一段，已办妥则停下。"
            return
        row=self.focus
        if turn.get("可选择清唱"):
            subject=self.current if song.named(text) else None
            if not subject and turn.get("点的歌") and not row:
                prior=next((v for v in reversed(history[:-1]) if allowed(v) and
                            any(x in song.named(v["text"]) for x in turn["点的歌"])),None)
                subject=prior["id"] if prior else None
            self.record(self.current,"演唱",now,"在想",subject=subject,form=turn.get("想听的版本",""),
                        prior=row if row and row["domain"]=="演唱" and not song.named(text) else None)
        elif isinstance(req,dict) and req.get("kind")=="android_use":
            self.record(self.current,"操作手机",now,"在想",form={"agent":"安卓多步操作","market":"QQ 商店入口","qqpage":"QQ 官网","catalog":"应用市场检索","download":"下载到手机"}.get(req.get("move"),""))
        elif req and (not isinstance(req,dict) or not req.get("problem")):
            self.record(self.current,"查阅",now,"在想",subject=req.get("subject") if isinstance(req,dict) else None)
        elif REQUEST.search(text) and not (row and row["domain"]!="讨论"):
            self.record(self.current,"讨论",now,"在想",prior=row)

    def search_receipt(self,ref,attempts,success):
        """Keep only provider-confirmed public search words on the original intent.
        Deactivating either message removes these data via the intention triggers.
        """
        if not ref or not self.available() or ref!=self.current:return
        words=[row["关键词"] for row in attempts[:2] if row.get("关键词")]
        if not words:return
        self.db.execute("UPDATE intention SET form=?,state=? WHERE latest=? AND domain='查阅' AND session=?",
                        (" → ".join(words),"已读到" if success else "未匹配",ref,self.b.s["session"]))

    def last_search(self,now):
        if not self.available():return {}
        row=self.db.execute("""SELECT form,at,state FROM intention WHERE domain='查阅' AND session=?
                AND latest<? AND at BETWEEN ? AND ? ORDER BY latest DESC LIMIT 1""",
                (self.b.s["session"],self.current,now-1800,now)).fetchone()
        if not row or not row[0]:return {}
        return {"关键词":row[0].split(" → "),"当时结果":row[2],"距今秒":int(now-row[1])}

    def decision(self,choice,scene,now,*,revised=False):
        """Only a verified outcome closes an action; a line by itself never does."""
        if not self.current or not self.available():
            return
        ref=self.current
        item=self.raw(ref)
        if not allowed(item) or ended(item["text"]):
            return
        row=self.db.execute("SELECT domain FROM intention WHERE latest=?",(ref,)).fetchone()
        status=getattr(choice,"progress","") if choice else ""
        if not row and status in ("待继续","等补充"):
            self.record(ref,"讨论",now,"在想")
            row=("讨论",)
        if not row:
            return
        kind=row[0]
        line=choice.say if choice else ""
        if kind=="演唱" and choice and (choice.track or choice.sing):
            return
        decision=getattr(choice,"_music","")
        explicit_refusal=(decision=="没兴致" or status=="暂不做" or DENIED.search(line))
        if kind=="操作手机":
            from .navigation import VERIFIED
            report=scene.get("本轮外部资料") or {}
            explicit_refusal=explicit_refusal or getattr(choice,"when","")=="不做" or declines_phone(line)
            value="已完成" if report.get("状态")==VERIFIED else "已谢绝" if explicit_refusal else "条件不足" if report else "未确认"
            if report.get("状态") in ("只完成部分操作","仅观察"):value=report["状态"]
            if value=="已完成" and report.get("当前应用")=="Google Play":
                value="已到商店，未安装"
            if value=="已完成" and report.get("当前应用")=="腾讯手机 QQ 官网":
                value="已看官网，未安装"
        elif kind=="查阅":
            receipt=scene.get("本轮外部资料") or {}
            value="未匹配" if receipt.get("状态")=="检索无匹配" else "仅有标题" if receipt.get("状态")=="仅找到标题" else "已读到" if receipt.get("状态") in browse.SUCCESS else (
                "已谢绝" if explicit_refusal else "条件不足" if receipt else "未确认")
        elif kind=="演唱" and (decision=="没学过" or not scene.get("曲库") and not scene.get("邀你创作") and decision!="没兴致"):
            value="条件不足"
        elif explicit_refusal:
            value="已谢绝"
        elif status=="等补充" or dialogue.question(line):
            value="等补充"
        elif decision=="安静" or choice and choice.next=="rest":
            value="已暂停"
        elif not self.reviewing and (status=="待继续" or len(line)<42 and DEFER.search(line)
                or kind=="演唱" and scene.get("曲库") and not decision and not line and revised):
            value="待继续"
        elif not choice or not line:
            value="未确认"
        elif kind=="演唱":
            value="未演唱"
        else:
            value="待回应"
        self.db.execute("UPDATE intention SET state=? WHERE latest=?",(value,ref))
        if (value=="待继续" and kind in ("讨论","演唱") and not self.reviewing
                and self.b.listeners and self.b.s["initiative"]):
            self.pending=dict(ref=ref,after=now+6.5,until=now+100,kind=kind,tail=ref)

    def delivered_opening(self,mid,*,partial=False):
        """A complete, acknowledged spoken opening can answer a discussion only."""
        if not self.current or not mid or not self.available():return
        action=self.db.execute("""SELECT id FROM action WHERE kind='speak' AND status='done'
                    AND json_extract(args,'$.source')='opening' AND json_extract(args,'$.message')=?
                    ORDER BY id DESC LIMIT 1""",(mid,)).fetchone()
        if action and partial:
            self.db.execute("""UPDATE intention SET reply=?,action=?,state='已播首句'
                        WHERE latest=? AND domain='讨论' AND state='未确认'""",(mid,action[0],self.current))
        elif action:
            self.db.execute("""UPDATE intention SET reply=?,action=?,state=CASE WHEN state='待回应'
                        THEN '已回应' ELSE state END WHERE latest=? AND domain='讨论' AND state IN ('待回应','等补充')""",
                        (mid,action[0],self.current))

    def dispatched(self,mid,action,kind,track):
        if not self.current or not self.available():
            return
        if self.pending and self.pending["ref"]==self.current:
            self.pending.update(tail=mid,action=action)
        if kind=="sing":
            self.db.execute("""UPDATE intention SET state='播放中',action=?,reply=?,track=?
                            WHERE latest=? AND domain='演唱'""",(action,mid,track,self.current))
        else:
            self.db.execute("""UPDATE intention SET action=?,reply=? WHERE latest=?
                AND state NOT IN ('已取消','播放中','已播完','进行中','已完成')""",(action,mid,self.current))

    def outcome(self,action,status,now):
        if not action:
            return
        if self.pending and self.pending.get("action")==action:
            if status!="done":
                self.pending=None
            else:
                self.pending.update(after=now+6.5,until=now+69)
        failure={"interrupted":"中断","failed":"失败","expired":"未确认","deferred":"没播出"}.get(status)
        if failure:
            self.db.execute("""UPDATE intention SET state=? WHERE action=?
                   AND state IN ('播放中','待回应','待继续','等补充')""",(failure,action))
        elif status=="done":
            self.db.execute("""UPDATE intention SET state=CASE state WHEN '播放中' THEN '已播完'
                       WHEN '待回应' THEN '已回应' ELSE state END WHERE action=?""",(action,))

    def reconsider(self,now):
        p=self.pending
        b=self.b
        if not p:
            return False
        if (self.current!=p["ref"] or now>=p["until"] or not self.available() or not b.listeners
                or not b.s["initiative"] or b.s["quiet"] or b.s["busy"] or b.rhythm.departing):
            self.pending=None
            return False
        if now<p["after"] or not b._chat_ready(now,"pursuit"):
            return True
        tail=b.history(1)
        check=self.db.execute("SELECT state FROM intention WHERE latest=?",(p["ref"],)).fetchone()
        self.pending=None
        if not check or check[0]!="待继续" or not tail or tail[-1]["id"]!=p["tail"]:
            return False
        # Consume before calling the cloud. No ticket is re-created on a failure.
        self.reviewing=p["ref"]
        b.rhythm.waiting=b.followup=None
        b.notice("goal","回看原话，核对还没做完的事")
        b._think("刚刚停了一下。对照原话和结果，接着想做但尚未做完的部分。",review=p)
        b.save()
        return True

    def awaiting_result(self,now):
        """Waiting for a capability is not a new invitation to discuss it."""
        if not self.available():
            return False
        row=self.db.execute("""SELECT i.state,e.at FROM intention i JOIN episode e ON e.id=i.latest
          WHERE e.active=1 AND e.role='user' AND i.session=? AND i.domain IN ('演唱','操作手机','翻手机','画室','查阅')
          ORDER BY i.latest DESC LIMIT 1""",(self.b.s["session"],)).fetchone()
        return bool(row and row[0] in ("条件不足","已到商店，未安装","已看官网，未安装","中断","没播出","失败","未确认","未演唱","未匹配")
                    and row[1]>=self.b.s["last_user"] and 0<=now-row[1]<4*3600)

    def visible(self):
        """Observability without showing another copy of a conversation."""
        if not self.available():
            return None
        row=self.db.execute("""SELECT domain,state,form,at FROM intention
                        WHERE session=? ORDER BY latest DESC LIMIT 1""",(self.b.s["session"],)).fetchone()
        return dict(row) if row and row[0]!="中止" else None
