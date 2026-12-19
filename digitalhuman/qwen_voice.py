"""Qwen Realtime TTS. Only the approved line and delivery cues, never the history."""
import asyncio
from contextlib import AsyncExitStack, aclosing, asynccontextmanager, suppress
from dataclasses import dataclass, field
import json
import os
import re
import sys
import uuid

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, WebSocketException

from . import intonation, qwen_contour, vocal_bank, voice
from .cloud import CloudError, VOCALS
from .config import ROOT

MODEL="qwen-audio-3.0-tts-plus"
SPEAKERS={"lingxin":("longanlingxin","龙安灵心","知心温暖")}
DEFAULT="lingxin"
CHECK="嗯？你今天就要走？我还以为是明天呢。"
KEYFILE=ROOT/"var"/"qwen-voice.dpapi"
MAX_SIZE=240*voice.RATE*2


@dataclass(frozen=True)
class Account:
    key:str=field(default="",repr=False)
    workspace:str=field(default="",repr=False)

    def check(self,deepseek):
        if not re.fullmatch(r"sk-[A-Za-z0-9_.-]{12,240}",self.key):
            raise CloudError("需要在声音设置中填写北京地域的阿里云百炼 API Key。",400)
        if self.key and self.key in deepseek:
            raise CloudError("请使用独立的百炼语音密钥。DeepSeek 密钥不能用于百炼。",400)
        if self.key.startswith("sk-sp-") and self.workspace:
            raise CloudError("Token Plan 使用专属地址，无需填写业务空间。",400)
        if self.workspace and not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",self.workspace):
            raise CloudError("请只填北京地域的业务空间 ID，不含网址。",400)

    @property
    def endpoint(self):
        host=self.workspace+".cn-beijing.maas.aliyuncs.com" if self.workspace else "dashscope.aliyuncs.com"
        if self.key.startswith("sk-sp-"):
            host="token-plan.cn-beijing.maas.aliyuncs.com"
        return f"wss://{host}/api-ws/v1/inference"


def _save(account):
    if sys.platform!="win32":
        raise CloudError("本机不支持 Windows 加密保存，请仅本次连接或设置 DASHSCOPE_API_KEY。",400)
    import win32crypt
    path=KEYFILE.with_suffix(".dpapi.new")
    try:
        data=json.dumps([account.key,account.workspace]).encode("ascii")
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(win32crypt.CryptProtectData(data,"DigitalHuman Qwen speech",None,None,None,1))
        path.replace(KEYFILE)
    except (OSError,win32crypt.error) as exc:
        raise CloudError("无法加密保存语音密钥，请检查 var 目录权限，或改用本次连接。") from exc


def _load():
    if os.environ.get("DIGITALHUMAN_QWEN_TOKEN_PLAN_KEY","").strip():
        return Account(os.environ["DIGITALHUMAN_QWEN_TOKEN_PLAN_KEY"].strip()),"环境变量"
    if os.environ.get("DASHSCOPE_API_KEY","").strip():
        return Account(os.environ["DASHSCOPE_API_KEY"].strip(),os.getenv("DASHSCOPE_WORKSPACE","").strip()),"环境变量"
    if sys.platform=="win32" and KEYFILE.is_file():
        import win32crypt
        try:
            token,workspace=json.loads(win32crypt.CryptUnprotectData(KEYFILE.read_bytes(),None,None,None,1)[1])
            if isinstance(token,str) and isinstance(workspace,str):
                return Account(token,workspace),"本机加密"
        except (OSError,ValueError,TypeError,win32crypt.error):
            pass
        raise CloudError("无法读取本机百炼密钥，请使用原来的 Windows 账户，或重新连接。")
    return Account(),""


# Only the performance is sent to TTS. Use the same primary tempo as the
# character's other voices, without applying their waveform processing twice.
ALERT=("生气","惊讶","害怕","慌张")
GESTURE={
    "疲倦":"眼皮很沉，压低声音，轻轻拖住韵母，句尾逐渐没力气。",
    "难过":"压着嗓子说得轻一点，词组间留一点空，句尾往下落。",
    "生气":"重音有棱角，字头短促，最后几个字收紧。",
    "欣喜":"带着笑意，轻快地往上跳，再自然落下来。",
    "惊讶":"开头一下提起音高，停半拍，再缓过来。",
    "害怕":"气息不太稳，声音小一点，尾音轻轻发颤。",
    "慌张":"起声急，几处短促的换气，咬字有点赶。",
    "不耐烦":"语气短促，重音压低，句尾干脆收住。",
}


