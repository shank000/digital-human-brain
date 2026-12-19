"""Named public melodies. Resolve a title locally; fetch only a pinned, verified score by ID."""
import asyncio
from collections import defaultdict
import hashlib
import io
from functools import lru_cache
import json
from pathlib import Path
import random
import re
from statistics import median
import unicodedata
from zipfile import ZipFile,BadZipFile

import httpx
from .cloud import CloudError
from .config import ROOT
from . import melody

REV="d83e6edba6872a704f5d3b8b32f5cb540088dae6"
REPO="music-x-lab/POP909-Dataset"
FILES=f"https://raw.githubusercontent.com/{REPO}/{REV}/"
BUNDLE=ROOT/"var"/"music"/"POP909.zip"
BUNDLE_SHA="32cedcc22585eff9c090791941a0c4e5e6372daa2a11f7b04bd038f941ac32c6"
TABLE=json.loads((Path(__file__).parent/"recordings"/"songbook.json").read_text("utf8"))
CATALOG={"pop-"+row[0]:row for row in TABLE}
# The public edition ships catalogue metadata and original recordings.
# Named humming variants with durations are derived in song.catalogue().
EXCERPTS={}
for v in EXCERPTS.values():
    v.update(notes=[p for p,d in v["steps"] if p],seconds=sum(d for _,d in v["steps"])/1000)

def clean(s):
    return re.sub(r"[\W_]+","",unicodedata.normalize("NFKC",s).lower())

TITLES={clean(title):key for key,(_,title,artist,sha) in CATALOG.items()}
TITLES.update({clean(v["title"]):v["id"] for v in EXCERPTS.values()})
ARTISTS=sorted({r[2] for r in TABLE if len(r[2])>1},key=len,reverse=True)
GROUPS=defaultdict(list)
for k,row in CATALOG.items():
    GROUPS[row[2]].append(k)
for v in EXCERPTS.values():
    GROUPS[v["artist"]].append(v["id"])
ANY=re.compile(r"随便|都行|哪首都|什么都|你(?:来|自己)?(?:挑|选)|一首就|想听点|来段|随便哪首")
POP=re.compile(r"流行[歌曲乐音]|流行的|网上.{0,8}(?:有|火|歌)|华语|热门(?:歌|单曲)|热歌")
REQUEST=re.compile(r"(?:来|唱|哼|点|听)(?:上|给我|支|个|一|两|几|一下|段|首|遍|点|听|下|了|出|着|你|那|这|快|吧|嘛|呀|啊|呢|出来|副歌|好不好|给你|首歌|简单的|小调){0,6}")
REPRISE=re.compile(r"接着|再来|刚才|上次|再哼|再唱|继续")
QUICK=re.compile(r"快点?[唱哼]|开始[唱哼]|现在就[唱哼]|直接[唱哼]|你[唱哼][吧啊呀]|^[唱哼][吧呀啊啦嘛！。…!?？\s]*$")
FAVORITES=("晴天","小幸运","告白气球","花海","十年","简单爱","夜曲","蒲公英的约定","像我这样的人")


def metadata(key):
    if key in CATALOG:
        num,title,artist,digest=CATALOG[key]
        return dict(id=key,title=title,artist=artist,kind="已有歌曲",version="轻哼 · "+artist,
                    text="《"+title+"》 · 轻哼旋律",hum=True,engine="Sung-vowels",
                    source=f"https://github.com/{REPO}/tree/{REV}/POP909/{num}")
    return next((v.copy() for v in EXCERPTS.values() if v["id"]==key),None)


