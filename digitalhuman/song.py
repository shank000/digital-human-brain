"""Repertoire, requests, neural performances and optional improvised sketches.

The singer chooses a real take before a player can confirm delivery. A private
composition uses its own new lyrics and score only when expressly requested.
"""
import asyncio
import json
from pathlib import Path
import math
import random
import re
from statistics import median

from .cloud import CloudError
from . import scores, songstudy
from .voice import RATE

MUSIC=Path(__file__).parent/"recordings"
TAKES={t["id"]:t for t in json.loads((MUSIC/"index.json").read_text("utf8"))}

def studio(item):
    """Only reproductions of a catalogue score with a dedicated sung performance."""
    key=item.get("id")
    if (not key or key not in TAKES or item.get("steps") or
            any(item.get(k)!=TAKES[key].get(k) for k in ("title","notes","text","version"))):
        return ""
    engine=TAKES[key]["engine"]
    if engine.startswith("SoulX-Singer"):
        return "SoulX-Singer + Qwen longanlingxin" if "千问" in engine else "SoulX-Singer"
    if engine=="DiffSinger · OpenCpop":
        return "DiffSinger OpenCpop"
    return ""


def songs(catalog=None):
    return [{k:t[k] for k in ("id","title","version","kind","seconds")} for t in (TAKES if catalog is None else catalog).values()]


def catalogue(learned):
    catalog={**TAKES,**{t["id"]:t for t in scores.EXCERPTS.values()}}
    for name,item in TAKES.items():
        if not item.get("durations"):
            continue
        notes=iter(item["notes"])
        steps=[[next(notes) if v>0 else 0,abs(v)] for v in item["durations"]]
        key="h-"+name
        catalog[key]=dict(id=key,title=item["title"],version="轻哼旋律",seconds=item["seconds"],
            steps=steps,kind=item["kind"],hum=True,notes=item["notes"],text="《"+item["title"]+"》 · 轻哼旋律",
            engine="Sung-vowels")
    catalog.update(learned)
    return catalog


def receipt(row):
    item=next((r for r in TAKES.values() if r["text"]==row["text"]),None)
    version=("《"+item["title"]+"》"+item["version"]) if item else (row["text"] if row["text"].startswith("《") else "新编两句")
    # The device's full receipt belongs to the activity log. A remembered
    # performance is an event in the conversation, not an utterance by the UI.
    event={"song_done":"数字人唱完了这一段","song_ready":"还没确认是否唱出来",
           "song_cut":"唱到一半停了","song_wait":"备好了，还没唱","song_failed":"这段没能唱出来"}
    return version+" · "+event[row["source"]]


def _decode(name):
    import av
    if name not in TAKES:
        raise CloudError("没有找到这首歌。",404)
    with av.open(str(MUSIC/(name+".flac"))) as stream:
        fmt=av.AudioResampler(format="s16",layout="mono",rate=RATE)
        return b"".join(out.to_ndarray().tobytes() for frame in stream.decode(audio=0)
                        for out in fmt.resample(frame))


async def recorded(name,*,cues=False,offset=0):
    """A neural performance prepared in the cloud. No new speech call."""
    try:
        pcm=await asyncio.to_thread(_decode,name)
    except (FileNotFoundError,ValueError,OSError) as exc:
        raise CloudError("曲库文件无法读取，请检查工程里的 recordings 目录。") from exc
    if not pcm:
        raise CloudError("曲库内的音频是空的。")
    song=TAKES[name]
    lines=song.get("cues") or [{"line":song["text"],"at":0}]
    i=2*round(offset*RATE/1000)
    if i>=len(pcm):
        raise CloudError("这段演唱已到结尾，点歌曲可以从头听。",409)
    for j,part in enumerate(lines):
        end=2*round(lines[j+1]["at"]*RATE) if j+1<len(lines) else len(pcm)
        if end<=i:
            continue
        if cues:
            yield dict(kind="verse",title=song["title"],line=part["line"])
        while i<end:
            nxt=min(i+12000,end)
            yield pcm[i:nxt]
            i=nxt


HAN=re.compile(r"[\u3400-\u9fff]")
TOPIC=re.compile(r"唱(?!片|歌机|机|腔|法|功|作人)|快点?哼|哼(?:[啊吧呀嘛呢了呗哦]|$|首|个|一|段|几|两|歌|曲|这|那|过|旋律|副歌|给|出来|起来|起|点|一下)|欠.{0,5}(?:歌|曲子)|想听.{0,6}歌")
DECLINE=re.compile(r"我(?:不是|没有|没|不想|并非).{0,5}(?:要你|让你|请你).{0,5}(?:唱|哼)|(?:我)?(?:不(?:是|想|需要|打算)|没(?:说|有|想)).{0,5}(?:让|请|叫)你.{0,3}(?:唱|哼)|我(?:只是|就)(?:想)?问.{0,12}(?:喜欢|为什么).{0,4}唱|(?:不(?:要|用|许|想听)|别|停止|先别|不必|别再|不准).{0,4}(唱|哼|歌)|(?:唱|哼).{0,4}(停下|够了|算了|别再)")
CLAIM=re.compile(r"(?:我|刚刚|刚才|刚才那首|这边|早就|明明|确实|真的).{0,9}(?:唱过|唱完|唱了|已经唱|哼完|哼了|唱出来了)")
REPLAY=re.compile(r"再(?:唱|哼)(?:一遍|一次|刚才那首|刚才那段)|唱.{0,6}(?:没听|听不|听没|没声音)|(?:听不|没听|听没|没声音|不唱|没唱|还没唱|不是说要|不是要).{0,12}唱|怎么.{0,6}不唱|^快?唱[啊呀吧嘛]?$")
PLEDGE=re.compile(r"(?:我|这(?:次|回)|马上|现在|就|给你).{0,8}(?:真唱|开唱|开口唱|唱给你|唱一|唱个|就唱|哼一|哼给你)|我(?:这就|马上)开口|听我唱|你听好.{0,4}$|(?:好|行)[啊呀吧了，、。 …]*那?你听(?:[，。！…—]|$)(?=.{0,26}(?:唱|哼|[。！…—]|$))")
CUES={"song_ready":"已有歌词和曲谱，尚未确认播放","song_done":"浏览器已播完整段歌声。没有故障反馈，无需追问音量和播放效果",
      "song_failed":"歌声播放失败","song_cut":"歌声中途停止","song_wait":"已经准备好，用户端关闭了朗读，还没唱出声"}


