"""Conversation-local time, turn ownership and emotional relevance.

The OS clock timestamps events. A visitor's time zone and silence are unknown.
A hint is a reason to pay attention, never evidence that a feeling is mutual.
"""
from datetime import datetime
import re

from . import dialogue, home, threads


# A phrase can be quoted as tomorrow's first message, reported, or said
# directly. Only the last two-person exchange can resolve an intended addressee.
PERSONAL=re.compile(r"^(?:数字人|我想说|我想跟你说|其实|说实话|那个|等等|我|就|我会|真的|一直|特别|已经|好|很|都|现在|有点|嗯|，|,| |…)*(?:爱你|喜欢你|对你动心了|想你|想和你在一起|舍不得你)(?:啊|呀|啦|呢|了|哦|很久了|数字人|[。！!，,～~… ])*$")
PROSPECT=re.compile(r"""^(?:我|那|就|我想|第一条|第一句|打算|准备|先|给你|会|，|,| )*(?:发|写|说)(?:一句|一条|给你|的就是|的是|[，,:： “「『"‘'])*(?:我爱你|我喜欢你|我想你了|我想和你在一起)[。！!呀啦”」』"’' ]*$""")
OPENING=re.compile(r"第一(?:句|条)|想(?:给我|跟我)(?:发|说)|准备发|打算发|给我发|想说什么")
RESET=re.compile(r"不提了|到此为止|忘掉|没事了|说开了|已经好了|不生气了|误会解开了|开玩笑的|逗你玩|逗你的|我说错了|口误|下一题")
# "你喜欢吃什么" and "你喜欢我吗" can follow the very same exchange.
# Treat short follow-ups differently from questions about a new subject.
RELATED=re.compile(r"当真|认真的|开玩笑|表白|喜欢[你我]|爱你|我俩|生气|难过|害羞|紧张|吃醋|那句话|那几个字|那三个字|不是这个意思|在意|别扭|误会")
FOLLOW=re.compile(r"(?:那|嗯|你|我|所以|，|,| ){0,4}(?:为什么|怎么了|然后呢|是真的|真的|你呢|想知道|怎么想|害羞了)[呢吗呀啊吧，,。！？!?… ]*")
AFFECT=re.compile(r"(?:你|我).{0,12}(?:生气|惹你|开玩笑|误会|委屈|讨厌我|嫌弃我|伤心|伤到你|对我发火|真心|不想理我)|(?:你|我).{0,6}为什么.{0,6}(?:凶|烦)|怎么.{0,5}(?:还|又)?生气")
QUOTED=re.compile(r"歌词|演戏|台词|剧本|小说|电影|表演|造句|翻译|转述|转发|唱|念一|读一|举例|比如|第几人称|测试|复述|(?:发|写)给[他她它]|给[他她它].{0,3}(?:发|写)|[他她]说")
OUTSIDE=re.compile(QUOTED.pattern+r"|假如|如果|什么意思|怎么写|写给|你说[的：:]|我不爱你")
TIMEQ=re.compile(r"几[点分秒时]|星期几|什么时间|几月几|几号|多久|时差|多长时间|过了.{0,6}久|间隔|隔了|几点钟|多少秒|上句话|上一句话|刚才.{0,8}什么时候|报时|精确到秒|现在的时间")


def significance(history,text,*,now=None):
    if len(text)>240 or threads.SENSITIVE.search(text) or OUTSIDE.search(text) or dialogue.SWITCH.search(text) or dialogue.NO_QUESTIONS.search(text):
        return ""
    last=history[-1] if history else None
    if (PROSPECT.fullmatch(text) and last and last["role"]=="assistant"
            and last.get("source") not in ("interrupted","speech_cut") and not last.get("background")
            and (now is None or 0<=now-last.get("at",now)<540)
            and OPENING.search(last["text"]) and not QUOTED.search(last["text"])):
        return "准备说的话"
    if PERSONAL.fullmatch(text):
        return "当面表达"
    if AFFECT.search(text) and not dialogue.REPORTED.search(text):
        return "彼此的感受"
    return ""


def _seconds(delta):
    return round(max(0.,delta),1)