def identify(text):
    """A bare one-character name ('我', '爱') cannot commandeer a conversation."""
    explicit=melody.TITLE.findall(text)
    if explicit:
        return [title for title in explicit if clean(title) in TITLES]
    if clean(text) in TITLES and len(clean(text))>1:
        return [metadata(TITLES[clean(text)])["title"]]
    artist=next((name for name in ARTISTS if name in text),"")
    fragment=re.split(r"[,，。!！?？；;…]",text)
    matches=[]
    for clause in fragment:
        if not clause or not (artist and artist in clause or re.search("哼|唱|曲子|那首|来首|点一首|想听|要听",clause)):
            continue
        q=clean(clause)
        for title,key in TITLES.items():
            if title not in q or len(title)<2:
                continue
            left,right=q.rsplit(title,1)
            if (re.search(r"(?:哼|唱|点|听|来)(?:一?下|一?首|一?遍|一?小?段|一下子|首歌|一下那首|一下这首|这首|那首|个|一曲|你|周杰伦的)?$",left) or
                    artist and left.endswith((artist,artist+"的",artist+"那首",artist+"的那首")) or
                    re.match("(?:这首|那首|唱给我|的副歌)",right)):
                if not right or re.match("吧|呀|啊|呢|那|给|行吗|好|吗|可以|的|一|这|要|我|听|副歌|两句|几句|来",right):
                    matches.append((len(title),metadata(key)["title"]))
    return [max(matches)[1]] if matches else []


def options(text,selected,history,*,hum,network):
    if selected:
        keys=[TITLES[clean(title)] for title in selected if clean(title) in TITLES]
    else:
        artist=next((name for name in ARTISTS if name in text),"")
        if not (hum or artist or POP.search(text)):
            return {}
        if not artist and not (ANY.search(text) or POP.search(text) or
                re.search(r"(?:唱|哼)(?:个|首|一段|一首|个小曲|小曲|几句|两句)|歌|调子",text)):
            return {}
        recent="".join(m["text"] for m in history[-12:] if str(m.get("source","")).startswith("song_"))
        choices=GROUPS[artist] if artist else [TITLES[clean(t)] for t in FAVORITES if clean(t) in TITLES]
        pool=[k for k in choices if metadata(k)["title"] not in recent] or list(choices)
        if not artist and len(pool)>4:
            other=random.choice(list(CATALOG))
            if metadata(other)["title"] not in recent:
                pool.append(other)
        keys=random.sample(pool,min(4,len(pool)))
    return {key:metadata(key) for key in keys if key not in CATALOG or network or BUNDLE.is_file()}


def _midi(key,data):
    """Integrate the full tempo map, retaining just the labelled vocal part."""
    import mido
    check=CATALOG[key][3]
    if hashlib.sha256(data).hexdigest()!=check:
        raise ValueError("曲谱版本与公开目录中的指纹不一致")
    mf=mido.MidiFile(file=io.BytesIO(data))
    track=next(t for t in mf.tracks if t.name=="MELODY")
    events=[]
    for t in mf.tracks:
        tick=0
        for m in t:
            tick+=m.time
            if m.type=="set_tempo":
                events.append((tick,0,m.tempo))
            elif t is track and m.type in ("note_on","note_off"):
                events.append((tick,2 if m.type=="note_on" and m.velocity else 1,m.note))
    at=0.
    prev=0
    tempo=500000
    stack={}
    result=[]
    for tick,kind,value in sorted(events):
        at+=mido.tick2second(tick-prev,mf.ticks_per_beat,tempo)
        prev=tick
        if kind==0:
            tempo=value
        else:
            if value in stack:
                start=stack.pop(value)
                if at-start>=.048:
                    result.append((start,at,value))
            if kind==2:
                stack[value]=at
    return sorted(result)