NAMED=re.compile(r"《([^》]{1,44})》")
KNOWN_TITLE=re.compile("|".join(sorted({re.escape(t["title"]) for t in TAKES.values()},key=len,reverse=True)))


def intent_words(text):
    # The last character of a title (送别) is not an imperative (别唱).
    # ASR often returns titles without punctuation. Protect both forms.
    text=KNOWN_TITLE.sub("曲名",NAMED.sub("曲名",text))
    return re.sub(r"(?:别|不要|不用|不许)(?:只|再|老)?(?:(?:念|读|朗读)(?:歌词|词)?|(?:带着?)?歌词)","要歌声",text)


def invited(text,history):
    """Offer a capability to the model. It can still choose conversation or silence."""
    text=intent_words(text)
    if DECLINE.search(text):
        return False
    if TOPIC.search(text) or re.search("来(?:一首|首|一段|段).{0,8}(?:歌|小曲|曲名|曲子|音乐)",text):
        return True
    follow=re.fullmatch(r"(?:那|你|好|嗯|快|赶紧|怎么|为什么|我|还|就|现在|来|开始|继续|听|没|不|到|见|声音|呢|啦|吧|啊|呀|再|一|遍|次|首|段|[，。？！、,.!?…\s])+",text)
    return bool(follow and re.search("听|首|声音|开始|一遍|来一段",text) and
                any(m["source"] in CUES or TOPIC.search(m["text"]) for m in history[-4:]))


# Separate the scope of an invitation from the response to it. A retry is
# proposed to the singer, never taken as her consent. A player replay is an
# independent action on an already selected performance.
ORIGINAL=re.compile(r"原创|自创|即兴|现[写编谱作]|新编|(?:自己|自个儿?|亲自|随便|现场|临时|现在|当场)(?:来|去|给我|重新|新)?[写编谱创]|(?:写|编|谱|创作)(?:一|个|几|两|段|点|首|曲|新|的|歌|给我|来|词|句){1,8}(?:听|曲|歌|唱|哼)|自己(?:的|做的)(?:歌|曲)|你(?:写|编|作)(?:的|过的)(?:歌|曲)")
NO_ORIGINAL=re.compile(r"(?:别|不|不要|不用|不想|不必|不能|不准|不许|并非|没有).{0,8}(?:自己[的写编创]|原[唱创]|编|自创|即兴|写|创作)|(?:现成的|已经有的|现有的|别人写的|真实存在|老歌|翻唱)")
NO_SHOW=re.compile(r"(?:不想|不爱|不喜欢|不乐意|不愿意|不敢|不会|喜欢|爱|愿意|能不能|会)唱(?:歌)?(?:吗|的原因|这件事|是什么感觉)|(?:只|就是|只是).{0,3}(?:问问|好奇|聊聊)|(?:怎么|为什么|为啥).{0,6}(?:喜欢|讨厌|热爱|爱上|学会)唱|(?:谁|哪位).{0,2}唱的")


# A title by itself can complete an invitation, including a second ASR segment.
# It is not a standing order and it must never survive a change of subject.
ASK_SONG=re.compile(r"(?:给我|想听|能不能|可不可以|要不|听你|请你|你来|你可以).{0,9}(?:歌|唱|哼)|(?:唱|哼|来)(?:个|一?段|一?首|几句|两句|给我|一下|一遍|出来)|(?:点歌|点一首)|^(?:快|你)?[唱哼][啊呀嘛吧]?[\s。！？!?]*$")
CONTINUE=re.compile(r"^(?:你就|就|嗯|那|对|好的|好|没问题|来|是|再|想听|我要听|你|请|听|这首|那首|这个|这段|这曲|它|这就|只|哼|唱|行|可以|啊|吧|呀|一遍|一次|一下|段|几句|两句|出来|给我|带词|有词的|副歌|调子|旋律|试试|开始|继续|来吧|现在|嘛|啦|[，。？！、,.!?…\s]){1,18}$")
REPAIR=re.compile(r"(?:别|不要|不要再|怎么|还在|又在|像|只是|是在).{0,5}(?:读|念)(?:歌?词|歌|书|出来|诗|的|了|啊|呢|吧|[，。！？,!?]|$)|(?:根本|压根|怎么|还是|没).{0,5}(?:旋律|调子|在唱|唱出来|唱啊)|(?:歌词|这首歌).{0,6}(?:念|读)")
HUM=re.compile(r"(?:哼|无词|不要歌?词|不用歌?词|不带歌?词|别带歌?词|光听调|只(?:想)?听(?:旋律|调))")
WITH_WORDS=re.compile(r"(?:别|不要|不用|不想听|不许)(?:只|光|再)?哼|带(?:着)?(?:歌)?词|有(?:歌)?词的|唱出歌词")
SONG_EVIDENCE=re.compile(r"[♪♫♬♩🎵🎶]|[（(【*\[][^）)】*\]]{0,12}(?:唱[起着出歌]|哼[起了着唱]|轻哼|歌声|清唱|吟唱|跟着旋律|开口唱|唱[）)】*\]])|(?:[嗯啦哒啊呜哼噜嗒嘟咿呀]|[～~—…\s]){5,}")
STRING=re.compile(r"[^\w\u3400-\u9fff]+")
NO_MUSIC=re.compile(r"先?别唱|不用唱|不唱了|不要唱|不听了|算啦|算了|换个话题|不想听|别再|停一下|停下|^停[吧了。！]?$")