class Exchange:
    """Only indices and times survive within this visit. Resolve text on demand."""
    def __init__(self):
        self.inputs={}
        self.last_output=None
        self.focus=None

    def receive(self,history,row,voice=None):
        now=row["at"]
        start=min(now,(voice or {}).get("at",now))
        end=max(start,min(now,(voice or {}).get("ended",now)))
        self.inputs[row["id"]]=(start,end)
        if len(self.inputs)>12:self.inputs.pop(next(iter(self.inputs)))
        text=row["text"]
        if RESET.search(text) or dialogue.SWITCH.search(text) or dialogue.NO_QUESTIONS.search(text) or threads.SENSITIVE.search(text):
            self.focus=None
            return
        kind=significance(history,text,now=now)
        if kind:
            self.focus=dict(origin=row["id"],at=end,kind=kind,personal=kind!="彼此的感受",priority=.82)
        elif self.focus:
            if not self.relevant(now) or OUTSIDE.search(text) or not (RELATED.search(text) or FOLLOW.fullmatch(text)):
                self.focus=None
            else:
                # A new reply supersedes any unanswered question. Keep only
                # the emotional context for interpreting this reply.
                self.focus["personal"]=False

    def appraise(self,row,moment):
        if not moment or threads.SENSITIVE.search(row["text"]) or OUTSIDE.search(row["text"]) or dialogue.REPORTED.search(row["text"]):return
        if dialogue.SWITCH.search(row["text"]) or dialogue.NO_QUESTIONS.search(row["text"]) or RESET.search(row["text"]):return
        intensity=max(moment.surprise,*(moment.felt.get(k,0) for k in ("震惊","惊讶","惊喜","心动","害羞","难堪","委屈","羞怯")))
        curiosity=max(moment.aims.get(k,0) for k in ("了解","求证","亲近","倾听","坦白"))
        if self.focus and self.focus["origin"]==row["id"]:
            self.focus["priority"]=max(self.focus["priority"],intensity)
        elif (intensity>=.67 and curiosity>=.45 and moment.agency in ("共同","对方")
              and moment.continuation not in ("说完了","想安静")):
            end=self.inputs.get(row["id"],(row["at"],)*2)[1]
            self.focus=dict(origin=row["id"],at=end,kind="意外的消息",personal=True,priority=intensity)

    def relevant(self,now):
        return bool(self.focus and 0<=now-self.focus["at"]<540)

    def marked(self,ref,now):
        return bool(self.relevant(now) and self.focus["origin"]==ref and self.focus["personal"])

    def context(self,now,s,history,proactive):
        rows=[m for m in history if m.get("role")=="user" and not m.get("background") and m["at"]<=now]
        this=None if proactive or not rows else rows.pop()
        when=self.inputs.get(this["id"],(this["at"],)*2)[0] if this else now
        detail=bool(this and TIMEQ.search(this["text"]))
        clock={"本机":datetime.fromtimestamp(now).astimezone().strftime("%Y-%m-%d %H:%M:%S %z" if detail else "%m-%d %H:%M"),
               "数字人在":home.location(s["home"],now),"说明":"以画室为准，不能推断对方的位置、当地时间或沉默原因。平常不用报时。"}
        if detail:
            clock["星期"]="星期"+"一二三四五六日"[datetime.fromtimestamp(now).weekday()]
        if rows:
            previous=rows[-1]
            _,end=self.inputs.get(previous["id"],(previous["at"],)*2)
            if end<=when:
                clock["距对方上句结束约秒" if this else "对方最后一句距今约秒"]=_seconds(when-end)
                if detail:
                    clock["对方上句时间"]=datetime.fromtimestamp(end).strftime("%m-%d %H:%M:%S")
        if self.last_output is not None and 0<=when-self.last_output<14400:
            clock["自己上次说完后约秒"]=_seconds(when-self.last_output)
        result={"此刻与间隔":clock}
        if self.relevant(now):
            focus=self.focus
            origin=next((m for m in history if m["id"]==focus["origin"] and m.get("role")=="user" and not m.get("background")),None)
            if origin:
                kind=focus["kind"]
                result["仍在意的交流"]={"缘由":kind,"对方原话":origin["text"][:85],
                    "原话距今约秒":_seconds(now-focus["at"]),
                    "分寸":("他在回答将来想发什么。关系和真实心意还不确定。" if kind=="准备说的话" else
                            "在意的是这次相处。别替他决定用意。"),
                    "此刻":("他没有补充。只围绕这件事，想知道的可以顺势问，问过的换个角度或留白。"
                            if proactive else "先体会他这一句在对谁说、想表达什么。你可以惊讶、害羞、迟疑，按自己的心意回应。")}
        return result