def song_source(speaker):
    return "Qwen Realtime "+MODEL+" "+SPEAKERS[speaker][0]+" + score/Praat"


def performance_rate(request,mood):
    if not request.intensity or not request.strength:
        return 1.
    weight=min(1.,request.intensity*request.strength*(1-.48*request.reserved))
    tempo=voice.DELIVERY.get(mood,voice.DELIVERY["平静"])[0]
    factor=1.+(tempo-1.)*weight*.76
    if request.drowsiness and mood not in ALERT:
        factor=min(factor,1.-.13*request.drowsiness)
    return max(.87,min(1.16,request.pace*factor))


def instruction(request,text,offset=0,mood=None):
    """Direct delivery, not content. Quote only a validated span of the spoken line."""
    guide=["请用普通话，像和身边熟悉的人聊天。只说给定的台词。"]
    if not request.intensity or not request.strength:
        return "".join(guide)
    color=request.color if mood in (None,request.mood) else ""
    style=mood or request.mood
    amount=request.intensity*request.strength*(1-.48*request.reserved)
    sleepy=request.drowsiness>.5 and style not in ALERT
    if sleepy:
        guide.append("很困，"+GESTURE["疲倦"])
    elif style in voice.DELIVERY and style!="平静":
        guide.append(("只露出一点" if amount<.38 else "明显有些" if amount<.78 else "情绪很强，带着")+style+"。")
        if amount>=.38:
            guide.append(GESTURE.get(style,""))
    if not offset and not sleepy:
        other=max((k for k,v in request.blend.items() if k in voice.DELIVERY and k!=style and .32<=v<=1),
                  key=request.blend.get,default=None)
        if request.settle in voice.DELIVERY and request.settle!=style:
            guide.append("缓过来以后转为"+request.settle+"。")
        elif other:
            guide.append("还隐约带着一点"+other+"。")
    if color in voice.prosody.COLOR:
        guide.append({"得意":"带一点藏不住的笑意，重音稍扬，句尾轻收。",
                      "反讽":"像掩着笑说一句反话，反差最大的词稍放慢，尾音往下落。",
                      "试探":"起声轻一点，拿不准的地方有细微迟疑。"
                      }.get(color,"口气偏"+color+"。"))
    pos=request.accent-offset
    plan=intonation.phrase(text,pos,request.accent_width,color)
    guide.append({"check":"像在确认，尾音轻轻扬起来。","echo":"有点没料到，先停半拍再扬起来。","call":"短短一声，带疑惑向上转。",
                  "wh":"疑问落在想弄清的地方，收尾自然。","retort":"带一点反问的劲，重读以后收住。",
                  "turn":"转念处犹豫半拍。","plain":"词组之间有轻重，尾音自然收住。"}[plan.form])
    if plan.start>=0:
        word=text[plan.start:plan.stop]
        if re.fullmatch(r"[\u3400-\u9fff]{1,6}",word):
            guide.append("稍稍强调「"+word+"」，后面放轻些。")
    hold=request.hold-offset
    if 0<=hold<len(text) and intonation.TOKEN.match(text,hold):
        guide.append("「"+text[hold]+"」的韵母自然拖长一点。")
    if request.rhythm in voice.prosody.PATTERNS:
        guide.append("节奏"+request.rhythm+"。")
    for stop in sorted(set(request.rests)):
        end=stop-offset
        if 0<end<len(text) and (unit:=re.search(r"[\u3400-\u9fff]{1,3}$",text[:end])):
            if text.count(unit[0])==1:
                guide.append("在「"+unit[0]+"」后稍停。")
                break
    return "".join(guide)


def fault(code):
    """An upstream body can echo the key or text. Only report safe identifiers."""
    name=str(code)
    lower=name.lower()
    if name in ("401","403") or any(x in lower for x in ("api_key","apikey","accessdenied","authentication","unauthor")):
        return CloudError("百炼语音鉴权失败，请核对北京地域的 API Key、业务空间和模型权限。",403)
    if name=="429" or any(x in lower for x in ("quota","throttl","rate_limit","ratelimit","balance")):
        return CloudError("百炼语音额度不足或请求过快，请检查用量并稍后再试。",429)
    if "model" in lower or name=="404":
        return CloudError("当前百炼业务空间无法使用 "+MODEL+"，请检查模型是否开通。",422)
    label=name if re.fullmatch(r"[a-zA-Z0-9_.]{1,42}",name) else "ServiceError"
    return CloudError("百炼实时语音请求失败（"+label+"），请核对音色及服务状态。")


