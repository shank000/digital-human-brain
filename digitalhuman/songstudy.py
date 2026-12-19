"""Look up a named track, verify a sung phrase, then expose just that version.

Search results are untrusted. Never put raw lyrics or search snippets into the
model context. Only Unicode Han syllables tied to a verified score reach TTS.
"""
import asyncio
from bisect import bisect_left
from collections import Counter
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re

import httpx
from opencc import OpenCC

from . import melody, scores
from .cloud import CloudError

SEARCH="https://lrclib.net/api/search"
REVISION="b9a2ed0fe2d80624b8b63d2925fa7ddb78a06ff0"
CORPUS="https://huggingface.co/datasets/pymaster/CrawlSinger-OS/resolve/"+REVISION+"/"


def annotation_path(source):
    archive="metadata-00000.tar" if source in ("muchin","songformdb") else "annotations.json"
    return source+"/"+archive


INDEX=Path(__file__).parent/"recordings"/"songprints.json"
USER_AGENT="DigitalHumanMusic/3.22 (http://127.0.0.1:8765/)"
STAMP=re.compile(r"^\[(\d{1,2}):(\d{2}(?:[.:]\d{1,3})?)\]\s*(.*)$")
SYLLABLES=re.compile(r"[\u3400-\u9fff ，。？！、；…“”～！,.!?'~\-]{1,62}")
CREDIT=re.compile(r"^(?:词曲|作曲|作词|编曲|演唱|发行|制作人|录音|混音|监制|出品|翻唱|版权|未经|企划|歌词|和声|吉他|制作|原唱|出品人|词[:：]|曲[:：])")
SUFFIX=re.compile(r"[\(（](?:电影|电视剧|动画|影视|网剧|主题曲|插曲|片尾曲|片头曲)[^）)]{0,45}[）)]$")


async def _get(client,url,limit,*,params=None,span=None):
    headers={}
    if span:
        start,size=span
        headers["Range"]=f"bytes={start}-{start+size-1}"
    async with client.stream("GET",url,params=params,headers=headers,follow_redirects=bool(span)) as r:
        if r.status_code==429:
            raise CloudError("查谱服务暂时限流，稍后才能再查。")
        r.raise_for_status()
        if span and (r.status_code!=206 or not r.headers.get("Content-Range","").startswith(headers["Range"].replace("="," ")+"/")):
            raise CloudError("逐音谱库没有返回指定片段，未使用。")
        data=bytearray()
        async for chunk in r.aiter_bytes():
            if len(data)+len(chunk)>limit:
                raise CloudError("返回的音乐资料过大，未采用。")
            data.extend(chunk)
        return bytes(data)


def tracks(rows,title,artist):
    """Ignore covers, remixes and other songs with the same search keywords."""
    if not isinstance(rows,list):
        raise CloudError("歌词目录格式已变。")
    seen=set()
    for row in rows[:30]:
        if (not isinstance(row,dict) or type(row.get("id"))!=int or not 0<row["id"]<10**12
                or row.get("instrumental") or not isinstance(row.get("trackName"),str)
                or not isinstance(row.get("artistName"),str)
                or any(v is not None and not isinstance(v,str) for v in (row.get("plainLyrics"),row.get("syncedLyrics")))):
            continue
        if scores.clean(SUFFIX.sub("",row["trackName"]))!=scores.clean(title):continue
        if not re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9· &、.\-]{1,40}",row["artistName"]):continue
        if artist and scores.clean(row["artistName"])!=scores.clean(artist):continue
        words=row.get("syncedLyrics") or row.get("plainLyrics")
        if not isinstance(words,str) or not 12<=len(words)<=20000 or words in seen:continue
        seen.add(words)
        yield row


def lines(row):
    # Keep unknown, blank and non-Mandarin lines as separators. Removing them
    # would shift every note up to the next reliable time boundary.
    out=[]
    for raw in (row.get("syncedLyrics") or "").splitlines()[:240]:
        m=STAMP.fullmatch(raw.strip())
        if not m:continue
        t=int(m[1])*60+float(m[2].replace(":","."))
        line=m[3].strip()
        words=characters(line) if SYLLABLES.fullmatch(line) and not CREDIT.match(line) else ""
        if out and t<=out[-1][0]:continue
        out.append((t,words))
    return out


def _score(title,artist,row,phrases,source,origin):
    """phrases contains [(syllable, [(pitch, duration_ms), ...], rest_ms)]."""
    steps,spans,words,breaks=[],[],[],[]
    for phrase in phrases:
        for char,notes,rest in phrase:
            if not melody.CJK.fullmatch(char) or not 1<=len(notes)<=6:
                raise ValueError("音节没有可靠的字音对应")
            words.append(char)
            spans.append(len(notes))
            steps.extend(notes)
            if rest:steps.append((0,rest))
        breaks.append(len(words))
    if steps and not steps[-1][0]:steps.pop()
    if not 6<=len(words)<=32 or not 3500<=sum(d for p,d in steps)<=18500 or any(
            ms<65 or ms>3500 or not p and ms>1300 for p,ms in steps):
        raise ValueError("句子太短、过长或断句不清")
    words="".join(words)
    steps=melody.validate(steps)
    identity=melody.key(title+":"+artist,steps,words)
    return dict(id=identity,title=title,artist=artist,steps=steps,words=words,spans=spans,breaks=breaks,
                seconds=round(sum(ms for _,ms in steps)/1000,3),source=source,
                evidence={"lyrics":row["id"],"score":origin})


