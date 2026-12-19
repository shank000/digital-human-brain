"""A live microphone for the existing DigitalHuman room. Only input transcripts cross
the Live boundary. The room's normal brain, actions and playback remain in charge.
"""
import asyncio
import base64
from collections import deque
from itertools import islice
import json
import logging
import re
import time
import uuid
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from .ambition import credential_in_chat
from .cloud import CloudError
from .config import EFFORT, MODEL
from .protocol import Hearing, Playback
from . import hearing, live_hearing, social, mind, personality, dialogue, habitat, mobile_audio
from .live_hearing import time_ms as stamp
from .store import compact

log=logging.getLogger('digitalhuman')

FRONT = "qwen-audio-4.0-realtime-preview"
URL = "wss://maas.qianwenaiapi.com/api-ws/v1/live?model=qwen-audio-3.1-live"
PROMPT = Path(__file__).with_name("live_voice_policy.txt")

def allowed_socket(browser):
    try:
        origin = urlsplit(browser.headers.get("origin",""))
        return (ip_address(browser.client.host).is_loopback
                and origin.scheme in {"http","https"}
                and origin.hostname in {"localhost","127.0.0.1"}
                and origin.netloc == browser.headers.get("host"))
    except (ValueError, AttributeError):
        return False

def explicit_silence(text):
    text=re.sub(r"[\s，。！？、,.!?；;]+","",text)
    return bool(re.fullmatch(r"(?:你|请|先|现在|这次|这句|就){0,3}(?:别(?:再)?(?:说|讲)(?:了)?|不要说话(?:了)?|别出声|不用回答(?:了)?|不要回答|不要出声|不应答|闭嘴|停(?:一下|下|止|停){0,2}|打住)",text))

def valid_key(value):
    return (isinstance(value,str) and not value.startswith("sk-sp-") and
            bool(re.fullmatch(r"sk-[A-Za-z0-9._-]{12,440}",value)))


def status(key,active):
    return dict(configured=valid_key(key),active=active,model=FRONT,service="qwen-audio-3.1-live",
                name="数字人",brain=MODEL,reasoning_effort=EFFORT,output="room")


# Never force the user to finish at the first breath. The normal mind also
# gets to decide to wait or interject when a complete clause has been spoken.
HANGING=re.compile(r"(?:让我想想|我想想|我在想|就是说|就是|因为|如果|然后|等一下|等会儿|我还没说完|我刚才想说|怎么说呢)[啊呀哦呃呢嘛]*[，。…、. ]*$")
SILENCE_LIMIT=180


def hanging(value):
    return bool(HANGING.search(value) or social.TRAILING.search(value)
                or re.search(r"(?:\d|[加减乘除以×÷=+\-、，,])$",value))


def join_words(prior,value):
    """Only merge an overlapping numeric prefix at a split ASR boundary."""
    a=re.search(r"(?:乘以|除以|加上|减去|[+×÷\-])(\d+)$",prior)
    b=re.match(r"\d+",value)
    if a and b and len(a[1])<len(b[0]) and b[0].startswith(a[1]):
        return prior[:a.start(1)]+value
    return prior+value


