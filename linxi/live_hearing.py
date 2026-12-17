"""Turn-local Qwen ASR observations. No dialogue generation or voice profiles."""
import asyncio
import base64
from collections import deque
from difflib import SequenceMatcher
import json
import re
import time
import uuid

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, WebSocketException

from . import hearing
from .ambition import credential_in_chat

MODEL="qwen3-asr-flash-realtime"
URL="wss://maas.qianwenaiapi.com/api-ws/v1/realtime?model="+MODEL
LABELS={"surprised":"惊讶","neutral":"平静","happy":"愉快","sad":"悲伤",
        "disgusted":"厌恶","angry":"生气","fearful":"害怕"}
PREFIX="conversation.item.input_audio_transcription."
BACKCHANNEL=re.compile(r"(?:嗯+|唔+|哦+|噢+|啊+|哈+|啊哈|是啊|好+[呀啊的吧]?|对+[呀啊]?|没错|原来如此|行|我在听|我听着呢?|(?:你说)+|你继续|接着说|继续说|说下去)$")
# The two recognizers place VAD boundaries on different sides of the padding.
# Match only overlapping microphone intervals. A later repetition is meaningful.
PAD_MS=500
UNFINISHED=re.compile(r"(?:想问(?:一下|问)?|想说的是|算(?:一下|算)|帮我|比如|说的是|乘以|除以|加上|减去)[，。…、,. ]*$")


def time_ms(value,default):
    return int(value) if type(value) in (int,float) and 0<=value<=2**40 else default


def interject(text):
    """A word-bearing interruption, never just a breath or assent."""
    words=hearing.compact(text)
    if not words or hearing.NO_WORDS.fullmatch(words) or hearing.SIGH.fullmatch(words):
        return False
    if BACKCHANNEL.fullmatch(words) and not re.search(r"[?？]",text):
        return False
    return len(words)>=2 or words in ("停","错","不")


def _suffix(prior,line):
    """Strip a previously covered prefix, keeping the new words verbatim."""
    old=hearing.compact(prior)
    new=hearing.compact(line)
    if not old or not new:return None
    cut=len(old)
    if not new.startswith(old):
        # A name or final particle may be spelled differently by each ASR.
        # Match a strong prefix only, never a free substring in a later turn.
        if not 5<=len(old)<=240:return None
        blocks=SequenceMatcher(None,old,new[:2*len(old)+3],autojunk=False).get_matching_blocks()[:-1]
        if not blocks:return None
        last=blocks[-1]
        if last.a+last.size<len(old)-1:return None
        # Live may use digits where ASR spelled the operands in Chinese.
        # An identical beginning AND a matching end can locate the tail
        # without converting numbers or touching the actual transcript.
        digits=(len(blocks)>1 and old[:3]==new[:3] and last.size>=3 and
                bool(re.search(r"\d",old+new[:last.b])))
        brief_address=last.size>=3 and max(last.a,last.b)<=2
        if not (digits or brief_address) and sum(b.size for b in blocks)<.76*len(old):return None
        cut=last.b+last.size
        if last.a+last.size<len(old) and new[cut:cut+1] in ("啦","了","啊","呀","呢"):
            cut+=1
    if cut>=len(new):return ""
    index=next(match.start() for i,match in enumerate(re.finditer(r"\w",line)) if i==cut)
    return line[index:]