def _phrase(notes,words,stop):
    group=[]
    for i,((a,b,p),word) in enumerate(zip(notes,words,strict=True)):
        next_at=notes[i+1][0] if i+1<len(notes) else stop
        delta=round((next_at-a)*1000)
        ms=min(delta,round((b-a)*1000))
        if delta<142 or delta>3800:return []
        rest=delta-ms if delta-ms>=300 and ms>=170 else 0
        group.append((word,[(p,delta-rest)],rest))
    return group


def align(title,artist,key,notes,rows):
    """Estimate a single clock offset per recording, not a fit per line.

    Require several consistent line boundaries across the track, then select
    complete adjacent phrases with one-to-one syllables. Extra notes require
    an explicitly annotated score, never padding with repeated syllables.
    """
    starts=[n[0] for n in notes]
    if len(starts)<12:return
    candidates=[]
    for row in rows:
        data=lines(row)
        if len(data)<5:continue
        # Duplicated editions often differ only by a constant mastering delay.
        best=None
        for tenth in range(-10,13):
            offset=tenth/10
            match={}
            good=0
            for i,((at,words),(end,_)) in enumerate(zip(data,data[1:])):
                if not 2<=len(words)<=24 or not .6<end-at<13:continue
                start=bisect_left(starts,at+offset-.22)
                stop=bisect_left(starts,end+offset-.22)
                if stop>=len(notes) or stop-start!=len(words):continue
                drift=max(abs(starts[start]-at-offset),abs(starts[stop]-end-offset))
                if drift>.30:continue
                match[i]=(start,stop)
                good+=(1. if not start or starts[start]-starts[start-1]>.48 else .5)-drift
            quality=good-.06*abs(offset)
            if best is None or quality>best[0]:best=quality,match
        quality,matched=best
        if len(matched)<max(3,len(data)*.11):continue
        for i,(start,_) in matched.items():
            if start and starts[start]-starts[start-1]<.48 and starts[start]-notes[start-1][1]<.14:continue
            phrases=[]
            for j in range(i,i+3):
                if j not in matched:break
                a,b=matched[j]
                if starts[b]-starts[b-1]<.46 and starts[b]-notes[b-1][1]<.14:break
                group=_phrase(notes[a:b],data[j][1],notes[b][0])
                if not group:break
                phrases.append(group)
                try:
                    item=_score(title,artist,row,phrases,"POP909 · LRCLIB",key)
                except ValueError:
                    continue
                at=notes[start][0]/starts[-1]
                # Refrains are usually repeated. Prefer an intact breath over
                # a cut just before another fast syllable.
                repeated=sum(data[i][1]==w for _,w in data)>1
                value=(min(1,quality/8)+min(item["seconds"],10)*.14+.42*min(len(phrases),2)
                       +1.65*int(repeated)+.65*(.16<at<.57)+min(.8,starts[b]-starts[b-1])-.35*at)
                candidates.append((value,item))
    if candidates:
        return max(candidates,key=lambda x:x[0])[1]


WIDTH=8
_SIMPLIFIED=OpenCC("t2s")


def characters(text):
    return "".join(melody.CJK.findall(_SIMPLIFIED.convert(text)))


def fingerprint(text):
    return hashlib.blake2s(text.encode(),digest_size=8).hexdigest()


@lru_cache(maxsize=1)
def _index():
    try:
        data=json.loads(INDEX.read_bytes())
        if data["revision"]!=REVISION or data["width"]!=WIDTH:
            raise CloudError("词曲索引与曲库版本不匹配，请恢复同版 songprints.json。")
        if not isinstance(data["entries"],list) or not isinstance(data["titles"],list):
            raise ValueError("bad song index")
        return data["entries"],frozenset(data["titles"])
    except (OSError,KeyError,TypeError,ValueError,RecursionError) as exc:
        raise CloudError("词曲索引缺失或已损坏，请从同版源码恢复 songprints.json。") from exc


def known_title(text):
    # A missing optional score source cannot break normal conversation.
    # A direct request still reaches study(), which reports the specific fault.
    try:
        return fingerprint(characters(text)) in _index()[1]
    except CloudError:
        return False


def locate(rows):
    """Only a content match can identify an untitled score. Reject a single shared line."""
    found={}
    for index,row in enumerate(rows):
        text=row.get("plainLyrics") or row.get("syncedLyrics")
        if not isinstance(text,str) or len(text)>20000:continue
        words=characters(text)[:2400]
        for i in range(len(words)-WIDTH+1):
            key=fingerprint(words[i:i+WIDTH])
            found.setdefault(key,set()).add(index)
    best=1
    result=None
    for source,start,size,sha,keys in _index()[0]:
        matches=[k for k in keys if k in found]
        if len(matches)<=best:continue
        # Different renditions often share a chorus. Count matches separately
        # for each rendition even when a previous row had one of its lines.
        counts=Counter(i for k in set(matches) for i in found[k])
        index=min(counts,key=lambda i:(-counts[i],i))
        if counts[index]>best:
            result=(source,start,size,sha,rows[index])
            best=counts[index]
    return result


