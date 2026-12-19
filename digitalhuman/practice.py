"""Idle practice against real outcomes. No evaluator text, self-rating or conversation copies."""
import asyncio
import logging
import subprocess
from collections import Counter

from . import extensions, phone

log=logging.getLogger("digitalhuman")
WINDOW=30*86400
FIELDS={
    "page":("公开阅读","泛读遇到空结果时换个来源","核对到新的原文"),
    "study":("知识练习","回到上次做错的题目","同一道题独立复练通过"),
    "tea":("茶水台","再喝茶前先确认杯子和温度","条件合适时喝到了茶"),
    "plant":("绿植","看过土壤湿度后再浇水","土壤确实需要水且完成浇水"),
    "voice":("说话","声音中断过，尝试一句说清","短句确实播放完"),
    "hearing":("听话","没听清时给后半句多一点时间","相邻声音片段合并后识别到文字"),
}
STAGES={"trial":"待试","kept":"复验通过","retired":"暂时停用"}


class Practice:
    def __init__(self,b):
        self.b=b
        self.db=b.store.db
        self.todo=asyncio.Event()
        self.invalidate()

    def allowed(self):
        return bool(self.b.s["retain"] and self.b.correspondence.route=="room")

    def invalidate(self):
        self.revision=getattr(self,"revision",0)+1
        self.tracks={}
        self.counts=Counter()
        self.issue=""
        self.playing=None
        self.todo.set()

    def record(self,area,passed,*,used=0,subject="",origin=None,ref=""):
        """Only a distinct, completed attempt can test an earlier policy."""
        if not self.allowed() or area not in FIELDS or type(passed)!=bool:
            return
        if origin is not None and (origin<=0 or not self.db.execute(
                "SELECT 1 FROM episode WHERE id=? AND active=1 AND source NOT LIKE 'phone_%'",(origin,)).fetchone()):
            return
        if area=="study":
            if type(subject)!=int or subject<=0:return
            subject=str(subject)
        elif area=="page":
            if subject not in phone.GENERAL:return
        else:
            subject=""
        if area!="page":
            ref=""
        elif passed and (not ref or not self.b.discovery.find(ref)):
            return
        if used!=self.basis(area):
            used=0
        if used:
            previous=self.tracks[area]["subject"]
            if area=="study" and subject!=previous or area=="page" and subject==previous:
                used=0
        self.db.execute("""INSERT INTO practice_result(at,area,subject,passed,basis,origin,ref)
                           VALUES(?,?,?,?,?,?,?)""",(self.b.clock(),area,subject,int(passed),used,origin,ref))
        removed=self.db.execute("""DELETE FROM practice_result WHERE
            id<=(SELECT max(id)-512 FROM practice_result) OR at<? RETURNING id,area""",
            (self.b.clock()-WINDOW,)).fetchall()
        for row in removed:
            key=row["area"]
            if self.tracks.get(key,{}).get("basis")==row["id"]:
                self.tracks.pop(key)
                self.todo.set()
            if self.counts[key]:
                self.counts[key]-=1
        if not passed and used:
            self.tracks.pop(area,None)
        self.revision+=1
        # Ordinary successes have no candidate to verify. Keep counts fresh
        # without starting Node for every healthy playback.
        if used or not passed or self.todo.is_set():
            self.todo.set()
        else:
            self.counts[area]+=1

    def rows(self):
        now=self.b.clock()
        return self.db.execute("""SELECT p.id,p.at,p.area,p.subject,p.passed,p.basis FROM practice_result p
            WHERE p.at BETWEEN ? AND ?
              AND (p.origin IS NULL OR EXISTS (SELECT 1 FROM episode e WHERE e.id=p.origin AND e.active=1))
              AND (p.area!='page' OR p.ref='' OR EXISTS (SELECT 1 FROM reading_archive r WHERE r.ref=p.ref AND r.active=1))
              AND (p.area!='study' OR EXISTS (SELECT 1 FROM current_study c WHERE c.id=CAST(p.subject AS INTEGER)))
            ORDER BY p.id""",(now-WINDOW,now)).fetchall()

    async def replay(self):
        self.todo.clear()
        if not self.allowed() or not self.b.harness.official:
            return
        rev=self.revision
        rows=self.rows()
        records={r["id"]:r for r in rows if r["area"] in FIELDS}
        # A positive observation without a preceding failure is evidence of
        # execution only. No need to start a plugin in that case.
        output=[]
        if any(not r["passed"] for r in records.values()):
            packet=[dict(id=i,area=r["area"],passed=bool(r["passed"]),basis=r["basis"]) for i,r in records.items()]
            try:
                raw=await asyncio.to_thread(extensions.process,dict(activities=packet))
                output=raw["results"]
                if not isinstance(output,list):
                    raise ValueError("缺少复查结果")
            except (OSError,RuntimeError,subprocess.TimeoutExpired,ValueError,TypeError,KeyError,IndexError) as e:
                if rev==self.revision:
                    self.issue="活动复查未完成，保留上次结果 · "+type(e).__name__
                    self.b.publish()
                return
        if rev!=self.revision or not self.allowed():
            if self.allowed():self.todo.set()
            return
        tracks={}
        for item in output:
            if not isinstance(item,dict) or type(item.get("basis"))!=int:
                continue
            first=records.get(item["basis"])
            if (not first or first["passed"] or item.get("key")!=first["area"]
                    or item.get("stage") not in STAGES or type(item.get("verified"))!=int):
                continue
            tracks[first["area"]]=dict(basis=first["id"],at=first["at"],subject=first["subject"],
                                       stage=item["stage"],verified=item["verified"])
        before=self.public()
        self.issue=""
        self.tracks=tracks
        self.counts=Counter(r["area"] for r in records.values())
        if before!=self.public():
            self.b.publish()

    async def run(self):
        """Wait for evidence, coalesce a burst and leave the foreground free."""
        while True:
            await self.todo.wait()
            await asyncio.sleep(1.5)
            if self.b.phase not in ("idle","reading") or self.b.thinking or self.b.speaking:
                continue
            if self.b.typing_until>self.b.clock() or self.b.floor_until>self.b.clock():
                continue
            try:
                await self.replay()
            except Exception as exc:
                self.todo.clear()
                self.issue="活动复查暂停 · "+type(exc).__name__
                log.exception("Practice replay failed")
            if self.issue:
                await asyncio.sleep(90)
                self.todo.set()

    def basis(self,area):
        r=self.tracks.get(area)
        if (r and self.allowed() and r["stage"] in ("trial","kept")
                and 0<=self.b.clock()-r["at"]<=WINDOW):
            return r["basis"]
        return 0

    def alternative(self,original):
        """Rotate only autonomous, open-ended reading. The caller owns the scope."""
        basis=self.basis("page")
        if not basis or original not in phone.GENERAL:
            return original,0
        choices=[k for k in phone.GENERAL if k!=self.tracks["page"]["subject"]]
        if not choices:return original,0
        past=self.b.s["phone"]["notes"][:12]
        recent={n["app"] for n in past[:2] if n.get("app")}
        proof=Counter(n["app"] for n in past if n.get("app") and n.get("status")=="read")
        best=max(choices,key=lambda k:(k not in recent,proof[k],k==original))
        return best,basis

    def home_bias(self,h,now):
        from . import home
        current=home.sensors(h,now)
        bias={}
        degrees=current["degrees"]
        if self.basis("tea"):
            bias["tea" if degrees is None else "fan" if degrees>=58 else "taste"]=1.28
        if self.basis("plant"):
            bias["plant" if current["wet"]>=.36 else "water"]=1.25
        return bias

    def public(self):
        if not self.allowed():
            return None
        return dict(status=self.issue,hearing=self.basis("hearing"),rows=[
            dict(title=FIELDS[key][0],method=FIELDS[key][1],test=FIELDS[key][2],count=self.counts[key],
                 stage=STAGES[r["stage"]],verified=r["verified"])
            for key,r in self.tracks.items() if 0<=self.b.clock()-r["at"]<=WINDOW],
            results=sum(self.counts.values()))
