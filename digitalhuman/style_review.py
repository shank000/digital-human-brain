"""Idle review of a single room. Only codes and evidence links survive a review."""
import asyncio
import json
import logging
import os
from difflib import SequenceMatcher
import re

from . import style_trials as trial, threads, timeline, personality
from .cloud import CloudError, EmptyOutput, IncompleteOutput, InvalidJSON
from .store import compact

log=logging.getLogger("digitalhuman.style")
SOURCES=("living","model","attitude","routine","grounded","reading","opening",*sorted(trial.WAITING))
SKIP=re.compile(r"验证码|密钥|密码|隐私|私密|邮箱|银行|病历|联系方式|微信|朋友圈|原样输出|系统消息|用户名|我叫|真名|住址|链接|网址|手机号|账号|转账|支付宝|地址|街道|(?:sk|ak)-|[\w.-]+@|[<>{}\x00-\x1f]|https?://|\d{6,}",re.I)
QUOTES=re.compile(r"“[^”]*”|「[^」]*」|《[^》]*》|\".*?\"|‘[^’]*’")
IDLE=25
BATCH=4
SCHEMA="""
CREATE TABLE IF NOT EXISTS speech_review(
    reply INTEGER PRIMARY KEY,origin INTEGER NOT NULL DEFAULT 0,area TEXT NOT NULL DEFAULT '',
    issue TEXT NOT NULL DEFAULT '',method TEXT NOT NULL,version INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS review_methods ON speech_review(method,reply DESC);
CREATE INDEX IF NOT EXISTS review_origin ON speech_review(origin);
CREATE INDEX IF NOT EXISTS review_applied ON speech_review(version,reply DESC);
CREATE INDEX IF NOT EXISTS review_targets ON speech_review(reply DESC) WHERE issue<>'';
CREATE TABLE IF NOT EXISTS speech_prompt(
    id INTEGER PRIMARY KEY AUTOINCREMENT,at REAL NOT NULL,sample INTEGER NOT NULL,area TEXT NOT NULL,
    parent INTEGER NOT NULL,recipe TEXT NOT NULL,wins INTEGER NOT NULL,losses INTEGER NOT NULL,
    state TEXT NOT NULL,reason TEXT NOT NULL,through INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS active_wording ON speech_prompt(area) WHERE state='在用';
CREATE INDEX IF NOT EXISTS speech_sample ON speech_prompt(sample);
CREATE INDEX IF NOT EXISTS learning_reply ON turn_learning(reply);
CREATE TRIGGER IF NOT EXISTS drop_spoken AFTER DELETE ON episode BEGIN
    DELETE FROM speech_review WHERE reply=OLD.id OR origin=OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS hide_spoken AFTER UPDATE OF active ON episode WHEN NEW.active=0 BEGIN
    DELETE FROM speech_review WHERE reply=OLD.id OR origin=OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS forget_speech AFTER DELETE ON speech_review BEGIN
    DELETE FROM speech_prompt WHERE area=OLD.area AND id>=(SELECT min(id) FROM speech_prompt WHERE sample=OLD.reply);
END;
"""


def allowed(line):
    return not (SKIP.search(line) or timeline.PRIVATE.search(line) or threads.SENSITIVE.search(line))


def guides(row):
    return trial.compile_hint(json.loads(row["recipe"])) if row else ""