# Speech recognition often loses Chinese book-title marks. Require a clear
# performance request and a bounded title, never use the conversation as a query.
TITLE_REQUEST=re.compile(r"(?:^|[，,。！!？? ])(?:数字人|还是|改成|不如|那|那就|换成|你|再|请|给我|想听你|能不能|可以|麻烦|我|就|帮我|快|快点|来|现在|直接){0,8}"
                         r"(?:[唱哼](?:一?首|一?小?段|一下|一遍|两句|一?个)?|想听|要听|点一首)"
                         r"(?:(?P<artist>[\u3400-\u9fff]{2,6})的)?(?P<title>[\u3400-\u9fff]{2,14}?)"
                         r"(?:这首歌|的副歌|给我听|听听|吧|呀|啊|好不好|可以吗|行吗)?[。.！!？?]*"
                         r"(?:[，, ](?:带|加上|连|要|不要|不带|有)歌?词.{0,6})?$")
GENERIC_TITLE=re.compile(r"随便|随机|喜欢|那首|这首|一首|首歌|自己|原创|流行|曲子|好听|刚才|上次|之前|还有|什么|唱|哼|你|我想|那个|这个|带词|歌词|歌声|编|弹|不限|哪|换|^首|^一段|给我|出来|学过|学会|^(?:歌[曲儿谣]|[一两几]句|[好行]吗|旋律|调子|[完一]遍|怎么|个歌)|的$|歌[吧啊呀]?$")


# A style request can itself contain catalog titles (e.g. 好听、情歌).
GENRE=re.compile(r"(?:好听|伤感|伤心|动听|温柔|抒情|轻快|安静|浪漫|舒缓|经典|流行|开心|治愈|中文|英文|粤语|好玩|悲伤|新|老|慢|快|甜|轻松|好听一点|很火|欢快){0,3}的?(?:情歌|儿歌|民谣|歌曲|歌|小曲|流行歌)[吧呀啊]?$")


def general_request(text):
    return bool(not NAMED.search(text) and re.search(r"[唱哼]一?(?:首|段|个)",text)
                and GENRE.fullmatch(re.split(r"[唱哼]一?(?:首|段|个)",text)[-1].strip("。！!？? ")))


def named(text):
    if general_request(text):return []
    hit=TITLE_REQUEST.search(text)
    if hit and hit["artist"]:
        whole=hit["artist"]+"的"+hit["title"]
        if scores.clean(whole) in scores.TITLES or songstudy.known_title(whole):return [whole]
    options=NAMED.findall(text) or KNOWN_TITLE.findall(text) or scores.identify(text)
    if not options and hit:
        title=hit["title"]
        artist=hit["artist"]
        explicit=re.search(r"[唱哼]一?(?:首|小?段)$",text[:hit.start("title")])
        if artist and GENERIC_TITLE.search(artist):return []
        if title not in ("这首","那首","一首","儿歌","歌曲","歌词","随便","随机","唱歌") and (
                songstudy.known_title(title) or (artist or explicit) and not GENERIC_TITLE.search(title)
                and not re.search("儿歌|哄|睡|民谣|首|随意|英文|中文|粤语|古风|好玩|开心|高兴|适合|情歌|小曲|新歌|点儿|最近|想要|伤感|安静|慢点|副歌|前奏|什么|就行|完整|试试|可以|不要|别的",title)):
            options=[title]
    return list(dict.fromkeys(x.strip() for x in options if x.strip()))


def vocalist(text,title):
    prefix=text.split(title,1)[0].rstrip("《 ")
    for name in scores.ARTISTS:
        if prefix.endswith((name,name+"的",name+"的那首")):return name
    hit=TITLE_REQUEST.search(text.replace("《","").replace("》",""))
    if hit and hit["title"]==title and hit["artist"] and not GENERIC_TITLE.search(hit["artist"]):
        return hit["artist"]
    return ""


# Bare agreement can fill an unanswered invitation. Only a request to perform
# again, a correction or a change of version can reopen a completed performance.
REDO=re.compile(r"^(?:(?:请|那|你|能不能|麻烦|要不|还是|给我|刚才|刚刚|就|重新|再|从头|这次|现在|快|赶紧|好|行|嗯|对|可以|[，, ]){0,12})(?:重来|再来|重新来|来一遍|来一次|重唱|重哼|再听|再试|重新唱|接着唱|接着哼|接着来|再唱|再哼|从头来|继续)(?:一遍|一回|一次|一段|这首|那首|这段|那段|一下|给我听|听听|吧|啊|呀|吗|好不好|好么|可以吗|[。！？，、,!?…\s])*$")
CORRECT_WORDS=re.compile(r"(?:要|让你|说的是|得|请你|直接|想听)唱(?:歌|出来|的)?[，,、 ]{0,3}(?:不是|别|不要|别再|不用)(?:光|只)?哼|(?:不是|不(?:要|想|用)|别|别再).{0,6}(?:只|光)?哼.{0,15}(?:要|得|请|换|是|给我|直接|让你|你)[^，。？！？]{0,5}唱|(?:把|连|带|加上|有|配上|要)(?:着|上|点)?歌?词.{0,7}(?:一起|唱|带上|唱出来|来|的|[！。!?？]|$)|连词带曲")
CORRECT_HUM=re.compile(r"(?:别|不(?:要|是|用|想)).{0,7}唱.{0,15}(?:只|就|要|让|给我|直接|换|你).{0,5}哼")
VERSION_ONLY=re.compile(r"^(?:你|就|那|这次|换成?|想听|要|试试|来|还是|只|不|有|带|上|无|没|着|歌词|词|的|那个|版本|吧|啊|呀|嘛|[，。？！,!?…\s]){1,16}$")


PICK=re.compile(r"随便|随意|随机|都(?:可以|行|成|好)|你(?:自己|来|看着|随便){0,2}(?:选|挑|定|决定)|换(?:个|一?首|别的)|另一首|一?首别的|哪首都|会唱的|能唱的|别的歌")
SHORT_PICK=re.compile(r"^(?:嗯|好|行|哦|那|就|吧|啊|呀|嘛|你|我|给|再|随便|随机|选|挑|都|来|首|一|可以|听|能|会|唱|歌|个|什么|的|换|别的|得|哪|段|对|啦|成|随意|曲|有|带|词|要|也|点|着|快|赶紧|看|由|定|自己|决定|另|其他|[，。！!？?、…\s])+$")