def decode(raw,task):
    try:
        event=json.loads(raw)
        header=event["header"]
        if header.get("task_id")!=task or not isinstance(header["event"],str):
            raise ValueError
    except (ValueError,KeyError,TypeError,AttributeError) as exc:
        raise CloudError("百炼返回的事件格式或任务编号不匹配，已停止播放。") from exc
    if header["event"]=="task-failed":
        raise fault(header.get("error_code","ServiceError"))
    return header["event"],event.get("payload") or {}


async def send(ws,task,kind,payload):
    header=dict(action=kind,task_id=task,streaming="duplex")
    await ws.send(json.dumps(dict(header=header,payload=payload),ensure_ascii=False))


class Boundaries:
    """Keep original character indexes through observed spelling and punctuation normalization."""
    def __init__(self,text,offset):
        self.text=text
        self.offset=offset
        self.written=0
        self.ends={}
        self.position=0
        self.index=-1
        self.base=self.samples=0

    def _word_end(self,start,word):
        # Lingxin can report 喔 for the isolated interjection 噢. One spelling
        # change used to discard all subsequent cues, even in the next sentence.
        # Never credit a different noun/pronoun, a missing word or a guess.
        text=self.text
        if text.startswith(word,start):return start+len(word)
        marks=" ，、。？！…；：,.!?;:「」“”‘’—~～\n\t"
        pos=start
        for char in word:
            if char in marks:
                if pos<len(text) and text[pos] in marks:pos+=1
                continue
            while pos<len(text) and text[pos] in marks:pos+=1
            if pos>=len(text):return None
            if text[pos]!=char and not (text[pos] in "噢喔哦" and char in "噢喔哦"
                    and (pos==0 or text[pos-1] in marks)
                    and (pos+1==len(text) or text[pos+1] in marks)):
                return None
            pos+=1
        return pos if pos>start else None

    def update(self,output):
        if not isinstance(output,dict):
            return
        sentence=output.get("sentence")
        if not isinstance(sentence,dict):
            return
        idx=sentence.get("index",0)
        if output.get("type")=="sentence-begin" and idx!=self.index:
            self.index=idx
            self.base=self.samples
            self.position=self.written
        if self.index!=idx or not isinstance(sentence.get("words"),list):
            return
        position=self.position
        for item in sentence["words"]:
            if not isinstance(item,dict):
                return
            word=item.get("text")
            end=item.get("end_time")
            if not isinstance(word,str) or not word:
                return
            position=self._word_end(position,word)
            if position is None:return
            if type(end)!=int or not 0<end<=240_000:
                return
            at=self.base+end*voice.RATE//1000
            if at>self.samples:
                self.ends[at]=self.offset+position
        if output.get("type")=="sentence-end":
            self.written=position

    def add(self,pcm):
        stop=self.samples+len(pcm)//2
        marks=[(s-self.samples,self.ends.pop(s)) for s in sorted(self.ends) if s<=stop]
        self.samples=stop
        return voice.TimedPCM(pcm,marks)


def socket(account):
    headers={"Authorization":"Bearer "+account.key}
    if account.workspace:
        headers["X-DashScope-WorkSpace"]=account.workspace
    return connect(account.endpoint,additional_headers=headers,open_timeout=7,
                   close_timeout=.4,max_size=2**22,proxy=None)


class PendingSocket:
    """Overlap only the handshake. No task, text or draft reaches TTS until speech is approved."""
    def __init__(self,account):
        self.account=account
        self.action=None
        self.stack=AsyncExitStack()
        self.opening=asyncio.create_task(self.open())
        self.expiry=asyncio.get_running_loop().call_later(8,self.cancel)

    async def open(self):
        try:
            return await self.stack.enter_async_context(socket(self.account))
        except (OSError,WebSocketException,TimeoutError):
            return None

    def cancel(self):
        self.expiry.cancel()
        if not self.opening.done():self.opening.cancel()
        else:asyncio.create_task(self.stack.aclose())

    @asynccontextmanager
    async def claim(self):
        self.expiry.cancel()
        async with self.stack:
            channel=await self.opening
            if channel is None or getattr(channel,"close_code",None) is not None:
                channel=await self.stack.enter_async_context(socket(self.account))
            yield channel


