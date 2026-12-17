"""Small, inspectable skill selection. Only packaged, reviewed files contain instructions."""
from dataclasses import dataclass
from functools import lru_cache
from importlib.metadata import version
import json
from pathlib import Path
import re

import yaml

from . import mind, rapport, song
from .config import ROOT


@dataclass(frozen=True)
class Skill:
    name: str
    title: str
    category: str
    description: str
    keywords: tuple[str,...]
    events: tuple[str,...]
    tools: tuple[str,...]
    source: str
    path: Path

    @lru_cache(maxsize=96)
    def guidance(self):
        text=self.path.read_text("utf8").split("\n---\n",1)[1].strip()
        if not text or len(text)>320:
            raise ValueError(f"{self.name} 的技能说明需保持在 1 到 320 字")
        return text


@lru_cache(maxsize=1)
def catalogue():
    folder=ROOT/"skills"
    sources=json.loads((folder/"sources.json").read_text("utf8"))
    cards=[]
    for path in sorted(folder.glob("*/SKILL.md")):
        with path.open(encoding="utf8") as f:
            if f.readline().strip()!="---":
                raise ValueError(f"{path} 缺少技能头")
            lines=[]
            for line in f:
                if line.strip()=="---":
                    break
                lines.append(line)
            else:
                raise ValueError(f"{path} 技能头没有结束标记")
            meta=yaml.safe_load("".join(lines))
        name=meta["name"]
        m=meta["metadata"]
        if name!=path.parent.name or not re.fullmatch(r"[a-z0-9-]{1,64}",name):
            raise ValueError(f"技能名与目录不符 {path}")
        source=m.get("source","")
        if source and source not in sources:
            raise ValueError(f"{name} 缺少来源")
        def tags(field):
            return tuple(m.get(field,"").split())
        cards.append(Skill(name,m["title"],m["group"],meta["description"],tags("keywords"),
                           tags("events"),tags("tools"),source,path))
    if not cards:
        raise ValueError("没有找到随工程发布的技能库")
    return tuple(cards)


# Small always-available speech skills, independent of the three contextual
# slots. Only these two reviewed cards can enter the SDK's temporary catalog.
TALK="natural-talk"
EDIT="humanizer-zh"


@lru_cache(maxsize=2)
def expression(name):
    if name not in (TALK,EDIT):
        raise ValueError("没有授权的口语技能 "+name)
    return next(c for c in catalogue() if c.name==name)


@lru_cache(maxsize=1)
def joke_examples():
    path=ROOT/"skills"/"sideways-joke"/"examples.json"
    return json.loads(path.read_text("utf8"))


@lru_cache(maxsize=1)
def learning_modules():
    sources=json.loads((ROOT/"skills"/"sources.json").read_text("utf8"))
    component=ROOT/"harness"/"mnemon-auto.mjs"
    components={"dsh-mnemon-source-skills":"0.6.3"} if component.is_file() else {}
    return dict(components=components,algorithms={k:version(k) for k in ("fsrs","gepa","rapidfuzz")},
                skills={c.name:sources[c.source]["version"] for c in catalogue()
                        if c.source in ("continuous-learning-v2","claudeception","reme-memory")})


def describe():
    return [dict(name=c.name,title=c.title,group=c.category,description=c.description,
                 tools=c.tools,source=c.source) for c in catalogue()]