def open_selection(text,previous=""):
    """Let her pick a song, without throwing away the request for words."""
    raw=intent_words(text)
    if (not PICK.search(raw) or named(text) or re.search(
            "不(?:许|能|用|要|准|想|让|是)|别(?:唱|哼|随便|随机|换|挑|选)|算了|不听|停下|为什么|你说|"
            "假如|如果|比如|随便(?:聊|看看|刷|写|问)|怎么|听过|我(?:自己|刚才|来|去)?(?:唱|哼)",raw.replace("给我唱","唱").replace("给我哼","哼"))):
        return False
    if re.search("唱(?!片)|哼|歌|(?:随便|随机|随意)来一?首",raw):
        return True
    return bool(previous and len(raw)<=40 and SHORT_PICK.fullmatch(raw) and
                re.search("随便|随意|随机|你(?:自己|来|看着){0,2}(?:挑|选|定|决定)|换[一首个]|换别的|别的也行|另一首|一?首别的|哪首都|都(?:行|可以|好|成)",raw))


def in_scope(history,now):
    """A bare choice belongs to the immediately shared music exchange only."""
    for item in reversed(history[-16:]):
        if item.get("background") or not 0<=now-item.get("at",now)<=180:
            return False
        text=item["text"]
        if item.get("role")=="user":
            raw=intent_words(text)
            if NO_MUSIC.search(raw) or NO_SHOW.search(raw):
                return False
            if TOPIC.search(raw) or requested_mode(raw) or named(text):
                return True
            if not SHORT_PICK.fullmatch(raw) and not CONTINUE.fullmatch(raw):
                return False
        elif item.get("source") in CUES:
            return True
        elif (re.search("？|[?]|吗[。 ]?$|呢[。 ]?$",text) and
                not re.search("唱|听|歌|哼|词|调|首|换|曲|旋律|挑|选|《",text)):
            return False
    return False


def requested_mode(text):
    """The affirmative part of a correction takes precedence over a negated verb."""
    if CORRECT_HUM.search(text) or re.search("不带歌?词|别带歌?词|不用歌?词|不要歌?词|无需带歌?词",text):
        return "无词哼唱"
    if (CORRECT_WORDS.search(text) or WITH_WORDS.search(text) or
            re.search("唱词|填词|歌词[:：]",text)):
        return "带歌词"
    if HUM.search(re.sub(r"(?<![给帮让])我(?:刚刚?|刚才|刚才给你|给你)?哼(?:过|的|了|完)?","",text)):
        return "无词哼唱"
    return ""


def music_thread(history,now):
    """Recover user selection, mode and an independent, possibly different play receipt."""
    selection=[]
    last_play=""
    last_title=[]
    latest=""
    for item in reversed(history[-16:]):
        if item.get("background") or not 0<=now-item.get("at",now)<600:
            break
        text=item["text"]
        if item.get("source") in CUES:
            if not last_play:
                take=next((r for r in TAKES.values() if r["text"]==text),None)
                last_play=text
                last_title=[take["title"]] if take else named(text)
                if take and not take.get("hum"):
                    last_play="带歌词"+text
            continue
        if item.get("role")!="user":
            continue
        raw=intent_words(text)
        mode=requested_mode(raw)
        correction=CORRECT_HUM.search(raw) or CORRECT_WORDS.search(raw)
        if (NO_MUSIC.search(raw) or DECLINE.search(raw)) and not REPAIR.search(raw) and not correction:
            break
        if not selection:
            selection=named(text)
        if mode and (not latest or not requested_mode(latest)):
            latest=text
        if selection and re.search("点的|点过|原来那首|那一首|另一首|这首才|唱错|哼错|我要听|不是这首|明明是|要的是",text):
            # A clarification can precede a retry. Its title is authoritative
            # but the requested delivery style may be on the earlier turn.
            latest=latest or text
            continue
        if (ASK_SONG.search(raw) or TOPIC.search(raw) or correction) and not NO_SHOW.search(raw):
            if selection or (scores.ANY.search(raw) or scores.POP.search(raw)):
                return latest or text,selection or last_title
            latest=latest or text
            continue
        if not (CONTINUE.fullmatch(raw) or REPAIR.search(raw) or REDO.fullmatch(raw) or
                re.fullmatch(r"(?:就|是|我想听|那首|这首|唱)?曲名[吧啊呀。！？!?\s]*",raw)):
            break
    return latest or last_play,selection if latest and selection else last_title


def empty_promise(line,scene):
    """A concrete alternative on offer is different from a pledge to perform now."""
    if not PLEDGE.search(line):return False
    options=scene.get("可换的带词曲目",()) if not scene.get("曲库") else ()
    for clause in re.split("[。！；!?？]",line):
        for match in PLEDGE.finditer(clause):
            piece=match[0]
            if re.search("我(?:现在|暂时|还)?(?:没法|不能|不会|不打算|不想|不愿|没准备好)(?:给你)?唱",piece):
                continue
            before=clause[:match.start()]
            if (options and re.search("要是|如果|你想听|你愿意|换成|换作|改成",before)
                    and any("《"+name+"》" in before for name in options)
                    and re.fullmatch(r"我(?:倒是|就|也)?(?:能|会|可以)(?:直接)?(?:带着?词|带歌词)?唱给你",piece)):
                continue
            return True
    return False


def spoken_instead(line,scene,turn):
    """Reject lyrics/stage directions in the speech lane. Discussion and requested readings are valid."""
    if not line or wants_reading(turn):
        return False
    explaining=bool(scene.get("演唱条件") and not scene.get("曲库") and
                    re.search(r"只能哼|只会哼|有旋律|缺.{0,3}词|哼了|哼的|没法唱|唱不了|不能唱",line) and
                    not re.search(r"我现在|我这就|先给你|这就哼|开始唱|[♪♫♬🎵🎶]",line))
    if not explaining and scene.get("可选择清唱") and re.search(r"你听好|我这就|先找找调|我(?:来|就)?[唱哼](?:两|几|小半|点|首|段)|唱完你|唱完再|等我唱|听好了|开唱[啦咯]|听我哼|那我试着?哼|给你来一段|听一小段",line):
        return True
    if not explaining and scene.get("可选择清唱") and re.search(
            r"(?:就|现在|马上|这次|这回)(?:来|开口)[了啦咯吧。！…]*$|哼完|只?哼(?:个|一|几)|"
            r"^(?:嗯|唔|好|行|可以|那|就|吧|呀|啊|啦|的|一小?段|冲你|这句|喜欢|[。…！ ，,]){2,24}$",line):
        return True
    if not scene.get("可选择清唱") and not TOPIC.search(turn) and not REPAIR.search(turn) and not re.search(r"唱|哼|[♪♫♬🎵🎶]",line):
        return False
    for hit in SONG_EVIDENCE.finditer(line):
        if len(hit[0].strip("～~—… \n"))>=3 or re.search(r"[♪♫♬♩🎵🎶]",hit[0]):
            return True
    letters=STRING.sub("",line)
    for take in TAKES.values():
        if take.get("hum"):
            continue
        verse=STRING.sub("","".join(r["line"] for r in take.get("cues",())) or take["text"])
        if any(verse[j:j+9] in letters for j in range(len(verse)-8)):
            return True
    return False