async def stream(account,speaker,style,text,offset=0,pace=1.,*,pronunciation=None,song_marks=None,prepared=None):
    """Receive native 24 kHz audio and timestamp events on a dedicated duplex task."""
    if speaker not in SPEAKERS:
        raise CloudError("请选择支持的千问音色。",400)
    task=str(uuid.uuid4())
    params=dict(text_type="PlainText",voice=SPEAKERS[speaker][0],format="pcm",sample_rate=voice.RATE,
                instruction=style,word_timestamp_enabled=True,rate=max(.87,min(1.16,pace)))
    if song_marks is not None:
        params["enable_llm_tn"]=False
        if pronunciation:
            params["hot_fix"]={"pronunciation":pronunciation}
    timing=Boundaries(text,offset)
    carry=b""
    started=complete=False
    try:
        channel=prepared.claim() if prepared else socket(account)
        async with asyncio.timeout(85),channel as ws:
            try:
                await send(ws,task,"run-task",dict(input={},task_group="audio",task="tts",
                           function="SpeechSynthesizer",model=MODEL,parameters=params))
                while True:
                    frame=await asyncio.wait_for(ws.recv(),timeout=12 if started else 8)
                    if isinstance(frame,bytes):
                        if not started:
                            raise CloudError("收到未确认的语音数据，已停止播放。")
                        block=carry+frame
                        even=len(block)&~1
                        if timing.samples*2+even>MAX_SIZE:
                            raise CloudError("百炼返回的声音过长，已停止播放。")
                        carry=block[even:]
                        if even:
                            yield timing.add(block[:even])
                        continue
                    kind,body=decode(frame,task)
                    if kind=="task-started" and not started:
                        started=True
                        await send(ws,task,"continue-task",{"input":{"text":text}})
                        await send(ws,task,"finish-task",{"input":{}})
                    elif kind=="result-generated" and started:
                        output=body.get("output",{}) if isinstance(body,dict) else {}
                        timing.update(output)
                        if song_marks is not None and isinstance(output,dict) and output.get("type")=="sentence-end":
                            sentence=output.get("sentence")
                            if isinstance(sentence,dict) and isinstance(sentence.get("words"),list):
                                song_marks.extend(sentence["words"])
                    elif kind=="task-finished":
                        complete=True
                        if carry or not timing.samples:
                            raise CloudError("百炼没有返回完整的 PCM 音频。")
                        return
                    else:
                        raise CloudError("百炼语音事件顺序异常，已停止播放。")
            finally:
                if started and not complete:
                    with suppress(WebSocketException,OSError,TimeoutError):
                        await asyncio.wait_for(send(ws,task,"finish-task",{"input":{"directive":"cancel"}}),.3)
    except InvalidStatus as exc:
        raise fault(exc.response.status_code) from None
    except TimeoutError:
        raise CloudError("百炼实时合成超时，已停止本轮声音。请检查网络后重新试听。",504) from None
    except (WebSocketException,OSError):
        raise CloudError("百炼实时语音连接中断，已保留字幕。请检查北京地域网络和业务空间。",503) from None