class Listener:
    def __init__(self,call):
        self.call=call
        self.queue=asyncio.Queue(maxsize=100)
        self.frames=0
        self.open={}
        self.closed=deque(maxlen=48)
        self.last_final=0.
        self.last_preview=None
        self.offered=None
        self.error=""
        self.running=True
        self.ready=False

    def feed(self,pcm):
        if self.running:
            try:
                self.queue.put_nowait(pcm)
            except asyncio.QueueFull:
                self.running=False
                self.error="识别音频积压"

    def evidence(self,start,end):
        # One hypothesis, never a fact about the speaker. A two-syllable
        # exclamation cannot outweigh a long, differently inflected phrase.
        rows=[]
        for r in self.closed:
            overlap=min(r["end"],end)-max(r["start"],start)
            if r["emotion"] and overlap>max(75,.45*min(end-start,r["end"]-r["start"])):
                rows.append(r)
        if not rows:
            return {}
        weights={}
        for r in rows:
            overlap=min(r["end"],end)-max(r["start"],start)
            weight=min(overlap,3500)*(1 if len(hearing.compact(r["line"]))>=3 else .35)
            weights[r["emotion"]]=weight+weights.get(r["emotion"],0.)
        winner=max(weights,key=weights.get)
        mixed=weights[winner]<sum(weights.values())*.68
        weak=sum(weights.values())<640 or all(len(hearing.compact(r["line"]))<3 for r in rows)
        result={"听感":winner if not mixed else "有变化","依据":"片段短，存疑" if weak else "语声线索，未确认"}
        if mixed or len(rows)>1 and winner!=rows[-1]["emotion"] and len(rows[-1]["line"])>3:
            result["前后"]=[r["emotion"] for i,r in enumerate(rows)
                           if not i or r["emotion"]!=rows[i-1]["emotion"]][:3]
        return result

    async def event(self,event):
        if not isinstance(event,dict):return
        kind=event.get("type","")
        ident=event.get("item_id")
        if not isinstance(kind,str) or not isinstance(ident,str) or not 1<=len(ident)<=160:
            return
        call=self.call
        if any(r["id"]==ident for r in self.closed):return
        if kind=="input_audio_buffer.speech_started":
            if ident in self.open:return
            if len(self.open)>=16:self.open.pop(next(iter(self.open)))
            self.open[ident]={"start":time_ms(event.get("audio_start_ms"),call.ms),"end":0}
            return
        if kind=="input_audio_buffer.speech_stopped":
            if ident in self.open:
                self.open[ident]["end"]=time_ms(event.get("audio_end_ms"),call.ms)
            return
        if not kind.startswith(PREFIX):return
        if kind==PREFIX+"failed":
            self.open.pop(ident,None)
            return
        if kind not in (PREFIX+"text",PREFIX+"completed"):return
        final=kind==PREFIX+"completed"
        # An orphan final has no reliable time. Guessing its position would
        # let stale or duplicated speech become a fresh user message.
        row=self.open.get(ident)
        if not row:return
        if final:self.open.pop(ident,None)
        head=event.get("transcript" if final else "text","")
        tail="" if final else event.get("stash","")
        if not isinstance(head,str) or not isinstance(tail,str):return
        line=(head+tail).strip()
        if not line or len(line)>1200 or credential_in_chat(line):return
        start=row["start"]
        end=row.get("end") or call.ms
        if end<=start or end>call.ms+PAD_MS:return
        if final:
            if any(r["start"]==start and r["end"]==end for r in self.closed):return
            words=hearing.compact(line)
            stable=bool(row["end"] and row.get("prefix")==words)
            self.closed.append(dict(id=ident,start=start,end=end,line=line,stable=stable,
                                    emotion=LABELS.get(str(event.get("emotion")),"")))
            if len(self.closed)>1 and self.closed[-2]["start"]>start:
                self.closed=deque(sorted(self.closed,key=lambda r:r["start"]),maxlen=self.closed.maxlen)
            self.last_final=time.monotonic()
        if end<=call.last_end+80 or start<call.last_end-PAD_MS:return
        if (ident,line)!=self.last_preview:
            self.last_preview=ident,line
            await call.browser.send_json(dict(type="partial",value=line))
        # Stash is revisable. It can soften playback, never be submitted as a
        # user utterance. A sustained overlap also needs local acoustic evidence.
        if interject(line) and (final or (call.talking and (interject(head) or
                end-start>380 and (len(hearing.compact(line))>=3 or row.get("prefix")==hearing.compact(line))))):
            await call.consider_yield(line,start,partial=not final)
        row["prefix"]=hearing.compact(line)

    def align_primary(self,value,start,end):
        """Reconcile a late Live sentence with an earlier final ASR fallback."""
        c=self.call
        if c.pending and c.secondary and start<c.end-100 and end>c.start:
            # Before dispatch Live can still replace the pending transcription
            # in full, even with a different spelling of the same name.
            if start<=c.start+PAD_MS and end>=c.end-200:
                return value,c.start,max(c.end,end)
            if end<=c.end+PAD_MS:return None
        if self.offered:
            first,last,prior=self.offered
            if last==c.secondary_end and start<last-100 and end>first:
                if end<=last:return None
                extra=_suffix(prior,value)
                # A delayed Live question can have a slightly longer VAD tail
                # and a different wording. Only collapse it when the first
                # two thirds are the same audio and nobody has spoken again.
                same_audio=(abs(start-first)<=PAD_MS and 3*(last-max(first,start))>=2*(end-min(first,start))
                            and c.started<=last and not self.open and self.closed[-1]["end"]<=last)
                if extra:
                    # A short difference at the tail can be punctuation, a
                    # different final particle or a real correction.
                    word=hearing.compact(extra)
                    if end<=last+PAD_MS and len(word)<2 and not interject(extra):return None
                    if same_audio and word in ("呀","啊","呢","吗","嘛","啦","吧"):return None
                    return extra,last,end
                if extra=="" or end<=last+PAD_MS:return None
                if (same_audio and prior.endswith(("？","?")) and value.endswith(("？","?"))
                        and not re.search(r"[。！？!?]",value[:-1])
                        and len(hearing.compact(value))<=len(hearing.compact(prior))):
                    return None
                # A later primary may combine only the last ASR item with
                # a new sentence, dropping the earlier items in this turn.
                trailing=""
                for row in reversed(self.closed):
                    if row["start"]<first:break
                    if row["end"]>last:continue
                    trailing=row["line"]+trailing
                    words=hearing.compact(trailing)
                    if (len(words)>=3 and hearing.compact(value).endswith(words)
                            and last-max(first,start)>.75*(end-start)):
                        return None
                    if abs(row["start"]-start)<=PAD_MS or len(words)>=3:
                        tail=_suffix(trailing,value)
                        if tail is not None:return (tail,last,end) if tail else None
        return value,start,end

    def _new_rows(self):
        c=self.call
        end=c.end if c.pending else c.last_end
        prior=c.pending or next((text for _,finish,text in reversed(c.recent) if finish==end),"")
        for row in self.closed:
            if row["end"]<=end+80:continue
            if row["start"]<end-PAD_MS:
                # A single final ASR item may span the end of a shorter Live
                # fragment. Never put the already heard prefix in history twice.
                tail=_suffix(prior,row["line"])
                if tail:
                    yield dict(row,start=end,line=tail,stable=False)
            elif not (row["start"]<end-100 and row["end"]<=end+PAD_MS and
                      hearing.compact(prior).endswith(hearing.compact(row["line"]))):
                yield row

    def wait_for_final(self,now):
        """Allow a confirmed continuation to join an incomplete Live clause.

        An open observer must never delay a complete sentence indefinitely.
        """
        c=self.call
        if not self.ready or not self.running or not c.pending:return False
        # The mic can restart between a fast ASR offer and the next watch
        # tick, before the remote speech_started event arrives.
        if c.secondary and c.started>c.end and now-self.last_final<.52:return True
        elapsed=now-c.last_input
        incomplete=bool(UNFINISHED.search(c.pending))
        # Live sometimes adds a period inside one thought. If the local mic
        # restarted at that boundary, let a matching ASR continuation finish.
        # Neither local noise alone nor an unanswered question extends the wait.
        resumed=(c.pending.endswith(("。",".")) and c.end-PAD_MS<=c.started<=c.end+420
                 and (c.talking or now<c.resumed))
        limit=4.25 if incomplete else 2.4 if resumed else .68
        if elapsed>limit:return False
        if any(c.end-PAD_MS<=r["start"]<=c.end+420 for r in self.open.values()):
            return True
        return next(self._new_rows(),None) is not None

    def completed(self,now):
        # Live normally supplies the coherent sentence. If it stalls, use
        # only final, non-overlapping ASR spans after the voice has settled.
        c=self.call
        elapsed=now-self.last_final
        if (not self.ready or not self.running or c.talking or elapsed<.18
                or any(0<=c.ms-r["start"]<12000 for r in self.open.values())):
            return
        rows=[]
        for row in self._new_rows():
            # Keep separate remarks separate if the event loop drains a
            # burst of recognition results. This matches LiveInput's split.
            if rows and row["start"]>rows[-1]["end"]+1100:break
            rows.append(row)
        if not rows:return
        last=rows[-1]
        quiet=c.ms-last["end"]
        if elapsed<.52 or quiet<410:
            # The ASR has already waited for server VAD. Only shorten the
            # additional Live merge window for a stable, final, single question.
            # Never race a correction, a second phrase or a floor handoff.
            line=last["line"]
            if (quiet<300 or len(rows)!=1 or c.pending or c.started>last["end"]
                    or c.brain.speaking or c.inertia or not last["stable"] or not last["emotion"]
                    or not line.endswith(("？","?")) or len(hearing.compact(line))<4
                    or re.search(r"[\d…=×÷+]|乘以|除以|减去|加上|等一下|我想想|不对|我是说",line)):
                return
        text="".join(r["line"].rstrip("。") for r in rows[:-1])+rows[-1]["line"]
        start,end=rows[0]["start"],rows[-1]["end"]
        shared=bool(c.pending and start<=c.end+1100)
        self.offered=(c.start if shared else start,end,(c.pending if shared else "")+text)
        return {"delta":text,"start_ms":start,"end_ms":end,"secondary":True}

    async def run(self,key):
        def decode(raw):
            event=json.loads(raw)
            if not isinstance(event,dict):raise ValueError("invalid event")
            if event.get("type")=="error":
                # Provider messages may contain request text. Only a short
                # diagnostic code is safe to put into the room status.
                problem=event.get("error")
                code=str(problem.get("code","")) if isinstance(problem,dict) else ""
                if re.fullmatch(r"[\w.\-]{1,48}",code) and not code.lower().startswith("sk-"):
                    self.error=code
                else:self.error="识别服务返回错误"
                raise ValueError("recognition")
            return event
        async def handle(ws):
            async def send(kind,**data):
                await ws.send(json.dumps(dict(type=kind,event_id=uuid.uuid4().hex,**data)))
            await send("session.update",session=dict(modalities=["text"],input_audio_format="pcm",sample_rate=16000,
                       turn_detection=dict(type="server_vad",threshold=.26,silence_duration_ms=460)))
            async with asyncio.timeout(6):
                while True:
                    if decode(await ws.recv()).get("type")=="session.updated":break
            if not self.running:return
            self.ready=True
            await self.call.browser.send_json(dict(type="perception",active=True,model=MODEL))
            async def upload():
                while self.running:
                    packets=[await self.queue.get() for _ in range(4)]
                    async with asyncio.timeout(2):
                        await send("input_audio_buffer.append",audio=base64.b64encode(b"".join(packets)).decode("ascii"))
                    self.frames+=4
            async def download():
                async for raw in ws:
                    await self.event(decode(raw))
            tasks=[asyncio.create_task(job()) for job in (upload,download)]
            try:
                done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                for task in done:task.result()
            finally:
                for task in tasks:task.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
                try:await asyncio.wait_for(send("session.finish"),.25)
                except (TimeoutError,OSError,WebSocketException):pass
        try:
            async with connect(URL,additional_headers={"Authorization":"Bearer "+key},open_timeout=5,
                               close_timeout=.5,max_size=2**20) as ws:
                await handle(ws)
        except InvalidStatus as exc:
            self.error=f"HTTP {exc.response.status_code}"
        except (OSError,TimeoutError,WebSocketException,ValueError,KeyError,TypeError) as exc:
            self.error=self.error or type(exc).__name__
        finally:
            self.running=self.ready=False
        await self.call.browser.send_json(dict(type="perception",active=False,
              message="语气识别暂不可用（"+(self.error or "连接关闭")+"），仍用 4.0 听写和声音节奏。"))

