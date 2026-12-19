"""A public reading can share attention with a room conversation.

Only one live page exists. No private app, personal attachment or unverified
summary is a source for a remark. The normal speech/receipt path owns the floor.
"""
import asyncio
import random
import re

from . import browse, dialogue, discovery, enactment, mind, navigation, phone, routine, social, threads, trends
from .language import lamp_request

VISIT="看手机时搭句话"
TOGETHER=re.compile(r"一边.{0,8}(?:刷|翻|看|玩).{0,12}一边.{0,6}(?:聊|说|陪)|边(?:刷|翻|看|玩).{0,8}边.{0,4}(?:聊|说)|(?:接着|继续|不用停|不用放下|不耽误).{0,7}(?:刷|翻|看|玩|手机)|有一搭没一搭")
FOCUS=re.compile(r"(?:别|不要|不许|不用|不准|别再|停止|别光|少)(?:再|去|老|一直|只顾着)?(?:刷|看|翻|玩)(?:了|手机|[Bb]站|抖音|知乎)|(?:放下|收起|放一放|关掉).{0,6}(?:手机|屏幕)|手机.{0,6}(?:放下|收起|放一放|放一边|放旁边|别看)|放下吧|看着我|认真听|专心.{0,4}(?:听|说|陪|聊)|有正事|听我说完|能不能陪陪我|别分心")
CURRENT=re.compile(r"(?:在|现在|刚刚|刚才|刚|手机|你).{0,5}(?:看|刷|读|翻|玩|扫|干|做)(?:见|到|的|着|了|是){0,4}(?:什么|啥|嘛|哪|那条|那个|有意思)|(?:刚才|刚刚|你又|手机).{0,5}(?:看到|刷到|看了|有什么|什么内容|在看)|那条|这一?条|这个帖子|那个视频|评论区|屏幕上|刚才那篇")
CAMERA=re.compile(r"我手[里上]|我穿|我身上|我现在|看到我|看见我|摄像头|照片|画面|镜头|图片|窗外|房间|旁边|周围|几根手指|我这边")
def looking_at(text):
    return bool(CURRENT.search(text) and not CAMERA.search(text))


RELEASE=re.compile(r"(?:^|[，。！？,!\s])(?:我|那我)?(?:就|先|这就|马上|已经)?(?:把手机(?:先)?放下|放下手机|手机放下|不刷了|不看了|不玩了|专心听你说|收起手机)")
ALERT=("loss","strain","panic","hurt","alarm")
FEEDS={"bili":"bili","zhihu":"zhihu","zhihulite":"zhihu","douyin":"douyin"}
PUBLIC="手上的手机"


def willingness(s,view,tired,affinity=0.,history_bias=0.):
    """One opportunity, not a periodic timer. Nothing is learned from silence."""
    traits=view["traits"]
    aims=view["aims"]
    mood=s["mood"]
    interest=max(-1.,min(1.,affinity*.4))
    outgoing=max(aims.get("分享",0),aims.get("亲近",0),aims.get("玩闹",0))
    distant=max(aims.get("独处",0),aims.get("保留",0),aims.get("休息",0),aims.get("设限",0))
    score=(.065+.23*traits["健谈"]+.11*traits["好奇心"]+.16*mood["connection"]
           +.28*outgoing+.1*interest+.1*mood["pleasure"]-.33*distant
           -.34*view.get("anger",0)-.31*tired+max(-.16,min(.16,history_bias)))
    return max(0.,min(.82,score))


