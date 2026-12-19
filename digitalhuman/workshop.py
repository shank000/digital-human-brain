"""Personal tools run without occupying the conversational floor."""
import asyncio
import hashlib
import logging
import re
import sqlite3
import threading

from . import craft, home, mind, source_study, timing, workbench
from .cloud import CloudError
from .store import compact

log=logging.getLogger("digitalhuman")
BLOCK=re.compile(r"不要|不用|不许|不是让|别(?:再|给|去|画|发|动|做)|(?<!能)不能|取消|算了|你说|假如|如果|我自己|他叫|她说|[“「]|登录|下载|上传|发布|注册|转账|消费|付款|支付|帐号|私信|密码|验证码|照片|真人|人像|换脸|模仿|明星|复刻|照搬|代码如下|https?://|[<>]|账号|密钥|[0-9]{7,}|[a-zA-Z]{14,}",re.I)
REQUEST=re.compile("给我|来一|帮我|弄一|生成|你[试能要可写画做来]|做一个|做个|画一|画个|试试|想看|能不能|请")
SCOPE=re.compile("工具|小程序|编程|写代码|短片|动画|视频|程序画|波浪|曲线|做完|做好|做到哪|生成|作品|沙漏|摆长|铜坠|摆动|单摆|摆锤|GitHub",re.I)
NUMBER=rf"(?<![0-9.负\-零〇一二三四五六七八九十百两千])({timing.NUM})"
CM=re.compile(NUMBER+r"(?:\.(\d{1,2}))?\s*(?:厘米|公分|cm)",re.I)
COUNT=re.compile(NUMBER+r"\s*(?:次|个?来回|趟)")
STOP=re.compile(r"别(?:再|去)?(?:写|做|画|弄|算)了|别生成|取消(?:创作|生成|任务|工具|视频|绘画|短片)?[了吧。!！ ]*$|^(?:算了|停|先停|停下|不用了|不做了)[。！!吧了 ]*$")


def invitation(text):
    if not text or len(text)>130 or BLOCK.search(text) or not REQUEST.search(text):return ""
    if re.search("做过|你在|你会不会|怎么做|怎么画|学过|原理|教程|什么是|还没做|为什么|帮我查|找一|搜一|刷视频|拍视频",text):return ""
    if re.search("动画|短片|一段视频|生成视频|做(?:个|一?段)视频|动图",text):return "loop"
    if re.search("程序画|线条画|用代码画|生成一[张幅](?:图|画|波纹|抽象|线条)|生图|生成图片|画.{0,5}(?:曲线|波纹|波浪|线条|花瓣)",text):return "plot"
    if re.search("摆长|单摆|摆动|铜坠|摆锤",text) and re.search("写|工具|编程|程序",text):return "timer"
    return ""


def topic(text,op):
    # Only public visual motifs travel from conversation to a saved tool.
    motifs=re.findall("海浪|水波|水纹|波浪|脉冲|潮汐|漩涡|星轨|星空|星星|波纹|花瓣|花朵|绽放|晚霞|圆环|爱心|心形|螺旋|曲线|涟漪|蝴蝶|山脉|摆动|钟摆|沙漏|长摆|短摆|计时|金色|青色|曲面|绸带|流光|夜空|极光|指纹|银河|水母|水滴|雨滴|花海",text)
    return "、".join(dict.fromkeys(motifs))[:36] or craft.NAMES[op]


