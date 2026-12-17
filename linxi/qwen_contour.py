"""Fine movement around Qwen's own performance, on the playback clock.

One streaming pass. No additional audio request, sentence buffer or insertion.
The voice provider sets the lexical tones and tempo. The word arcs vanish
with zero slope at both ends, so playback and interrupted-prefix marks stay put.
"""
import math
import re

import numpy as np

from . import intonation, voice


class Contour:
    def __init__(self,request,text,mood,offset):
        self.rate=voice.RATE
        self.level=min(1.,request.strength*request.intensity*(1-.55*request.reserved))
        self.mood=mood
        self.text=text
        self.offset=offset
        self.spoken=0
        self.pos=0
        self.past=np.zeros(128,dtype=np.float64)
        color=request.color if request.mood==mood else ""
        self.plan=intonation.phrase(text,request.accent-offset,request.accent_width,color)
        self.firm=color in ("严肃","认真","郑重","坚定") or mood=="生气"
        self.edge=color in ("反讽","打趣","不服","反问","得意")
        self.sleep=0 if mood in ("害怕","慌张","生气","惊讶") else max(request.drowsiness,float(mood=="疲倦")*.8)
        alarm=max(0,min(1,request.nuance.get("alarm",0.)))
        quiver={"慌张":1.,"害怕":.87,"不安":.46,"担心":.28,"难过":.32,"生气":.20}.get(mood,.04)
        if request.blend:
            quiver=max(quiver,.54*max(request.blend.get(k,0) for k in ("害怕","慌张")))
        self.tremor=max(quiver,.65*alarm)*self.level**1.35
        self.tempo=1.2 if mood in ("慌张","生气","欣喜") else .74 if self.sleep else 1.
        self.hold=request.hold-offset
        self.phase=(sum(ord(c) for c in text[:9])%79)/79*math.tau

    def process(self,packet):
        if not self.level or len(packet)<4:return packet
        raw=np.frombuffer(packet,dtype="<i2")
        n=raw.size
        x=np.arange(n,dtype=np.float64)
        t=(self.pos+x)/self.rate
        # Breathing accents and light irregular vibrato. Depth is bounded in
        # seconds. The short history is input only and never delays a packet.
        phi=self.phase
        beat=t*math.tau*self.tempo
        arc=np.sin(beat+.43*np.sin(beat*.79+phi))
        fade=1-np.exp(-t*28)
        shake=np.sin(beat*5.18+.6*np.sin(beat*1.71+phi)+.24*np.sin(beat*.51))
        depth=(.68+.24*np.cos(beat*1.3+phi)+.08*arc)*self.tremor
        delay=self.rate*fade*(.00148*depth*(1+shake)+.00034*self.level*(1-arc))
        db=fade*(depth*1.55*shake+self.level*(.62*arc+.25*np.sin(beat*2.2+phi)))
        if self.sleep:
            db-=self.level*self.sleep*(.5+1.6*(1.-np.exp(-t*1.16)))
        marks=getattr(packet,"marks",())
        left=0
        for boundary,token in marks:
            stop=token-self.offset
            if not left<boundary<=n or not self.spoken<stop<=len(self.text):continue
            start=self.spoken
            self.spoken=stop
            length=boundary-left
            span=slice(left,boundary)
            left=boundary
            if length<.075*self.rate:continue
            # We can move within this measured word. Never speculate about
            # unmarked speech or stretch an unverified character into the next one.
            word=self.text[start:stop]
            if not voice.WORD.search(word):continue
            terminal=re.search(r"^[^\w\u3400-\u9fff]*",self.text[stop:])[0]
            end=not self.text[stop:].strip("。？?！!…，,、；; “”—")
            query=any(p in word+terminal for p in "?？") or end and self.plan.form in ("echo","check","call")
            stressed=self.plan.start>=0 and self.plan.start<stop and self.plan.stop>start
            shape=(x[span]-span.start)/length
            centre=np.sin(math.pi*shape)**2
            rise,gain=.0035*math.sin(start*1.89+phi),.36*math.sin(start*2.714+phi)
            if stressed:
                rise=-.016 if self.edge else -.011
                gain+=2.9 if self.firm else 2.35
            if start<=self.hold<stop:
                rise+=.009
            if query:
                rise+=-.008 if self.plan.form=="retort" else .019 if self.plan.form in ("echo","call") else .012
                gain+=.83 if self.plan.form!="wh" else .17
            elif end or "。" in word+terminal:
                rise-=.007+.004*self.sleep
                gain-=.88+1.33*self.sleep
            # Local interpolation is monotone and pinned at both ends.
            delay[span]+=centre*(min(length,self.rate*.33)*max(-.019,min(.021,rise))*self.level)
            db[span]+=centre*self.level*gain
        self.pos+=n
        source=np.concatenate((self.past,raw))
        warped=np.interp(x+len(self.past)-delay,np.arange(len(source)),source)
        self.past=source[-128:].copy()
        warped*=10**(np.clip(db,-5.,4.2)/20.)
        # Leave the linear region untouched; ease unusually loud peaks in.
        high=np.abs(warped)>28500
        if np.any(high):
            clip=warped[high]
            warped[high]=np.sign(clip)*(28500+4210*np.tanh((np.abs(clip)-28500)/4210))
        return voice.TimedPCM(np.rint(warped).astype("<i2").tobytes(),marks)