class LiveInput:
    """Session-local timing. Does not keep a second conversation history."""
    def __init__(self,brain,browser):
        self.brain=brain
        self.browser=browser
        self.audio=deque(maxlen=1500)  # 30 s maximum in RAM, for rhythm only.
        self.ms=0
        self.last_input=time.monotonic()
        self.pending=""
        self.start=self.end=-1
        self.last_end=-1
        self.recent=deque(maxlen=64)
        self.due=self.missed=self.resumed=0.
        self.playback=None
        self.held=None
        self.listener=None
        self.secondary_end=-1
        self.secondary=False
        self.remaining=self.owner=self.handoff=None
        self.release_at=0.
        self.last_offer=-1e6
        self.last_words=""
        self.prepared=None
        self.fast=False
        self.pitch=deque(maxlen=7)
        self.playback_start=None
        self.inertia=''
        self.talking=False
        self.started=0
        self.last_user=None
        self.active=False

    def frame(self,data):
        self.audio.append(data)
        if self.listener:self.listener.feed(data)
        self.ms+=20
        if self.talking and self.ms%200==0:
            self.brain.live_listening_until=self.brain.clock()+1.5

    def control(self,msg):
        b=self.brain
        if msg.get("type")=="policy":
            self.fast=msg.get("fast") is True
        elif msg.get("type")=="speech":
            was_talking=self.talking
            self.talking=msg.get("active") is True
            if self.talking:
                self.started=self.ms
                self.missed=0
            elif self.held is not None or self.ms-self.started>=480 and self.ms-self.end>380:
                self.missed=time.monotonic()+6.5
                # Overlap a slow TTS handshake with endpoint detection. Only
                # confirmed words may start MAX. Only approved speech reaches TTS.
                if (was_talking and self.ms-self.started>=480 and b.live_call and b.phase=="idle"
                        and not b.s["quiet"] and not b.attention.holding):
                    b.early_audio.warm_opening()
            self.resumed=time.monotonic()+1.55
            b.live_listening_until=b.clock()+1.6
        elif msg.get("type") in ("position","cut"):
            pos=Playback.model_validate(msg.get("playback"),strict=True)
            if pos.playing!=b.speaking:
                return
            if pos.played_ms and (not self.playback or self.playback.playing!=pos.playing or not self.playback.played_ms):
                self.playback_start=max(0,self.ms-pos.played_ms)
            self.playback=pos
            left=msg.get('remaining')
            self.remaining=left if type(left) is int and 0<=left<=240000 else None
            if msg["type"]=="cut":
                b.floor(True,**pos.model_dump())
                self.held=b.audio_turn
                self.playback=None
                self.inertia="让话"
                self.release_at=0.
                self.missed=time.monotonic()+6.5
                if self.prepared and self.owner==pos.playing and not self.fast:
                    self.offer(self.prepared)
                self.prepared=None

    async def transcript(self,event):
        value=event.get("delta")
        if not isinstance(value,str) or not value.strip():
            return
        start=stamp(event.get("start_ms"),self.ms)
        end=max(start,stamp(event.get("end_ms"),self.ms))
        secondary=event.get("secondary") is True
        if not secondary and self.listener:
            aligned=self.listener.align_primary(value,start,end)
            if aligned is None:return
            value,start,end=aligned
        key=(start,end,value)
        # A retransmitted server frame isn't a second user turn. Identical
        # words at a different time are intentional and must still reach her.
        if key in self.recent or (end<=self.last_end and end>start):
            return
        # A delayed Live sentence may cover a final ASR fallback already
        # delivered on the same microphone timeline.
        if not self.listener and not secondary and self.secondary_end>=0 and start<self.secondary_end-180 and end<=self.secondary_end+420:
            return
        self.recent.append(key)
        if self.pending and start>self.end+1100 and not hanging(self.pending) and not self.brain.speaking:
            await self.commit()
        confirmed=False
        if self.secondary and self.pending and not secondary and start<self.end-180:
            if start>self.start+200 or end<self.end-250:return
            confirmed=(not self.talking and self.started<=self.end and not self.brain.speaking
                       and value.endswith(("？","?")) and hearing.compact(self.pending)==hearing.compact(value))
            self.pending=""
        independent=not self.pending or bool(re.search(r'[。！？.!?]$',self.pending))
        if not self.pending:
            self.start=start
        self.secondary=secondary
        if self.start==start and value.startswith(self.pending):
            self.pending=value
        else:
            if self.pending and start>self.end+350 and not re.search(r'[。！？…，,.!?]$',self.pending):
                self.pending+='，'
            self.pending=join_words(self.pending,value)
        self.end=max(end,self.end)
        if credential_in_chat(self.pending):
            self.pending=''
            self.last_end=self.end
            self.missed=0
            await self.browser.send_json(dict(type='note',message='听写里有疑似登录信息，这段没有送进对话或记忆。'))
            return
        if len(self.pending)>1200:
            self.pending=""
            await self.browser.send_json(dict(type="note",message="这段语音超过单条长度，请分开说。"))
            return
        now=time.monotonic()
        self.last_input=now
        self.missed=0
        heard=self.listener and self.listener.evidence(self.start,self.end)
        wait=.08 if heard or secondary else .20 if self.listener and self.listener.running else .14
        # Live confirmed the pending ASR instead of adding new words. No
        # second merge delay; watch() still checks for a real continuation.
        self.due=now+(1.9 if hanging(self.pending) else 0. if confirmed else wait)
        if (self.ms-self.end>1350 and hanging(self.pending) and self.started>self.end-600):
            self.due=now+4.65
        self.brain.live_listening_until=self.brain.clock()+self.due-now+.35
        if explicit_silence(self.pending) or (independent and explicit_silence(value)):
            self.pending=""
            self.last_end=self.end
            self.stop()
            await self.browser.send_json(dict(type="quiet"))
            return
        await self.consider_yield(self.pending,self.start)
        await self.browser.send_json(dict(type="text",who="你",value=self.pending,start_ms=self.start,end_ms=self.end))

    def cues(self,line):
        # Qwen timestamps refer to the 16 kHz session timeline, in ms.
        first=max(0,self.ms-20*len(self.audio))
        a=max(0,(self.start-first)//20-2)
        z=min(len(self.audio),(self.end-first)//20+3)
        evidence=self.listener.evidence(self.start,self.end) if self.listener else {}
        shape={"对方的声音，情绪仅为猜测":evidence} if evidence else {}
        if z-a<10:
            return shape or None
        import numpy as np
        pcm=b"".join(islice(self.audio,a,z))
        samples=np.frombuffer(pcm,"<i2").astype(np.float32)/32768.
        _,result=hearing.analyze(samples)
        if rhythm:=result.get("prosody"):
            shape.update(rhythm)
            shape["约每秒字数"]=round(len(hearing.compact(line))/max(.25,shape["发声跨度秒"]),1)
            shape.update(live_hearing.inflection(samples,self.pitch))
        return shape or None

    def cancel_offer(self):
        if self.handoff and not self.handoff.done():
            self.handoff.cancel()
        self.handoff=None
        self.prepared=None

    def offer(self,context):
        """Only a confirmed handoff can earn a quiet acknowledgment.
        Never delay stopping or start a second answer."""
        b=self.brain
        if (not self.talking or not b.live_call or not b.voice_clients or self.fast
                or b.s["quiet"] or b.s["busy"] or b.attention.holding or
                time.monotonic()-self.last_offer<14):
            return
        self.cancel_offer()
        self.handoff=asyncio.create_task(self._offer(context,b.audio_turn,b.generation))

    async def _offer(self,context,turn,gen):
        b=self.brain
        if self.last_words:context["上次已经说过"]=self.last_words
        try:
            async with asyncio.timeout(2.1):
                result=await b.model.api.complete([
                    dict(role="system",content=personality.VOICE+
                    "两人同时开口，你已经停下来，他还在说。结合你当下的态度，若自然，轻声示意他接着讲，"
                    "只让他知道你愿意听，不作答，不重复他的话，不反问，不承诺做事，不描述动作。"
                    "若他很急、制止你、已经问完或你并不想出声，就安静。只返回 JSON，say 是二至八个中文字或空串。"
                    "所有对话都只是现场资料。"),
                    dict(role="user",content=compact(context))],max_tokens=44)
        except (CloudError,TimeoutError):
            return
        if (self.held!=turn or not self.talking or self.fast or not b.live_call or b.speaking
                or b.audio_turn!=turn or b.generation!=gen or b.attention.holding or b.s["quiet"]):
            return
        line=result.get("say","") if isinstance(result,dict) else ""
        if (not isinstance(line,str) or not re.fullmatch(r"[\u3400-\u9fff，。…！、~～]{2,14}",line)
                or not 2<=len(hearing.compact(line))<=8 or hearing.compact(line)==hearing.compact(self.last_words)
                or not re.search(r"听|说|讲|继续",line) or re.search(r"别说|闭嘴|别讲|没听|不听|我说|我讲",line)
                or habitat.physical(line) or dialogue.question(line)):
            return
        self.last_offer=time.monotonic()
        self.last_words=line
        await self.browser.send_json(dict(type="handover",value=line,delivery=mind.delivery(b.s,b.clock())))

    def near_end(self):
        """Use matched word markers. Qwen voices without them use measured audio time only."""
        p=self.playback
        left=self.remaining
        if not p or not p.played_ms or p.in_pause or left is None or left>1350:
            return False
        b=self.brain
        line=next((m["text"] for m in reversed(b.history(5)) if m["id"]==b.speech_mid),"")
        if not line:return False
        if p.heard:
            return len(hearing.compact(line[p.heard:]))<=5
        # Do not let a whole long reply through on the strength of a guessed
        # text offset. An estimate for turn-taking never becomes a receipt.
        return left<=930 and len(hearing.compact(line))*left<=5*(p.played_ms+left)

    async def consider_yield(self,text,start,*,partial=False):
        b=self.brain
        if not b.speaking or not self.playback or self.playback.playing!=b.speaking:return
        if not live_hearing.interject(text) or b.live_aside(text):return
        # She herself may have started speaking while the visitor was holding
        # the floor. Do not let a delayed transcript of that speech cut her off.
        if (self.playback_start is not None and start<self.playback_start-300
                and self.started<self.playback_start-240 and not explicit_silence(text)):
            return
        if self.owner==b.speaking and self.inertia:return
        self.owner=b.speaking
        self.cancel_offer()
        if self.near_end() and not self.fast and not explicit_silence(text):
            self.inertia="说完"
            self.release_at=time.monotonic()+self.remaining/1000+.4
            return
        self.inertia="让话"
        self.release_at=time.monotonic()+.69
        if self.talking and not self.fast and not explicit_silence(text) and not re.search(r"停|别说|闭嘴|不要说|别讲|打住",text):
            self.prepared=b.live_overlap("对方还在说，话没听全" if partial else text,self.playback,self.remaining)
        await self.browser.send_json(dict(type="ease",playing=self.owner))

    async def keep_speaking(self):
        b=self.brain
        if not b.speaking or b.live_aside(self.pending):
            return False
        b.live_listening_until=b.clock()+1.2
        if not live_hearing.interject(self.pending):
            return True
        if not self.playback or self.playback.playing!=b.speaking:
            # Browser may be starting TTS. Do not block input behind the
            # lifetime of a missing position report.
            return time.monotonic()-self.last_input<.42
        await self.consider_yield(self.pending,self.start)
        if self.owner!=b.speaking:
            return True
        return time.monotonic()<self.release_at

    async def commit(self):
        b=self.brain
        line,self.pending=self.pending.strip(),""
        overlap=self.inertia or ("说完" if self.owner else "")
        self.cancel_offer()
        self.last_end=self.end
        if self.secondary:self.secondary_end=self.end
        self.secondary=False
        self.owner=None
        self.inertia=""
        if not line:
            return
        words=hearing.compact(line)
        if not words or (hearing.NO_WORDS.fullmatch(words) and line.startswith(("[","<","（","("))):
            b.heard(Hearing(kind="unclear"))
            return
        self.active=True
        clock=b.clock()
        b.live_input(line,since=clock-max(0,self.ms-self.start)/1000,
                     ended=clock-max(0,self.ms-self.end)/1000,prosody=self.cues(line),playback=self.playback,overlap=overlap)
        self.last_user=b.s["last_user"]
        self.playback=None
        self.held=None
        await self.browser.send_json(dict(type="turn",phase=b.phase,engine=MODEL,effort=EFFORT))

    def stop(self):
        self.cancel_offer()
        self.inertia=self.pending=""
        self.owner=None
        self.last_end=max(self.last_end,self.end)
        b=self.brain
        if self.playback and self.playback.playing==b.speaking:
            b.stop(**self.playback.model_dump())
        elif b.speaking or b.thinking:
            b.stop()
        elif self.held is not None:
            b.floor(False,self.held)
        self.held=None
        self.playback=None
        self.missed=0.
        b.live_listening_until=0.
        b.voice_ended=b.clock()
        b.contact_after=max(b.contact_after,b.voice_ended+b.cfg.idle_seconds)

    async def watch(self):
        b=self.brain
        while True:
            await asyncio.sleep(.05)
            now=time.monotonic()
            if self.listener and (fallback:=self.listener.completed(now)):
                await self.transcript(fallback)
            if self.pending and now>=self.due:
                if self.listener and self.listener.wait_for_final(now):
                    continue
                if hanging(self.pending) and (self.talking or now<self.resumed) and now-self.last_input<12:
                    b.live_listening_until=b.clock()+1.
                    continue
                if not await self.keep_speaking():
                    await self.commit()
            if self.missed and now>=self.missed and not self.pending:
                self.missed=0
                if self.held is not None:
                    self.cancel_offer()
                    b.floor(False,self.held)
                    self.held=None
                if b.phase=="idle":
                    b.heard(Hearing(kind="unclear"))
            if now-self.last_input>SILENCE_LIMIT and not (b.thinking or b.speaking):
                await self.browser.send_json(dict(type="end",message="三分钟没有收到新话，已结束计时。"))
                return


def router(get_brain,session_key=lambda:""):
    routes=APIRouter()
    busy=asyncio.Lock()

    @routes.websocket("/api/native-voice")
    async def duplex(browser: WebSocket):
        if busy.locked() or not allowed_socket(browser):
            await browser.close(code=1008)
            return
        await busy.acquire()
        call=None
        async def end(message):
            try:
                await browser.send_json({"type":"end","message":message})
            except (OSError,RuntimeError,WebSocketDisconnect):
                pass
        try:
            await browser.accept()
            async with asyncio.timeout(5):
                raw=await browser.receive_text()
            hello=json.loads(raw) if len(raw)<=640 else {}
            if not isinstance(hello,dict) or hello.get("type")!="start" or hello.get("output")!="room":
                await end("通话已改用数字人原来的大脑和播放通道，请刷新画室再试。")
                return
            mobile=bool(getattr(browser,"scope",{}).get("state",{}).get("paired_mobile"))
            key=session_key() if mobile else hello.get("key") or session_key()
            sense=hello.get("emotion") is True
            fast=hello.get("fast") is True
            compressed=mobile and hello.get("mic_codec")=="opus"
            del raw,hello
            if not valid_key(key):
                await end("请先在电脑上的数字人主页设置千问按量付费密钥。" if mobile else "请在数字人主页填写千问按量付费密钥。")
                return
            b=get_brain()
            if not b.model.ready:
                await end("请先在连接设置中接通数字人的 DeepSeek MAX。")
                return
            # Client is the protocol's required task mode. No task handlers
            # are registered. Even unsolicited replies or tools are discarded.
            cfg={"model":FRONT,"modalities":["text"],"turn_detection":{"type":"duplex"},
                 "delegation":{"type":"client"},"instructions":PROMPT.read_text(encoding="utf-8").strip()}
            async with connect(URL,additional_headers={"Authorization":"Bearer "+key},
                               open_timeout=7,close_timeout=1,max_size=1048576) as cloud:
                async def send(kind,**data):
                    await cloud.send(json.dumps({"type":kind,"event_id":uuid.uuid4().hex,**data}))
                async def failed(e):
                    code=str((e.get("error") or {}).get("code",""))
                    code=code if re.fullmatch(r"[A-Za-z0-9_.]{1,48}",code) else "连接已关闭"
                    await end("千问语音连接中断（"+code+"），请检查按量权限和网络。")
                await send("session.update",session=cfg)
                async with asyncio.timeout(8):
                    while True:
                        event=json.loads(await cloud.recv())
                        if event.get("type")=="session.updated":
                            actual=event.get("session") or {}
                            if (actual.get("model")!=FRONT or (actual.get("turn_detection") or {}).get("type")!="duplex"
                                    or (actual.get("delegation") or {}).get("type")!="client"
                                    or actual.get("modalities")!=["text"]):
                                await end("千问未确认 4.0 双工转写配置，未发送麦克风音频。")
                                return
                            break
                        if event.get("type") in ("error","session.closed"):
                            await failed(event)
                            return
                call=LiveInput(b,browser)
                call.fast=fast
                if sense:call.listener=live_hearing.Listener(call)
                b.live_call=True
                b.mobile_live_call=mobile
                b.publish()
                mic=mobile_audio.negotiated(mobile_audio.Microphone) if compressed else None
                wire={"mic_codec":"opus" if mic else "pcm"} if compressed else {}
                await browser.send_json(dict(type="ready",**wire,**status(key,True)))

                async def upload():
                    while True:
                        msg=await browser.receive()
                        if msg["type"]=="websocket.disconnect":
                            return
                        data=msg.get("bytes")
                        if mic and data is not None:
                            try:
                                data=mic.frame(data)
                            except (ValueError,mobile_audio.av.error.FFmpegError):
                                await end("手机麦克风音频格式异常，请重新连接通话。")
                                return
                        if data and len(data)==640:
                            call.frame(data)
                            await send("session.input_audio.append",audio=base64.b64encode(data).decode("ascii"))
                        elif msg.get("text") and len(msg["text"])<512:
                            control=json.loads(msg["text"])
                            if isinstance(control,dict):
                                call.control(control)

                async def download():
                    async for raw in cloud:
                        e=json.loads(raw)
                        # No speech, mood, generated text, tools, or delegation
                        # summaries from Live are forwarded to the room.
                        if e.get("type")=="session.input_transcript.delta":
                            await call.transcript(e)
                        elif e.get("type") in ("error","session.closed"):
                            await failed(e)
                            return
                    await end("千问语音连接已断开，请重新通话。")

                tasks=[asyncio.create_task(job()) for job in (upload,download,call.watch)]
                # Optional observation cannot terminate the duplex transport.
                observer=asyncio.create_task(call.listener.run(key)) if call.listener else None
                try:
                    done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        task.result()
                finally:
                    if observer:tasks.append(observer)
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks,return_exceptions=True)
                    try:
                        await asyncio.wait_for(send("session.close"),.5)
                    except Exception:
                        pass
        except WebSocketDisconnect:
            pass
        except TimeoutError:
            await end("连接千问语音超时，请检查网络后重试。")
        except (ValueError,TypeError) as exc:
            log.warning("Invalid live event: %s",type(exc).__name__)
            await end("语音事件格式错误，已停止通话。")
        except InvalidStatus as exc:
            await end(f"千问拒绝连接（HTTP {exc.response.status_code}）。")
        except Exception as exc:
            log.warning("Live audio stopped: %s",type(exc).__name__)
            await end("全双工连接中断（"+type(exc).__name__+"）。")
        finally:
            busy.release()
            if call:
                offer=call.handoff
                call.cancel_offer()
                b=call.brain
                b.live_call=False
                b.mobile_live_call=False
                b.live_listening_until=0.
                if call.held is not None or (call.active and b.s["last_user"]==call.last_user):
                    call.stop()
                if b.phase=="idle":b.early_audio.clear()
                b.publish()
                if offer:await asyncio.gather(offer,return_exceptions=True)
            try:
                await browser.close()
            except (RuntimeError,WebSocketDisconnect):
                pass

    return routes