def inflection(samples,baseline):
    """Relative pitch only, voiced 40ms windows. No saved reference voice."""
    import numpy as np
    if len(samples)<4800:return {}
    hop=max(480,(len(samples)-640)//180)
    frames=np.lib.stride_tricks.sliding_window_view(samples,640)[::hop]
    frames=frames-frames.mean(axis=1,keepdims=True)
    power=np.mean(frames**2,axis=1)
    active=frames[power>max(.000002,float(power.max())*.008)]
    if len(active)<8:return {}
    # Tapering penalises very long lags. Do not give perceptual meaning to
    # an absolute frequency or to an isolated Mandarin lexical tone.
    ac=np.fft.irfft(abs(np.fft.rfft(active*np.hanning(640),n=1280))**2,n=1280)
    lag=np.argmax(ac[:,39:202],axis=1)+39
    voiced=ac[np.arange(len(active)),lag]>ac[:,0]*.42
    if voiced.sum()<8 or voiced.mean()<.26:return {}
    scale=12*np.log2(16000/lag[voiced])
    center=float(np.median(scale))
    result={"音高起伏半音":round(float(np.quantile(scale,.85)-np.quantile(scale,.15)),1)}
    if len(scale)>=20:
        span=len(scale)//3
        result["后段音高变化半音"]=round(float(np.median(scale[-span:])-np.median(scale[:span])),1)
        if len(baseline)>=2:
            result["与本次通话前几句相比半音"]=round(center-float(np.median(baseline)),1)
        baseline.append(center)
    return result