class Company:
    def __init__(self,brain):
        self.b=brain
        # Initially owned by b.thinking, transferred here only for a casual
        # room turn. Owner identity invalidates a late non-cooperative fetch.
        self.reader=None
        self.last_offer=-1e9

    def clear(self):
        self.last_offer=-1e9
        self.cancel()

    def cancel(self):
        task,self.reader=self.reader,None
        if task and task is not self.b.thinking and not task.done():
            task.cancel()

    def owns(self,gen):
        task=asyncio.current_task()
        return (self.b.thinking is task and gen==self.b.generation) or self.reader is task

    def valid(self,now):
        b=self.b
        s=b.s
        if (not b.screen or not (self.reader or b.leisure) or not s["phone_on"] or not s["retain"]
                or not s["initiative"] or s["life"]["mode"]!="awake" or s["busy"] or s["quiet"]):
            return False
        if b.screen.get("on_device"):
            device=b.android.public()
            if not device["connected"] or device["state"] not in navigation.PUBLIC:
                return False
            front=device.get("app")
            if front and front!="reader" and FEEDS.get(front)!=b.screen["app"]:
                return False
            if b.leisure and b.leisure.get("front") and front!=b.leisure["front"]:
                return False
        return not b.leisure or now<=b.leisure["until"]+30

    def after_public_action(self,scene,now,*,device=False,ref=""):
        """Keep a verified public page visible after a direct app or search request.
        Never infer a watched video from an open app or auto-navigate on its behalf.
        """
        b=self.b
        if (not b.screens or not b.s["retain"] or not b.s["initiative"] or not b.s["phone_on"]
                or b.s["quiet"] or b.s["busy"] or b.s["presence"]!="here" or b.s["life"]["mode"]!="awake"
                or b.correspondence.route!="room" or b.store.due(now) or b.attention.holding):
            return
        now_app=""
        if device:
            d=b.android.public()
            now_app=d.get("app","")
            if not d["connected"] or d["state"] not in navigation.PUBLIC or now_app not in FEEDS:
                return
            app=FEEDS[now_app]
            b.reading_topic="看一会儿"
            b.screen=dict(app=app,cards=[],stage="dwell",at=now,cursor=0,on_device=True)
            seconds=round((39+27*b.s["mood"]["curiosity"])*(1-.5*routine.drowsiness(b.s,now)))
            b.leisure=dict(until=now+seconds,look=0,ref="",front=now_app)
        elif ref and (n:=b.discovery.find(ref)) and discovery.known(n) and trends.fresh(n,now):
            b._linger(n,now,requested=True)
        else:
            return
        b.leisure.update(manual=True,decided=True)
        self.context(scene,"",now,False)

    def stay(self,now,text=None):
        b=self.b
        if (not self.valid(now) or not b.screens or b.correspondence.route!="room"
                or b.store.due(now) or b.pending_stimulus or b.s["presence"]!="here"
                or b.attention.stance or b.attention.holding or b.missing):
            return False
        if text is None:  # Mic opened. Let the transcript decide.
            return True
        if (enactment.NO_TOGETHER.search(text) or FOCUS.search(re.sub("不用放下|别放下|不用收起","",text))
                or dialogue.DISTRESS.search(text) or threads.SENSITIVE.search(text)
                or mind.signal(text) in ALERT or social.OPT_OUT.search(text) or dialogue.LISTEN.search(text)
                or lamp_request(text) or dialogue.gesture_request(text,standalone=True)
                or re.search(r"提醒|设个闹钟|唱一|给我唱|哼一|我要睡|你去睡|你先睡|你先吃|关灯|开灯|我有件事|我想跟你说件事",text)):
            return False
        if navigation.request(text) or browse.request(text,b.history(8),now):
            return False
        if op:=enactment.invitation(text):
            return (op=="phone" and bool(TOGETHER.search(text))
                    and enactment.platform(text) in ("auto",b.screen["app"]))
        return True

    def detach(self):
        b=self.b
        if self.reader and self.reader is b.thinking:
            b.thinking=None
        if b.phase=="reading" and not b.thinking:
            b.phase="idle"

    def drop(self,now):
        b=self.b
        if self.reader and b.enactment.plan and b.enactment.plan.op=="phone":
            b.enactment.abort()
        self.cancel()
        b.android.reading.token=None
        b.leisure=b.screen=None
        b.reading_topic=""
        if b.phase=="reading":
            b.phase="idle"
            b.s.update(activity="若有所思",goal="整理心情",last_activity=now)

    def resume(self,now):
        b=self.b
        if (b.phase=="idle" and not b.speaking and not b.thinking and self.valid(now)
                and b.floor_until<=now and not b.attention.holding):
            b.phase="reading"
            b.s.update(activity="翻手机",focus="手机屏幕",target="desk",goal="接着看"+phone.source(b.screen["app"]))
            b.face("desk","look")
            b.publish()

    def note(self,now):
        b=self.b
        if not (b.leisure and self.valid(now)):
            return
        n=b.discovery.find(b.leisure.get("ref",""))
        if (n and n["app"]==b.screen["app"] and discovery.known(n) and n["at"]<=now and trends.fresh(n,now)
                and b.s["phone"]["interest"].get(n["topic"],0)>-2):
            return n

    def context(self,turn,text,now,proactive):
        b=self.b
        if not self.valid(now) or b.correspondence.route!="room" or proactive and b.proactive_kind!=VISIT:
            return
        note=self.note(now)
        on_device=b.screen.get("on_device")
        moved=on_device and b.screen.get("cursor",0)>0
        turn[PUBLIC]={"状态":"还拿着手机","接触到的内容":phone.source(b.screen["app"]),
            "范围":"刚翻过屏。仅能确认上条摘录，当前画面内容未核对" if moved else "仅核实公开应用在前台" if on_device and not note else "安卓端核对过标题" if on_device else "公开网页，不代表已操作客户端",
            "进度":"看到了摘录" if note else "未取得可核对的正文"}
        if note and not moved and (proactive or looking_at(text) or discovery.match(note,text)):
            turn[PUBLIC]["当前凭据"]=note["id"]
        if not proactive and TOGETHER.search(text):
            turn[PUBLIC]["此刻"]="对方愿意一起待着，边看边聊也可以。"
        elif b.learning.policy(now).company<0:
            turn[PUBLIC]["之前的分寸"]="对方曾在意聊天时分心。这次看他在讲什么，再决定要不要放下。"

    def opportunity(self,now):
        b=self.b
        s=b.s
        item=b.leisure
        if (not item or item.get("decided") or not b.screens or not b.engaged
                or now<item.get("aside_at",float("inf")) or item["until"]-now<5
                or b.followup or b.rhythm.waiting or b.pending_stimulus or b.contact_after>now
                or b.enactment.plan or b.store.due(now) or b.attention.stance
                or not b._chat_ready(now,"beside") or s["topics"] or b.correspondence.route!="room"
                or now-self.last_offer<100 or (s["last_cue"] in ALERT and now-s["cue_at"]<600)):
            return False
        tail=b.history(4)
        if (not tail or s["last_user"]<max(b.connected_at or 0,now-900) or
                tail[-1]["role"]=="assistant" and dialogue.question(tail[-1]["text"])):
            return False
        note=self.note(now)
        if not note or b.screen.get("cursor") or note.get("topic") in (trends.NEWS,trends.SLANG):
            return False
        item["decided"]=True
        if (b.store.db.execute("SELECT 1 FROM reading_archive WHERE ref=? AND (offered>? OR used>?)",
                (note["id"],now-1200,now-86400)).fetchone()
                or any(threads.SENSITIVE.search(r["text"]) or discovery.match(note,r["text"]) for r in tail)):
            return False
        tired=routine.drowsiness(s,now)
        view=mind.feelings(s,now)
        if tired>=.82 or view.get("anger",0)>.66:
            return False
        policy=b.learning.policy(now)
        tendency=willingness(s,view,tired,s["phone"]["interest"].get(note["topic"],0),
                              policy.curiosity*.035+policy.company*.105)
        if item["draw"]>=tendency:
            return False
        self.last_offer=now
        b.proactive_kind=VISIT
        b._think("人还在聊。上句有没说完的意思，就从那里往下想。只有对方也能明白这条关联，才顺带提眼前的一点新鲜事；"
                 "对方没看到你手里的屏幕。找不到关联就静静看，不另起话题。",True)
        if b.thinking:
            b.save()
            return True
        return False

    def decide(self,choice,scene,now):
        if PUBLIC not in scene or not self.valid(now):
            return
        b=self.b
        if (choice.phone_focus=="放下" or RELEASE.search(choice.say)
                or choice.track or choice.sing or choice.enact or choice.later in ("nap","meal")):
            self.drop(now)
            b.notice("action","放下手机")
            return
        if choice.phone_focus=="抬眼":
            choice.look="user"
        elif choice.phone_focus=="继续看":
            choice.look="desk"
        if choice.gesture in dialogue.LARGE:
            choice.gesture="nod"

    @staticmethod
    def schedule(now,seconds):
        return dict(aside_at=now+max(9.,min(42.,seconds*random.uniform(.26,.53))),draw=random.random(),decided=False)