def wants_reading(text):
    return bool(re.search(r"(?:念|读|背).{0,6}(?:歌?词|诗句)|歌词.{0,6}(?:读|念|背)",text)
                and not REPAIR.search(text) and not re.search("别|不[用要是]|唱出来",text))


def offer(text,history,last,now,*,catalog=None,lesson=None,network=True,anchor=None):
    text=text.strip()
    raw=intent_words(text)
    if re.search(r"(?:你(?:平时|是不是|会)?(?:喜欢|爱|常常|经常|习惯|平常)|你是会).{0,8}(?:唱|哼).{0,8}(?:吗|么|的人|[?？])",raw) and not re.search("给我|来一首|来一段|可以唱|能唱给",raw):
        return {}
    if wants_reading(raw) or (re.search(r"为什么|怎么(?:会|能|才能)|原因|区别|意思|什么叫|一个字|一字多音",text) and
            not re.search(r"唱给我|哼给我|来一首|试着|[唱哼]一[小段首遍]|没唱|没哼|怎么还|唱不出|听不到|不肯唱|\b唱吧",text)):
        return {}
    if not anchor and re.fullmatch(r"(?:哦|好|的|了|知道|嘿|嗯|挺好|行|可以|没问题|是|对|吧|呀|啊|[。！ ，,!?…])+",raw):
        recent=next((m for m in reversed(history) if m.get("role")=="user" or m.get("source") in CUES),{})
        if recent.get("source") in CUES:
            return {}
    previous_turn,previous_names=music_thread(history,now)
    if anchor:
        previous_turn,previous_names=anchor
    mode=requested_mode(raw)
    pick=open_selection(text,previous_turn) and (open_selection(text) or in_scope(history,now))
    redo=bool(REDO.fullmatch(raw))
    change=bool(CORRECT_HUM.search(raw) or CORRECT_WORDS.search(raw))
    if not (pick or lesson or previous_turn or last or re.search(r"唱|哼|《|听|歌|曲|简谱|来一|来首|来段|旋律",text)):
        return {}
    if callable(catalog):
        catalog=catalog()
    if catalog is None:
        catalog=catalogue({})
    if not text:
        return {}
    # "不要念歌词，唱出来" negates recitation, not the performance.
    if DECLINE.search(raw) and not change and not (
            WITH_WORDS.search(raw) and re.search("唱|带词",raw) and not NO_MUSIC.search(raw)):
        return {}
    prior=next((m for m in reversed(history) if last and m["id"]==last["message"] and 0<=now-m["at"]<600),None)
    retry=bool(prior and (REPLAY.search(text) or re.fullmatch(r"(?:刚才那首|那首再来一遍|继续|再来一遍|接着唱|没听见|没听到|再来一次)[。吧？！啊!？?]*",text)))
    generic=general_request(text)
    selected=[] if generic else named(text) or list(dict.fromkeys(t["title"] for t in catalog.values() if t["title"] in text))
    if not selected and not generic:
        singer=re.search(r"(?:唱|哼)(?:一首|一遍|一下|首|段)?([\u3400-\u9fff]{2,5})的([\u3400-\u9fff]{2,12}?)(?:好不好|吧|呀|啊|可以吗)?[。.！!？?]*$",text)
        if singer and not scores.POP.search(text) and not re.search("最|喜欢|自己|想听|学过|会唱|刚才|之前|现成|唱过|上次|编|写|首歌|歌[吧啊呀]?$|儿歌|歌曲|想要|随便|哪首|有的|没听",singer[0]):
            selected=[singer[2]]
    if lesson:
        selected=[lesson["title"]]
    if selected:
        for title in selected:
            raw=raw.replace(title,"曲名")
    follow=bool(previous_turn and (redo or change or mode and VERSION_ONLY.fullmatch(raw) or REPLAY.search(text) or REPAIR.search(text) or scores.QUICK.search(text) or re.fullmatch(r"(?:好的|没问题|可以呀|那就这首|就是这个|这首吧|行啊)[！。… ]*",text) or
        (selected and re.fullmatch(r"(?:嗯|就|是|我想听|那首|这首|唱|来|[，,\s])*曲名[吧啊呀。！？!?\s]*",raw)) or
        CONTINUE.fullmatch(raw) and re.search("来|好|听|唱|哼|继续|带词|开始|这首|那首|行|可以|出来|试试",raw)))
    originals=bool(ORIGINAL.search(text) and not NO_ORIGINAL.search(text))
    if not (pick or lesson or retry or follow or change or invited(text,history) or
            (re.search(r"哼",text) and re.search("半段|小段|一首|点儿|小曲|个曲|来听|听听|作品|旋律|调子|随便|流行",text)) or WITH_WORDS.search(text) and re.search("哼|唱",text) or
            originals and re.search("歌|曲|唱|哼",text) or
            selected and re.search("来一|来首|来段|想听|就听|要听|点一首|放一|哼|唱",text)):
        return {}
    if not lesson and NO_SHOW.search(text) and not re.search(r"(?:给我|听你|来一|来两|一首|唱段|一段|试试|两句|几句|想听)",text):
        return {}
    if not pick and not selected and not originals and not scores.POP.search(text) and not scores.ANY.search(text) and (follow or re.search(r"(?:这|那)(?:个|首|段|支)|刚才那|直接唱|再唱一遍|接着|继续唱|继续哼",text)):
        selected=previous_names
    previous=last.get("track","") if prior else ""
    if pick:
        retry=follow=False
        selected=[]
    if (not mode and not pick and previous and prior["source"]=="song_cut"
            and re.search("继续|接着|从刚才|往下|剩下",raw)):
        old=(catalog.get(previous) or scores.metadata(previous) or {})
        if old.get("hum"):mode="无词哼唱"
    if not mode and re.search(r"唱(?!片|机|功|法|腔)",raw) and not re.search("听个调|听调|调子就行|旋律就行",raw):
        mode="带歌词"
    if not mode and (follow or pick):
        mode=requested_mode(previous_turn)
    if not mode and (pick or selected and re.search("想听|要听|点一首",raw)):
        mode="带歌词"
    artist=""
    if len(selected)==1 and not (lesson or originals):
        artist=vocalist(text,selected[0]) or (vocalist(previous_turn,selected[0]) if follow else "")
    with_words=mode=="带歌词"
    hum=mode=="无词哼唱"
    extra={}
    if not originals and not with_words and not lesson:
        missing=[title for title in selected if not any(t["title"]==title for t in catalog.values())]
        if missing or not selected:
            extra=scores.options(text,missing,history,hum=hum,network=network)
        if previous and previous not in catalog and retry and (prior_song:=scores.metadata(previous)):
            extra[previous]=prior_song
    catalog={**catalog,**extra}
    if lesson:
        choices=[t for t in catalog.values() if t["id"] in (lesson["id"],"h-"+lesson["id"])]
    elif selected:
        choices=[t for t in catalog.values() if scores.clean(t["title"]) in {scores.clean(title) for title in selected}
                 and (t["kind"]!="原创" or not NO_ORIGINAL.search(text))]
    elif originals:
        choices=[t for t in catalog.values() if t["kind"]=="原创"]
    elif retry and previous and not NO_ORIGINAL.search(text):
        choices=[t for t in catalog.values() if t["id"]==previous]
    elif extra and (scores.POP.search(text) or any(t.get("artist") in text for t in extra.values() if t.get("artist"))):
        choices=list(extra.values())
    else:
        choices=[t for t in catalog.values() if t["kind"]!="原创" and (t["kind"]!="一起学的" or hum)]
    if artist:
        choices=[t for t in choices if not t.get("artist") or scores.clean(t["artist"])==scores.clean(artist)]
    if hum or with_words:
        choices=[t for t in choices if bool(t.get("hum"))==hum]
    elif any(not t.get("hum") for t in choices):
        choices=[t for t in choices if not t.get("hum")]
    if pick and choices:
        recent={name for m in history[-12:] if m.get("source") in CUES for name in named(m["text"])}
        recent.update(t["title"] for t in TAKES.values()
                      if any(m.get("source") in CUES and m["text"]==t["text"] for m in history[-12:]))
        choices=[t for t in choices if t["title"] not in recent] or choices
        if "随机" in text or "随便" in text:
            # One compatible title; consent is still the singer's.
            pool=[t for t in choices if studio(t)] or choices
            choices=[random.choice(pool)]
    # The model sees actual, bounded options, never a 900-title prompt.
    if len(choices)>7:
        choices=random.sample(choices,7)
    available=[{k:t[k] for k in ("id","title","version","kind","seconds") if k in t} for t in choices]
    context={"可选择清唱":"这是一次可能的邀请，先想你自己的意愿。","曲库":available}
    if not (retry or selected or lesson or hum or requested_mode(raw)=="无词哼唱" or scores.POP.search(text)):
        if prepared:=[t["id"] for t in choices if studio(t)]:
            context["已有专用歌声的版本"]=prepared
    if pick:
        context["换歌不换要求"]="歌名由数字人挑，前一首的限制不再适用。愿意就直接选这次曲库里的版本。"
    if any(t.get("hum") for t in choices):
        context["旋律来源"]="可选曲目有实际音符。版本写轻哼即无词演唱，有些是短句。点名歌曲只有曲谱时可直接哼，没指定歌可自己挑，不能假装知道全词。"
    if lesson:
        context["刚听到的曲调"]={"歌名":lesson["title"],"来源":lesson["source"],"音符":sum(bool(p) for p,_ in lesson["steps"]),
                                   "秒":lesson["seconds"],"有唱词":bool(lesson["words"])}
    if hum or with_words:
        context["想听的版本"]="无词哼唱" if hum else "带歌词"
    if selected and not available:
        melody_known=with_words and any(scores.clean(name) in scores.TITLES or any(
            item["title"]==name and item.get("hum") for item in catalog.values()) for name in selected)
        context["演唱条件"]="只熟悉调子，缺少带词版。" if melody_known else "还不会这个版本。"
    if selected:
        context["点的歌"]=selected
        if artist:context["点的歌手"]=artist
        if network and len(selected)==1 and not (available or originals or lesson) and (with_words or hum):
            context["可查词谱"]=True
        if not available and with_words:
            context["可换的带词曲目"]=list(dict.fromkeys(t["title"] for t in catalog.values()
                if not t.get("hum") and t["kind"]!="原创" and studio(t)))[:3]
    if not pick and previous_turn and choices and any(
        m.get("role")=="assistant" and m.get("source") not in CUES and re.search(r"就来|说好了|那就一|哼完|我哼|冲你这句|好吧|行吧|唱给你",m["text"])
        for m in history[-4:]):
        context["已经约好的一小段"]="上次口头应了，这一小段还没放。想兑现时选真实演唱，不需要再报幕。"
    if follow and (redo or change or anchor):
        context["对方在修正要求"]="以对方点名的曲目和现在所要版本为准。已经播过的其他版本不能当作这次的结果。"
    if follow:
        context["接着刚才的邀歌"]="把这句和上次的点歌合在一起听。刚才说过的歌词不能算已经唱过。"
    if REPAIR.search(raw):
        context["想听到实际的歌声"]="上次像念词。原话比自己的估计可靠，别用台词模拟音符。"
    if originals:
        context["邀你创作"]="可以选自己写过的版本。要你现写，才考虑新编两句。"
        if re.search("当场|临时|现写|现编|这会儿|没听过|即兴|重新|新编|写一首新|现在写|现在编",text):
            context["曲库"]=[]
    if prior:
        context["最近一次演唱"]={"版本":previous or "即兴", "结果":CUES.get(prior["source"],"未知")}
        if prior["source"]=="song_cut" and last.get("position") and re.search("继续|接着|从刚才|往下|剩下",text):
            context["可以续唱"]=previous
        if retry and not previous and not selected and not NO_ORIGINAL.search(text):
            context["可重试上次的草稿"]=True
    return context