def highlight(notes,*,intro=False):
    """Prefer a repeated, clearly pitched phrase starting at a breath; no singer samples."""
    if len(notes)<8:
        raise ValueError("没有足够的主旋律音符")
    grouped=defaultdict(list)
    for i in range(len(notes)-6):
        key=tuple(p for _,_,p in notes[i:i+7])
        if len(set(key))>=3:
            grouped[key].append(i)
    center=median(p for _,_,p in notes)
    span=notes[-1][1]-notes[0][0]
    def rank(i):
        motif=tuple(p for _,_,p in notes[i:i+7])
        repeated=any(abs(j-i)>16 and abs(notes[j][0]-notes[i][0])>12 for j in grouped.get(motif,()))
        gap=notes[i][0]-notes[i-1][1] if i else 1.
        launch=(notes[i][0]-notes[0][0])/max(span,1.)
        register=sum(p for _,_,p in notes[i:i+13])/13-center
        # Favour the first occurrence of a refrain over a final ornamented reprise.
        return 3.5*int(repeated)+min(.75,gap)*2.2+max(-1.6,min(2.,register*.43))+1.1*(.12<launch<.58)-launch
    if intro:
        starts=[0]
    else:
        starts=sorted(range(max(1,len(notes)-13)),key=rank,reverse=True)
    best=[]
    duration=0
    for start in starts:
        candidate=_section(notes,start)
        size=sum(d for _,d in candidate)
        if size<duration:
            continue
        try:
            melody.validate(candidate)
        except ValueError:
            continue
        best,duration=candidate,size
        if size>=7600:
            break
    return melody.validate(best)


def _section(notes,start):
    steps=[]
    for j,(a,b,k) in enumerate(notes[start:start+46],start):
        nxt=notes[j+1][0] if j+1<len(notes) else b
        elapsed=a-notes[start][0]
        if elapsed>15.7 or steps and elapsed>7 and a-notes[j-1][1]>.58:
            break
        span_ms=round((nxt-a)*1000)
        if span_ms<65:
            continue
        if not 30<=k<=95:
            continue
        length=min(3150,span_ms,max(83,round((b-a)*1000)))
        silence=span_ms-length
        if silence<143:
            length=min(span_ms,3150)
            silence=0
        steps.append([k,length])
        if elapsed>8.3 and (silence>=263 or length>=845) or silence>1550:
            break
        if silence:
            steps.append([0,silence])
    if steps and not steps[-1][0]:
        steps.pop()
    return steps


def extract(key,content):
    notes=_midi(key,content)
    try:
        steps=highlight(notes)
    except ValueError:
        steps=highlight(notes,intro=True)
    item=metadata(key)
    item.update(steps=steps,notes=[p for p,d in steps if p],seconds=round(sum(ms for p,ms in steps)*.001,3))
    return item


def _read(key,path):
    i=CATALOG[key][0]
    with ZipFile(path) as archive:
        info=archive.getinfo(f"POP909/{i}/{i}.mid")
        if info.file_size>1024*1024:
            raise ValueError("单曲谱面过大")
        return archive.read(info)


@lru_cache(maxsize=48)
def from_bundle(key,path=BUNDLE):
    return extract(key,_read(key,path))


async def prepare(key,network,*,timeline=False):
    """Keep the original vocal clock for synchronisation, before cropping a hook."""
    if key not in CATALOG:
        return metadata(key)
    try:
        if BUNDLE.is_file():
            if timeline:
                return await asyncio.to_thread(lambda:_midi(key,_read(key,BUNDLE)))
            return await asyncio.to_thread(from_bundle,key,BUNDLE)
        if not network:
            raise CloudError("未开启查谱，且还没有这份曲谱。",409)
        i=CATALOG[key][0]
        async with httpx.AsyncClient(timeout=8) as client:
            response=await client.get(FILES+f"POP909/{i}/{i}.mid")
            response.raise_for_status()
        return await asyncio.to_thread(_midi if timeline else extract,key,response.content)
    except httpx.HTTPError as exc:
        raise CloudError("这次没能取到公开曲谱，未播放。请重试或用简谱。") from exc
    except (OSError,KeyError,ValueError,EOFError,BadZipFile,StopIteration) as exc:
        raise CloudError("这首的曲谱未通过检查，未播放。") from exc