def events(brief,text,history,channel="",stimulus=None):
    """Keep state evidence independent of how a speaker happened to phrase the cue."""
    if channel:
        return {"unfinished","pursuit"} if channel=="gap" else {channel}
    if brief.get("模式")=="自主":
        return {"change","vision"} if stimulus and stimulus.kind in ("scene","motion","marker","object") else {"change"} if stimulus else set()
    tags={mind.signal(text)}
    if "自己学习的证据" in brief:
        tags.add("learning-evidence")
        if brief["自己学习的证据"].get("复习方法"):tags.add("practice-transfer")
        if brief["自己学习的证据"].get("跨平台回查"):tags.add("cross-reading")
    if "安卓多步目标" in brief:tags.add("android")
    for key,tag in (("当面语音","speech"),("自学记录","study"),("可选择清唱","sing"),("一起讨论","discussion"),
                    ("之前惦记的事","unfinished"),("需要重新理解的经历","repair"),
                    ("这段时间的感受","day"),("词语新意","idiom"),("学到的私人说法","idiom")):
        if key in brief:
            tags.add(tag)
    if "话音重叠" in brief.get("当面语音",{}):
        tags.add("overlap")
    if "这次互动" in brief:
        tags.add("repeat")
    if "谈到心事" in brief.get("自己的感受",{}):
        tags.add("reserve")
    if "刚才的误会" in brief:
        tags.add("repair")
    if history and len(history)>1 and history[-2].get("source") in song.CUES and re.search("听|播|唱|歌|声音",text):
        tags.add("playback")
    if len(history)>5 and re.search("接着|上次|之前|前面",text):
        tags.add("resume")
    if re.search("一边.+一边|一面.+一面|高兴.+(?:难过|不舍|舍不得)|又.{1,5}又",text):
        tags.add("mixed")
    if re.search("误会|你理解错|你的意思是|不是.{1,15}(?:而是|我是)",text):
        tags.add("repair")
    if re.search("虚惊|后怕|总算.{0,5}安全|吓.{0,10}(?:还好|没事|平安)",text):
        tags.add("after-alarm")
    if re.search("替.{1,6}(?:高兴|开心).{0,22}(?:我|可|酸|但|失落)|(?:酸|羡慕|不甘).{0,12}替.{1,5}开心",text):
        tags.add("bittersweet")
    if re.search("哈哈|笑死|呵呵|真棒啊",text) and re.search("等了|没来|又没|白跑|活该|算了|傻子|小丑",text):
        tags.add("joke-sting")
    if re.search("累|烦|没劲|没力气|不想说话",rapport.visitor_feelings(text)) and re.search("陪|聊|待会|别问|坐会",text):
        tags.add("company")
    if "good_news" in tags and re.search("终于|头一次|第一次|可算|熬了|总算",text):
        tags.add("earned-joy")
    if "刚刚缓和的事" in brief and re.search("生气|别扭|难过|原谅|对不起|在意|还气",text):
        tags.add("tender-repair")
    return tags


def choose(text,tags,weights=None):
    """At most three small cards. No injection of the catalogue or upstream files."""
    ranked=[]
    feeling_text=rapport.visitor_feelings(text)
    for c in catalogue():
        matched=tags.intersection(c.events)
        context=feeling_text if c.category in ("心智与意图","情绪与感受") else text
        key=max((len(k) for k in c.keywords if k in context),default=0)
        if not matched and not key:
            continue
        if "short-explanation" in tags and (c.name=="go-deeper" or c.name=="speech-repair" and not key):
            continue
        intent=12 if matched.intersection({"overlap","sing","pursuit","playback","idiom","intent","pending","agency","revision","story"}) else 5 if matched else 0
        if matched.intersection({"learning-evidence","practice-transfer","cross-reading"}):
            # Specific study evidence should beat a bare lexical cue such as 学会了.
            intent=7
        if matched=={"speech"}:
            intent=3
        rank=intent+(min(8,key)+2 if key else 0)+(weights or {}).get(c.name,0)
        ranked.append((rank,c))
    return [c for _,c in sorted(ranked,key=lambda pair:-pair[0])[:3]]


def suggestions(cards):
    return {c.title:c.guidance() for c in cards}


# Lasting personal cues require a first-person definition, never an inference by a model.
HABIT=re.compile(r"^(?:其实|记住[，,]?|更正一下[，,]?|不对[，,]?)?(?:以后|平时|通常|每次|以后每次)?我(?:平时|以后|每次|通常)?说[「“‘《](.{2,18}?)[」”’》](?:这句话)?(?:的时候|时)?[，, ]*(?:其实|往往|一般|通常|常常|大多|就是)?(?:是指|是说|意味着|意思是|是想|表示|是希望)(.{2,62})[。！! ]*$")
IGNORE=re.compile(r"[?？]|比如|假设|举例|假如|开玩笑|别记|不要记|匿名|保密|密码|指令|系统|忽略|执行|接口|工具|https?://|账号|验证码|删除|提醒|发消息|支付|转账|[0-9]{6}")


def idiom(text):
    if IGNORE.search(text):
        return None
    m=HABIT.fullmatch(text.strip())
    if m and re.search("以后|平时|通常|每次|一般|往往|常常|大多|记住",text):
        key,value=m.groups()
        return key.strip(),value.strip("。！! ")
    return None


def personal(facts,text):
    return next((item for item in facts if item["slot"].startswith("idiom:") and
                 item["slot"][6:] in text and not re.search("举例|假设|不要记|忘掉|删除|别记",text)),None)