def eligible(situation,name):
    return bool(name and situation.get("可选择清唱") and
                any(item["id"]==name for item in situation["曲库"]))


def resume(last,item,scene):
    """Resume from a scored line or note. Never guess elapsed time from a server clock."""
    if not last or not scene.get("可以续唱") or scene["可以续唱"]!=item["id"]:
        return 0
    position=min(last.get("position",0),round(item["seconds"]*1000)-200)
    if "steps" in item:
        starts=[]
        t=0
        for p,ms in item["steps"]:
            if p:
                starts.append(t)
            t+=ms
        if spans:=item.get("spans"):
            # A melisma is a single syllable. Do not resume partway through it.
            if sum(spans)==len(starts):
                boundaries=[]
                i=0
                for count in spans:
                    boundaries.append(starts[i])
                    i+=count
                starts=boundaries
    else:
        starts=[round(1000*s) for s in item.get("onsets",[])]
        if not starts:
            starts=[round(1000*r["at"]) for r in item.get("cues",[])]
    return max((s for s in starts if s<=position),default=max(0,position-230))


def lyrics(text):
    if re.search(r"[^\u3400-\u9fff，。？！、,.!?…～~\s]",text):
        return ""
    words="".join(HAN.findall(text))
    if not 6<=len(words)<=12:
        return ""
    return words[:len(words)//2]+"，"+words[len(words)//2:]+"。"


def verse(lines):
    if not 2<=len(lines)<=4:
        return ""
    words=["".join(HAN.findall(line)) for line in lines]
    combined="".join(lines)
    if (not all(3<=len(line)<=7 for line in words) or re.search(r"[^\u3400-\u9fff，。？！、,.!?…～~\s]",combined)
            or PLEDGE.search(combined) or CLAIM.search(combined)):
        return ""
    return "".join(line+("。" if i==len(words)-1 or i%2 else "，") for i,line in enumerate(words))


def compose(home,text,lines,melodies,mood):
    """A valid new tune wins. An absent/incomplete melody develops her existing motif."""
    from .melody import PITCHES
    lengths=[len(HAN.findall(line)) for line in lines]
    if (len(melodies)==len(lines) and len(set("".join(melodies)))>1 and
            all(re.fullmatch(r"[1-7]+",m) and len(m)==n for m,n in zip(melodies,lengths))):
        tune=[PITCHES[int(x)] for x in "".join(melodies)]
    else:
        tune=score(home,text,mood)
    steps=[]
    cursor=0
    for i,n in enumerate(lengths):
        if i:
            steps.append([0,216 if i%2 else 395])
        for j,p in enumerate(tune[cursor:cursor+n]):
            ms=(412,329,488,394,342,433,405)[j]
            if j==n-1:
                ms=984 if i+1==len(lines) else 728
            steps.append([56+p,ms])
        cursor+=n
    return tune,dict(title="即兴小曲",steps=steps,words="".join(HAN.findall(text)),engine="DeepSeek-PSOLA",
                     seconds=sum(d for _,d in steps)/1000,notes=tune,text=text)


def score(home,text,feeling):
    n=len(HAN.findall(text))
    tune=next((w["tune"] for w in home["works"] if w.get("kind")=="旋律" and w.get("tune")),None)
    if not tune:
        tune=home.get("motif")
    if not tune or len(set(tune))<2:
        # Compose in short phrases, resolving the second one to the tonic.
        scale=(0,3,5,7,10,12) if feeling in ("难过","不安","担心","害怕") else (0,2,4,7,9,12)
        top=random.choice((3,4,5))
        tune=[scale[a] for a in (1,2,top,3,2,1,random.choice((1,2)),0)]
    # Keep the ends, including an unresolved ending if that is how she wrote it.
    return [tune[round(i*(len(tune)-1)/(n-1))] for i in range(n)]


def notes(tune,voice_id,mood):
    """Transpose the work to the selected speaker. Preserve every melodic interval."""
    high=voice_id=="stella"
    root=round((62 if high else 52)-median(tune))
    root=min(root,(69 if high else 60)-max(tune))
    root=max(root,(50 if high else 40)-min(tune))
    beat=.47 if mood in ("欣喜","好奇","惊讶") else .56 if mood in ("难过","担心","亲近") else .51
    for i,key in enumerate(tune):
        group_end=i==len(tune)//2-1
        final=i==len(tune)-1
        weight=2.05 if final else 1.62 if group_end else (1.,.83,1.11,.92)[i%4]
        yield 440*2**((root+key-69)/12),round(beat*weight,3),group_end


def _syllables(x,total):
    """Find inter-syllable gaps. Recover connected pairs at local energy valleys."""
    import numpy as np
    hop=RATE//200
    energy=np.sqrt(np.mean(x[:len(x)//hop*hop].reshape(-1,hop)**2,axis=1))
    active=np.flatnonzero(energy>max(.002,.023*energy.max()))
    if len(active)<total*10:
        raise CloudError("清唱原声太短，没有足够的发声。可点歌名重试。")
    groups=[(int(a[0]),int(a[-1])+1) for a in np.split(active,np.flatnonzero(np.diff(active)>9)+1) if len(a)>5]
    if not groups:
        raise CloudError("没能找到歌词中的发声，点歌名可重新合成。")
    while len(groups)>total:
        # Merge gaps that are more likely inside a single syllable.
        i=min(range(len(groups)-1),key=lambda j:groups[j+1][0]-groups[j][1])
        groups[i:i+2]=[(groups[i][0],groups[i+1][1])]
    smooth=np.convolve(energy,[.25,.5,.25],"same")
    if len(groups)<total:
        import pyworld as pw
        frequency,_=pw.dio(x,RATE,f0_floor=73,f0_ceil=600)
    while len(groups)<total:
        # A long fricative followed by one vowel is not two syllables.
        i=max(range(len(groups)),key=lambda j:np.count_nonzero(frequency[groups[j][0]:groups[j][1]]))
        a,b=groups[i]
        if b-a<30:
            raise CloudError("清唱分字不清楚，点歌名可重试。")
        margin=max(12,(b-a)//4)
        # Don't split the 'x' of 心 or the 'q' of 轻 off from its vowel.
        harmonic=np.flatnonzero(frequency[a:b]>0)+a
        lo,hi=a+margin,b-margin
        if len(harmonic)>16:
            lo=max(lo,int(harmonic[7]))
            hi=min(hi,int(harmonic[-7]))
        if lo>=hi:
            raise CloudError("清唱未能分出两个音，点歌名可重试。")
        gap=lo+int(np.argmin(smooth[lo:hi]))
        groups[i:i+1]=[(a,gap),(gap,b)]
    for i,(a,b) in enumerate(groups):
        left=max(0,a-4,(groups[i-1][1]+a)//2 if i else 0)
        right=min(b+6,(b+groups[i+1][0])//2 if i+1<total else len(energy))
        yield x[left*hop:right*hop].copy()


def _note(x,seconds,hz,previous,following,final):
    """Warp voiced material, retaining short consonants and the speaker's spectral envelope."""
    import pyworld as pw
    import numpy as np
    f0,t=pw.dio(x,RATE,f0_floor=73,f0_ceil=600)
    f0=pw.stonemask(x,f0,t,RATE)
    voiced=np.flatnonzero(f0>0)
    if len(voiced)<4:
        raise CloudError("有个音没唱稳，点歌名可重新合成。")
    envelope=pw.cheaptrick(x,f0,t,RATE)
    noise=pw.d4c(x,f0,t,RATE)
    first,last=t[voiced[0]],t[voiced[-1]]
    lead=min(first,seconds*.33,.138)
    tail=min(t[-1]-last,seconds*.16,.065)
    at=np.arange(0,seconds,.005)
    pos=np.interp(at,[0,lead,seconds-tail,seconds],[0,first,last,t[-1]])/.005
    i=np.clip(pos.astype(int),0,len(t)-2)
    mix=np.clip(pos-i,0,1)[:,None]
    def resample(field):
        return field[i]+(field[i+1]-field[i])*mix
    u=np.maximum(0,at-lead)
    v=np.maximum(0,seconds-tail-at)
    # Small portamento between adjacent notes. Vibrato develops on a sustained vowel.
    attack=-.86 if not previous else np.clip(6*math.log2(previous/hz),-2.5,2.5)
    release=-.62 if final else np.clip(4*math.log2(following/hz),-1.25,1.25)
    pitch=attack*np.exp(-u/.047)+release*np.exp(-v/.033)
    pitch+=.22*np.sin(2*np.pi*(5.15*u+.03*np.sin(9*u)))*np.clip((u-.115)/.24,0,1)
    pitch+=.11*np.exp(-((u-.115)/.057)**2)
    target=hz*2**(pitch/12)*(f0[i]>0)
    y=pw.synthesize(target,resample(envelope),resample(noise),RATE)
    rms=np.std(y)
    if not np.isfinite(rms) or rms<.0005:
        raise CloudError("这个音没有合成成功，点歌名可重试。")
    y*=min(5.,.124/rms)
    u=np.linspace(0,1,len(y))
    y*=np.minimum(1,u*48)*np.minimum(1,(1-u)*(5.3 if final else 25))
    y*=.93+.09*np.sin(u*np.pi)-(.15 if final else .04)*u
    return y


def render(phrases,tune,voice_id,mood):
    import numpy as np
    split=len(tune)//2
    if not 6<=len(tune)<=12 or len(phrases)!=2 or any(len(p)<RATE*.4 or len(p)>RATE*26 for p in phrases):
        raise CloudError("这段清唱的时长不合适，点歌名可重试。")
    score=list(notes(tune,voice_id,mood))
    result=[]
    fragments=[clip for pcm,count in zip(phrases,(split,len(tune)-split))
               for clip in _syllables(np.frombuffer(pcm,'<i2').astype(float)/32768.,count)]
    for i,(fragment,(hz,duration,break_after)) in enumerate(zip(fragments,score)):
        end=break_after or i+1==len(score)
        y=_note(fragment,duration,hz,score[i-1][0] if i and not score[i-1][2] else None,
                None if end else score[i+1][0],end)
        if result and not score[i-1][2]:
            join=min(len(result[-1]),len(y),round(.021*RATE))
            result[-1][-join:]+=y[:join]
            y=y[join:]
        result.append(y)
        if break_after:
            result.append(np.zeros(round(.145*RATE)))
    return (np.tanh(np.concatenate(result))*32767).astype("<i2").tobytes()


async def sing(api,text,tune,voice_id,mood):
    words=HAN.findall(text)
    if len(words)!=len(tune) or not lyrics(text):
        raise CloudError("歌词与曲谱没有对齐，不能播放。",422)
    half=len(words)//2
    # The only speech source is an original text synthesized by DeepSeek.
    async def phrase(line):
        # Protect the midpoint of longer lines from a run of merged syllables.
        # Each half is still synthesized in a single call to preserve the voice.
        raw="、".join(line)
        if len(line)>=5:
            cut=(len(line)//2)*2-1
            raw=raw[:cut]+"，"+raw[cut+1:]
        return b"".join([part async for part in api.speech(raw+"。",voice_id)])
    # With a single request, punctuation between two short lines can vanish.
    # Keep their boundaries exact, and never emit a half-generated song.
    requests=[asyncio.create_task(phrase(line)) for line in (words[:half],words[half:])]
    try:
        phrases=await asyncio.gather(*requests)
    finally:
        for task in requests:
            if not task.done():
                task.cancel()
        await asyncio.gather(*requests,return_exceptions=True)
    track=await asyncio.to_thread(render,phrases,tune,voice_id,mood)
    for i in range(0,len(track),12000):
        yield track[i:i+12000]