class StyleReview:
    def __init__(self,b):
        self.b=b
        self.db=b.store.db
        self.db.executescript(SCHEMA)
        self.enabled=not b.cfg.test_controls and os.getenv("DIGITALHUMAN_REVIEW","1").lower() not in ("0","off","false")
        self.job=self.selected=self.snapshot=None
        self.status=""
        self.cache={}
        self.trial_key=None
        self.next_cloud=self.next_scan=0.
        self.failures=0
        self.audit_next=False
        self.batch=BATCH

    def permitted(self):
        b=self.b
        return (self.enabled and b.learning.permitted() and not b.correspondence.on_phone
                and b.harness.official and not b.missing)

    def idle(self):
        b=self.b
        now=b.clock()
        s=b.s
        return (self.permitted() and b.phase=="idle" and not b.speaking and not b.thinking
                and not b.model.blocked and not (s["quiet"] or s["busy"] or b.attention.holding)
                and s["initiative"] and (b.listeners or s["background"]) and not b.store.due(now)
                and now>=max(b.typing_until,b.floor_until,s["last_user"]+IDLE,s["last_spoke"]+IDLE))

    def pause(self):
        self.selected=None
        if self.job and not self.job.done():
            self.job.cancel()
        self.status=""

    def clear(self):
        self.pause()
        self.cache.clear()
        self.snapshot=None
        self.next_cloud=self.next_scan=0.
        self.batch=BATCH
        self.failures=0

    def active(self,area):
        return self.db.execute("SELECT * FROM speech_prompt WHERE area=? AND state='在用'",(area,)).fetchone()

    def apply(self,scene,text,trace,proactive=False):
        self.selected=None
        if not self.permitted() or (not text and not proactive) or trial.EXACT.search(text) or not allowed(text):
            return
        area="等候" if proactive else "分寸" if scene.get("数字人的性格与余绪",{}).get("刚才在意的事") else trial.area(text)
        current=self.active(area)
        if current:
            scene[trial.GUIDE]=json.loads(current["recipe"])
            personality.practice(self.b.s,scene[trial.GUIDE])
            trace["wording_revision"]=current["id"]
            self.selected=(self.b.generation,current["id"],area)

    def opening(self,text):
        """Only reviewed style fragments cross the low-latency boundary."""
        if self.permitted() and text and allowed(text) and not trial.EXACT.search(text):
            if current:=self.active(trial.area(text)):
                return current["id"],guides(current)
        return 0,""

    def delivered(self,reply,status):
        if not reply or not self.permitted():
            return
        e=self.db.execute("SELECT source FROM episode WHERE id=? AND active=1",(reply,)).fetchone()
        if not e or e[0] not in SOURCES:
            return
        revision=0
        if e[0]=="opening":
            revision=self.b.first_voice.version
        else:
            if self.selected and self.selected[0]==self.b.generation:
                _,revision,_=self.selected
            self.selected=None
        self.db.execute("""INSERT OR IGNORE INTO speech_review(reply,origin,method,version)
                           VALUES(?,coalesce((SELECT origin FROM turn_learning WHERE reply=?),0),?,?)""",
                        (reply,reply,"待查" if status=="done" else "跳过",revision))
        self.snapshot=None

    def correction(self,origin,text):
        if (not self.permitted() or not trial.REQUEST.search(text) or not allowed(text)
                or re.search("不像|没那么|没有.{0,3}味|一点也不|没.{0,2}机械|假如|比如|[他她]说|[「“]",text)):
            return
        # A direct objection to a just-delivered wording undoes that version now.
        row=self.db.execute("""SELECT r.version,r.reply FROM speech_review r
                JOIN episode e ON e.id=r.reply AND e.active=1
                WHERE r.reply=? AND e.session=? AND r.method!='跳过' AND e.at>=?""",
                (origin-1,self.b.s["session"],self.b.clock()-240)).fetchone()
        if row and (data:=self.detail(row["reply"])):
            self.db.execute("""UPDATE speech_review SET method='明确反馈',issue=?,area=?,origin=? WHERE reply=?""",
                            (data[2] or "套话",data[1],data[0],row["reply"]))
            self.retire(row["version"],"对方指出机械感")
            self.snapshot=None

    def retire(self,version,why):
        row=self.db.execute("SELECT parent FROM speech_prompt WHERE id=? AND state='在用'",(version,)).fetchone()
        if row:
            self.db.execute("UPDATE speech_prompt SET state='撤回',reason=? WHERE id=?",(why,version))
            self.db.execute("UPDATE speech_prompt SET state='在用' WHERE id=? AND state='已替换'",(row[0],))
            personality.practice(self.b.s)
            self.snapshot=None

    def detail(self,reply):
        """Private cases are never sent to the reviewer. Never copy a user sentence into its prompt."""
        row=self.db.execute("""SELECT e.id,e.at,e.source,e.session,e.text,t.origin,t.delivery
            FROM episode e LEFT JOIN turn_learning t ON t.reply=e.id
            WHERE e.id=? AND e.active=1 AND e.role='assistant'""",(reply,)).fetchone()
        if not row or row["source"] not in SOURCES or row["delivery"] not in (None,"done","displayed"):
            return
        user=self.db.execute("""SELECT id,text,source,active FROM episode WHERE session=?
              AND role='user' AND id<? AND id>=? ORDER BY id DESC LIMIT 1""",
              (row["session"],reply,max(0,reply-6))).fetchone()
        if (not user or not user["active"] or user["source"] not in ("speech","text") or (row["origin"] and user["id"]!=row["origin"])
                or self.db.execute("SELECT 1 FROM correspondence WHERE episode BETWEEN ? AND ?",
                                   (user["id"],reply)).fetchone()):
            return
        if row["source"]=="opening":
            # Failed, unconfirmed and migrated first beats cannot become examples.
            heard=self.db.execute("SELECT method FROM speech_review WHERE reply=?",(reply,)).fetchone()
            if not heard or heard[0]=="跳过":return
        incoming,line=user["text"],row["text"]
        if (not line or not allowed(incoming) or not allowed(line) or trial.EXACT.search(incoming)
                or any(v and (v in line or v in incoming) for v in self.b.concerns.muted().values())):
            return
        previous=self.db.execute("""SELECT text FROM episode WHERE session=? AND id<? AND role='assistant'
                AND active=1 AND source!='opening' ORDER BY id DESC LIMIT 1""",(row["session"],reply)).fetchone()
        issue=trial.detect(incoming,line,previous[0] if previous else "")
        cleaned=""
        if row["delivery"] and not issue:
            cleaned=QUOTES.sub("（引文）",line)[:128]
            for fact in self.b.known_facts():
                value=fact["value"]
                if isinstance(value,str) and value:
                    cleaned=cleaned.replace(value,"（省略）")
            for _,i,size in reversed(SequenceMatcher(None,incoming[:300],cleaned,autojunk=False).get_matching_blocks()):
                if size>=5:
                    cleaned=cleaned[:i]+"（省略）"+cleaned[i+size:]
        return user["id"],trial.area(incoming,row["source"]),issue,cleaned,row["delivery"]

    def scan(self):
        """Process a small slice. Old rows lacking playback acknowledgements stay local."""
        ids=[r[0] for r in self.db.execute("""SELECT reply FROM speech_review WHERE method='待查'
                                              ORDER BY reply DESC LIMIT 24""")]
        if len(ids)<24:
            ids.extend(r[0] for r in self.db.execute("""SELECT e.id FROM episode e
                LEFT JOIN speech_review r ON r.reply=e.id WHERE e.active=1 AND e.role='assistant'
                AND r.reply IS NULL AND e.source IN ("""+",".join("?"*len(SOURCES))+""")
                ORDER BY e.id DESC LIMIT ?""",(*SOURCES,24-len(ids))))
        if not ids:
            return 0
        with self.db:
            for ref in ids:
                data=self.detail(ref)
                origin,area,issue,method=0,"","","跳过"
                if data:
                    origin,area,issue,_,delivery=data
                    method="本机" if issue or not delivery else "待复核"
                self.db.execute("""INSERT INTO speech_review(reply,origin,area,issue,method) VALUES(?,?,?,?,?)
                      ON CONFLICT(reply) DO UPDATE SET method=excluded.method,origin=excluded.origin,
                          area=excluded.area,issue=excluded.issue""",(ref,origin,area,issue,method))
            self.regressions()
        self.snapshot=None
        return len(ids)

    def regressions(self):
        for row in self.db.execute("SELECT id FROM speech_prompt WHERE state='在用'").fetchall():
            recent=self.db.execute("""SELECT issue FROM speech_review WHERE version=? AND method
                IN ('本机','语境','明确反馈') ORDER BY reply DESC LIMIT 5""",(row[0],)).fetchall()
            if sum(bool(r[0]) for r in recent)>=2:
                self.retire(row[0],"最近五次又发现两处问题")

    async def request(self,system,data):
        if not self.idle():
            raise asyncio.CancelledError
        body=compact(data)
        # Cache only synthetic replays and code selections for ONE unfinished
        # comparison. No historical sentences or user inputs in this checkpoint.
        key=(system,body)
        replay=system!=trial.DIAGNOSE
        if replay and key in self.cache:
            return self.cache[key]
        content=await self.b.model.api.complete([dict(role="system",content=system),
                         dict(role="user",content=body)],max_tokens=640,deliberate=True)
        if not self.idle():
            raise asyncio.CancelledError
        if replay:
            self.cache[key]=content
        return content

    async def diagnose(self,ids):
        self.status="在听之前的说法"
        samples=[]
        for i,ref in enumerate(ids,1):
            row=self.detail(ref)
            if row and row[4]:
                samples.append(dict(n=i,场合=row[1],数字人=row[3]))
        if samples:
            try:
                verdict=await self.request(trial.DIAGNOSE,dict(类别=trial.ISSUES,材料=samples))
                if not isinstance(verdict.get("issues"),list):
                    raise InvalidJSON("缺少可核对的复盘结果")
            except (IncompleteOutput,EmptyOutput,InvalidJSON) as exc:
                # Keep the batch pending until a smaller request finishes. At one
                # example, retain the local result without blocking older entries.
                if not self.idle():
                    raise asyncio.CancelledError from exc
                self.batch=max(1,len(ids)//2)
                if len(ids)==1:
                    with self.db:
                        self.db.execute("UPDATE speech_review SET method='仅本机' WHERE reply=? AND method='待复核'",(ids[0],))
                    self.batch=BATCH
                    self.snapshot=None
                raise
            self.batch=min(BATCH,self.batch+1)
        evidence={x["n"]:x["数字人"] for x in samples}
        results={}
        for obj in verdict["issues"] if samples else []:
            if not isinstance(obj,dict):
                raise ValueError("口语诊断标注无效")
            i,kind,span=(obj.get(k) for k in ("n","kind","fragment"))
            if (type(i) is not int or i not in evidence or kind not in trial.ISSUES or not isinstance(span,str)
                    or not 2<=len(span)<=24 or span not in evidence[i]):
                continue
            results[i]=kind
        with self.db:
            for i,ref in enumerate(ids,1):
                row=self.detail(ref)
                valid=i in evidence and row and row[3]==evidence[i]
                self.db.execute("""UPDATE speech_review SET method=?,issue=?
                         WHERE reply=? AND method='待复核'""",
                         ("语境" if valid else "跳过",results.get(i,"") if valid else "",ref))
            self.regressions()

    def candidate(self):
        # Do not train repeatedly on a backlog after a deployment. A future
        # revision needs a new example that the active version failed to solve.
        return self.db.execute("""SELECT r.reply,r.area,r.issue,count(p.id) AS trials
            FROM speech_review r LEFT JOIN speech_prompt p ON p.sample=r.reply
            JOIN episode e ON e.id=r.reply AND e.active=1
            WHERE r.issue<>'' AND r.reply>coalesce((SELECT max(through) FROM speech_prompt
                    WHERE area=r.area AND state IN ('在用','已替换','撤回')),0)
            AND NOT EXISTS (SELECT 1 FROM speech_prompt x JOIN speech_review old ON old.reply=x.sample
                WHERE x.area=r.area AND r.reply<=x.through AND old.issue=r.issue
                AND (x.state='放下' OR (SELECT count(*) FROM speech_prompt a WHERE a.sample=x.sample)>=2))
            GROUP BY r.reply HAVING count(p.id)<2 AND sum(CASE WHEN p.state='放下' THEN 1 ELSE 0 END)=0
            ORDER BY (r.method='明确反馈') DESC,(r.issue='参数口播') DESC,r.reply DESC LIMIT 1""").fetchone()

    async def improve(self,target):
        area=target["area"]
        sample=target["reply"]
        if not self.detail(sample):
            with self.db:
                self.db.execute("UPDATE speech_review SET issue='',method='跳过' WHERE reply=?",(sample,))
            return
        self.status="在试新的说法"
        parent=self.active(area)
        old=json.loads(parent["recipe"]) if parent else {}
        trial_key=(sample,parent["id"] if parent else 0,target["trials"])
        if self.trial_key!=trial_key:
            self.cache.clear()
            self.trial_key=trial_key
        attempts=[dict(组合=json.loads(r["recipe"]),胜=r["wins"],负=r["losses"],结果=r["reason"])
                  for r in self.db.execute("""SELECT * FROM speech_prompt WHERE area=?
                                          ORDER BY id DESC LIMIT 4""",(area,))]
        data=dict(情境=area,问题=target["issue"],现行组合=old,最近试验=attempts,菜单=trial.AXES)
        proposed=await self.request(trial.PROPOSE,data)
        recipe=proposed.get("recipe")
        if not isinstance(recipe,dict):
            raise ValueError("没有返回可核对的口语组合")
        wins=losses=0
        state,reason="放下","没有提出新组合"
        if recipe and recipe!=old and not any(t["组合"]==recipe for t in attempts):
            hint=trial.compile_hint(recipe)
            self.status="在做换序对照"
            passed,wins,losses,reason=await trial.compare(self.request,area,guides(parent),hint,(sample+target["trials"])%2)
            state="在用" if passed else "未通过"
        if (not self.idle() or self.active(area)!=parent or not self.detail(sample)
                or not self.db.execute("SELECT 1 FROM speech_review WHERE reply=? AND issue=?",(sample,target["issue"])).fetchone()):
            return
        with self.db:
            high=self.db.execute("SELECT max(id) FROM episode").fetchone()[0]
            if state=="在用" and parent:
                self.db.execute("UPDATE speech_prompt SET state='已替换' WHERE id=?",(parent["id"],))
            self.db.execute("""INSERT INTO speech_prompt(at,sample,area,parent,recipe,wins,losses,state,reason,through)
                      VALUES(?,?,?,?,?,?,?,?,?,?)""",(self.b.clock(),sample,area,parent["id"] if parent else 0,
                      compact(recipe),wins,losses,state,reason,high))

    def local_step(self,now):
        # A judge may run for a minute. Keep indexing bounded slices during that
        # time; the reviewer still revalidates each source before committing.
        if now>=self.next_scan:
            self.next_scan=now+20
            if self.scan():
                self.next_scan=now+2
                self.b.publish()

    async def step(self):
        now=self.b.clock()
        if not self.idle():
            return
        self.local_step(now)
        if now<self.next_cloud:
            return
        target=self.candidate()
        batch=[r[0] for r in self.db.execute("SELECT reply FROM speech_review WHERE method='待复核' ORDER BY reply DESC LIMIT ?",(self.batch,))]
        if not target and not batch:
            self.next_cloud=now+20
            return
        if target and (self.cache or not batch or not self.audit_next):
            await self.improve(target)
            self.audit_next=True
        else:
            await self.diagnose(batch)
            self.audit_next=False
        self.cache.clear()
        self.failures=0
        self.next_cloud=self.b.clock()+45
        self.status=""
        self.snapshot=None
        self.b.publish()

    async def run(self):
        try:
            while True:
                await asyncio.sleep(2)
                if self.job:
                    if not self.job.done():
                        if not self.idle():
                            self.job.cancel()
                        else:
                            try:
                                self.local_step(self.b.clock())
                            except Exception as exc:
                                self.next_scan=self.b.clock()+60
                                log.warning("Local review deferred: %s",type(exc).__name__)
                        continue
                    done,self.job=self.job,None
                    if done.cancelled():
                        self.status=""
                        continue
                    exc=done.exception()
                    if exc:
                        self.cache.clear()
                        self.failures+=1
                        self.next_cloud=self.b.clock()+min(600,30*2**min(4,self.failures-1))
                        if isinstance(exc,(IncompleteOutput,EmptyOutput,InvalidJSON)) and self.status=="在听之前的说法":
                            self.status=("本次复核结果不完整，稍后分小批再试" if self.batch<BATCH else "这句只保留本机筛查结果，稍后继续")
                        else:
                            self.status=("云端复核未完成" if isinstance(exc,CloudError) else
                                         "复核结果格式不符" if isinstance(exc,ValueError) else "复盘暂停")
                            self.status+="（"+type(exc).__name__+"），稍后重试"
                        log.warning("Idle review deferred: %s",type(exc).__name__)
                        self.b.publish()
                    continue
                if self.idle() and self.b.clock()>=min(self.next_cloud,self.next_scan):
                    self.job=asyncio.create_task(self.step())
        finally:
            if self.job:
                self.job.cancel()
                await asyncio.gather(self.job,return_exceptions=True)
                self.job=None
            self.cache.clear()

    def public(self):
        if not self.permitted():
            return None
        if self.snapshot is None:
            n=self.db.execute("""SELECT count(*),count(CASE WHEN issue!='' THEN 1 END),
                      count(CASE WHEN method='语境' THEN 1 END),count(CASE WHEN method='仅本机' THEN 1 END) FROM speech_review
                      WHERE method NOT IN ('待查','跳过')""").fetchone()
            current=self.db.execute("SELECT * FROM speech_prompt WHERE state='在用' ORDER BY id DESC").fetchall()
            last=self.db.execute("""SELECT p.id,p.area,p.reason,p.wins,p.losses,p.state,r.issue
                              FROM speech_prompt p JOIN speech_review r ON r.reply=p.sample
                              ORDER BY p.id DESC LIMIT 1""").fetchone()
            issues=self.db.execute("""SELECT e.at,r.reply,r.area,r.issue FROM speech_review r
                    JOIN episode e ON e.id=r.reply AND e.active=1 WHERE r.issue<>'' ORDER BY r.reply DESC LIMIT 4""")
            self.snapshot=dict(checked=n[0],flagged=n[1],semantic=n[2],local_only=n[3],recent=[dict(r) for r in issues],
                active=[dict(area=r["area"],id=r["id"],rule=guides(r)) for r in current],last=dict(last) if last else None)
        return dict(self.snapshot,status=self.status or ("等空闲再接着试" if self.cache else "空闲时复盘"))
