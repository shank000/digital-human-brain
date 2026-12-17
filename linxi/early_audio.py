"""Overlap cloud synthesis with the tail of a MAX decision. No unapproved audio leaves the server."""
import asyncio
from contextlib import aclosing
import re
import time

from . import dialogue, rapport, voice
from .cloud import CloudError


class Take:
    """One short-lived raw take. The normal prosody pipeline consumes it once."""
    def __init__(self,api,text,speaker):
        self.text=text
        self.speaker=speaker
        self.action=None
        self.pcm=asyncio.Queue(maxsize=8)
        self.start=time.monotonic()
        self.task=asyncio.create_task(self._synthesise(api))
        # A browser can close after fetching headers but before pulling any PCM.
        self.abandoned=asyncio.get_running_loop().call_later(20,self.task.cancel)

    async def _synthesise(self,api):
        try:
            async with aclosing(voice.speaking(api,self.text,self.speaker)) as source:
                async for frame in source:
                    await self.pcm.put(frame)
            await self.pcm.put(None)
        except CloudError as exc:
            await self.pcm.put(exc)
        except Exception as exc:
            await self.pcm.put(CloudError("提前合成失败（"+type(exc).__name__+"）。"))

    async def speech(self,text,which):
        if (text,which)!=(self.text,self.speaker):
            raise CloudError("声音与本轮对白不符。")
        self.abandoned.cancel()
        if self.task.cancelled():
            raise CloudError("已撤回这段预备声音。")
        try:
            while True:
                frame=await self.pcm.get()
                if frame is None:return
                if isinstance(frame,CloudError):raise frame
                yield frame
        finally:
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)


class EarlyAudio:
    def __init__(self,b):
        self.b=b
        self.speakers={}
        self.qwen_clients=set()
        self.qwen=None
        self.current=self.timeout=None
        self.overlap_ms=0

    def clear(self,*,keep_handshake=False):
        # A call may already have opened a blank TTS channel during VAD.
        # Never transfer a previous action or its audio across turns.
        if self.qwen and self.qwen.prepared and (not keep_handshake or self.qwen.prepared.action is not None):
            self.qwen.discard()
        if self.timeout:self.timeout.cancel()
        if self.current:
            self.current.abandoned.cancel()
            self.current.task.cancel()
        self.current=self.timeout=None

    def warm_opening(self):
        # At most one unclaimed handshake. No draft or voice data crosses it.
        if self.qwen and self.qwen_clients and not self.speakers:
            active=self.qwen.prepared
            if active is None or active.expiry.cancelled():
                self.qwen.anticipate()

    def bind_opening(self,action):
        if self.qwen and self.qwen.prepared and not self.qwen.prepared.action:
            self.qwen.prepared.action=action

    def offer(self):
        b=self.b
        if not (b.thinking is asyncio.current_task() and b.harness.official and b.s["retain"]
                and b.correspondence.route=="room" and not b.correspondence.on_phone
                and not b.attention.holding and not b.s["quiet"]):
            return
        if self.qwen and self.qwen_clients and not self.speakers:
            generation=b.generation
            def connect_once(line):
                if (b.generation==generation and b.thinking is asyncio.current_task()
                        and self.qwen_clients and b.s["retain"] and not b.s["quiet"] and not b.attention.holding
                        and isinstance(line,str) and line.strip()):
                    self.warm_opening()
            return connect_once
        speakers=set(self.speakers.values())
        if len(speakers)!=1:return
        speaker=speakers.pop()
        gen=b.generation
        self.clear()
        self.overlap_ms=0
        def stage(line):
            if (gen!=b.generation or b.thinking is not asyncio.current_task() or speaker not in self.speakers.values()
                    or not b.s["retain"] or b.s["quiet"] or not isinstance(line,str) or not 5<=len(line)<=220
                    or re.search(r"[<>\x00-\x1f]|https?://|密码|验证码",line) or dialogue.spoken_words(line)!=line
                    or rapport.wording(line) or dialogue.offers_alternatives(line)):
                return
            self.current=Take(b.model.api,voice.spoken_form(line),speaker)
            self.timeout=asyncio.get_running_loop().call_later(16,self.clear)
        return stage

    def bind(self,action,text,delivery):
        if self.qwen and self.qwen.prepared:self.qwen.prepared.action=action
        take=self.current
        if not take:return
        if (take.text!=voice.spoken_form(text) or delivery.get("beat")
                or voice.marked_opening(text,delivery.get("rhythm"))):
            self.clear()
        else:
            take.action=action

    def claim(self,request):
        take=self.current
        if not (take and take.action and take.action==self.b.speaking==request.speech_action
                and request.voice_id==take.speaker and request.beat is None
                and not voice.marked_opening(request.text,request.rhythm)
                and voice.spoken_form(request.text)==take.text):
            return
        self.timeout.cancel()
        self.current=self.timeout=None
        self.overlap_ms=round((time.monotonic()-take.start)*1000)
        return take
