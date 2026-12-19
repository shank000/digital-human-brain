"""Turn-level audio evidence. A breath-like sound is not a diagnosis or a word."""
import re

from .cloud import NoTranscript
from .voice import wav


def analyze(audio):
    """Use energy, envelope and periodicity at 16 kHz. No learned local classifier."""
    import numpy as np
    meta = dict(seconds=round(audio.size/16000,2),
                level_db=round(20*float(np.log10(max(1e-6, np.sqrt(np.mean(audio**2))))),1))
    x = audio-audio.mean()
    n = len(x)//320
    if not n:
        return None, dict(meta,kind="silent")
    frames = x[:n*320].reshape(n,320)
    rms = np.sqrt(np.mean(frames**2,axis=1))
    peak = float(rms.max())
    if peak < .00085:
        return None, dict(meta,kind="silent")
    if n < 10:
        return None, dict(meta,kind="unclear")
    threshold = max(.00065, min(.18*peak, .001+2*float(np.quantile(rms,.15))))
    active = np.flatnonzero(rms > threshold)
    if len(active) < 4:
        return None, dict(meta,kind="sound")
    begin,end = active[0],active[-1]+1
    length = end-begin
    # A single, diffuse exhale often has a sustained onset and a falling tail.
    # Reject pitched vowels, long steady fans and very brief taps.
    if 16 <= length <= 113 and len(active)/length > .79:
        region = rms[begin:end]
        contour = np.convolve(region, [.2]*5, "valid")
        # Twenty milliseconds can contain fewer than two periods of a lower
        # voice. Use 40 ms around every active hop so a falling "等一下"
        # is not mistaken for an exhale and discarded before recognition.
        windows=np.lib.stride_tricks.sliding_window_view(np.pad(x,(160,160)),640)[::320]
        power = abs(np.fft.rfft(windows[active]*np.hanning(640),n=1280))**2
        ac = np.fft.irfft(power,n=1280)
        periodic = (ac[:,35:235].max(axis=1) / np.maximum(ac[:,0],1e-10) > .34).mean()
        high = power[:,48:440].sum()/max(1e-10,power[:,4:].sum())
        ending = float(np.mean(region[-max(3,length//5):]))
        falls = int(np.argmax(contour)) < .65*len(contour) and ending < .61*max(contour)
        if falls and periodic < .18 and high > .16:
            return None, dict(meta,kind="breath")
    # Describe within-turn shape before normalisation. Room gain and Mandarin
    # lexical tones make absolute volume and individual rises unreliable labels.
    loud=rms[active]
    span=max(1,len(loud)//3)
    meta["prosody"]={
        "发声跨度秒":round(float(length)*.02,2),
        "最长停顿毫秒":int(max(0,np.diff(active).max()-1))*20,
        "强弱跨度分贝":round(float(20*np.log10(np.quantile(loud,.9)/np.quantile(loud,.1))),1),
        "后段相对起始分贝":round(float(20*np.log10(np.median(loud[-span:])/np.median(loud[:span]))),1),
    }
    # Normalise weak but distinct speech before the cloud recognizer, keeping headroom.
    gain = min(16, .10 / peak, .96/max(1e-6,float(abs(x).max())))
    pcm = np.clip(x*max(1,gain)*32767,-32767,32767).astype("<i2").tobytes()
    return wav(pcm,16000), dict(meta,kind="faint" if peak < .008 else "unclear")


SIGH = re.compile(r"(?:(?:唉|哎|欸|诶|唉呀|哎呀|哎哟|哎呦|唉声叹气|叹气声|叹气|叹了口气|sighs?)[呀啊哟～~…]*)+",re.I)
NO_WORDS = re.compile(r"(?:听不清|无法识别|背景噪声|非语音|听不懂|静音|杂音|噪音|空白|无语音|无声|音乐|silence|noise|inaudible|unk|music)",re.I)


def compact(text):
    return re.sub(r"[^\w\u4e00-\u9fff]+","",text)


async def hear(api, prepared, mode):
    """Distinguish a successful empty ASR from a service or transport failure."""
    wave, meta = prepared
    if wave is None:
        if mode=="review" and meta["kind"]=="sound":
            meta["kind"]="unclear"
        return meta
    try:
        text = await api.transcribe(wave)
    except NoTranscript:
        return meta
    words = compact(text)
    if not words or NO_WORDS.fullmatch(words):
        return meta
    if SIGH.fullmatch(words) and meta["seconds"] <= 4:
        return dict(meta,kind="breath")
    if cues:=meta.get("prosody"):
        cues["约每秒字数"]=round(len(words)/max(.25,cues["发声跨度秒"]),1)
    return dict(meta,kind="speech",text=text)


def describe(event,now):
    """Ephemeral features for this conversational turn, never a speaker profile."""
    summary={"对方开口距今秒":round(max(0,now-event["at"]),1)}
    if event.get("inertia"):
        summary["两人同时说话"]=dict(说完="他插话时你没有立刻停，按实际播过的内容往下聊。",
                              让话="你愿意停下来听他刚说的事。没说完的部分对方可能不知道。",
                              重申="你担心他漏听了自己很在意的那一点。如果此刻仍值得，顺口再强调一次，不用整句重来。")[event["inertia"]]
    if event.get("during_pause"):
        summary["对话节奏"]="数字人说到一半停顿时对方开口，没有话音相撞，后半句没说完。"
    if event.get("overlap"):
        summary["话音重叠"]=event["overlap"]
    if event.get("cues"):
        summary["语音片段，音量变化和停顿只作弱线索"]=[c for _,_,c in event["cues"]]
    return summary


def written_sigh(text):
    return bool(re.fullmatch(r"(?:我)?(?:又|轻轻地?|深深地?|默默地?|长长地?)?叹(?:了)?(?:一口|口|一声|一小口)?气",compact(text))
                or SIGH.fullmatch(compact(text)))


def response(kind, count, *, listening=False, sensitive=False):
    if kind=="breath":
        if listening:
            return "嗯……我在听。"
        if sensitive:
            return "嗯……还想接着说刚才的事吗？"
        return ("嗯？刚才好像听见你叹了口气。怎么了？", "怎么啦？我听见一点声音。", "嗯？想说点什么吗？")[count%3]
    if kind=="silent":
        return "咦，我这边一点声音都没收到。麦克风开着吗？"
    if count:
        return ("还是有点断。要不，靠近一点说？" if count==1 else "这边还是听不清。要不先打字告诉我？")
    if kind=="faint":
        return "嗯？声音有点轻，能再说一遍吗？"
    return "嗯？后面我没听清，再说一遍？"

def preference(text):
    if (not re.search(r"(?:以后|往后|下次|今后|每当|每次).{0,9}(?:我|听见我|听到我)?.{0,4}叹(?:了)?(?:口|一口)?气",text)
            or re.search(r"[?？]|比如|假设|别记|不要记|能不能|说这句",text)):
        return ""
    if re.search("别.{0,4}问|不用.{0,4}问|不要.{0,4}问|安静|听着就好|别说话|看看我就好|不用说",text):
        return "叹气时安静陪着，不追问"
    if re.search("问问|问我|问一声|关心|关照|主动问|问一句|说句话",text):
        return "叹气时可以主动关心一句"
    return ""


# An ASR gap is not an invitation to invent a name. A known referent or an
# explicit request to identify something from clues calls for normal reasoning.
_UNNAMED=re.compile(r"(?:那|这|那个什么|这个什么|有个什么|什么)(?:个|条|首|种|本|位|篇)?(?:什么|啥)?"
                    r"(定理|公式|引理|法则|定律|算法|概念|术语|作家|歌手|演员|教授|专辑|论文)")
def missing_reference(line,history):
    hit=_UNNAMED.search(line)
    if not hit or re.search(r"猜|推断|举个例|叫什|叫什么|找出|帮我找|怎么证明|怎么推|怎么判断|[《「“]|(?:可以|应该|要|能)用什么",line):
        return ""
    noun=hit[1]
    if noun in line[:hit.start()] or noun in line[hit.end():]:
        return ""
    if any(noun in item["text"] for item in history[-5:] if not item.get("background")):
        return ""
    if not re.search(r"讲|说说|解释|没听懂|介绍|教我|没弄懂|没搞懂|你知道|怎么用",line):
        return ""
    return noun