class Realtime:
    """One server credential, per-browser opt-in voice choice, one socket per utterance."""
    def __init__(self,enabled=False):
        self.enabled=enabled
        self.account=Account()
        self.storage=""
        self.issue=""
        self.verified=False
        self.lock=asyncio.Lock()
        self.take_index={}
        self.prepared=None
        if enabled:
            try:
                self.account,self.storage=_load()
            except CloudError as exc:
                self.issue=str(exc)

    def discard(self):
        if self.prepared:
            self.prepared.cancel()
            self.prepared=None

    def anticipate(self):
        self.discard()
        if self.account.key:
            self.prepared=PendingSocket(self.account)

    def public(self):
        return dict(model=MODEL,configured=bool(self.account.key),verified=self.verified,
                    voices={k:{"label":s[1],"tone":s[2]} for k,s in SPEAKERS.items()},default=DEFAULT,
                    plan=self.account.key.startswith("sk-sp-"),save=self.enabled and sys.platform=="win32",
                    storage=self.storage,error=self.issue)

    async def configure(self,token,workspace,speaker,persist,deepseek):
        if speaker not in SPEAKERS or not isinstance(token,str) or not isinstance(workspace,str) or type(persist)!=bool:
            raise CloudError("请在声音设置中选择千问音色并核对语音凭据。",400)
        if persist and not self.enabled:
            raise CloudError("隔离环境只允许本次连接。",400)
        async with self.lock:
            account=Account(token.strip(),workspace.strip()) if token.strip() else self.account
            account.check(deepseek)
            if self.storage=="环境变量" and token.strip() and persist:
                raise CloudError("语音环境变量已设置。更换密钥请仅本次连接，或更新该环境变量。",409)
            # Verify the entire route, not just the WebSocket handshake. Send
            # only a fixed, non-personal sentence. Never replay the conversation.
            test=b"".join([part async for part in stream(account,speaker,"请用自然的普通话，先疑惑，再轻轻收住。",CHECK)])
            if len(test)<voice.RATE//5 or not any(test):
                raise CloudError("没有收到可用的千问试音，原音色未变。")
            if persist:
                _save(account)
            self.storage="本机加密" if persist else "本次运行" if token.strip() else self.storage
            self.discard()
            self.account=account
            self.verified=True
            self.issue=""
        return self.public()

    async def disconnect(self):
        async with self.lock:
            if self.storage=="环境变量":
                raise CloudError("百炼密钥来自环境变量。请改用海星音色，或移除对应的语音环境变量后重启。",409)
            if self.enabled and KEYFILE.exists():
                try:
                    KEYFILE.unlink()
                except OSError:
                    raise CloudError("无法移除本机加密凭据，请检查 var 目录权限。") from None
            self.discard()
            self.account=Account()
            self.verified=False
            self.storage=self.issue=""

    async def short_audio(self,req):
        # The room distinguishes nonverbal thinking cues from ordinary speech.
        # A matching phrase in a message still gets its own live performance.
        if (not req.murmur or req.preview or req.performance or req.speech_action
                or req.timing or req.beat or req.text not in VOCALS and req.text not in vocal_bank.STUDIO_CUES):
            return None
        bank=await asyncio.to_thread(vocal_bank.recordings,"inbetween" if req.text in vocal_bank.STUDIO_CUES else "lingxin")
        key=(req.voice_id,req.text)
        takes=bank.get(key)
        if not takes:
            return None
        if req.text=="嗯……" and len(takes)==3:
            if req.drowsiness>.55:
                return takes[-1]
            takes=takes[:2]
        index=self.take_index.get(key,0)%len(takes)
        self.take_index[key]=index+1
        return takes[index]

    async def speak(self,req,deepseek):
        account=self.account
        account.check(deepseek)
        text=req.text
        beat=req.beat
        if (not beat or not req.intensity or not req.strength or not 0<beat.cut<len(text)
                or text[beat.cut-1] not in voice.EDGE or not voice.WORD.search(text[:beat.cut]) or not voice.WORD.search(text[beat.cut:])):
            beat=None
        segments=[(0,text,req.mood)] if not beat else [
            (0,text[:beat.cut],req.mood),(beat.cut,text[beat.cut:],beat.resume if beat.resume in voice.DELIVERY else req.mood)]
        for offset,line,mood in segments:
            if offset:
                yield dict(kind="pause",seconds=beat.seconds,scheduled=bool(req.cues and req.schedule_pause))
                if not (req.cues and req.schedule_pause):
                    yield bytes(2*round(voice.RATE*beat.seconds))
                yield dict(kind="resume",mood=mood)
            style=instruction(req,line,offset,mood)
            pace=performance_rate(req,mood)
            contour=qwen_contour.Contour(req,line,mood,offset)
            options={}
            if (not offset and self.prepared and self.prepared.account is account and not req.preview
                    and not req.murmur and req.speech_action and req.speech_action==self.prepared.action):
                if not self.prepared.expiry.cancelled():options["prepared"]=self.prepared
                self.prepared=None
            async with aclosing(stream(account,req.voice_id,style,line,offset,pace,**options)) as audio:
                async for packet in audio:
                    yield contour.process(packet)
        if self.account is account:
            self.verified=True