def _syllables(seg):
    """One annotation segment. A slur changes pitch without re-singing its word."""
    words=seg["word"]
    if not isinstance(words,list) or not 5<=len(words)<=92:return []
    groups=[[] for _ in words]
    last=-1
    for p,seconds,i in zip(seg["pitch"],seg["pitch_dur"],seg["pitch2word"],strict=True):
        if (type(i)!=int or not last<=i<len(words) or i<0 or type(p)!=int or
                not (p==0 or 30<=p<=95) or not 0<seconds<4):return []
        last=i
        ms=round(seconds*1000)
        group=groups[i]
        if group and group[-1][0]==p:
            group[-1][1]+=ms
        else:
            group.append([p,ms])
    phrase=[]
    for word,group in zip(words,groups):
        if word in ("SP","AP"):
            if any(p for p,ms in group):return []
            pause=sum(ms for p,ms in group)
            if phrase and pause:
                if pause<153:phrase[-1][1][-1][1]+=pause
                else:phrase[-1][2]+=pause
            continue
        if (not melody.CJK.fullmatch(word) or not group or any(not p for p,ms in group)
                or sum(ms for _,ms in group)<146):return []
        phrase.append([word,group,0])
    return phrase


def annotated(title,source,start,row,raw):
    """The lyric excerpt must also occur verbatim in the requested rendition."""
    segments=(json.loads(raw)["lyric"] if annotation_path(source).endswith(".tar")
              else json.loads(b"["+raw+b"]"))
    words=characters(row.get("plainLyrics") or row["syncedLyrics"])
    evidence=f"{source}@{start}"
    best=None
    for seg in segments:
        phrase=_syllables(seg)
        if not phrase:continue
        try:
            item=_score(title,row["artistName"],row,[phrase],"CrawlSinger · LRCLIB",evidence)
        except ValueError:
            continue
        if item["words"] not in words:continue
        # Prefer a recognizable repeated line with unambiguous vowel nuclei.
        quality=(min(9,item["seconds"])+1.5*(words.count(item["words"])>1)
                 -.4*sum(max(0,n-2) for n in item["spans"])
                 -.5*sum(p>0 and ms<100 for p,ms in item["steps"]))
        if best is None or quality>best[0]:best=(quality,item)
    if best:return best[1]


async def _lookup(client,title,artist):
    key=scores.TITLES.get(scores.clean(title))
    if key not in scores.CATALOG:key=None
    if key and artist and scores.clean(artist)!=scores.clean(scores.CATALOG[key][2]):
        key=None
    if key:artist=scores.CATALOG[key][2]
    params={"track_name":title}
    if artist:params["artist_name"]=artist
    data=await _get(client,SEARCH,1024*1024,params=params)
    rows=list(tracks(json.loads(data),title,artist))
    if not rows:
        raise CloudError("没查到歌名和歌手都吻合的唱词。")
    if key:
        try:
            notes=await scores.prepare(key,True,timeline=True)
        except CloudError as exc:
            score_issue=exc
        else:
            score_issue=None
            if item:=await asyncio.to_thread(align,title,artist,key,notes,rows):
                return item
    else:
        score_issue=None
    if match:=await asyncio.to_thread(locate,rows):
        source,start,size,sha,row=match
        data=await _get(client,CORPUS+annotation_path(source),size,span=(start,size))
        if len(data)!=size or hashlib.sha256(data).hexdigest()!=sha:
            raise CloudError("逐音曲谱与目录指纹不一致，未采用。")
        if item:=await asyncio.to_thread(annotated,title,source,start,row,data):
            return item
    if score_issue:raise score_issue
    raise CloudError("查到唱词，没核对到同一首里能逐字配上旋律的片段。")


async def study(title,artist="",*,transport=None):
    """Bound the whole attempt; failure must not result in a substituted song."""
    try:
        async with asyncio.timeout(11),httpx.AsyncClient(transport=transport,timeout=6,
                headers={"User-Agent":USER_AGENT}) as client:
            return await _lookup(client,title,artist)
    except (TimeoutError,httpx.TimeoutException) as exc:
        raise CloudError("查词谱这次超时了，还没核实这一段。") from exc
    except httpx.HTTPStatusError as exc:
        raise CloudError(f"音乐资料服务返回 HTTP {exc.response.status_code}，未取得可唱的版本。") from exc
    except httpx.HTTPError as exc:
        raise CloudError("这次没连上词谱服务，还没查到可唱的片段。") from exc
    except (OSError,ValueError,TypeError,KeyError,IndexError,OverflowError,RecursionError) as exc:
        raise CloudError("返回的词谱没通过格式检查，未采用。") from exc