class Workshop:
    def __init__(self,b):
        self.b=b
        self.db=b.store.db
        self.task=None
        self.cancelled=None
        self.status=""
        self.op=""
        self.origin=0
        self.sources={}

    def available(self):
        s=self.b.s
        return (not self.task and self.b.continuity.available() and s["living_on"] and s["initiative"]
                and not s["quiet"] and not s["busy"] and s["life"]["mode"]=="awake"
                and self.b.model.ready and not self.b.model.blocked and bool(self.b.listeners or s["background"]))

    def previous(self,op):
        return self.db.execute("""SELECT id,script,revision,uses FROM craft_version
            WHERE op=? AND verified=1 ORDER BY id DESC LIMIT 1""",(op,)).fetchone()

    def inventory(self):
        if not self.b.s["retain"]:return {}
        entries=self.db.execute("""SELECT op,revision,title,uses,proof FROM craft_version WHERE id IN
             (SELECT max(id) FROM craft_version WHERE verified=1 GROUP BY op) ORDER BY id DESC""").fetchall()
        return dict(status=self.status,tools=[dict(r) for r in entries])

    def recall(self,text):
        if not self.b.continuity.available() or not SCOPE.search(text):return
        tool=self.inventory()
        info={"目前":self.status or "没有正在试写的工具","验证过的工具":tool["tools"],
              "范围":list(craft.LIMITS.values())}
        cm=CM.search(text)
        if (cm and re.search("摆长|单摆|铜坠|摆锤|摆动|来回",text) and
                not re.search("能不能写|程序|代码|别算|不用算|月球|火星|重力|引力|[负点]|-\\s*[0-9]",text) and not BLOCK.search(text)
                and len(CM.findall(text))==1 and len(COUNT.findall(text))<=1):
            matched=COUNT.search(text)
            if not matched and re.search("几次|[次趟]|几个来回",text):return info
            try:
                length=timing.number(cm[1])+(float("0."+cm[2]) if cm[2] else 0)
                n=timing.number(matched[1]) if matched else 1
            except ValueError:
                return info
            if 0<length<=500 and 1<=n<=500:
                if result:=self.calculate(length,n):info["这次实际运行，计算不代表亲手测量"]=result
        return info

    def calculate(self,cm,n):
        if not self.b.continuity.available() or not 0<cm<=500 or not 1<=n<=500:return
        # Verify again before reuse. A damaged candidate cannot replace a working version.
        for _ in range(2):
            previous=self.previous("timer")
            if not previous:return
            try:
                script=craft.Script.model_validate_json(previous["script"])
                craft.calculator(script)
                result=craft.seconds(workbench.Formula(script.x),cm,n)
            except (TypeError,ValueError):
                self.db.execute("UPDATE craft_version SET verified=0 WHERE id=?",(previous["id"],))
                continue
            self.db.execute("UPDATE craft_version SET uses=uses+1 WHERE id=?",(previous["id"],))
            return dict(摆长厘米=cm,往返次数=n,用时秒=result,版本=previous["revision"])
        return None

    def stop(self):
        if self.task:
            if self.cancelled:self.cancelled.set()
            self.task.cancel()
            self.task=None
            self.finish("中断")
            self.rest()
        self.status=""
        self.op=""
        self.origin=0

    def rest(self):
        if self.b.s["activity"]=="试写代码":
            self.b.s.update(activity="歇一会儿",goal="整理心情",last_activity=self.b.clock())
        self.origin=0
        self.op=""

    def finish(self,state):
        if not self.origin:return
        self.db.execute("UPDATE intention SET state=? WHERE latest=? AND state='进行中'",(state,self.origin))
        actions=self.b.enactment
        if actions.last.get("动作")==self.op and actions.last.get("结果") in ("进行中","已完成"):
            actions.last.update(at=self.b.clock(),结果=state,实际结果="" if state=="中断" else self.status)
            if actions.trace is not None and "activity" in actions.trace:
                actions.trace["activity"].update(result=state,saved=state=="已完成")

    def begin(self,op,theme,origin=0,*,consult=False):
        if op not in craft.KINDS or not self.available():return False
        b=self.b
        now=b.clock()
        self.origin=origin
        self.op=op
        self.status="试写代码 · "+craft.NAMES[op]
        self.cancelled=threading.Event()
        home.move(b.s["home"],"desk",now)
        b.s.update(goal=craft.KINDS[op],activity="试写代码",focus="窗边书桌",last_activity=now)
        b.notice("goal",self.status)
        self.task=asyncio.create_task(self._run(op,topic(theme,op),self.cancelled,consult))
        b.save()
        return True

    async def reference(self,op,active):
        b=self.b
        if not b.s["phone_on"] or not active():return
        if op not in self.sources:
            self.status="查阅 GitHub · "+craft.NAMES[op]
            b.publish()
            note=await source_study.inspect(op)
            if not active():return
            if not b.s["phone_on"]:return
            if "issue" in note:
                b.notice("failure",note["issue"])
            else:
                self.sources[op]=note
                b.notice("learn","已核对 "+note["repo"]+" · "+note["license"])
        self.status="检验新版本 · "+craft.NAMES[op]
        b.publish()
        return self.sources.get(op)

    async def _run(self,op,theme,cancel,consult):
        b=self.b
        active=lambda:not cancel.is_set()
        error=""
        try:
            async with asyncio.timeout(240):
                previous=self.previous(op)
                code=None
                if previous:
                    try:
                        old=craft.Script.model_validate_json(previous["script"])
                        for expr in (old.x,old.y):
                            if expr:workbench.Formula(expr)
                        code=old.model_dump()
                    except (TypeError,ValueError):
                        with self.db:
                            self.db.execute("UPDATE craft_version SET verified=0 WHERE id=?",(previous["id"],))
                example=await self.reference(op,active) if consult else None
                result=await craft.develop(b.model.api,op,theme,previous=code,
                      reference=lambda key:self.reference(key,active),active=active,example=example)
        except asyncio.CancelledError:
            return
        except CloudError as exc:
            error=str(exc)[:112]
        except TimeoutError:
            error="试写超时，旧版本仍可用。"
        except Exception as exc:
            log.warning("Workshop failed: %s",type(exc).__name__)
            error="没有生成能验证的结果 · "+type(exc).__name__
        if not active() or self.task is not asyncio.current_task():return
        self.task=None
        now=b.clock()
        original=b.s["home"]["works"]
        origin,operation=self.origin,self.op
        if not error and self.available():
            try:
                with self.db:
                    self.commit(op,result,now)
                    self.finish("已完成")
                    self.rest()
                    b.save()
                return
            except (sqlite3.Error,ValueError) as exc:
                b.s["home"]["works"]=original
                self.origin,self.op=origin,operation
                log.warning("Workshop save failed: %s",type(exc).__name__)
                error="试作没有保存成功 · "+type(exc).__name__
        with self.db:
            if not self.available():
                self.finish("中断")
                self.status=""
            elif error:
                self.status="本次试作未通过 · "+error
                self.finish("失败")
                b.notice("failure",self.status)
                b.experience.add(b.s,now,"setback",ref=op)
            self.rest()
            b.save()

    def commit(self,op,result,now):
        b=self.b
        payload=result["data"]
        digest=hashlib.sha256(payload).hexdigest()
        if digest!=result["digest"]:raise ValueError("产物与验证指纹不同")
        script=result["script"]
        row=self.db.execute("SELECT coalesce(max(revision),0) FROM craft_version WHERE op=?",(op,)).fetchone()
        revision=row[0]+1
        source=result.get("ref") or {}
        label=craft.NAMES[op]
        evidence=[*result["checks"],result["proof"]]
        # A new candidate only becomes visible after the decoder or test suite succeeds.
        record=self.db.execute("""INSERT INTO craft_version(op,revision,at,title,script,proof,source,digest,content,verified,uses)
          VALUES(?,?,?,?,?,?,?,?,?,1,1)""",(op,revision,now,script["title"],compact(script),result["proof"],
                compact(source),digest,payload)).lastrowid
        h=b.s["home"]
        work=home.create(h,now,label,script["title"],result["proof"],source="画室工具 · 第 "+str(revision)+" 版",
                         origin="plan",evidence=evidence)
        work.update(asset=record,format=op,revision=revision)
        if op in ("plot","loop") and script.get("share") is True:work["share"]=True
        if source.get("repo"):
            work.update(reference={k:source[k] for k in ("repo","url","license","terms")})
        kept={w["asset"] for w in h["works"] if w.get("asset")}
        # Keep the two latest passing tools for rollback, independently of gallery rotation.
        self.db.execute("""DELETE FROM craft_version WHERE id NOT IN (SELECT value FROM json_each(?)) AND
          id NOT IN (SELECT id FROM (SELECT id,row_number() OVER (PARTITION BY op ORDER BY id DESC) AS n
          FROM craft_version WHERE verified=1) WHERE n<=2)""",(compact(sorted(kept)),))
        self.status=label+" · "+result["proof"]
        b.experience.add(b.s,now,"work",ref=work["id"])
        if b.phase=="idle":mind.react(b.s,"good_news",now,.62)
        b.notice("outcome","《"+work["title"]+"》 · "+self.status)
        return work

    def asset(self,identifier):
        if not self.b.s["retain"]:return
        row=self.db.execute("SELECT op,content,digest FROM craft_version WHERE id=? AND verified=1",(identifier,)).fetchone()
        if row and hashlib.sha256(row["content"]).hexdigest()==row["digest"]:
            return row["op"],row["content"],row["digest"]
