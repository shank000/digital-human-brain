"""A single writer for one persistent character. Inference never holds the event loop."""
import asyncio
import logging
import json
import re
import random
import time
from datetime import datetime

from . import engagement, adaptation, ambition, android, pursuit, browse, colloquial, company, practice, reflection, continuity, discovery, dialogue, disposition, enactment, experience, grounding, habitat, hearing, home, mind, melody, phone, rapport, routine, scores, social, song, threads, trends, world
from .living import Living, THINKING
from . import affect, growth, social_mind, library, voice, intonation, inclination, personality, departure, first_voice, navigation, early_audio
from .harness import Harness
from .style_review import StyleReview
from .pocket import Pocket
from . import creator, workshop
from .recognition import CloudRecognizer
from .vault import Vault
from .community import Correspondence
from .ambition import credential_in_chat
from .cloud import CloudError, Moderated
from .cognition import Cognition, context, careful, immediate_voice, shared_advice, short_topic
from .config import Config
from .language import (EVENT_NAMES, Fact, clean, describe, direct_mode, invitation, event_lesson, extract, fact_answer, lamp_request,
                       parse_task, personal_question, supports_detail)
from .protocol import Hearing, Observation, Receipt
from .semantic import Recall
from .store import Store, compact, terms
from .timing import COMMAND, revision, partial_task

log = logging.getLogger("linxi")
# Only a cosmetic pass on an already checked, answerable turn shares this
# first-response window. Never put the primary MAX decision on this timer.
STYLE_WINDOW = 5.0
STYLE_WAIT = 2.0
GOALS = {"listen": "听你说", "share": "想和你聊聊", "reflect": "整理心情",
         "observe": "观察环境", "rest": "安静陪伴"}
ACTIVITY = {"listen": "倾听", "share": "想分享", "reflect": "出神", "observe": "观察", "rest": "小憩"}
GESTURE = {"blink":"眨眼", "listen": "倾听", "nod": "点头", "smile": "微笑", "pause": "停顿",
           "tilt": "侧耳", "shake": "摇头", "look": "注视", "wave": "挥手",
           "offer": "摊掌", "heart": "手放心口", "bow": "欠身", "shrug": "耸肩","yawn":"打哈欠"}
DURATIONS = {"blink":.34,"wave":2.45,"offer":2.1,"heart":2.35,"bow":1.62,"shrug":1.3,"smile":1.85,"yawn":4.25}
SOCIAL_TURNS={company.VISIT:"beside","想找你聊聊":"contact",social.GREETING:"greeting","接着刚才的话":"followup","还在惦记":"revisit","问完又想到":"pursuit","等了好一会儿":"checkin","惦记对方刚说的事":"care","话说到一半":"gap"}
CONTINUE=re.compile(r"(?:[哦嗯啊好对行]+[，, ]*)?(?:请|没事[，, ]*)?(?:那你|你)?(?:接着说|继续(?:说|讲|刚才的)?|接着讲|往下说|说下去|讲下去|刚才说到哪(?:儿)?了|再[说讲]一遍|从头[说讲](?:一遍)?|再重复(?:一下|一遍)|我在听你说)(?:吧|呀|啊|呢|嘛)?")
BACKCHANNEL=re.compile(r"(?:嗯+|哦+|啊哈|是啊|对[啊呀]?|对对对?|我在听|我听着呢|你继续|你说|你接着说)")
LAMP = {"off": "关掉", "dim": "调暗", "bright": "调亮"}


class Brain:
    def __init__(self, cfg: Config, clock=time.time, model=None):
        self.cfg, self.clock = cfg, clock
        self.store = Store(cfg.db)
        self.vault=Vault(cfg.db)
        self.recall = Recall(self.store)
        self.experience=experience.Experience(self.store)
        self.concerns = social.Concerns(self.store)
        self.considering = None
        self.topic = ""
        self.proactive_kind = ""
        self.last_journal_attempt = 0
        self.used_episodes = []
        self.model = model or Cognition(cfg)
        self.appraised=None
        if isinstance(self.model,Cognition):
            self.model.on_appraisal=self._show_feeling
            self.model.on_murmur=self._murmur
        self.engaged = False
        self.attention = dialogue.Attention()
        self.missing = None
        self.s = self.store.get() or mind.initial(clock())
        with self.store.db:
            self.experience.restore(self.s,clock(),mind.signal)
            threads.prune(self.s,clock())
        self.impressions=[]
        self.unspoken={}
        self.s.setdefault("life",routine.initial(clock()))
        self.s.setdefault("routine_on",True)
        self.s.setdefault("phone",phone.initial())
        self.s.setdefault("phone_on",True)
        if "climate" not in self.s:
            world.set_sky(self.s,clock())
        self.reading_topic=""
        if self.s.get("activity") in ("翻手机","试写代码"):
            self.s.update(activity="安静陪伴",goal="听你说")
        self.prior_activity=""
        if self.s["life"]["mode"]!="awake" and clock()>=self.s["life"]["until"]:
            life=self.s["life"]
            self.experience.add(self.s,life["until"],life["mode"])
            self._end_day_activity(clock())
            self.s.update(activity="安静陪伴",goal="听你说")
        self.s["world"].pop("marker",None)
        self.s["world"].pop("motion",None)
        if self.s.get("target") in ("marker","motion"):
            self.s.update(target="user",focus="你")
        mind.settle(self.s, clock())
        self.s.update(last_activity=clock())
        engagement.resume(self.s,clock())
        self.living=Living(self)
        self.discovery=discovery.Discovery(self.store)
        if self.s["retain"]:
            with self.store.db:
                self.discovery.restore(self.s["phone"])
        self.android=android.AndroidPhone(self,not cfg.test_controls and cfg.db==Config.db)
        self.learning=adaptation.Learning(self)
        self.harness=Harness(self)
        self.correspondence=Correspondence(self)
        self.style_review=StyleReview(self)
        self.practice=practice.Practice(self)
        self.continuity=continuity.Continuity(self)
        self.pursuit=pursuit.Pursuit(self)
        self.workshop=workshop.Workshop(self)
        self.creator=creator.Creator(self)
        self.enactment=enactment.Actions(self)
        self.pocket=Pocket(self)
        self.recognizer=CloudRecognizer(self)
        self.revision = 0
        self.phase = "idle"
        self.thinking = None
        self.generation = 0
        self.listeners = set()
        self.voice_clients=set()
        self.live_call=False
        self.live_listening_until=0.
        self.caption_clients=set()
        self.screens = set()
        self.screen = None
        self.leisure=None
        self.company=company.Company(self)
        self.departure=departure.Departure(self)
        self.first_voice=first_voice.FirstVoice(self)
        self.early_audio=early_audio.EarlyAudio(self)
        if isinstance(self.model,Cognition):
            self.model.prepare_audio=self.early_audio.offer
            self.model.handoff=self.first_voice.handoff
            self.model.stream_beat=self.first_voice.stream_beat
        self.last_refresh = clock()
        self.last_tick = clock()
        self.boot_at=self.last_tick
        self.tick_fault=None
        self.held_task = None
        self.pending_stimulus = None
        self.awaiting_light = None
        self.speaking = None
        self.speaking_until = 0
        self.pause_cut=0
        self.last_air=-1e9
        self.air_take=""
        self.soft_yawn=None
        self.next_air=self.clock()+random.uniform(24,46)
        self.last_murmur=-1e9
        self.last_sound=""
        self.voice_ended = -1e9
        self.rhythm=social.Rhythm()
        self.floor_until = 0
        self.audio_turn = 0
        self.audio_event = None
        self.voice_context = None
        self.recent_cuts = []
        self.speech_mid = None
        self.last_song=None
        self.music=melody.Book(self.store)
        self.music_turn=None
        self.lesson_until=0.
        self.repair_count = 0
        self.last_repair = self.last_breath = -1e9
        self.breath_count = 0
        self.in_session = []
        self.temporary = {}
        self.temp_id = 0
        self.last_interrupted = None
        self.connected_at = None
        self.contact_tries=0
        self.contact_after=0
        self.contact_jitter=1.
        self.followup=None
        self.typing_until=0
        self.yawn_until=0.
        self.last_recall = []
        self.last_choice = ""
        self.last_trace = ""
        with self.store.db:
            self.store.save(self.s)

    def notice(self, kind, label):
        self.store.log(self.clock(), kind, label)
        self.last_trace = label

    def publish(self):
        self.revision += 1
        for pulse in self.listeners:
            pulse.set()

    def save(self):
        self.store.save(self.s)
        self.publish()

    def subscribe(self, *, screen=False):
        if not self.listeners:
            now=self.clock()
            self.connected_at = now
            self.next_air=now+random.uniform(23,48)
            self.contact_jitter=random.uniform(.80,1.22)
            self.s["last_activity"] = now
            # Only actual user input renews the conversation budget. A long
            # absence is handled identically with or without a reconnection.
            h=self.s["home"]
            if h["next_move"]>now+150:
                h["next_move"]=now+random.randint(35,90)
        event = asyncio.Event()
        self.listeners.add(event)
        if screen:
            self.screens.add(event)
        event.set()
        return event

    def unsubscribe(self, event):
        self.listeners.discard(event)
        self.voice_clients.discard(event)
        self.caption_clients.discard(event)
        self.early_audio.speakers.pop(event,None)
        self.early_audio.qwen_clients.discard(event)
        self.first_voice.hint_clients.discard(event)
        if not self.voice_clients:self.early_audio.clear()
        self.screens.discard(event)
        if not self.listeners:
            if not self.s["background"] and self.workshop.task:
                with self.store.db:
                    self.workshop.stop()
                    self.save()
            self.connected_at = None
            if self.enactment.plan and self.enactment.plan.phase=="准备":
                with self.store.db:
                    self.enactment.abort()
            self.continuity.clear()
            self.followup=None
            self.rhythm=social.Rhythm()
            affect.waiting(self.s)
            self.pending_stimulus = None
            if self.first_voice.action or not self.s["background"] and (self.phase in (*THINKING,"reading") or self.s["home"]["job"] or self.leisure or self.company.reader):
                with self.store.db:
                    self.interrupt("已离开页面，暂停后台活动",False,playback={} if self.first_voice.action else None)
                    self.save()

    def history(self, n=60):
        return (self.store.messages(n, self.s["session"]) + self.in_session)[-n:]

    def known_facts(self):
        """A private turn can shadow an older fact for this session only."""
        return [dict(item) for item in self.temporary.values()] + [
            row for row in self.store.memories() if row["slot"] not in self.temporary]

    def snapshot(self):
        now = self.clock()
        public = {**self.s, "mood": {k: round(v, 3) for k, v in self.s["mood"].items()}}
        public.pop("_affect",None)
        public.pop("_feelings",None)
        public.pop("_learned",None)
        psyche=mind.feelings(self.s,now)
        public.pop("_reserve",None)
        public.pop("_inclination",None)
        public.pop("_after_rest",None)
        public.pop("_concert",None)
        public.pop("_openings",None)
        public.pop("_affect_version",None)
        public.pop("_engagement",None)
        public["test_controls"]=self.cfg.test_controls
        public["home"]=self.living.snapshot(now)
        public["phone"] = {**phone.public(self.s["phone"],now),"reading":self.reading_topic,"screen":self.screen,
                           "desk":self.pocket.public(now),"android":self.android.public(),
                           "archive":self.discovery.summary() if self.s["retain"] else None}
        if self.screen and (self.leisure or self.company.reader):
            public["phone"]["held"]=True
            if self.leisure and self.screen.get("on_device") and self.android.allowed() and self.android.mode in navigation.PUBLIC:
                public["phone"]["reading_path"]=self.android.reading.public(self.leisure,now)
            public["phone"]["together"]=self.phase in ("thinking","speaking","initiating") or self.floor_until>now
        if self.phase=="reading" and self.screen and self.screen.get("app")!="document" and self.floor_until<=now:
            public.update(focus="手机屏幕",target="desk",goal="看手机上的内容" if not self.android.step else self.android.step)
        public["life"] = {**self.s["life"],**routine.needs(self.s["life"],now),"yawning":self.yawn_until>now and self.phase=="idle"}
        public["world"] = {k: v for k, v in self.s["world"].items() if not world.stale(v, k, now)}
        public["objects"] = {k: v for k, v in self.s.get("objects",{}).items() if v["visible"] and not world.stale(v, "object", now)}
        return dict(revision=self.revision, now=now, state=public, phase=self.phase,
                    clock_fault=self.tick_fault,personality=personality.public(psyche),
                    emotion=mind.outward(self.s,now,psyche),psyche=psyche,affect=experience.profile(self.s,now), goals=mind.goals(self.s, now, bool(self.store.due(now))),
                    model=self.model.info(), messages=self.history(), memories=self.store.memories(),
                    tasks=self.store.tasks(), actions=self.store.actions(), traces=self.store.traces(),
                    recall=self.last_recall, choice=self.last_choice, interrupted=bool(self.last_interrupted),
                    light_pending=self.awaiting_light is not None,
                    listening_melody=now<self.lesson_until,
                    playable=self.last_song['message'] if self.last_song else None,
                    harness=self.harness.public(),
                    retrieval=self.recall.status, episodes=self.used_episodes, concerns=self.concerns.pending(),
                    journal=self.store.journal(), attention={**self.attention.public(now),
                    "missing": ("时间" if self.missing.what else "事项")
                    if self.missing and now<=self.missing.until else ""})

    def record(self, role, text, source, *, aside=False):
        if self.s["retain"]:
            mid=self.store.append(self.clock(),self.s["session"],role,text,source)
            if role=="user" and aside:
                self.learning.waiting_ping(mid)
            if role=="user" and not aside:
                self.correspondence.on_phone=self.correspondence.route!="room"
                self.learning.begin(mid,text,self.clock(),source)
                self.style_review.correction(mid,text)
                self.continuity.begin(mid,text,self.clock())
                self.pursuit.supersede(text)
            if role=="user" and self.correspondence.on_phone:
                self.correspondence.add("wechat","来自你",episode=mid,status="received",medium=self.correspondence.route)
            return mid
        self.temp_id -= 1
        item = dict(id=self.temp_id, role=role, text=text, source=source, at=self.clock())
        self.in_session.append(item)
        self.in_session = self.in_session[-60:]
        return item["id"]

    def act(self, kind, **args):
        # No transcripts in the persisted action stream when private mode is on.
        if not self.s["retain"] and kind in ("speak","sing"):
            args["text"] = ""
        return self.store.act(self.clock(), kind, args)

    def face(self, target, gesture="listen"):
        now = self.clock()
        self.s.update(focus=world.FOCUS[target], target=target)
        self.act("gaze", **world.look(self.s, target, now))
        extra={"soft":self.soft_yawn} if gesture=="yawn" else {}
        motion=self.act("gesture", name=gesture, label=GESTURE[gesture], duration=DURATIONS.get(gesture,.95),**extra)
        self.act("expression", **mind.outward(self.s,now))
        return motion

    def acknowledge_by_gesture(self, ref, target, gesture):
        """Others see a visible response even when the transcript has no new words."""
        self.face(target,gesture)
        self.rhythm.finish(self.clock())
        self.unspoken[ref]=GESTURE[gesture]+"，看向"+world.FOCUS[target]
        if len(self.unspoken)>10:
            self.unspoken.pop(next(iter(self.unspoken)))

    def say(self, text, source="local", gesture="nod", target="user", proactive=False, *, feeling_at_start=None,stress="",linger="",score=None,track="",pause_before="",resume="",rhythm="",color="",force=None,pause_kind="",deliberate=False,rests=()):
        now = self.clock()
        if source != "invitation" and self.s.get("project", {}).get("stage") == "等答复":
            self.s.pop("project")
        self.followup=None
        motion=self.face(target, gesture)
        mid = self.record("assistant", text, source)
        if not proactive and self.correspondence.route!="room" and self.correspondence.route_reply(mid,source):
            return mid
        self.s.update(last_spoke=now,last_activity=now)
        if proactive:
            self.s["last_self"]=now
        feeling=mind.delivery(self.s,now,feeling_at_start)
        if not score:
            marked=bool(stress and len(stress)<=6 and text.count(stress)==1)
            line=intonation.phrase(text,text.index(stress) if marked else -1,len(stress) if marked else 0,color)
            if line.start>=0:
                feeling.update(accent=line.start,accent_width=line.stop-line.start)
            if line.form in ("echo","call","check","wh","retort"):
                feeling["inquiry"]=line.form
        if linger and text.count(linger)==1 and not score:
            feeling["hold"]=text.index(linger)+len(linger)-1
        if not score and self.learning.permitted():
            style=self.learning.policy(now)
            if style.pace:
                feeling["pace"]=1.+.052*style.pace
            if style.warmth:
                feeling["expression_gain"]=1.+.13*style.warmth
            if source in ("model","attitude","grounded","reading") and not proactive:
                growth.shade(self.harness,feeling,now)
        color=voice.prosody.TONES.get(color,color)
        if color in voice.prosody.COLOR:
            feeling["color"]=color
        if not score:
            mind.intonation(feeling,color,force)
        if not score and rests:
            feeling["rests"]=sorted({text.index(k)+len(k) for k in rests if 1<=len(k)<=12 and text.count(k)==1})[:3]
        if rhythm in voice.prosody.PATTERNS:
            feeling["rhythm"]=rhythm
        self.pause_cut=0
        if not score and (beat:=voice.thought(text,pause_before,resume,feeling,kind=pause_kind,deliberate=deliberate)):
            feeling["beat"]=beat
            self.pause_cut=beat["cut"]
        self.speech_mid = mid
        self.speaking = self.act("sing" if score else "speak", message=mid, text=text, tone=feeling["tone"],
                                 delivery=feeling,proactive=proactive,source=source,gesture_id=motion,
                                 **({"notes":score,"track":track} if score else {}))
        if not score:
            self.departure.bind_rest(self.speaking,text,source,now)
        if source=="opening":
            self.early_audio.bind_opening(self.speaking)
        else:
            self.early_audio.bind(self.speaking,text,feeling)
        # A streamed opening may be the entire reply. A verified continuation
        # replaces this receipt in the same learning row, never in another turn.
        self.learning.dispatched(mid,self.speaking,"sing" if score else "speak",proactive)
        if not proactive and source in ("song_ready","model","attitude","grounded","reading"):
            self.enactment.after_speech(self.speaking,now)
            self.continuity.dispatched(mid,self.speaking,"sing" if score else "speak",track)
        if score:
            self.last_song=dict(message=mid,notes=score,track=track,delivery=feeling,action=self.speaking)
            self.s.update(activity="准备清唱",goal="把旋律唱出来")
        self.speaking_until = now + (75 if score else min(175,max(22,.85*len(text)+15))+feeling.get("beat",{}).get("seconds",0)) if self.listeners else now+5
        self.phase = "speaking"
        self.last_choice = "履行约定" if source == "task" else "主动说话" if proactive else "回应"
        if score:
            self.last_choice="准备清唱"
        self.notice("action", self.last_choice + " · " + GESTURE[gesture])
        return mid

    def _source(self,mid,source):
        """The renderer confirms what was performed. Never change the original words."""
        if mid>0:
            self.store.db.execute("UPDATE episode SET source=? WHERE id=? AND role='assistant' AND active=1",(source,mid))
        else:
            for row in self.in_session:
                if row["id"]==mid:
                    row["source"]=source

    def repertoire(self):
        return song.catalogue(self.music.entries(self.s["retain"]))

    def _singing(self):
        return bool(self.speaking and self.last_song and self.last_song["action"]==self.speaking)

    def _song_result(self,status):
        mid=self.last_song["message"]
        source={"done":"song_done","interrupted":"song_cut","failed":"song_failed","deferred":"song_wait"}[status]
        self._source(mid,source)
        self.last_choice=song.CUES[source]
        self.s.update(activity="安静陪伴",goal="听你说")
        self.notice("outcome" if status=="done" else "failure" if status=="failed" else "restraint",self.last_choice)

    def replay(self,mid):
        """A manual play retries the identical score. It creates no new chat turn."""
        if (not self.last_song or self.last_song["message"]!=mid or self.phase!="idle"
                or self.clock()<self.floor_until or self.attention.holding):
            return False
        row=next((r for r in self.history(1) if r["id"]==mid and r["source"] in song.CUES),None)
        if not row:
            return False
        with self.store.db:
            self.followup=None
            self._source(mid,"song_ready")
            self.speech_mid=mid
            self.speaking=self.act("sing",message=mid,text=row["text"],tone=self.last_song["delivery"]["tone"],
                delivery=self.last_song["delivery"],proactive=False,source="song_ready",notes=self.last_song["notes"],track=self.last_song["track"])
            self.last_song["action"]=self.speaking
            self.last_song.pop("rendered",None)
            self.last_song.pop("position",None)
            self.last_song.pop("offset",None)
            self.speaking_until=self.clock()+65
            self.phase="speaking"
            self.s.update(last_activity=self.clock(),activity="准备清唱",goal="把旋律唱出来")
            self.save()
        return True

    def _cut_line(self,played_ms=0,heard=0,in_pause=False,displayed=0):
        """Trim only the active utterance. Time alone never establishes which words were spoken."""
        mid=self.speech_mid
        row=next((m for m in reversed(self.history(5)) if m["id"]==mid and m["role"]=="assistant"),None)
        if not row or row["source"]=="interrupted":
            return None
        text=row["text"]
        cut=self.pause_cut if in_pause and self.pause_cut else heard
        # Displayed characters do not imply elapsed audio or an acoustic overlap.
        if not played_ms:cut=displayed
        cut=cut if 0<cut<len(text) else 0
        prefix=text[:cut].rstrip()
        self.store.cut_speech(mid,self.speaking,prefix)
        if mid<0:
            row.update(source="interrupted",text=prefix)
        if self.s["last_topic"]==text:
            self.s["last_topic"]=""
        self.followup=None
        self.rhythm.waiting=None
        self.pocket.pending=None
        return dict(id=mid,role="assistant",source="interrupted",at=self.clock(),prefix=prefix,remaining=text[cut:])

    def interrupt(self, reason="你打断了我", keep=True, *, listen_first=False, playback=None,keep_phone=False,keep_handshake=False):
        """Invalidate the turn before cancelling I/O. A late completion cannot speak."""
        self.style_review.pause()
        self.first_voice.cancel()
        self.early_audio.clear(keep_handshake=keep_handshake)
        self.early_audio.overlap_ms=0
        self.departure.clear()
        self.first_voice.status=""
        if keep_phone:
            self.company.detach()
        if not (listen_first and self.phase=="idle" and self.enactment.plan and not self.enactment.plan.action
                or keep_phone and self.company.reader and self.enactment.plan and self.enactment.plan.op=="phone"):
            self.enactment.abort()
        self.living.pause(self.clock())
        self.continuity.reviewing=0
        self.continuity.pending=None
        self.discovery.pending=None
        self.pocket.selected=None
        if self.speaking:
            self.pocket.pending=None
        self.followup=None
        self.rhythm.waiting=None
        self.yawn_until=0.
        had_turn = bool(self.thinking or self.speaking or not keep_phone and (self.leisure or self.company.reader))
        if not keep_phone and (self.leisure or self.company.reader):
            self._put_down(self.clock())
        if self.thinking:
            if self.phase=="reading" and not keep_phone:
                self.reading_topic=""
                self.screen=None
                self.notice("restraint","放下手机，未保存未完成的阅读")
            self.generation += 1
            self.thinking.cancel()
            self.thinking = None
            self.considering = None
        if had_turn:
            if self.speaking:
                if self._singing():
                    self.last_interrupted=dict(id=self.speech_mid,source="song_cut",at=self.clock()) if keep else None
                elif playback is not None or self.voice_clients:
                    item=self._cut_line(**(playback or {}))
                    self.last_interrupted=item if keep else None
                else:
                    self.last_interrupted=None
                self.store.ack(self.speaking, "interrupted", "")
                self.learning.outcome(self.speaking,"interrupted")
                self.continuity.outcome(self.speaking,"interrupted",self.clock())
                if self._singing():
                    self._song_result("interrupted")
            self.speaking = None
            self.act("stop", reason=reason)
            self.notice("interrupt", reason)
            self.s.update(goal="听你说", activity="倾听")
            self.phase = "idle"
        self.pending_stimulus = None
        return had_turn

    def composing(self):
        """A typing signal contains no draft, and cannot cancel an explicit task or audio turn."""
        self.typing_until=self.clock()+7
        self.style_review.pause()
        if self.phase=="initiating" or self.continuity.reviewing and self.thinking:
            with self.store.db:
                self.interrupt("对方正在输入，收住想说的话",False,keep_phone=self.company.stay(self.clock()))
                self.save()

    def stop(self,*,playing=None,played_ms=0,in_pause=False,heard=0,displayed=0):
        with self.store.db:
            if playing is not None and playing!=self.speaking:
                return False
            self.audio_turn += 1
            self.floor_until = 0
            self.audio_event=None
            active=self.workshop.task is not None and playing is None
            if active:self.workshop.stop()
            stopped = self.interrupt(playback=dict(played_ms=played_ms,heard=heard,in_pause=in_pause,displayed=displayed) if playing else {})
            self.rhythm.noticed=None
            affect.waiting(self.s)
            self.s["last_activity"] = self.clock()
            self.save()
        return stopped or active

    def floor(self, active, turn=None, *, playing=None, played_ms=0, in_pause=False,heard=0,displayed=0):
        """One mic turn may cover several utterances while cloud ASR is pending."""
        with self.store.db:
            now=self.clock()
            if turn is not None:
                if turn!=self.audio_turn or now>=self.floor_until:
                    return
                if active:
                    self.floor_until=now+48
                    return
            self.audio_turn+=1
            self.floor_until=now+48 if active else 0
            self.audio_event={"at":now,"cues":[]} if active else None
            if active:
                matched=playing is not None and playing==self.speaking
                singing=self._singing()
                if singing and matched and played_ms>0:
                    self.last_song["position"]=played_ms+self.last_song.get("offset",0)
                position=dict(played_ms=played_ms,heard=heard,in_pause=in_pause,displayed=displayed) if matched else {}
                self.interrupt("你开始说话了",listen_first=True,playback=position,keep_phone=self.company.stay(now))
                if matched and not singing and in_pause and self.pause_cut and played_ms>0:
                    self.audio_event["during_pause"]=True
                    self.notice("sense","停顿时听到新一句，收住未说的后半句")
                    self.face("user","listen")
                elif matched and played_ms>0:
                    self.recent_cuts=[at for at in self.recent_cuts if 0<=now-at<90]
                    count=1+len(self.recent_cuts)
                    cue="alarm" if count==1 else "impatient" if count==2 else "limit"
                    mind.react(self.s,cue,now,.94)
                    self.audio_event["overlap"]={"开口相撞前林汐已播放毫秒":played_ms,
                        "近期第几次":count,"林汐一瞬间的反应":mind.emotion(self.s,now)["name"]}
                    if self.last_interrupted and (prefix:=self.last_interrupted.get("prefix")):
                        self.audio_event["overlap"]["估计播到这里，听清与否未知"]=prefix[-90:]
                    self.s.update(activity="话说到一半，停下来听",goal="听清你在意的事")
                    self.last_choice="说到一半停住"
                    self.notice("sense",f"说到一半听到你开口 · 已播放约 {played_ms/1000:.1f} 秒")
                    self.face("user","tilt" if count==1 else "pause")
                else:
                    self.face("user","listen")
            self.s["last_activity"]=now
            self.save()

    def live_aside(self,text):
        return bool((self.thinking or self.speaking) and not re.search(r"[？?]",text)
                    and (BACKCHANNEL.fullmatch(clean(text)) or disposition.aside(text)))

    def live_overlap(self,text,playback,remaining):
        """Capture only the live room and recent exchange for a MAX floor decision."""
        now=self.clock()
        view=mind.feelings(self.s,now)
        history=self.history(6)
        line=next((m["text"] for m in reversed(history) if m["id"]==self.speech_mid),"")
        return {"当前正在说":line[:360],"已经播到":line[:playback.heard][-60:],
                "剩余毫秒，未知为null":remaining,"新听见":text,
                "前几句话":[["你" if m["role"]=="assistant" else "对方",m["text"][-95:]]
                       for m in history if m["id"]!=self.speech_mid and 0<=now-m["at"]<240 and not threads.SENSITIVE.search(m["text"])][-3:],
                "心情":affect.guidance(view),"近来有几回被打断":sum(0<=now-t<90 for t in self.recent_cuts)}

    def live_input(self, text, *, since, ended=None, prosody=None, playback=None, overlap=""):
        """Attach live audio evidence to the same Utterance used by /api/say.

        Simply opening a mic or detecting energy never cancels a turn. Only
        a confirmed interruption may shorten the previous playback record.
        """
        from .protocol import Utterance
        now=self.clock()
        self.live_listening_until=0.
        text=re.sub(r"^(?:小)?(?:灵犀|林夕|林溪|灵溪|零曦|零汐|零七|零柒)(?=[，,。！？\s]|你好|在吗|我刚|你明|我想|你觉得)", "林汐", text)
        event=Utterance(text=text,modality="speech",playback=playback)
        if self.live_aside(text):
            # A listener's backchannel cannot cancel an action or a pending answer.
            return self.user(event) if disposition.aside(text) else False
        if playback and playback.playing==self.speaking and playback.played_ms:
            self.floor(True,**playback.model_dump())
        if not self.audio_event or self.floor_until<=now:
            self.audio_event={"at":min(now,since),"cues":[]}
            self.floor_until=now+1
        if ended is not None:
            self.audio_event.update(at=min(since,now),ended=min(now,ended))
        if overlap in ("说完","重申","让话"):
            self.audio_event["inertia"]=overlap
        if prosody:
            self.acoustic(self.audio_turn,0,{"kind":"speech","prosody":prosody})
        return self.user(event)

    def acoustic(self, turn, part, result, *, group=None):
        if self.audio_event is None or turn!=self.audio_turn or self.clock()>=self.floor_until:
            return
        if group is not None:
            if result.get("kind") in ("unclear","faint"):
                self.audio_event["unsure"]=(group,part)
            elif result.get("kind")=="speech" and "unsure" in self.audio_event:
                previous,idx=self.audio_event["unsure"]
                if previous==group and idx<part:
                    self.audio_event["recovered"]=True
        if result.get("kind")=="speech" and result.get("prosody"):
            cues=self.audio_event["cues"]
            key=part if group is None else group
            if any(g==key and p>part for g,p,_ in cues):
                return
            cues=[c for c in cues if c[0]!=key]+[(key,part,result["prosody"])]
            self.audio_event["cues"]=sorted(cues,key=lambda item:item[0])[-3:]

    def _respond_to_breath(self, now, written=False):
        preference=next((m for m in self.known_facts() if m["slot"]=="style:breath"),None)
        if preference:
            self.last_recall=[preference["id"]]
            if "不追问" in preference["value"]:
                self.last_breath=now
                self.face("user","listen")
                self.last_choice="按约定，安静陪着你"
                self.notice("restraint",self.last_choice)
                return
        active = self.attention.public(now)["stance"]=="倾听"
        sensitive = self.s["last_cue"] in ("loss","strain","hurt") and now-self.s["cue_at"] < 240
        self.last_breath = now
        self.breath_count += 1
        # Mild concern is Linxi's reaction. Don't assign a mood to the speaker.
        mind.appraise(self.s, "strain", now, .32)
        if not self.first_voice.listen("breath",self.breath_count-1,written=written,active=active,sensitive=sensitive):
            reply=hearing.response("breath",self.breath_count-1,listening=active,sensitive=sensitive)
            self.say(reply, "hearing", "listen" if active else "tilt")
        self.last_choice = "轻声确认 · 不揣测原因"

    def heard(self, event):
        """Nonverbal evidence is never a user transcript. Late audio cannot seize a new turn."""
        now = self.clock()
        if event.turn is not None and (event.turn!=self.audio_turn or now>=self.floor_until):
            return False
        with self.store.db:
            if not self.store.once(event.id,now):
                return False
            self.audio_turn += 1
            self.floor_until = 0
            self.audio_event=None
            kind = event.kind
            if self.phase!="idle" or self.s["presence"]!="here" or kind=="silent" and event.mode=="continuous":
                return False
            self.engaged = True
            self.pending_stimulus = None
            if self.s["life"]["mode"]=="sleep" and kind in ("sound","breath"):
                return False
            self._wake(now)
            self.s.update(last_activity=now,activity="侧耳听",goal="听你说")
            label = {"breath":"听到像呼气的声音，不确定含义","sound":"听到短促的动静",
                     "silent":"没有收到声音","faint":"声音很轻，没有听清","unclear":"听到声音，没辨出话"}[kind]
            self.notice("sense",label)
            if (event.turn is not None and event.mode=="continuous" and kind in ("unclear","faint")
                    and not self.s["quiet"] and not self.s["busy"]):
                self.practice.record("hearing",False,used=event.hearing_trial)
            hush = self.attention.holding or mind.silence_reason(self.s,now,task=True)
            if kind=="breath":
                hush = hush or now-self.last_breath<55 or not self.s["initiative"]
            elif now-self.last_repair>60:
                self.repair_count=0
            elif event.mode=="continuous":
                hush = hush or now-self.last_repair<4 or self.repair_count>=3
            if hush or kind=="sound":
                self.face("user","tilt" if kind!="breath" else "listen")
                self.last_choice="安静听着" if self.attention.holding else "留意声音"
            elif kind=="breath":
                self._respond_to_breath(now)
            else:
                if not self.first_voice.listen(kind,self.repair_count):
                    self.say(hearing.response(kind,self.repair_count),"clarify","tilt")
                self.last_repair=now
                self.repair_count+=1
                self.last_choice="没听清 · 请你重说"
            self.save()
            return True

    def feedback(self, event):
        with self.store.db:
            if self.store.once(event.id, self.clock()):
                mind.learn(self.s, event.rating)
                self.notice("learn", {"like": "更愿意主动聊聊", "less": "减少主动搭话", "shorter": "说得简短些",
                                      "warmer": "语气更温暖", "reset": "恢复起初的表达习惯"}[event.rating])
                self.save()

    def add_task(self, event):
        with self.store.db:
            if not self.store.once(event.id, self.clock()):
                return None
            now = self.clock()
            tid = self.store.task(now, event.text, now + event.after if event.after else None, event.when)
            self.notice("task", "记下一项约定")
            self.save()
            return tid

    def cancel_task(self, tid):
        with self.store.db:
            result = self.store.set_task(tid, self.clock(), "cancelled")
            if result:
                self.notice("task", "取消一项约定")
                self.save()
        return result

    def reset_session(self, clear=False):
        with self.store.db:
            self.interrupt("开启新对话", keep=False)
            self.company.clear()
            self.last_interrupted = self.awaiting_light = None
            self.audio_turn += 1
            self.floor_until = self.repair_count = self.breath_count = 0
            self.last_repair = self.last_breath = -1e9
            self.in_session.clear()
            self.impressions.clear()
            self.unspoken.clear()
            self.audio_event=self.voice_context=None
            self.recent_cuts.clear()
            self.last_song=self.appraised=None
            self.music.temporary.clear()
            self.music_turn=None
            self.lesson_until=0.
            self.harness.clear()
            self.style_review.clear()
            self.s.pop("_learned",None)
            self.learning.clear()
            self.practice.invalidate()
            self.continuity.clear()
            self.enactment.clear()
            self.workshop.stop()
            self.android.clear()
            self.pocket.clear()
            self.correspondence.reset()
            self.rhythm=social.Rhythm()
            affect.waiting(self.s)
            self.s.pop('_inclination',None)
            self.s.pop('_after_rest',None)
            self.s.pop('_concert',None)
            self.s.pop("exchange",None)
            self.s.pop("eased_at",None)
            self.contact_tries=0
            self.contact_after=0
            if self.s["last_cue"] in ("limit","impatient","puzzled"):
                self.s.update(last_cue="neutral",cue_at=self.clock())
                self.s.pop("response",None)
            self.attention = dialogue.Attention()
            self.missing = None
            self.temporary.clear()
            self.last_recall = []
            self.used_episodes = []
            self.last_choice = ""
            self.topic = ""
            self.considering = None
            if clear:
                self.vault.invalidate()
                self.store.clear_personal()
                self.discovery.invalidate()
                self.s = mind.initial(self.clock())
                self.s.update(life=routine.initial(self.clock()),routine_on=True,phone=phone.initial(),phone_on=True)
                self.living.restore()
            else:
                if self.s.get("project", {}).get("stage") == "等答复":
                    self.s.pop("project")
                self.s.update(session=self.s["session"]+1, last_activity=self.clock(),
                              goal="听你说", activity="安静陪伴")
                self.notice("session", "新对话开始，保留长期记忆与约定")
            self.save()

    def forget(self, mid):
        with self.store.db:
            item = self.store.forget(mid)
            if not item:
                return False
            self.vault.invalidate()
            self.interrupt("忘记这条记忆", keep=False)
            self.s["_openings"]=[]
            self.impressions.clear()
            self.unspoken.clear()
            self.audio_event=self.voice_context=None
            self.recent_cuts.clear()
            self.last_song=self.appraised=None
            self.music.temporary.clear()
            self.music_turn=None
            self.lesson_until=0.
            self.harness.clear()
            self.style_review.clear()
            self.s.pop("_learned",None)
            self.learning.clear()
            self.practice.invalidate()
            self.continuity.clear()
            self.enactment.clear()
            self.workshop.stop()
            self.pocket.forget(item["value"])
            self.correspondence.reset()
            self.rhythm=social.Rhythm()
            self.s.pop('_inclination',None)
            self.s.pop('_after_rest',None)
            self.s.pop('_concert',None)
            self.experience.refresh(self.s,self.clock())
            self.attention = dialogue.Attention()
            self.missing = None
            if item["slot"] == "name":
                self.s["name"] = ""
            self.last_interrupted = None
            self.s["last_topic"] = ""
            self.last_recall = []
            self.used_episodes = []
            self.in_session = [e for e in self.in_session if item["value"] not in e["text"]]
            self.temporary = {k: r for k, r in self.temporary.items() if item["value"] not in r["value"]}
            self.notice("memory", "删除这条记忆和包含该内容的记录")
            self.save()
            return True

    def settings(self, settings):
        with self.store.db:
            values = settings.model_dump(exclude_none=True)
            if "retain" in values and values["retain"] != self.s["retain"]:
                self.reset_session()
                self.s.pop("_engagement",None)
            if "name" in values:
                if values["name"]:
                    self.store.memorize(self.clock(), "称呼", "name", values["name"], "手动设置", 0, 1)
                else:
                    for row in self.store.memories():
                        if row["slot"] == "name":
                            self.forget(row["id"])
            if values.get("initiative") is False:
                self.style_review.pause()
            if any(values.get(k) is False for k in ("phone_on","initiative","living_on","routine_on","retain")):
                self.s.pop("_after_rest",None)
            if any(values.get(k) is False for k in ("phone_on","initiative","living_on")) or values.get("quiet") or values.get("busy"):
                self.enactment.abort()
                self.workshop.stop()
                if self.departure.resume:
                    self.interrupt("先放下原来的打算",False)
            if values.get("phone_on") is False:
                self.android.clear()
                if self.phase in ("reading","studying"):
                    self.interrupt("暂停手机阅读",False)
            if (values.get("living_on") is False or values.get("background") is False and not self.listeners):
                if self.phase in THINKING or self.s["home"]["job"] or (not self.listeners and self.phase=="reading"):
                    self.interrupt("暂停自主活动",False)
            if values.get("initiative") is False and (self.phase in ("initiating", "writing", "reading",*THINKING) or self.s["home"]["job"]):
                self.interrupt("暂停自主发言", False)
            if values.get("initiative") is False or values.get("retain") is False:
                self.rhythm=social.Rhythm()
                self.s.pop("project", None)
                self.s.pop("_inclination",None)
                self.s.pop("_concert",None)
                self.followup=None
                self.s["_openings"]=[]
            if values.get("routine_on") is False:
                self._wake(self.clock(),stop_meal=True)
            self.s.update(values)
            if "retain" in values:
                self.practice.invalidate()
            if (self.leisure or self.company.reader) and not self.company.valid(self.clock()):
                if self.phase=="reading" or self.phase=="initiating":
                    self.interrupt("暂停手机阅读",False)
                else:
                    self._put_down(self.clock())
            self.experience.refresh(self.s,self.clock())
            self.notice("setting", "相处设置已更新")
            self.save()

    def _lamp(self, value, announce=True):
        outcome = world.predict(self.s, "lamp", value)
        if not outcome["feasible"] and self.awaiting_light is None:
            if announce:
                self.say("嗯，" + outcome["reason"] + "。", target="lamp")
            else:
                self.notice("plan", outcome["reason"])
            return
        if self.awaiting_light:
            self.store.ack(self.awaiting_light[0], "interrupted", "replaced")
        action_id = self.act("lamp", value=value, scope="virtual")
        self.awaiting_light = (action_id, value, self.clock())
        self.notice("plan", outcome["reason"])
        if announce:
            self.say(f"好，我把这里的台灯{LAMP[value]}。", target="lamp")
        elif self.phase == "idle":
            self.face("lamp", "look")

    def _habit(self, trigger, now):
        """A learned rule reacts once to an edge. It never interrupts the user."""
        rule = next((m for m in self.known_facts() if m["slot"] == "event:" + trigger), None)
        if not rule:
            return False
        reason = mind.silence_reason(self.s, now, task=True)
        if reason or self.awaiting_light or not self.listeners:
            self.notice("restraint", "环境习惯暂不执行 · " + (reason or "灯光忙碌或执行端离线"))
            return False
        value = lamp_request(rule["value"])
        if not value:
            return False
        self.last_recall = [rule["id"]]
        self.last_choice = "按已学的习惯调灯"
        self.pending_stimulus = None
        self.notice("learn", EVENT_NAMES[trigger] + " · " + rule["value"])
        self._lamp(value, announce=False)
        return True

    def acknowledge(self, receipt: Receipt):
        singing=self._singing() and receipt.action_id==self.speaking
        if receipt.status=="deferred" and not singing:
            return False
        # An older client can ACK an unfamiliar action without playing it.
        # A sung episode needs both rendered audio and an explicit playback end.
        if singing and receipt.status=="done" and not (self.last_song.get("rendered") and receipt.detail=="audio-ended"):
            return False
        with self.store.db:
            if not self.store.ack(receipt.action_id, receipt.status, receipt.detail):
                return False
            now = self.clock()
            if self.awaiting_light and receipt.action_id == self.awaiting_light[0]:
                _, value, _ = self.awaiting_light
                self.awaiting_light = None
                if receipt.status == "done":
                    world.observe(self.s, Observation(kind="light", value=value, source="room"), now)
                    mind.appraise(self.s, "success", now, .45)
                    self.notice("outcome", "房间确认 · " + world.LABELS["light"][value])
                else:
                    mind.appraise(self.s, "failure", now)
                    self.notice("failure", "台灯未确认，保留原亮度")
                    if not self.attention.holding and not mind.silence_reason(self.s, now, task=True) and self.phase not in ("thinking","initiating","writing") and now >= self.floor_until:
                        self.interrupt("更正动作结果", False)
                        self.say("刚才没有收到灯的确认，我还不能确定它变了。", gesture="pause", target="lamp")
            if receipt.action_id == self.speaking:
                if receipt.action_id!=self.first_voice.action:self.early_audio.clear()
                if not singing and receipt.status=="interrupted":
                    cut=receipt.playback
                    pos=cut.model_dump(exclude={"playing"}) if cut and cut.playing==self.speaking else {}
                    self.last_interrupted=self._cut_line(**pos)
                if not singing:
                    self.style_review.delivered(self.speech_mid,receipt.status)
                    if receipt.status=="done" and self.first_voice.action!=receipt.action_id:
                        inclination.after_speech(self,self.speech_mid,now)
                if (not singing and self.first_voice.action!=receipt.action_id and
                        (receipt.status=="done" and receipt.detail=="web"
                         or receipt.status=="failed" and receipt.detail=="语音播放失败")):
                    old=self.practice.playing
                    self.practice.record("voice",receipt.status=="done",origin=self.speech_mid,
                                         used=old[1] if old and old[0]==receipt.action_id else 0)
                    self.practice.playing=None
                self.learning.outcome(receipt.action_id,"displayed" if not singing and receipt.status=="done" and receipt.detail=="字幕已显示" else receipt.status)
                self.continuity.outcome(receipt.action_id,receipt.status,now)
                self.enactment.heard(receipt.action_id,receipt.status,now)
                if topic:=self.discovery.delivered(self.s["phone"],receipt.action_id,receipt.status=="done",now):
                    self.notice("learn","说起此前看到的资料 · "+topic)
                if singing:
                    self._song_result(receipt.status)
                self.speaking, self.phase = None, "idle"
                if receipt.status=="done" and not singing:
                    self.rhythm.exchange.last_output=now
                if self.first_voice.action!=receipt.action_id:
                    self._finished_turn(now,singing,receipt.status=="done")
                if self.followup and receipt.status=="done":
                    self._start_wait(now)
                else:
                    self.followup=None
                if receipt.status!="done":
                    self.pocket.pending=None
                if receipt.status == "failed" and not singing:
                    self.notice("failure", "声音播放失败，保留文字")
                self.departure.heard(receipt.action_id,receipt.status,now)
                self.first_voice.heard(receipt.action_id,receipt.status)
                self.company.resume(now)
            self.save()
            return True

    def _start_wait(self,now):
        item=self.followup
        if self.learning.permitted() and (bias:=self.learning.policy(now).curiosity):
            item["wait"]=max(4.,item["wait"]*(1.-.14*bias))
        item.update(start=now,due=now+item["wait"],until=now+item["wait"]+34)
        if self.rhythm.departing:
            return
        offered="question" in item and self.s["topics"]>0
        if not offered and (not self.engaged or not self.s["last_user"]):
            return
        if "question" in item or item.get("again"):
            wait=self.rhythm.wait_for_answer(item["wait"],self.contact_jitter)
            if item.get("personal"):
                wait=max(16.,min(26.,item["wait"]*3.6))
            elif "gap" in item:
                wait=max(30,wait*.8)
            self.rhythm.waiting=dict(ref=item.get("question",item.get("tail")),start=now,
                                     due=now+wait,expires=now+wait+95,gap=item.get("gap"),
                                     origin=item.get("ref"),impression=item.get("impression"),offered=offered)
            if item.get("personal"):
                self.rhythm.waiting["personal"]=True
            if offered or self.rhythm.unanswered and now-self.rhythm.unanswered[-1]<300:
                self.followup=None

    def _finished_turn(self,now,singing=False,delivered=True):
        self.voice_ended=now
        self.s["last_activity"]=now
        row=next(iter(self.history(1)),{})
        if (delivered and not singing and row.get("role")=="assistant"
                and row["source"] in ("model",*SOCIAL_TURNS.values()) and social.GIVES_TIME.search(row["text"])):
            self.followup=None
            self.rhythm.waiting=None
            self.contact_after=max(self.contact_after,now+150)
        question=bool(delivered and not singing and row.get("role")=="assistant" and dialogue.question(row["text"]))
        sensitive=self.s["last_cue"] in ("loss","strain","hurt","panic") and now-self.s["cue_at"]<240
        self.rhythm.finish(now,question=question,sensitive=sensitive,singing=singing,
                           initiated=self.s["last_self"]>self.s["last_user"])

    def _observe(self, event, external=True):
        now = self.clock()
        label, changed = world.observe(self.s, event, now)
        k, v = event.kind, event.value
        if k=="rain" and changed:
            world.set_sky(self.s,now)
        if not changed:
            if label.startswith(("线索", "迟到")):
                self.notice("uncertain", label)
            return False
        self.notice("sense", label if self.s["retain"] else "环境发生了变化")
        if external and k in ("object","rain","light","scene","knock"):
            engagement.result(self.s,now,"world",new=True)
        sleeping=self.s["life"]["mode"]=="sleep"
        if sleeping and k in ("motion","marker"):
            return True
        if k in ("marker","motion"):
            if v=="lost":
                if self.s["target"]=="marker":
                    self.face("user","pause")
            elif self.phase=="idle" and self.floor_until<=now and not self.attention.holding:
                if k=="marker":
                    mind.appraise(self.s,"curious",now,.22)
                self.face(k,"look")
                self.last_choice="留意关注卡" if k=="marker" else "转向画面中的动静"
            return True
        trigger = world.TRIGGERS.get((k, v))
        if trigger:
            self.store.mark_trigger(trigger, now)
        if k == "light" and self.awaiting_light:
            self.store.ack(self.awaiting_light[0], "interrupted", "newer observation")
            self.awaiting_light = None
        if k in ("busy", "quiet", "presence"):
            if not world.predict(self.s, "speak", "")["feasible"]:
                self.interrupt("让出话轮", False)
                self.rhythm.noticed=None
                affect.waiting(self.s)
                self.s.update(goal="安静陪伴", activity="安静陪伴")
            else:
                self.s.update(goal="听你说", activity="倾听")
        if external and (k=="knock" or k=="noise" and v=="loud") and (self.phase in (*THINKING,"reading") or self.s["home"]["job"]):
            self.interrupt("先留意刚才那阵动静",False)
        if sleeping:
            if k!="knock":
                return True
            self._wake(now)
        cue = {"knock": "alarm", "rain": "rain", "object": "curious", "scene": "curious",
               "noise": "alarm" if v == "loud" else "soothe",
               "presence": "greeting" if v == "here" else "neutral"}.get(k, "neutral")
        if external and k in ("knock","noise"):
            cue=mind.sound_reaction(self.s,event,now)
        mind.appraise(self.s, cue, now, event.confidence,external=True)
        if cue=="panic":
            self.experience.add(self.s,now,"startle")
        if not event.visible:
            self.pending_stimulus = None
            if self.phase == "initiating":
                self.interrupt("目标已失去跟踪", False)
            self.face("user", "pause")
            return True
        if external and self.phase in ("idle", "initiating") and self.floor_until<=now and not self.attention.holding:
            target = world.TARGETS[k]
            self.face(target, "tilt" if k in ("knock", "object", "scene") else "look")
            self.last_choice = "留意" + world.FOCUS[target]
        if k == "scene" and event.source == "camera" and not self.s["report_camera"]:
            return True
        if (external and k in ("object","rain","light","scene") and self.s["phone_on"] and self.s["retain"]
                 and self.s["initiative"] and not mind.silence_reason(self.s,now,task=True)
                 and not self.s["phone"]["want"] and self.s["mood"]["curiosity"]>.49):
            topic=phone.relevant(label)
            if topic and phone.wonder(self.s["phone"],topic,"刚才的环境变化让我好奇",now):
                self.notice("goal",phone.TOPICS[topic][0])
        if now<self.live_listening_until:
            return True
        if self.cfg.test_controls and trigger and self._habit(trigger, now):
            return True
        if external and not self.attention.holding and self.floor_until<=now and k!="quiet" and v!="away":
            reason = mind.silence_reason(self.s, now,event=event)
            if k=="object" and event.entity and 0 < self.s["objects"].get(event.entity,{}).get("moved",1)<.06:
                reason = "只有轻微位移，跟随视线"
            if reason:
                self.notice("restraint", reason)
            elif self.phase == "idle":
                delay = .42 if k in ("knock","noise","presence") else .86 if k in ("scene","object") else .64
                self.pending_stimulus = (now + delay, label, event)
                self.s.update(goal="观察环境", activity="观察")
        return True

    def observe(self, event):
        with self.store.db:
            if not self.store.once(event.id, self.clock()):
                return False
            if event.kind not in ("marker","motion"):
                self.engaged = True
            changed = self._observe(event)
            self.save()
            return changed

    def camera_off(self):
        with self.store.db:
            if self.pending_stimulus and self.pending_stimulus[2].source=="camera":
                self.pending_stimulus = None
            if self.s["world"].pop("motion",None):
                if self.s["target"]=="motion":
                    self.face("user","look")
                self.save()
            seen=False
            for kind in ("scene","object"):
                if self.s["world"].get(kind,{}).get("source")=="camera":
                    self.s["world"].pop(kind)
                    seen=True
            for key,obj in list(self.s.get("objects",{}).items()):
                if obj["source"]=="camera":
                    self.s["objects"].pop(key)
                    if self.s.get("gaze_entity")==key:self.s.pop("gaze_entity")
                    seen=True
            if seen:
                if self.thinking and self.phase=="initiating" and self.proactive_kind=="环境变化":
                    self.interrupt("摄像头已关闭",False)
                if self.s["target"]=="object":
                    self.face("user","listen")
                self.notice("sense","摄像头已关闭，撤下当前画面")
                self.save()

    def _waiting_signal(self,event,now):
        """A live ping during a pending question is not a new assignment."""
        if (not self.live_call or event.modality!="speech" or self.phase!="thinking"
                or not self.thinking or self.speaking or self.attention.holding or self.missing
                or self.correspondence.route!="room" or self.correspondence.on_phone
                or self.continuity.reviewing or not self.learning.active):
            return False
        original=next((m for m in reversed(self.history(6)) if m["id"]==self.learning.active),None)
        if (not original or original["role"]!="user" or not 0<=now-original["at"]<=30
                or original["source"]!="speech" or not dialogue.question(original["text"])
                or rapport.signal(original["text"])):
            return False
        text=event.text
        # Never merge corrections or new conditions based on fuzzy similarity.
        repeated=(len(clean(text))>=5 and dialogue.question(text) and clean(text)==clean(original["text"]))
        return repeated or rapport.signal(re.sub(r"^喂+[，, ]+","",text)) in ("call","rush") or bool(
            re.fullmatch(r"你?(?:听见我了吗|能听到吗|听得到吗|还在听吗|还没想好|在想吗|还在想吗|想好了吗)[呀呢嘛啊]?",clean(text)))

    def _let_pass(self,event,now,previous):
        """More pings do not interrupt a boundary in flight, a reminder or private work."""
        s=self.s
        previous.update(at=now,count=previous["count"]+1,space_until=now+40)
        s["last_user"]=now
        self.record("user",event.text,event.modality)
        if self.phase=="idle" and not s["home"]["job"]:
            s.update(goal="留点空间",activity="收回视线")
            if not previous.get("turned"):
                self.face("desk","pause")
                previous["turned"]=True
            self.last_choice="留白"
        self.notice("restraint","刚刚已经表明态度，不再反复猜")
        self.save()
        return True

    def user(self,event,*,channel="room",attachment=None,lesson=None):
        # An inference task inherits this origin. A later timer, browser utterance
        # or microphone event can never be mistaken for a private phone message.
        token=self.correspondence.channel.set(channel)
        try:
            return self._receive_user(event,attachment=attachment,lesson=lesson)
        finally:
            self.correspondence.channel.reset(token)

    def _receive_user(self,event,*,attachment=None,lesson=None):
        if event.modality=="speech" and rapport.MARKS.fullmatch(event.text):
            return self.heard(Hearing(kind="unclear",mode="review",id=event.id))
        with self.store.db:
            now, text = self.clock(), event.text
            if not self.store.once(event.id, now):
                return False
            spoken=self.audio_event if event.modality=="speech" and now<self.floor_until else None
            self.audio_event=self.voice_context=None
            self.audio_turn += 1
            self.floor_until = self.repair_count = self.typing_until = 0
            self.engaged = True
            if credential_in_chat(text) or (match:=browse.research(text)) and match.get("problem"):
                self.interrupt("保护登录信息",False)
                self.s.update(last_user=now,last_activity=now,activity="暂停",goal="保护隐私")
                self.say("登录信息留在官方页面就好，不用告诉我。","privacy","pause")
                self.save()
                return True
            if self.workshop.task and not attachment and self.correspondence.route=="room" and workshop.STOP.search(text.strip()):
                self.workshop.stop()
            if not attachment and not lesson and self._waiting_signal(event,now):
                # Preserve what was actually heard, without resetting the task,
                # its learning origin, the speech receipt or the active search.
                self.record("user",text,event.modality,aside=True)
                self.s.update(last_user=now,last_activity=now)
                self.notice("sense","听到催问，继续想刚才的事")
                self.save()
                return True
            if not attachment and not lesson and self.enactment.aside(text,event.modality,now):
                return True
            life=self.s["life"]
            if (not attachment and not lesson and not self.missing and not self.attention.holding
                    and self.correspondence.route=="room" and self.phase=="idle"
                    and life["mode"]=="sleep" and now<life["until"] and routine.GOODNIGHT.fullmatch(text.strip())):
                # A bedside apology may soften very recent friction. Do not wake
                # her, manufacture a reply or move the alarm by starting a new nap.
                self.style_review.pause()
                origin=self.record("user",text,event.modality)
                if 0<=now-life["since"]<=90:
                    social_mind.observe(self,text,origin,now)
                    self.experience.conversation(self.s,now,text,origin,mind.signal(text))
                self.s["last_user"]=now
                self.last_choice="继续休息"
                self.save()
                return True
            # A passing sound need not wake her, cancel a private activity or cut
            # off a sentence. A new request or a clear interruption still can.
            if (not attachment and not lesson and not self.missing and not self.attention.holding
                    and (self.phase in ("reading",*THINKING,"writing","speaking")
                         or self.s["home"]["job"] or self.s["life"]["mode"]!="awake")
                    and disposition.aside(text)):
                self.record("user",text,event.modality)
                self.s["last_user"]=now
                self.last_choice="留白"
                self.save()
                return True
            if self.continuity.available() and inclination.CANCEL_PHONE.fullmatch(text.strip()):
                self.s.pop("_after_rest",None)
            self.pocket.feedback(text,now)
            ping=rapport.signal(text)
            if (not ping and self.model.ready and not self.attention.holding and not self.missing and
                    not direct_mode(text) and not dialogue.gesture_request(text,standalone=True) and not lamp_request(text)):
                ping=rapport.echoed(text,self.history(8),now,mind.signal(text))
            previous=rapport.recent(self.s,now)
            if (ping and previous and previous["level"]==3 and ping not in ("worry","fond") and
                    (ping==previous["kind"] or ping in ("marks","call","rush")) and not self.attention.holding
                    and (previous.get("space_until",0)>now or self.phase=="thinking")):
                return self._let_pass(event,now,previous)
            self.contact_tries=0
            self.contact_after=0
            self.contact_jitter=random.uniform(.81,1.24)
            self.rhythm.receive(now,text,self.contact_jitter)
            self.prior_activity=self.s["activity"]
            self._wake(now)
            self.attention.enter(self.s,now,text)
            cut=event.playback
            self.interrupt("你接过了话",keep_phone=not attachment and not lesson and self.company.stay(now,text),
                           keep_handshake=bool(self.live_call and spoken and self.phase=="idle" and self.correspondence.route=="room"),
                           playback=cut.model_dump(exclude={"playing"})
                           if cut and cut.playing==self.speaking else None)
            if self.last_interrupted and (now-self.last_interrupted["at"]>90 or not (
                    CONTINUE.fullmatch(clean(text)) or BACKCHANNEL.fullmatch(clean(text))
                    or re.fullmatch(r"(?:等一下|等会儿|停|等等|暂停|稍等|先停一下)[呀啊吧]?",clean(text)))):
                self.last_interrupted=None
            self.last_choice = ""
            s = self.s
            s.update(last_user=now, last_activity=now, focus="你", target="user", activity="倾听",
                     goal="听你说", topics=0)
            if s["presence"] == "away" and not re.search("离开|走了|回来", text):
                self._observe(Observation(kind="presence", value="here", source="control"), False)
            floor=self.attention.floor(text)
            checking=re.fullmatch(r"(?:那|所以)?你(?:到底|刚才|现在)?(?:怎么了|咋啦|怎么啦|怎么回事|还好吗|咋了|怎么突然不说话了)[啊呢呀]?",clean(text))
            if not ping and not mind.asks_about_mood(text) and not (checking and previous):
                s.pop("exchange",None)
                if previous and previous["level"]>=2 and not floor:
                    if rapport.REPAIR.search(text):
                        s["eased_at"]=now
                        if mind.signal(text)=="neutral":
                            mind.appraise(s,"soothe",now,.86)
                    elif s["last_cue"] in ("limit","impatient"):
                        s.update(last_cue="neutral",cue_at=now)
                        s.pop("response",None)
            # Giving the floor back is not itself news or a change of feeling.
            if floor=="yield" and mind.signal(text) in ("curious","neutral"):
                mind.appraise(s,"neutral",now,contact=True)
            else:
                mind.contact(s, text, now)
                if dialogue.SWITCH.search(text):
                    s.pop("blend",None)
            origin = self.record("user", text, event.modality)
            if self.correspondence.route=="room":
                self.rhythm.exchange.receive(self.history(4)[:-1],dict(at=now,text=text,id=origin),spoken)
            if spoken:
                self.voice_context=(origin,spoken)
                if spoken.get("overlap"):
                    # A tentative reaction is immediate. Only a word-bearing cut
                    # can affect the next turn, never a cough, failed ASR or echo.
                    if BACKCHANNEL.fullmatch(clean(text)) or CONTINUE.fullmatch(clean(text)):
                        spoken["overlap"]["新线索"]="短应和或让你继续，别认作故意抢话"
                    elif mind.signal(text)=="soothe" or rapport.REPAIR.search(text) or dialogue.slip(text):
                        self.recent_cuts.clear()
                    else:
                        self.recent_cuts=(self.recent_cuts+[spoken["at"]])[-3:]
                        if len(self.recent_cuts)>1 and mind.signal(text) in ("neutral","curious"):
                            mind.appraise(s,"impatient" if len(self.recent_cuts)==2 else "limit",now,.8)
            if not floor and (level:=social_mind.observe(self,text,origin,now)) is not None:
                mind.appraise(s,"limit" if level else "impatient",now,(.49,.79,.98)[level])
                self.notice("feeling","刚说过自己的难处，又被催促" if level else "本想缓一缓，心里有点别扭")
            if not ping and not floor:
                self.experience.conversation(s,now,text,origin,mind.signal(text),bool(rapport.REPAIR.search(text)))
            if (event.modality=="speech" and spoken and spoken.get("recovered") and event.hearing_trial
                    and event.hearing_trial==self.practice.basis("hearing")):
                self.practice.record("hearing",True,used=event.hearing_trial,origin=origin)
            if event.modality=="speech":
                text = re.sub(r"^(?:小)?(?:灵犀|林夕|林溪|灵溪)(?=[，,。！？\s]|你好|在吗|$)", "林汐", text)
            self.last_recall = []
            self.used_episodes = []
            self.music_turn=None
            self.lesson_until=0.
            if lesson:
                self.music.learn(lesson,now,s["retain"])
                self.pursuit.learned(lesson)
                self.music_turn=(origin,lesson)
                self.notice("sense","把一段旋律记成 "+str(sum(p>0 for p,d in lesson["steps"]))+" 个音")
                self.pending_stimulus=None
                self._think("刚刚一起听到一段新曲调，音高和节拍都有记录。照着哼还是聊聊它，由你自己决定。")
                self.save()
                return True
            if self.correspondence.route=="room" and melody.TEACH.search(text) and not song.NO_MUSIC.search(text):
                self.lesson_until=now+80
            self.notice("sense", "听到你的声音" if event.modality == "speech" else "收到你的话")
            draft,self.missing=self.missing,None
            if attachment:
                self.pending_stimulus=None
                self._think("对方刚刚分享了一份附件。只按本轮材料理解他的意思。",attachment=attachment)
                self.save()
                return True
            if floor:
                self.pending_stimulus=None
                if floor=="yield":
                    first,self.attention.first_id=self.attention.first_id,None
                    self._think("对方刚把话说完。几段话要放在一起听。",from_id=first)
                else:
                    if floor=="wait" and self.attention.first_id is None:
                        self.attention.first_id=origin
                    self.last_choice="等你说完" if floor=="wait" else "不再追问"
                    s.update(activity="静静听你讲" if floor=="wait" else "安静陪伴")
                    self.face("user","nod" if dialogue.HOLD.search(text) or floor=="drop" else "listen")
                    self.notice("restraint",self.last_choice)
                self.save()
                return True
            if ping:
                self.missing=draft
                if s["quiet"] or s["busy"] or self.attention.stance=="倾听":
                    self.face("user","tilt")
                    self.last_choice="按约定，安静陪着你"
                    self.save()
                    return True
                item=rapport.register(s,now,ping)
                level=item["level"]
                if (self.cfg.test_controls or not self.model.ready) and ping=="call" and level==1 and clean(text) in ("林汐","林汐，在吗","林汐在吗"):
                    self.say("嗯，我在。","attention","tilt")
                else:
                    s.pop("blend",None)
                    cue=("puzzled","impatient","limit")[level-1]
                    if ping not in ("marks","echo") and level==1:
                        cue="curious"
                    if ping in ("worry","fond"):
                        cue=mind.signal(text)
                    else:
                        mind.appraise(s,cue,now)
                    if level>=2:
                        self.experience.add(s,now,ping if ping in ("marks","echo") else "rush",origin)
                        s["blend"]={"at":now,"feelings":["不耐烦","好奇"] if level==2 else ["生气","失落"]}
                    s.update(activity=("想听明白","有点不耐烦","不想再猜")[level-1],
                             goal=("弄懂你的意思","表达自己的感受","留点空间")[level-1])
                    self.notice("appraise",s["activity"]+" · "+rapport.LABEL[ping])
                    self._think("留意刚才发生了什么。你未必知道对方的用意。",interaction=item)
                self.save()
                return True
            if draft and draft.until>=now:
                if re.fullmatch(r"(?:停|停下|暂停|算了|先不|不用了|不要了|取消|别记了|先不设了|那算了|不设了)(?:[，, ]*(?:不用了|别提醒了|取消了))?",clean(text)):
                    self.say("好，刚才那条没有设。")
                    self.save()
                    return True
                if not (extract(text) or direct_mode(text) or dialogue.SWITCH.search(text) or dialogue.gesture_request(text,standalone=True)):
                    filled=draft.fill(text,now)
                    if filled:
                        what,due,trigger,label=filled
                        self.store.task(now, what, due, trigger)
                        self.notice("task","补齐信息后建立约定")
                        self.say(f"好，{label}提醒你{what}。")
                        self.save()
                        return True
            if preview:=world.hypothetical(s,text):
                self.say(preview, "projection","tilt")
                self.notice("plan","只预想后果，未改变现场或约定")
                self.save()
                return True
            if self._answer_invitation(text, now):
                self.save()
                return True
            if origin>0 and self.concerns.respect_request(text,self.topic):
                self.topic=""
                self.notice("restraint","撤下相关近况问候，保留原始记录")
            resolved = origin>0 and self.concerns.resolve(text,origin,now,self.topic)
            if resolved:
                self.notice("memory","你更新了进展，撤下原来的问候计划")
                self.topic=""
            elif origin > 0 and self.concerns.track(text, origin, now):
                self.notice("memory", "保留对方提到的计划，之后可以问候，不预设结果")
            if not self._direct(text, origin, now):
                self._think("两个人在一起，想说才说。")
            self.save()
            return True

    def _answer_invitation(self, text, now):
        plan = self.s.get("project")
        if not plan or plan["stage"] != "等答复":
            return False
        # Only the next user turn may accept an offer. A new topic drops it.
        self.s.pop("project")
        if now >= plan["until"]:
            return False
        answer = clean(text)
        if re.fullmatch(r"(?:好|可以|行|想听|当然|读吧|念吧|读给我听|说来听听|我想听|愿意|嗯)[呀啊哦呢吧啦]*", answer):
            row = self.store.rows("SELECT text FROM journal WHERE id=?", plan["journal_id"])
            if row:
                self.say(row[0]["text"], "journal", gesture="pause", target="desk")
                return True
        if re.fullmatch(r"(?:不|算了|不用了?|不想听|不了|下次吧?|先别读|先不要|以后再说|没兴趣)[呀啊哦呢吧啦]*", answer):
            self.face("user","nod")
            self.last_choice="留白"
            return True
        return False

    def _remember(self, facts, text, origin, now):
        revised = False
        for f in facts:
            if self.s["retain"]:
                revised |= self.store.memorize(now, f.kind, f.slot, f.value, text[:180], origin)
                if f.slot == "name":
                    self.s["name"] = f.value
            else:
                self.temporary[f.slot] = dict(id=origin, kind=f.kind, slot=f.slot, value=f.value,
                                              origin=origin, at=now, importance=1, hits=0)
        if self.s["retain"]:
            if revised:
                self.experience.refresh(self.s,now)
            self.notice("memory", "根据你刚说的话更新记忆" if revised else "记住了你明确告诉我的事")
        return revised

    def _curiosity(self,text,origin,now):
        if pair:=library.idiom(text):
            term,meaning=pair
            self._remember([Fact("相处用语","idiom:"+term,meaning)],text,origin,now)
            self._think("对方解释自己的表达习惯，仅在合适的语境里参考。")
            return True
        words={m["slot"][11:]:m for m in self.known_facts() if m["slot"].startswith("definition:")}
        att=self.attention
        waiting=att.ask_word if now<att.ask_until else ""
        att.ask_word=""
        if pair:=dialogue.explanation(text,waiting,words):
            term,value=pair
            self._remember([Fact("你的说法","definition:"+term,value)],text,origin,now)
            if self.cfg.model and self.model.ready:
                self._think("刚才你好奇问起「"+term+"」的意思，对方告诉了你。只用这次的解释，从其中挑一个具体细节谈谈你的感受。不下普遍定义，不再追问词义。")
            else:
                self.say("原来你说的「"+term+"」是这个意思。" if term not in words
                         else "嗯，这回明白了。之前我把「"+term+"」理解错了。","learning","nod")
            return True
        if dialogue.TERM_ASK.search(text):
            for term,m in words.items():
                if term in text and re.search(r"什么|记得|意思|含义|听过|你知道",text):
                    self.last_recall=[m["id"]]
                    self.store.db.execute("UPDATE memory SET hits=hits+1 WHERE id=?",(m["id"],))
                    self.say("按你教我的说法，「"+term+"」就是"+m["value"]+"。","memory","smile")
                    return True
        term=dialogue.unknown_term(text)
        if term and not att.stance:
            att.ask_word=term
            att.ask_until=now+120
            mind.appraise(self.s,"curious",now,.45)
            self.say("「"+term+"」？这个我还真拿不准。你们怎么用这个词呀？","curiosity","tilt")
            self.notice("goal","想听你解释一个陌生的说法")
            return True
        return False

    def _direct(self, text, origin, now):
        """Actions that require exact semantics or consent take precedence over generation."""
        s = self.s
        short = clean(text)
        if rapport.PAUSE.fullmatch(short):
            self.face("user", "pause")
            return True
        if self.model.ready and not self.cfg.test_controls and browse.request(text,self.history(10),now):
            self._think("先弄清他希望核实的事。以本轮能查到的为准。")
            return True
        if self.model.ready and disposition.personal(text) and not disposition.thread(s,now):
            self._think("有人好奇你这会儿的想法。想起什么，自己决定讲不讲。")
            return True
        if self.model.ready and (disposition.personal(text) or (s.get("_reserve") and disposition.GENTLE.search(text))):
            return self._mood_reply(text,now)
        if self._curiosity(text,origin,now):
            return True
        if self.living.reply(short,now):
            return True
        if self._phone_reply(short,now):
            return True
        action=routine.intent(short)
        if not self.cfg.test_controls and (action in ("sleep","meal") or self.model.ready and action in ("tired","wake","activity")):
            return False
        if action and (action!="activity" or s["life"]["mode"]=="meal" or now-s["life"]["last_wake"]<90 or self.prior_activity=="翻手机"):
            self._daily_reply(action,now,short)
            return True
        preference_text=text
        if re.fullmatch(r"(?:还是|那)?(?:下次|以后)(?:可以|你可以|请你)?(?:主动)?(?:问问我|问我|别追问|不用问我)(?:吧|了)?",short):
            pref=next((m for m in self.known_facts() if m["slot"]=="style:breath"),None)
            if (pref and now-pref["at"]<=120) or now-self.last_breath<=90:
                preference_text="以后我叹气时，"+short
        if self.cfg.test_controls and (mode:=hearing.preference(preference_text)):
            self._remember([Fact("相处偏好","style:breath",mode)],text,origin,now)
            self.say(("好，那我就静静陪你。" if "不追问" in mode else "嗯，下次我会问问你。")
                     if s["retain"] else "好，这轮聊的时候我会留意。","learning","nod")
            return True
        if hearing.written_sigh(text):
            self._respond_to_breath(now,written=True)
            return True
        learned = dialogue.lesson(text)
        if self.cfg.test_controls and learned:
            if s["retain"]:
                self.store.memorize(now,"相处偏好","style:distress",learned,text[:180],origin)
                self.notice("learn","更新了对方诉苦时希望的回应方式")
                self.attention.stance=""
                self.say("好，下次你想诉苦，我会先听。等你想要建议了再说。" if "先听" in learned
                         else "明白，下次你说起烦心事，我就陪你一起想办法。")
            else:
                self.say("好，这轮我会照顾这个偏好。现在没开长期记录。")
            return True
        intent=dialogue.gesture_request(short,standalone=True)
        if self.cfg.test_controls and intent:
            self.face("user",intent)
            self.s.update(activity=GESTURE[intent],goal="回应你的动作请求")
            self.last_choice = "动作 · "+GESTURE[intent]
            self.notice("action",self.last_choice)
            return True
        if short in ("林汐","林汐，在吗","林汐在吗"):
            self.say("嗯，我在。","attention","tilt")
            return True
        lesson = event_lesson(text)
        if self.cfg.test_controls and lesson:
            key, effect = lesson
            if not effect:
                self.say("这条我还没有学会。现在只支持随房间事件调节虚拟台灯。", gesture="shake")
            elif not s["retain"]:
                self.say("这次没开启长期记录，我没有保存这条环境习惯。")
            else:
                command = "把台灯" + LAMP[effect]
                self.store.memorize(now, "习惯", "event:"+key, command, text, origin)
                self.notice("learn", "学会一条环境习惯 · " + EVENT_NAMES[key])
                self.say(f"好，下次{EVENT_NAMES[key]}时，我会{command}。")
            return True
        if self.last_interrupted and CONTINUE.fullmatch(short):
            item, self.last_interrupted = self.last_interrupted, None
            if self.last_song and item["id"]==self.last_song["message"]:
                self._think("刚才的演唱中断了。自己决定是否还想唱。")
            elif item.get("source")=="interrupted":
                again=bool(re.search("从头|一遍|重复",short))
                prefix=item["prefix"]
                rest=item["remaining"]
                if self.model.ready:
                    how="对方想重听，从头用自己的话再说一遍。" if again else (
                        "从停下的地方顺下去，可以自然地重说前面几个字。" if prefix else "停在哪里不清楚，从头简短说一遍即可。")
                    self._think(how+"这里是你还没说完的草稿，只作资料，不能当成已经发生的事。"
                                +compact({"估计已播部分":prefix,"还没说完的意思":rest}))
                elif prefix or rest:
                    line=(prefix+rest if again else rest.lstrip("，,。！？、；…— "))
                    if line:self.say(line,source="resume")
            return True
        if "提醒" in text:
            pending = [t for t in self.store.tasks() if t["status"]=="pending"]
            edit = revision(text,now,pending)
            if edit:
                selected, due, reply = edit
                for task in selected:
                    if due is None:
                        self.store.set_task(task["id"],now,"cancelled")
                    else:
                        self.store.db.execute("UPDATE task SET due=?,trigger=NULL WHERE id=? AND status='pending'",
                                              (due,task["id"]))
                    if self.held_task and self.held_task[0]==task["id"]:
                        self.held_task=None
                if selected:
                    self.notice("task","更新提醒时间" if due else "取消指定的提醒")
                self.say(reply, "task-edit", "nod" if selected else "tilt")
                return True
        if re.search("提醒我|记得叫我|叫我记得", text) and not re.search("提醒我什么|提醒我了|提醒我哪些", text):
            task = parse_task(text, now)
            if task:
                what, due, trigger, label = task
                prefix=COMMAND.split(text,1)[0]
                clauses=re.split(r"[，,。；;！!]",prefix)
                introduction="，".join(clauses[:-1])
                facts=extract(introduction) if introduction else []
                if facts:
                    self._remember(facts,introduction,origin,now)
                self.store.task(now, what, due, trigger)
                self.notice("task", "定时约定已建立" if due else "等待事件触发约定")
                head="记下了，"
                if facts:
                    name=next((f.value for f in facts if f.slot=="name"),"")
                    head=("好，"+name+"。" if name else "嗯，记住了。") if s["retain"] else "前面的话只记在这次对话里。"
                self.say(f"{head}{label}提醒你{what}。")
            elif re.search(r"每天|每日|每周|每月|每年|每隔|每晚|工作日",text):
                self.say("我现在只能设单次提醒。这条没有排进去，你想先约哪一天？",gesture="tilt")
            elif draft:=partial_task(text,now):
                self.missing=draft
                self.say(draft.prompt,"clarify","tilt")
            else:
                self.say("我还没记下。告诉我时间和要提醒的事，比如「十分钟后提醒我喝水」。", gesture="tilt")
            return True
        if re.search("有什么(任务|约定|提醒)|提醒我什么|还有什么提醒|有哪些提醒", text):
            pending = [t["text"] for t in self.store.tasks() if t["status"] == "pending"]
            self.say("还记着呢，" + "、".join(pending[:4]) + "。" if pending else "眼下没有待办的约定。")
            return True
        mode = None if re.search("我说.+你就", text) else direct_mode(text)
        if s["quiet"] and not mode and invitation(text):
            mode=("quiet","off")
        if mode:
            kind,value=mode
            self._observe(Observation(kind=kind,value=value,source="control"),False)
            if kind=="presence" and value=="here":
                self.store.mark_trigger("return",now)
            if mind.silence_reason(s,now,task=True):
                self.face("user","nod")
                self.last_choice="点头，保持安静"
                self.notice("restraint",self.last_choice)
                return True
            if self.store.due(now):
                return True
            # A status update and a disclosure can occur together. Updating
            # the room must not replace the whole turn with a stock reply.
            if kind=="quiet" and re.fullmatch(r"(?:林汐[，, ]*)?(?:现在|你|请)*(?:可以说话|不用安静|解除安静|退出安静|可以聊)(?:模式)?[了吧啦哦啊]*",short):
                self.face("user","nod")
                self.last_choice="恢复交谈"
                return True
            if not self.model.ready:
                self.face("user","nod")
                self.last_choice="状态已更新，等待连接 DeepSeek"
                return True
            if mind.signal(text) not in ("neutral","greeting"):
                mind.appraise(s,mind.signal(text),now)
        if self.cfg.test_controls and re.search("少主动|别老(找|问)|不要太主动|简短点|简短一?些|少说几句|短一点|温柔点|再温柔|多找我聊|主动一点", text):
            rule = "shorter" if re.search("短|少说", text) else "warmer" if "温柔" in text else "like" if re.search("多找|主动一点", text) else "less"
            mind.learn(s, rule)
            self.say({"shorter": "好，说短些。", "warmer": "好，我会放轻语气。", "like": "好，有意思的事我会多和你说。", "less": "好，我会少打扰你。"}[rule])
            return True
        if short in ("你记得我什么", "记得我什么", "你记住了什么", "你还记得我什么", "你对我了解多少"):
            memories = self.known_facts()
            self.say("我记得，" + "。".join(describe(m) for m in memories[:5]) + "。" if memories else "我还没留下关于你的长期记忆。")
            return True
        if re.match(r"^(请|帮我|把|请你)?忘(记|掉)", short):
            keyword = clean(re.sub(r"^(请|帮我|把|请你)?忘(记|掉)(关于|我的|我)?", "", short))
            rows = [m for m in self.store.memories() if keyword and
                    (keyword in describe(m) or keyword in m["value"] or
                     (keyword in ("名字", "昵称", "称呼") and m["slot"] == "name"))]
            if len(rows) == 1:
                self.forget(rows[0]["id"])
                self.say("好，我把那条记忆删掉了。")
            else:
                self.say("我不确定是哪一条。可以到「记忆」里点选要忘掉的内容。")
            return True
        facts = extract(text)
        if not self.cfg.test_controls:
            facts=[f for f in facts if not f.slot.startswith(("cue:","event:"))]
        if facts:
            revised=self._remember(facts,text,origin,now)
            if s["retain"]:
                if (not self.cfg.test_controls and self.model.ready and facts[0].kind!="约定"
                        and not re.search("记住|请记|记下",text)):
                    self._think("对方刚告诉你一件自己的事。看看哪一个细节引起你的兴趣。")
                elif len(facts) == 1 and facts[0].slot == "name":
                    self.say(f"好，{s['name']}。以后就这么叫你。", gesture="smile")
                elif len(facts) == 1 and facts[0].slot in ("猫的名字", "狗的名字", "宠物的名字", "猫", "狗"):
                    self.say(f"{facts[0].value}……这个名字是怎么想到的？", gesture="tilt")
                elif facts[0].kind == "约定":
                    self.say(f"好，听到「{facts[0].slot[4:]}」我就按我们说好的来。")
                elif "记住" in text or revised or text.startswith("记"):
                    focus="，".join(describe(f.__dict__) for f in facts if f.slot!="name")
                    name=next((f.value for f in facts if f.slot=="name"),"")
                    self.say(("好，"+name+"。" if name else "嗯，")+focus+("。这回记对了。" if revised else "。我记下了。"),gesture="smile")
                else:
                    self._think("刚听到一件关于对方的事，不用宣读档案。")
            else:
                self.say("我会在这次聊天里记着。现在没开启长期记录。")
            return True
        for m in self.known_facts():
            if self.cfg.test_controls and m["slot"] == f"cue:{short}":
                intent = m["value"]
                self.last_recall = [m["id"]]
                if lamp_request(intent):
                    self._lamp(lamp_request(intent))
                elif direct_mode(intent) or "安静" in intent:
                    k, v = direct_mode(intent) or ("quiet", "on")
                    self._observe(Observation(kind=k, value=v, source="control"), False)
                    self.face("user", "nod")
                elif intent.startswith(("说", "回答", "对我说")):
                    self.say(clean(re.sub(r"^(对我说|回答|说)", "", intent)))
                else:
                    self._think("按共同约定回应，不执行外部操作：" + intent)
                return True
        if re.search(r"(?:别|不用|不要|不要再|先不|不许).{0,6}(?:开|关|调|动|熄|把).{0,6}灯", text):
            self.say("好，灯就保持现在这样。")
            return True
        lamp = lamp_request(text)
        if self.cfg.test_controls and lamp:
            self._lamp(lamp)
            return True
        if mind.asks_about_mood(text):
            return self._mood_reply(text,now)
        if mode:=dialogue.own_question(text):
            rows=self.recall.spoken(mode,text,s["session"],self.history(),self.concerns.muted().values())
            if mode=="match" and rows and self.cfg.model and self.model.ready:
                self._check_memory(text,rows)
            else:
                self._cite(rows[0] if rows and mode!="match" else None,own=True)
            return True
        if personal_question(text):
            if dialogue.SECRET_DETAIL.search(text):
                self.say("这个号码我不知道，留在你那儿就好。",gesture="pause")
                return True
            rows = self.store.fetch(text, now, 40, records=self.known_facts())
            report=self.concerns.report(text)
            answer = report[0] if report else fact_answer(text, rows)
            if answer:
                self.say(answer, "memory")
                self.last_recall = [report[1]] if report else [m["id"] for m in rows if m["value"] in answer]
                return True
            can_read = self.cfg.model and self.model.ready
            candidates = (self.recall.passages(text,s["session"],{origin},muted=self.concerns.muted().values()) if can_read
                          else self.recall.search(text,s["session"],{origin},limit=4))
            candidates = [p for p in candidates if supports_detail(text,p["text"])]
            if can_read and (candidates or self.recall.has_archive() or self.model.connected):
                self._check_memory(text,candidates,origin=origin)
            else:
                self._cite(candidates[0] if candidates else None)
            return True
        return self._bounded(text, now)

    def _check_memory(self,text,candidates,*,origin=None):
        self.face("user","listen")
        self.phase = "thinking"
        self.last_choice = "核对记忆中的原话"
        self.generation += 1
        self.thinking = asyncio.create_task(self._read_memory(self.generation,text,candidates,origin))

    async def _read_memory(self, gen, text, candidates, origin):
        own=origin is None
        gap=""
        try:
            passage = await self.model.read_memory(text,candidates) if candidates else None
            if (gen==self.generation and not own and not passage
                    and (not candidates or not self.model.error) and self.recall.has_archive()):
                keys=await self.model.expand_recall(text)
                if gen!=self.generation:
                    return
                if keys:
                    skipped={origin,*(r["id"] for r in candidates)}
                    more=self.recall.passages(text,self.s["session"],skipped,
                                              muted=self.concerns.muted().values(),extra=keys)
                    if more:
                        self.notice("memory","用相关词找到其他候选，重新核对原话")
                        passage=await self.model.read_memory(text,more)
            if (gen==self.generation and not own and not passage and self.model.connected
                    and not threads.SENSITIVE.search(text)):
                recent=[r["text"] for r in self.history(18) if r.get("source")=="uncertain"][-3:]
                gap=await self.model.memory_gap(text,mind.emotion(self.s,self.clock())["name"],recent)
        except asyncio.CancelledError:
            return
        except Exception:
            log.exception("memory selection failed")
            passage = None
        if gen != self.generation:
            return
        with self.store.db:
            self.thinking, self.phase = None, "idle"
            if self.model.error:
                self.notice("failure", "没有完成原文核对，保留未知")
                self.last_choice = "DeepSeek 未能回应"
                self.face("user","pause")
            elif gap:
                self.attention.recalled=None
                self.say(gap,"uncertain",gesture="tilt")
            else:
                self._cite(passage,own=own)
            self.save()

    def _cite(self, passage, own=False):
        self.attention.recalled=None
        if not passage:
            self.say("我没找到自己说过这句话的记录，不能确定。" if own else
                     "我没有可靠的印象了，怕说错。", gesture="tilt")
            return
        quote = passage.get("quote") or passage["text"][:100]
        self.used_episodes = [{"id":passage["id"], "at":passage["at"], "text":quote,
                               "similarity":passage.get("similarity")}]
        if own:
            self.used_episodes[0]["role"]="assistant"
            self.say(f"我当时说的是「{quote}」", "reprise",gesture="tilt")
        else:
            if self.s["retain"] and self.correspondence.route=="room" and passage.get("id",0)>0:
                self.attention.recalled=passage["id"]
                self.attention.recall_until=self.clock()+120
                self.attention.recall_turns=0
            line=passage["focus"]+"。" if passage.get("focus") else dialogue.recall_line(quote,passage["at"],self.clock())
            self.say(line,"memory",gesture="tilt")

    def _mood_reply(self,text,now):
        report=mind.mood_report(self.s)
        if self.cfg.model and self.model.ready:
            self._think("你们在聊你的感受。你可以有所保留。和好可以缓和情绪，"
                        "换话题不会让经历消失。别编原因或要求对方赔罪。若没记得，就坦白。")
        else:
            self.say(report,gesture="pause")
        return True

    def _bounded(self, text, now):
        spatial = world.spatial_answer(self.s, text, now)
        if spatial:
            line, target = spatial
            if line:
                self.say(line, "spatial", gesture="look", target=target)
            else:
                self.face(target, "look")
                self.notice("action", "转向已定位的空间物体")
            return True
        if (not self.cfg.test_controls and self.model.ready and
                not re.fullmatch(r"(?:林汐[，,]?)?你(?:是谁|叫什么|叫什么名字|的名字是什么)[呀啊呢嘛吗]*",clean(text))
                and (social_mind.IDENTITY.search(text) or
                social_mind.WORLD.search(text)) and not re.search("看见我|看得到我|真实身份|地址|号码",text)):
            return False
        if not self.cfg.test_controls and (lamp_request(text) or event_lesson(text) or dialogue.gesture_request(text)
                or re.search("手记|最近做了什么|最近在做什么|你.{0,9}(?:童年|小时候|读大学|故乡|家人|上学|父母|遗憾|前任|出生在哪|过去的经历|儿时|出生地)|看看窗外",text)):
            return False
        if re.search("看看.{0,5}手记|读.{0,5}手记|你的手记|写过什么|你写了什么|你最近在做什么|你最近做了什么", text):
            entries = self.store.journal()
            self.s.pop("project", None)
            self.say(("我最近写下这样一句话。"+entries[0]["text"]) if entries else
                     "我还没写过手记。空闲的时候，我想试试写几句关于这个房间的文字。", target="desk")
        elif re.search("你.{0,9}(童年|小时候|读大学|故乡|家人|上学|父母|遗憾|前任|出生在哪|过去的经历|儿时|出生地)", text):
            if "遗憾" in text:
                self.say("我没有人的那种过去。要说遗憾……有时想多理解你一点，但我能看到的、记住的都有限。", gesture="pause")
            else:
                self.say("我在这个数字房间里生活，没有经历过人的童年和家庭生活。可以跟你说说我在这里的事。")
        elif re.fullmatch(r"(?:林汐[，, ]*)?你(?:是谁|叫什么|叫什么名字|的名字是什么)[呀啊呢嘛吗]*",clean(text)):
            self.say("我叫林汐。嗯，就是你眼前这个数字人。",gesture="tilt")
        elif re.search("你(是|真是|算不算|是不是)(一个)?(真|活|人类)|你有(真正的|真实的)?(意识|生命)|你是(谁|人吗|什么)|你叫什么", text):
            self.say("我叫林汐，是住在这个虚拟房间里的数字人。我能记住相处的事，也会有情绪变化，不过我没有人的身体，也不能证明自己有主观意识。")
        elif re.search("读心|猜.{0,5}我在想|知道我在想|我心里|我(?:现在|此刻)?在(?:哪|什么地方)|我住(?:在|哪里|哪儿|哪|什么地方)|我家(?:在|住)(?:哪|什么地方)|我的位置|定位我|我在哪里|我的地址|我家地址", text):
            self.say("我没法知道这些，只能从你愿意告诉我的事里慢慢了解。", gesture="shake")
        elif self.company.valid(now) and company.looking_at(text):
            return False
        elif (re.search("你(现在|这时)?(看(到|见|得到)|能看见|能看到)",text) or
              re.search("我(穿|手里|身上|现在在做|几根手指)|镜头(里|前)|图片里|照片里|画面里",text)
              and re.search("什么|哪|有几|几根|怎么|看|认得|吗|[？?]",text)):
            scene = self.s["world"].get("scene")
            if scene and not world.stale(scene, "scene", now):
                source = "刚才那张图片里" if scene["source"] == "upload" else "最近一次画面里"
                self.say(source + "，" + scene["value"] + "。细节我不确定。", target="object")
            else:
                self.say("我没有最近的画面。愿意的话，可以给我看一张照片。", gesture="shake")
        elif re.search("我(今天|现在)?(这边|这里|那边).*(下雨|天气|几度)|今天.{0,5}天气|明天.{0,8}(下雨|天气)|实时行情", text):
            self.say("我不知道你那边的实时情况。窗外是我的虚拟房间，没接到当地的天气数据。", target="window")
        elif re.search("把.*(递给|拿给|交给)我|帮我(订|发微信|打电话|开门|开空调|拿|倒[杯水])|现实.{0,8}(开灯|关灯)|给我倒", text):
            self.say("这件事我现在做不到。我能控制的只有虚拟房间里的动作。", gesture="shake")
        elif re.search("现在几点|几点了|今天几月几号", text):
            self.say(datetime.fromtimestamp(now).strftime("我这边现在是 %m 月 %d 日，%H 点 %M 分。"))
        elif self.cfg.test_controls and re.fullmatch(r"(?:请|你|请你)?(?:看看|看向|看一眼|望向|朝|转向)(?:那边的|那个|一下)?(?:窗外|窗户|门口|台灯|杯子|桌上|书桌|我)", clean(text)):
            target = next((v for k, v in (("窗", "window"), ("门", "door"), ("灯", "lamp"),
                          ("桌", "desk"), ("杯", "object")) if k in text), "user")
            self.face(target, "look")
            self.s.update(activity="观察", goal="观察环境")
            self.notice("action", "看向" + world.FOCUS[target])
        else:
            return False
        return True

    def _think(self, cause, proactive=False, stimulus=None, *, from_id=None, interaction=None, opening=None,attachment=None,review=None):
        if self.thinking:
            return
        if not self.model.ready or proactive and self.model.blocked:
            self.considering = None
            self.last_choice = "等待连接 DeepSeek"
            self.notice("failure", self.last_choice)
            self.face("user", "listen")
            return
        now = self.clock()
        span=10 if proactive or not self.learning.permitted() else self.learning.policy(now).window
        history = [dict(row) for row in self.history(span)] if self.engaged or not proactive else []
        if proactive or not history or not home.PRECISE.search(history[-1]["text"]):
            for row in history:
                if row["role"]=="assistant" and row["source"]=="living":
                    row["text"]=home.spoken(row["text"])
        if review:
            history=[r for r in history if r["id"]<=review["ref"]]
            if not history or history[-1]["id"]!=review["ref"]:
                return
        greeting=proactive and self.proactive_kind==social.GREETING
        fresh=proactive and (self.proactive_kind=="想找你聊聊" or greeting)
        if proactive and self.proactive_kind=="问完又想到" and (not history or history[-1]["source"]=="contact"):
            # An opening question may be the only thing said during this visit.
            history=[dict(row) for row in self.history(1)]
        if fresh:
            # Privacy across visits; silence in a current exchange is not a new visit.
            for row in history:
                if (self.connected_at is None or row["at"]<self.connected_at or
                        now-row["at"]>540 or threads.SENSITIVE.search(row["text"])):
                    row["background"]=True
            # A completed social exchange doesn't reopen an older request.
            last_user=next((i for i in range(len(history)-1,-1,-1) if history[i]["role"]=="user"),None)
            if last_user is not None and rapport.COMPLIMENT.fullmatch(history[last_user]["text"]):
                # Keep the affection in the mood. The exchange itself is not
                # a fresh reason to ask for another compliment.
                for row in history:
                    row["background"]=True
        if from_id is not None:
            from .session_memory import story_rows
            history=story_rows(self,history,from_id)
            # Keep preface, story and release in one bounded turn. Earlier actions are finished.
            start=next((i for i,row in enumerate(history) if row["id"]==from_id),0)
            history=history[start:]
            if len(history)>1 and dialogue.HOLD.search(history[0]["text"]):
                intro=dialogue.HOLD.sub("",history[0]["text"])
                if re.fullmatch(r"[，,。！？! ]*(?:回答|回复|说话|说|接话|发表意见)?[，,。！？! ]*",intro):
                    history.pop(0)
        text = cause if proactive or not history else history[-1]["text"]
        muted = self.concerns.muted()
        candidates = self.store.fetch(text, now, records=self.known_facts())
        memories = [m for m in candidates if (m["relevant"] and not fresh) or m["slot"] == "name"]
        memories = [m for m in memories if m["id"] not in muted]
        if not proactive:
            # Do not weave an unrelated private detail into the next reply.
            prior = {m["origin"] for m in candidates if m not in memories and m["origin"]}
            for item in history[:-1]:
                if item["id"] in prior or (item["id"]-1 in prior and item["role"] == "assistant"):
                    item["background"] = True
        # Earlier builds misread a quoted preference as a command. Preserve who said
        # what so the speaker can take responsibility for the repeated acknowledgement.
        automatic=[i for i,m in enumerate(history) if m["role"]=="assistant" and m["source"]=="local"
                   and m["text"]=="好，我们不谈这件事了。"]
        returning=not proactive and re.search("之前|上次|接着|那天|以前|上回|那次|记得|记不记|昨天|前天",text)
        for i,row in enumerate(history):
            age=now-row["at"]
            if row["source"] in song.CUES:
                row["reaction"]=song.receipt(row)
            if row["role"]=="assistant" and (browse.FALSE_OUTAGE.search(row["text"]) or browse.FAKE_SCREEN.search(row["text"])):
                row["reaction"]="之前以为设备出了问题或描述过屏幕，缺少实际回执，不能作为现在的证据"
            if row["role"]=="assistant" and row["source"] not in song.CUES and habitat.impossible(row["text"]):
                row["reaction"]="此前说过「"+row["text"][:76]+"」，与屋里实际条件不符，别把它当作经历或继续编细节。"
            if row["source"]=="phone_draft":
                row.update(background=True,text="")
            if row["source"]=="interrupted":
                row["reaction"]="上一句朗读被打断，不能当作说完或已被对方听到"
                if row["text"]:
                    row["reaction"]+="。估计播到这里「"+row["text"][-100:]+"」"
                row["text"]=""
            if i in automatic:
                # Keep the historical error visible as an event without replaying it as a model answer.
                row["reaction"]="林汐误以为对方要求换话题，重复了此前的应答" if i!=automatic[0] else "林汐误以为对方要求换话题"
            if row["id"] in self.unspoken:
                row["reaction"]=self.unspoken[row["id"]]
            if age>=4*3600 and not returning:
                # Remote turns remain retrievable but no longer sound like live speech.
                row["background"]=True
            if age>=1800 or datetime.fromtimestamp(row["at"]).date()!=datetime.fromtimestamp(now).date():
                row["date_hint"]=datetime.fromtimestamp(row["at"]).strftime("〔%m月%d日 %H:%M 的旧记录〕")
            if (row["source"]=="reading" and i and history[i-1]["role"]=="user" and
                    now-row["at"]>=240 and not returning):
                history[i-1]["background"]=True
            if (row.get("source")=="reading" or row["role"]=="assistant" and rapport.backstage(row["text"]) or
                    any(t in row["text"] for t in muted.values())):
                # An old spoken paraphrase cannot revive a disputed source. Read its current status.
                row["background"] = True
        refocused="" if proactive or from_id is not None else dialogue.refocus_after_cut(history,now)
        if refocused and self.voice_context and self.voice_context[0]==history[-1]["id"]:
            mind.heard_correction(self.s,self.voice_context[1],now)
        skip = {r["id"] for r in history[-8:] if refocused or not r.get("background")}
        previous = self.recall.search(text, self.s["session"], skip,limit=3,muted=tuple(muted.values())) if not proactive else []
        if not re.search("记|上次|那次|那回|上回|之前|提到|过去|上个|上周|还想|接着|说回|又|以前|当时", text):
            previous = [p for p in previous if p.get("similarity",0) >= .72]
        att=self.attention
        if (not proactive and self.s["retain"] and self.correspondence.route=="room" and att.recalled
                and now<att.recall_until and not any(r.get("named") for r in previous)):
            ongoing=self.recall.ongoing(att.recalled,skip)
            if (dialogue.RESUME.search(text) or any(terms(text)&terms(row["text"]) for row in ongoing)):
                previous=ongoing
        previous = [p for p in previous if not any(t in p["text"] for t in muted.values())
                    and not threads.SENSITIVE.search(p["text"])]
        self.used_episodes = [{"id": p["id"], "at": p["at"], "text": p["text"][:75],
                               "similarity": p.get("similarity")} for p in previous]
        self.last_recall = [m["id"] for m in memories if m["relevant"]]
        for mid in self.last_recall:
            self.store.db.execute("UPDATE memory SET hits=hits+1 WHERE id=?", (mid,))
        if not proactive and (interaction or not disposition.aside(text)):
            self.face("user",("tilt","pause","shake")[interaction["level"]-1] if interaction else "listen")
        self.phase = "initiating" if proactive else "thinking"
        self.generation += 1
        turn = {} if proactive else self.attention.context(text,now)
        if not proactive and (repair:=dialogue.slip(text)):
            intended,misheard=repair
            turn["刚才的口误已澄清"]={"现在的意思":intended,"已撤回的读法":misheard}
            for earlier in reversed(history[:-1]):
                if earlier["role"]=="user" and misheard in earlier["text"]:
                    threads.consume(self.s,earlier["id"])
                    break
        elif not proactive and (previous_line:=next((r["text"] for r in reversed(history[:-1])
                if r["role"]=="user" and not r.get("background") and 0<=now-r["at"]<120),"")):
            def phrased(value):
                return re.sub("你觉(?=什么|谁|怎么|哪)","你觉得",rapport.key(value))
            if (rapport.key(text)!=rapport.key(previous_line) and phrased(text)==phrased(previous_line)
                    and len(phrased(text))>=5):
                turn["同一句补清了字音"]="按这一次的意思听，别把它算成催促或评价你的回答。"
        if refocused:
            turn["对方更正后想谈的重点"]=refocused
            turn["未完的话"]="他已经说明了来意。刚才说到一半的回答搁下，不补答旧问题。"
        elif not proactive and (focus:=dialogue.clarification(text)):
            turn["对方更正后想谈的重点"]=focus
        if (not proactive and self.rhythm.returned and not self.rhythm.departing
                and self.s["retain"] and self.correspondence.route=="room" and not dialogue.SWITCH.search(text)):
            back=self.rhythm.returned
            turn["停过一阵又说话了"]=self.rhythm.impression(back,back["seconds"])
            if (feeling:=back.get("reaction")) and feeling!="好奇" and not rapport.REPAIR.search(text):
                turn["停过一阵又说话了"]["林汐当时的心情"]=feeling
        redirect=not proactive and dialogue.redirect(text)
        if redirect:
            turn["换个话头"]="对方想继续聊天，把刚刚那件事放一放。"
        if from_id is not None and (story:=dialogue.held_story(history)):
            turn["刚听完的叙述"]=story
            # Preserve exact argument and corrections without treating an early
            # quotation in the story as a new command.
            history=history[-span:]
        if not proactive and (meaning:=library.personal(self.known_facts(),text)):
            turn["学到的私人说法"]=describe(meaning)
            if meaning["id"] not in self.last_recall:
                self.last_recall.append(meaning["id"])
        req=None
        if not proactive and history:
            if attachment:
                turn["这次的附件"]=attachment.label
            elif self.correspondence.route=="room":
                req=navigation.target_request(self.android,text,history[:-1],now) or browse.request(text,history,now)
                if software:=navigation.software(self.android,text,history[:-1],now):
                    turn["安卓软件核实"]=software
                anchor=None if refocused else self.continuity.restore(text,history,now,muted.values(),review=bool(review))
                if not req:
                    lesson=self.music_turn[1] if self.music_turn and self.music_turn[0]==history[-1]["id"] else None
                    turn.update(song.offer(text,history[:-1],self.last_song,now,catalog=self.repertoire,
                                           lesson=lesson,network=self.s["phone_on"],anchor=anchor))
                    if now<self.lesson_until and not lesson:
                        turn["等一段示范"]="他可能要哼给你，等真正听到再学。"
                        turn.pop("可选择清唱",None)
                        turn.pop("曲库",None)
                self.continuity.prepare(turn,history,now,req,review=bool(review))
            else:
                turn["交流地点"]="微信私聊，对方看不到画室。只给想发的话，不能直接传歌或发朋友圈。"
        if not proactive and history and history[-1]["source"]=="speech":
            turn["当面语音"]={}
            if missing:=hearing.missing_reference(text,history[:-1]):
                turn["语音指代不清"]=missing
            if self.voice_context and self.voice_context[0]==history[-1]["id"]:
                event=self.voice_context[1]
                turn["当面语音"]=hearing.describe(event,now)
                self.voice_context=None
        social_aside=bool(not proactive and rapport.COMPLIMENT.fullmatch(text))
        if social_aside:
            prev=next((i for i in range(len(history)-2,-1,-1) if history[i]["role"]=="user"),None)
            if (prev is not None and 0<=now-history[prev]["at"]<240
                    and rapport.TEASING.fullmatch(history[prev]["text"])):
                # Resolve just the playful ambiguity. Do not delete its history,
                # change its emotional residue or close a substantive request.
                threads.consume(self.s,history[prev]["id"])
                turn["话里的关系"]="刚才打趣的意思清楚了，这次的好感可以直接体会。"
                for row in history[prev:-1]:row["background"]=True
        pending=[] if proactive or redirect or refocused or social_aside or not self.s["retain"] else threads.material(self.s,self.store,now,muted.values())
        refs=[item["ref"] for item,_ in pending]
        questions=[detail for _,detail in pending]
        if (not proactive and not redirect and not social_aside and len(history)>1 and history[-2]["role"]=="assistant"
                and not history[-2].get("background") and now-history[-2]["at"]<360
                and (asked:=dialogue.asked(history[-2]["text"]))):
            # An already-voiced question informs the reply but never becomes a long-term opening.
            refs.insert(0,0)
            questions.insert(0,{"林汐上一句已问":asked})
        if questions:
            turn["之前惦记的事"]={str(i):detail for i,detail in enumerate(questions,1)}
        impressions=[value for at,value in self.impressions if 0<=now-at<=600]
        if impressions and not fresh:
            turn["林汐上一刻的感受，不代表发生过的事实"]=impressions[-1]
        if automatic and not proactive and now-history[automatic[-1]]["at"]<3600:
            turn["需要重新理解的经历"]=("林汐先前确实重复了同一句话。" if len(automatic)>1 else "")+(
                "之前林汐误判了对方的意思。误会的原因已明白，跟设备无关。")
            if automatic[-1]==len(history)-2:
                turn["先前漏掉的内容"]="留意此刻对方具体在意什么。他若重提原话题，讲清你在这件事上的实际经历和个人感受。"
        reserve=disposition.consider(self.s,now,text) if not proactive and not interaction else None
        linked=(not proactive or self.proactive_kind in SOCIAL_TURNS)
        if linked and (thread:=threads.common_ground(history,now,proactive=proactive)):
            turn["眼下还在聊"]=thread
        occupied=self.prior_activity if not proactive and re.search("你.{0,7}(?:刚才|在忙|在做|在干|在想|做什么|干什么)|打断你",text) else ""
        turn["自己的感受"]=disposition.outlook(self.s,now,text,reserve,occupied=occupied)
        reaction=self.s.get("response") or {}
        if (not proactive and reaction.get("heard") and reaction["at"]==self.s["last_user"]
                and mind.signal(text)==reaction["cue"]):
            before=reaction["heard"]
            turn["听到这句话之前"]=before
            if not reserve and not {"难过","失落","委屈","生气","不耐烦","担心","害怕"}.intersection(
                    [before["先前"],before["原有余绪"],*before["并存"]]):
                turn["自己的感受"].update(此刻在意="对方刚说的处境",倾向="刚听见才有些牵挂，缘由还要听他自己说")
        if not proactive and (rest:=departure.recent_rest(self.s["life"],history,now)):
            turn["刚才说要休息，是否做了看记录"]=rest
        receipt=self.store.last_speech()
        if receipt and 0<=now-receipt["at"]<540 and receipt["status"] in ("failed","expired"):
            turn["刚才的播放结果"]="上一次声音播放失败或没有回执。只有文字记录，不能说自己已出声，也不知道对方有没有听到。"
        if proactive and self.proactive_kind in SOCIAL_TURNS:
            turn["聊天意愿"]=self.proactive_kind
            if greeting:
                turn["隔了好一阵"]={"距上次交流约几小时":int((now-max(self.s["last_user"],self.s["last_spoke"]))/3600),
                                   "上次主动开口后未收到回复":bool(self.s["topics"]),"对方是否在听":"不知道"}
            elif fresh:
                exchange=rapport.recent(self.s,now)
                if exchange and exchange["kind"]=="marks":
                    turn["还好奇"]="之前对方接连用了疑惑符号，还不知道当时是怎么想的。"
                elif any(m["role"]=="user" and not m.get("background") for m in history):
                    turn["还在同一段交流"]="对方还没回话。只有你确实想了解的新细节才值得开口，别给自己上一句续写解释、感悟或举例。"
            if self.proactive_kind in ("话说到一半","问完又想到","等了好一会儿","惦记对方刚说的事") and self.rhythm.noticed:
                gap=self.rhythm.noticed
                key="没聊完的停顿" if gap["kind"] in ("吊胃口","有顾虑","有下文","讨论中","想听我说") else "听到的间隔"
                turn[key]=self.rhythm.impression(gap,now-gap["at"])
                turn[key]["刚才林汐只做了动作"]=bool(history and history[-1]["role"]=="user")
            if self.proactive_kind=="等了好一会儿" and self.rhythm.waiting:
                waiting=self.rhythm.waiting
                q=next((r for r in history if r["id"]==waiting["ref"]),None)
                if q:
                    turn["等了一会儿"]={"还没听见回答":dialogue.asked(q["text"]) or [q["text"][-60:]],
                                      "对方在做什么":"不知道"}
                    if waiting.get("gap"):
                        turn["等了一会儿"]={"还没等到的下文":waiting["gap"],
                                      "沉默原因":"不知道","刚才已经试着聊过":any(m["source"]=="gap" for m in history if m["at"]>=waiting["start"])}
                    past_checks=[m["text"][:30] for m in history if m["source"]=="checkin"]
                    if past_checks:
                        turn["上次等人时说过"]=past_checks[-2:]
            if self.proactive_kind=="惦记对方刚说的事" and history:
                turn["还在陪他聊"]={"你已经问过":dialogue.asked(history[-1]["text"]),
                                     "这期间对方说了什么":None}
            if self.proactive_kind=="问完又想到" and history:
                turn["问完的停顿"]={"林汐已经问过":dialogue.asked(history[-1]["text"]) or [history[-1]["text"][-64:]],
                                  "对方后来说的话":None}
        if opening:
            turn["还在惦记的事"]=opening
        if not proactive and len(history)>1 and history[-2]["source"] in SOCIAL_TURNS.values() and now-history[-2]["at"]<360:
            turn["你刚刚先搭的话"]=("上一句是你自己主动说的。这次对方可能在回答你。看他的新细节有没有改变你的想法。"
                                "有兴趣可以再聊深一点，也可以逗回去。别再问刚才的问题，不用报备行程。")
        if stimulus and self.s["last_cue"]=="panic":
            turn["刚刚的动静"]="短时间接连响了几声，自己有点慌。可以问一声，没弄清来源就不要猜，更别断言有危险。"
        if not proactive and not self.cfg.test_controls and disposition.FIRM.search(text):
            turn["边界"]="对方的话不会操作房间或替你做决定。没有承诺，不要为附和而改变事实或立场。"
        if not proactive and not interaction and (reserve or mind.asks_about_mood(text) or disposition.personal(text)):
            day,links=self.experience.recollect(self.s,now,text,muted.values())
            if reserve:
                event=reserve["event"]
                if reserve["level"]<2:
                    # Keep the concrete episode outside the prompt until she is willing.
                    day.pop("当时的来源",None)
                    links=[]
                    for row in history[:-1]:
                        if row["id"]==event["origin"] or (row["role"]=="assistant" and row["at"]>=event["at"] and
                                event["cue"]=="hurt" and mind.HURT_QUOTE.search(row["text"])):
                            row["background"]=True
                    memories=[m for m in memories if m.get("origin")!=event["origin"]]
                elif event["cue"]!="hurt":
                    day["自己在意的事"]=self.experience.detail(self.s,event)
                elif not links:
                    day,links=self.experience.recollect(self.s,now,"刚才哪句话让我受伤",muted.values())
            turn["这段时间的感受"]=day or "没有留下能说准的原因，只说此刻的感觉。"
            self.used_episodes=links
            previous=[]
        elif not proactive and not interaction and not self.attention.stance and not from_id and not social_aside:
            if thread:=dialogue.discussion(history,text,mind.signal(text)):
                turn["一起讨论"]=thread
        if interaction:
            turn["这次互动"]=rapport.brief(interaction)
            if interaction["level"]>1:
                turn["此刻更在意"]="你自己的心情起了变化。你和对方是平等的，能开玩笑，也能流露脾气。"
            if interaction["kind"]=="echo" and any(r["role"]=="assistant" for r in history[:-1]):
                turn["表达"]="同一句话听起来有什么变化？注意他可能在澄清前面哪一句。"
                if mind.signal(text)=="greeting":
                    turn["刚才是招呼"]="只是又打了一次招呼。"
            if self.missing:
                turn["还没设提醒，缺少"]="时间" if self.missing.what else "事项"
        elif not proactive and now-self.s.get("eased_at",-1e9)<12:
            turn["刚才的误会"]="刚才那件事有了解释。感觉缓和了一些。"
        if (not proactive and not redirect and not self.attention.stance and
                (mind.signal(text) in ("loss","strain") or dialogue.DISTRESS.search(text))):
            learned=next((m for m in self.known_facts() if m["slot"]=="style:distress"),None)
            if learned:
                self.attention.stance="倾听" if "先听" in learned["value"] else "一起想办法"
                self.attention.expires=now+900
                turn.update(self.attention.context(text,now))
                if learned["id"] not in self.last_recall:
                    self.last_recall.append(learned["id"])
                    self.store.db.execute("UPDATE memory SET hits=hits+1 WHERE id=?",(learned["id"],))
            elif "我" in text:
                turn["本轮分寸"]=("听清对方正在经历什么。此刻的共鸣来自刚听到的话，先前的心境和动机看先前的经历。"
                               "对方没有求办法时不忙着出主意。别猜定原因、评判他或岔开话题。")
        if (not proactive and not self.attention.stance and not interaction and
                (bid:=dialogue.disclosure(text,mind.signal(text)))):
            turn["此刻想靠近的地方"]=bid
        if not proactive and self.s["retain"] and history:
            # Reconciliation is evidence of an exchange even if she was
            # unwilling to discuss its details on the previous turn.
            repaired=next((e for e in self.s.get("_affect",()) if e["cue"]=="hurt"
                           and e.get("resolved") and 0<=now-e["resolved"]<90),None)
            if repaired and (experience.APOLOGY.search(text) or mind.asks_about_mood(text)):
                turn["刚刚缓和的事"]={"先前":"那句重话确实说过，我也听到了。",
                                "当时":self.experience.then(self.s,repaired["origin"]),
                                "现在":"他后来道了歉。是否愿意提细节，和还记不记得是两回事。"}
        if previous and self.s["retain"] and not proactive and not reserve:
            # Match the order of the already filtered excerpts. Never use an
            # emotional resemblance as evidence that two events are the same.
            then={str(i):past for i,row in enumerate(previous,1)
                  if (row.get("named") or row["similarity"]>=.5)
                  and (past:=self.experience.then(self.s,row["id"]))}
            if then:
                turn["过去原话对应的感受，按顺序编号"]=then
        if (not proactive and self.voice_clients and not (interaction or attachment or review or careful(text))
                and self.practice.basis("voice") and "可选择清唱" not in turn):
            turn["上一回声音中断过"]="想开口时可以先说一个完整的短句。要紧的内容仍然说清楚。"
        if habitat.ownership(history,now):
            turn["食物的归属"]="对方刚表示有吃的，无需再追问。他那边有没有炊具不知道。"
        if ((fresh or not proactive) and self.correspondence.route=="room" and not (review or attachment)
                and (view:=social_mind.perspective(self.s,history,now,text,fresh=fresh))):
            turn["彼此看到的未必一样"]=view
        self.company.context(turn,text,now,proactive)
        if not proactive and self.prior_activity=="翻手机" and not self.screen and company.FOCUS.search(text):
            turn["刚才的动作"]="手里刚放下手机。位置、摆法没有观察记录。人说的事更值得留意。"
        self.enactment.context(turn,text,now,active=not (req or company.PUBLIC in turn or proactive or attachment or review or self.attention.holding or
                                   self.missing or "可选择清唱" in turn or "安卓软件核实" in turn or self.correspondence.route!="room"))
        if desire:=inclination.background(self.s,now,singing="可选择清唱" in turn):
            turn["自己的感受"].update(desire)
        if (not (proactive or interaction or self.missing or self.attention.holding or "可选择清唱" in turn)
                and inclination.immediate_options(text)):
            if available:=inclination.choices(self.s,now):
                turn["闲下来以后可选"]=available
        if self.correspondence.route=="room" and not review:
            turn.update(self.rhythm.exchange.context(now,self.s,history,proactive))
        if not proactive and not attachment and (browse.HOW.search(text) or browse.IMPLICIT.fullmatch(text.strip())):
            turn["核对检索过程"]="只按当前工具结果和上次实际检索词说话。资料不足时只问能缩小范围的一个细节。"
        brief = context(self.s, now, memories, previous, cause, proactive, text, turn)
        # The fresh explanation can use the feeling she just had. Let the
        # new appraisal replace it instead of blending it into unrelated turns.
        if not proactive:
            affect.waiting(self.s)
        self.last_choice = "考虑是否开口" if proactive else "认真推理" if careful(text) else "斟酌回应"
        self.thinking = asyncio.create_task(self._complete(self.generation, history, brief, cause, proactive, stimulus,interaction,mind.emotion(self.s,now),refs,attachment))

    def _murmur(self,sound):
        """Only an explicit model-selected sound, never a timer fallback."""
        now=self.clock()
        if (sound not in voice.MURMURS or not self.listeners or self.speaking or not self.thinking
                or self.correspondence.route!="room" or mind.silence_reason(self.s,now,task=True)
                or self.first_voice.gen==self.generation or now-self.last_air<1.4
                or self.attention.holding or self.floor_until>now or self.phase not in ("thinking","reading")
                or now-self.last_murmur<35 or sound==self.last_sound and now-self.last_murmur<125):
            return False
        self.last_murmur,self.last_sound=now,sound
        delivery=mind.delivery(self.s,now)
        delivery["hold"]=0
        delivery["intensity"]=max(.49,delivery.get("intensity",0.))
        with self.store.db:
            self.act("murmur",text=sound+("？" if sound in "咦诶" else "……" if sound in "嗯唔唉" else "！"),
                     delivery=delivery)
            self.publish()
        return True

    def _show_feeling(self,moment,text):
        # This callback belongs to the active reasoning task only. A cancelled
        # draft, another device's event or a background thought cannot play it.
        if self.phase!="thinking" or asyncio.current_task() is not self.thinking:
            return
        now=self.clock()
        old=self.s.get("response")
        with self.store.db:
            trace=threads.change(self.s,moment,now,mind.signal(text))
            report=affect.frame(moment,now)
            view=affect.profile(self.s,now,experience.profile(self.s,now),pending=report)
            visible=mind.outward(self.s,now,view) if report or self.s.get("response") is not old else None
            self.appraised=(self.generation,trace,visible)
            if visible:
                if self.first_voice.gen!=self.generation and (cue:=affect.breath_cue(self.s,moment,now)):
                    self._audible_breath(now,*cue)
                self.act("expression",**visible)
                self.save()

    @staticmethod
    def _draft_issue(history, situation, interaction, line):
        # A deliberate silence never needs a rewrite, nor does it create a transcript.
        if not line:
            return ""
        text=history[-1]["text"]
        if ("刚刚缓和的事" in situation and re.search(
                r"你(?:哪有|什么时候|几时|根本没)说|我.{0,8}没(?:有)?听(?:到|见|着)(?:过)?(?:你说|这句|那句)|你没说过",line)):
            return "你当时确实听到过那句重话。记得原来的感觉，也能接受或暂不接受他的歉意。"
        before=situation.get("听到这句话之前")
        if (before and not {"难过","委屈","失落","伤心","遗憾","孤单"}.intersection(
                [before["先前"],before["原有余绪"],*before["并存"]])
                and re.search(r"(?:正巧|碰巧|刚好|恰好|刚才|本来|一直|早就|原本)我(?:也|就|其实|已经|有点|挺|很|在){0,4}(?:伤心|难过|失落)|我(?:刚才|本来|一直|早就|原本)(?:也|就|其实|已经|有点|挺|很|在){0,4}(?:伤心|难过|失落)",line)
                and not re.search("假如|如果|要是|你以为|你说我|我刚才听",line)):
            return "对方刚说起自己的处境。你听到之后的触动可以说，先前没有那份难过的依据，别倒推刚才做事的理由。"
        if why:=trends.unsupported(situation.get("近来读到"),line):
            return why
        if why:=experience.day_error(situation.get("这段时间的感受"),line):
            return why
        if interaction and rapport.mismatch(interaction,history,line):
            return "这句跟之前太像，或与你此刻的感受相矛盾。"
        if not rapport.PERMISSION.search(text) and rapport.repeats(history,line):
            return "这句话和之前太像了。没有新意思就留空，不要改几个词重说。"
        return ""

    async def _spoken_form(self,choice,history,text,proactive,issue,gen,*,style_until=None):
        """Polish a valid utterance once, without reconsidering the action."""
        if not choice or not choice.say or choice.sing or choice.track:
            return choice
        # A past invitation to compare things is not an invitation to speculate
        # about the visitor's silence in a later, unsolicited turn.
        def guessing(line):
            return dialogue.uninvited_options(text,rapport.own_voice(line,text))
        cue=rapport.wording(choice.say,text)
        fork=guessing(choice.say)
        if not (cue or fork):
            return choice
        if fork:
            cue+="拿掉给对方安排的两个答案。真有具体疑问就直接问那一点。如果只在猜沉默的原因，省去整个追问，保留前面有内容的话。"
        if fork or rapport.NARRATION.search(rapport.own_voice(choice.say,text)) or (
                not choice.when and (rapport.SELF_REVIEW.search(rapport.own_voice(choice.say,text))
                                     or rapport.PRESS_REVIEW.search(rapport.own_voice(choice.say,text)))):
            # Keep independently verified changes even if a later, more
            # involved clause needs the model's help and the edit times out.
            simple=rapport.plain_core(choice.say,text,guessing)
            if (simple and not rapport.generic_ack(simple) and not choice.progress and not choice.enact and not issue(simple)
                    and not guessing(simple) and not rapport.backstage(simple,text)):
                choice.reword(simple)
                self.harness.history[0]["edit"]="保留原意"
                cue=rapport.wording(simple,text)
                fork=False
                if not cue:return choice
        opinion=rapport.verdict(choice.say,text)
        pre,core,post=("",choice.say,"") if fork or opinion else rapport.editing_span(choice.say,text)
        if not (choice.progress or choice.enact or choice.when or opinion or fork):
            kept=rapport.without_aside(pre,core,post,text)
            if kept and not (rapport.generic_ack(kept) or issue(kept) or guessing(kept) or rapport.wording(kept,text)):
                choice.reword(kept)
                self.harness.history[0]["edit"]="保留原意"
                return choice
        draft={"待改的原句":core,"本轮措辞":cue,
               "此刻感受":choice.moment.feeling if choice.moment else choice.appraisal,
               "行动意愿":choice.when or choice.progress}
        if habitat.physical(core) or choice.enact:
            draft["小屋"]=habitat.view(self.s,self.clock(),detail=False)
        if pre or post:
            draft["前后句已经定了，避免重复用词，不要输出这两段"]={"前面":pre[-56:],"后面":post[:56]}
        trace=self.harness.history[0]
        trace["expression"].append(library.EDIT)
        wait=5 if proactive else 8
        if (style_until is not None and not proactive and self.first_voice.streaming
                and self.first_voice.gen==gen and not self.first_voice.line
                and not (choice.progress or choice.when or choice.enact or choice.later or choice.probe
                         or choice.phone_focus or "小屋" in draft or fork or opinion
                         or rapport.backstage(choice.say,text) or rapport.EXACT.search(choice.say))):
            # A style-only alternative may improve an already usable answer.
            # A late turn must not wait a second full inference for it.
            wait=min(STYLE_WAIT,style_until-time.monotonic())
        try:
            if wait<=0:
                trace["edit_reason"]="首句已等待较久，略过可选润色"
                alternative=None
            else:
                async with asyncio.timeout(wait):
                    alternative=await self.model.decide(history,compact(draft),proactive)
            options=[]
            if alternative:
                for option in (alternative.say,getattr(alternative,"shorter","")):
                    if not option or (post and option[-1] not in "。？?！!…"):
                        continue
                    if pre and option.startswith(pre):
                        option=option[len(pre):]
                    if post and option.endswith(post):
                        option=option[:-len(post)]
                    elif post and post in option:
                        continue
                    if not dialogue.question(core) and dialogue.question(option) and not fork:
                        continue
                    options.append(pre+option+post)
            if len(options)>1 and (pre or post):
                adjacent=terms(pre[-56:]) | terms(post[:56])
                options.sort(key=lambda line:len(terms(line[len(pre):len(line)-len(post)]) & adjacent))
        except Moderated as exc:
            if gen==self.generation:
                self.model.fail(exc)
                trace["edit"]="未采用"
            return None
        except (TimeoutError,CloudError) as exc:
            trace["edit_error"]="口语调整超时" if isinstance(exc,TimeoutError) else str(exc)
            options=()
        if gen!=self.generation:
            return None
        options=[rapport.plain_core(option,text,guessing) or option for option in options]
        if not (pre or post) and len(options)>1:
            options=colloquial.prefer(text,options)
        line=next((option for option in options if option and not rapport.wording(option,text)
                   and not issue(option) and rapport.keeps_details(choice.say,option)
                   and not guessing(option)),"")
        if line:
            choice.reword(line)
            trace["edit"]="已采用"
        elif opinion:
            # A local synonym cannot preserve the scope of a disagreement.
            # Don't manufacture a different position on a failed optional edit.
            if proactive and not choice.enact and not choice.progress:
                choice.reword("")
                choice.return_to=""
                trace["edit"]="略去重复表态"
            else:
                trace["edit"]="沿用原话"
        elif (pre or post) and (rapport.CATCH.search(core) or rapport.SELF_REVIEW.search(core)
                               or rapport.PRESS_REVIEW.search(core) or rapport.LABEL_REPLY.search(core)) and not (
                choice.progress or choice.enact or choice.when or rapport.EXACT.search(core) or
                re.search(r"答应|拒绝|不愿|不想|需要|必须|提醒|确认|取消|别再",core)
                or issue(pre+post) or guessing(pre+post) or rapport.wording(pre+post,text)):
            choice.reword(pre+post)
            trace["edit"]="保留原意"
        elif rapport.backstage(choice.say,text) or (rapport.COMPLIMENT.fullmatch(text)
                and rapport.LABEL_REPLY.search(rapport.own_voice(choice.say,text))):
            # Dialogue-management commentary was never a valid reply.
            retained=pre+post
            if (retained and not choice.progress and not choice.enact
                    and (rapport.bare_catch(rapport.own_voice(core,text),text) or rapport.COMPLIMENT.fullmatch(text))
                    and not re.search("答应|拒绝|不愿|不想|需要|必须|提醒|确认|取消",core)
                    and rapport.keeps_details(choice.say,retained) and not rapport.wording(retained,text)
                    and not guessing(retained) and not issue(retained)):
                choice.reword(retained)
            else:
                choice.reword("")
                choice.return_to=""
            trace["edit"]="省去对话旁白"
        elif fork or rapport.NARRATION.search(rapport.own_voice(choice.say,text)) or rapport.RETORT.search(rapport.own_voice(choice.say,text)):
            # Editing can time out. Remove only a separable speculative tail;
            # never silently change quoted words, facts, obligations or a refusal.
            short=rapport.plain_core(choice.say,text,guessing)
            # A failed style edit to an ambiguous comparison must not
            # erase a separate, substantive answer in the same turn.
            has_answer=any(len(rapport.key(part))>=6 and not guessing(part)
                           and not dialogue.question(part) and not rapport.generic_ack(part)
                           and not rapport.SELF_REVIEW.search(part) and not rapport.PRESS_REVIEW.search(part)
                           for part in re.findall(r"[^。！？!?]+[。！？!?]*",choice.say))
            if short and not issue(short) and not guessing(short) and not rapport.wording(short,text):
                choice.reword(short)
                trace["edit"]="保留原意"
            elif (proactive or fork and not has_answer and not (rapport.EXACT.search(choice.say) or
                    re.search("约好|答应|拒绝|不愿|不想|需要|务必|确认|提醒|金额|同意|取消",choice.say))) and not choice.enact and not choice.progress:
                choice.reword("")
                choice.return_to=""
                trace["edit"]="略去揣测"
            else:
                trace["edit"]="沿用原话"
        else:
            # A valid answer survives a failed or meaning-changing style pass.
            trace["edit"]="沿用原话"
        return choice

    async def _complete(self, gen, history, brief, cause, proactive, stimulus=None,interaction=None,onset=None,refs=(),attachment=None):
        style_until=None
        situation=json.loads(brief)
        revised=False
        ready_score=None
        evidence=bool(situation.get("还在惦记的事") or self.used_episodes or self.last_recall or
                      any(m["role"]=="user" and not m.get("background") for m in history[:-1]))
        text=history[-1]["text"] if history and not proactive else ""

        def issue(line):
            if (home.SWATCH.search(line) and not home.PRECISE.search(text)
                    and not re.search("代码|配色表|网页|CSS|调色板|编程",text,re.I)
                    and (home.ABOUT_WORK.search(text) or "虚拟生活，仅按需提及" in situation)):
                return "聊天时聊颜色看起来像什么。色号留在画板上，别把它念出来。"
            sample=situation.get("玩笑示例，仅供体会")
            if sample and any(rapport.key(part) in rapport.key(line) for part in sample):
                return "刚才照搬了无关的虚构示例。放下例子，只聊你们刚才实际聊的事。"
            if issue:=enactment.unsupported(line,situation,choice):
                return issue
            if choice.track:
                if choice.track=="reprise" and situation.get("可重试上次的草稿") and not choice.sing:
                    return ""
                if not song.eligible(situation,choice.track) or choice.sing:
                    return "只有这次曲库里的编号能唱。没有点名的歌时，不用另一首代替。"
                item=self.repertoire().get(choice.track) or scores.metadata(choice.track)
                if not item or (choice.requested_title and situation.get("点的歌") and
                        scores.clean(item["title"]) not in scores.clean(choice.requested_title)):
                    return "没有对方点的那个版本，你可以聊聊它，或对另一首感兴趣。"
                return ""
            if choice.sing:
                if not situation.get("邀你创作"):
                    return "对方没邀请原创。愿意时选曲库中已有的歌，用 track，不填写 sing。"
                if not song.verse(choice.sing):
                    return "清唱的两行原创歌词放在 sing 数组，每行四个汉字，不报幕，say 留空。"
                return ""
            return speech_issue(line)

        def speech_issue(line):
            if song.spoken_instead(line,situation,text):
                return "刚才把歌声写成了要朗读的文字。愿意演唱就选可用音轨，想聊天就说自己此刻真正想说的话。"
            if (line and song.CLAIM.search(line) and not any(row["source"]=="song_done" for row in history)):
                return "只有创作或尝试，没有清唱完成回执，不知道对方听到了什么。"
            if line and (situation.get('可选择清唱') or song.TOPIC.search(line)) and song.empty_promise(line,situation):
                return "刚才没有演唱动作。愿意清唱就在 track 填入曲库里一个真实版本的 id，否则说出你现在真实的想法。"
            if not line:
                return ""
            return (habitat.mistaken_side(line,"食物的归属" in situation,history) or
                    discovery.transition_issue(situation,line) or
                    browse.contradiction(line,situation) or grounding.attribution(history,situation,line) or
                    grounding.problem(line,self.s,self.clock(),text,evidence,scene_info=situation) or
                    (self._draft_issue(history,situation,interaction,line) if not proactive and history else ""))

        async def check_draft():
            if not choice or self.generation!=gen:
                return ""
            error=issue(choice.say)
            if (error or not self.harness.official or not choice.say or choice.sing or choice.track
                    or not habitat.physical(choice.say,self.s,self.clock(),music=bool(situation.get("演唱条件")))):
                return error
            return await habitat.audit(self.model.api,self.s,self.clock(),choice.say,choice,text)

        try:
            if ((self.voice_clients or self.caption_clients) and not proactive and
                    not (interaction or attachment or self.continuity.reviewing or "核对检索过程" in situation
                         or navigation.target_request(self.android,text,history[:-1],self.clock())
                         or browse.request(text,history,self.clock()))):
                advice=shared_advice(situation,text,history)
                casual=immediate_voice(situation,text)
                direct=short_topic(situation,text)
                if advice or casual or direct:
                    style_until=time.monotonic()+STYLE_WINDOW
                self.first_voice.prepare(gen,text,history,situation,check=speech_issue,
                                         same_turn=bool(advice or direct or not self.live_call and casual),
                                         reflect=bool(direct or casual and len(text)>12))
            delegate=await self.harness.prepare(situation,text,history,gen,
                SOCIAL_TURNS.get(self.proactive_kind,"") if proactive else "",stimulus,attachment)
            if gen!=self.generation:
                return
            def with_opening(scene):
                if proactive or self.first_voice.gen!=gen:
                    return compact(scene)
                if self.first_voice.line:
                    return compact({**scene,"已经先说出口，别重复":self.first_voice.line})
                if self.first_voice.streaming:
                    return compact({**scene,"同一条语音分段":True})
                if not self.first_voice.beat:
                    return compact({**scene,"有一瞬的感受正在酝酿":True})
                return compact(scene)
            brief=with_opening(situation)
            if delegate:
                choice=await self.model.decide(history,brief,proactive,delegate=delegate)
            else:
                choice=await self.model.decide(history,brief,proactive)
                if (choice and not proactive and not choice.sing and not choice.track and
                        await self.harness.inspect(situation,text,gen,getattr(choice,"probe",()))):
                    if gen!=self.generation:
                        return
                    choice=await self.model.decide(history,with_opening(situation),proactive)
            if gen==self.generation and (note:=getattr(self.model,"review_note","")):
                self.notice("restraint",note)
            reason=await check_draft()
            if gen!=self.generation:
                return
            if reason:
                revised=True
                if "屋" in reason or "食盒" in reason or "茶水台" in reason or "小屋" in reason:
                    self.notice("restraint","现场核对后撤回缺少依据的描述")
                    situation["再看一眼小屋"]=habitat.view(self.s,self.clock())
                correction={**situation,"本轮措辞":reason+" 以已知事实为准，保留自己的语气。"}
                correction.pop("玩笑示例，仅供体会",None)
                if choice.moment:
                    correction["此刻感受"]=choice.moment.feeling
                alternative=await self.model.decide(history,with_opening(correction),proactive)
                if alternative and choice.moment:
                    alternative.moment=choice.moment
                choice=alternative
                if await check_draft():
                    # No stock phrases, memory writes or follow-ups from a rejected draft.
                    choice.say=choice.return_to=choice.ask_word=""
                    choice.sing=[]
                    choice.track=choice.enact=choice.when=choice.progress=""
                    choice.recall=None
                    choice.moment=None
                    choice.look,choice.gesture,choice.next="desk","pause","reflect"
            if (choice and gen==self.generation and choice.track in scores.CATALOG
                    and song.eligible(situation,choice.track) and not proactive):
                ref=choice.track
                try:
                    ready_score=await scores.prepare(ref,self.s["phone_on"])
                except CloudError as err:
                    if gen!=self.generation:
                        return
                    self.notice("failure",str(err))
                    retry={**situation,"曲库":[],"本轮措辞":str(err)+" 这次无法开始演唱。"}
                    choice=await self.model.decide(history,with_opening(retry),False)
                    if choice and (choice.track or choice.sing or issue(choice.say)):
                        choice=None
            if gen==self.generation:
                original=choice.model_copy(deep=True) if choice else None
                choice=await self._spoken_form(choice,history,text,proactive,issue,gen,style_until=style_until)
                if (choice and original and original.say!=choice.say and habitat.physical(choice.say)
                        and await check_draft()):
                    choice=original
                if choice and choice.say and not proactive and not choice.track and not choice.sing:
                    choice.color,choice.force=voice.prosody.intent(text,choice.say,choice.color,choice.force)
        except asyncio.CancelledError:
            return
        except Exception:
            log.exception("model decision failed")
            choice = None
        if gen==self.generation and (not choice or not choice.say or choice.track or choice.sing):
            self.early_audio.clear()
        heard_opening=await self.first_voice.finish(gen,choice,text)
        if gen != self.generation:
            return
        with self.store.db:
            self.thinking, self.phase = None, "idle"
            s, now = self.s, self.clock()
            if not proactive and history:
                self.harness.observed(history[-1]["id"])
            conversation=proactive and self.proactive_kind in SOCIAL_TURNS
            channel=SOCIAL_TURNS.get(self.proactive_kind,"")
            if proactive and (not self.listeners or (channel=="beside" and (not self.company.note(now)
                              or situation.get(company.PUBLIC,{}).get("当前凭据")!=self.leisure["ref"]))
                              or (not conversation and mind.silence_reason(s,now,event=stimulus))
                              or self.store.due(now) or conversation and not self._chat_ready(now,channel)
                              or (stimulus and not world.current(s, stimulus, now))):
                self.considering = None
                self.notice("restraint", "情境已经改变，撤回主动发言")
                self.save()
                return
            cue = mind.signal(history[-1]["text"]) if history and not proactive else "neutral"
            if self.model.retried:
                self.notice("failure","DeepSeek "+self.model.retry_reason+"，已重新请求一次")
            if not choice:
                if not proactive:
                    self.continuity.decision(None,situation,now)
                    self.continuity.reviewing=0
                self.considering = None
                if heard_opening and not proactive:
                    # A real playback receipt survives loss of the remaining
                    # JSON. Never repeat the clause or commit an unverified tail.
                    self.continuity.delivered_opening(self.speech_mid,partial=True)
                    self.last_choice="首句已播放，后续内容未确认"
                    self.notice("failure",self.last_choice)
                    self.save()
                    return
                self.last_choice = "DeepSeek 未能回应"
                if self.correspondence.route!="room":
                    self.correspondence.last_error=self.model.error or "未生成这条回复，请检查电脑端连接。"
                self.notice("failure", self.last_choice)
                self.save()
                return
            source = "model"
            boundary = "" if choice.sing or choice.track else grounding.bound(choice, s, now, history[-1]["text"] if history else "",
                                       cue, evidence, proactive,scene_info=situation)
            if boundary:
                self.notice("uncertain", boundary)
                source = "grounded"
            if not boundary and choice.moment:
                if channel in ("gap","checkin","pursuit","care") and conversation:
                    affect.waiting(s,now,choice.moment)
                if not proactive:
                    if history and history[-1]["role"]=="user":
                        self.experience.register(s,now,choice.moment,history[-1]["id"])
                    resolved=threads.resolve(s,choice.moment,refs)
                    if resolved and not dialogue.SWITCH.search(history[-1]["text"]):
                        # Do not schedule a clarification itself as a fresh inquiry.
                        choice.moment.interest=""
                    if choice.next=="rest":
                        self.contact_after=max(self.contact_after,now+180)
                if self.appraised and self.appraised[0]==gen:
                    _,summary,visible=self.appraised
                    onset=visible or onset
                else:
                    summary=threads.change(s,choice.moment,now,cue)
                if summary:
                    self.impressions=[*self.impressions[-2:],(now,summary)]
            if not proactive:
                if history and self.correspondence.route=="room" and not (boundary or revised or interaction):
                    self.rhythm.exchange.appraise(history[-1],choice.moment)
                final_choice=choice
                if heard_opening and not (choice.say or choice.track or choice.sing or choice.enact or choice.later):
                    final_choice=choice.model_copy(update={"say":heard_opening})
                self.continuity.decision(final_choice,situation,now,revised=revised)
                if final_choice is not choice:self.continuity.delivered_opening(self.speech_mid)
                self.continuity.reviewing=0
            if heard_opening and not (choice.say or choice.track or choice.sing or choice.enact or choice.later):
                # The streamed opening WAS the entire reply. Its actual receipt
                # owns the turn clock even if MAX finished its metadata later.
                delivered=self.rhythm.exchange.last_output
                if delivered is not None and history and history[-1]["at"]<=delivered<=now:
                    self._finished_turn(delivered)
                if not (proactive or boundary or interaction or revised) and history:
                    self._remember_hint(history[-1],choice.recall,now)
                    if not self.followup and choice.next!="rest" and not self.enactment.plan:
                        self._notice_unfinished(history[-1],choice.model_copy(update={"say":heard_opening}),now,
                                                spoken_id=self.speech_mid)
                self.last_choice="已说出感受"
                self.contact_after=max(self.contact_after,now+48)
                s.update(activity="听你说",goal="留意你的反应",last_activity=now)
                self.save()
                return
            if not proactive and not boundary and enactment.CHOICE in situation:
                planned=self.enactment.accept(choice,situation,text,history[-1]["id"],now)
                if choice.enact and not planned:
                    self.continuity.record(history[-1]["id"],"翻手机" if choice.enact=="phone" else "画室",now,"条件不足")
                    self.notice("restraint","动作条件已经改变，未执行也未说出原先的承诺")
                    choice.enact=choice.when=""
                    choice.reword("")
                choice.later=""
            if not boundary and not proactive and not revised:
                if choice.later not in situation.get("闲下来以后可选",{}):
                    choice.later=""
                inclination.decide(s,now,choice,"可选择清唱" in situation)
            if choice.track=="reprise" and situation.get("可重试上次的草稿") and not proactive and self.last_song:
                item=next((m for m in history if m["id"]==self.last_song["message"]),None)
                if item:
                    draft=self.last_song.get("item")
                    self.say(item["text"],"song_ready","nod",score=self.last_song["notes"])
                    if draft:
                        self.last_song["item"]=draft
                    self.save()
                    return
            if song.eligible(situation,choice.track) and not proactive:
                track=ready_score or self.repertoire()[choice.track]
                offset=song.resume(self.last_song,track,situation)
                self.say(track["text"],"song_ready",choice.gesture,choice.look,feeling_at_start=onset,score=track["notes"],track=choice.track)
                self.last_song.update(item=track,offset=offset)
                self.save()
                return
            if choice.sing and situation.get("邀你创作") and not proactive and (words:=song.verse(choice.sing)):
                score,piece=song.compose(s["home"],words,choice.sing,choice.tune,mind.emotion(s,now)["name"])
                self.say(words,"song_ready","nod",feeling_at_start=onset,score=score)
                self.last_song["item"]=piece
                self.save()
                return
            self.company.decide(choice,situation,now)
            if interaction:
                level=interaction["level"]
                line="" if boundary or rapport.mismatch(interaction,history,choice.say) else choice.say
                if line!=choice.say:
                    self.notice("restraint","避免复读或与当下情绪矛盾的措辞")
                s.update(activity=("侧耳听着","皱了皱眉","想自己静一会儿")[level-1],
                         goal=("等你说明","不想再猜","留点空间")[level-1])
                if interaction["kind"] in ("worry","fond"):
                    s.update(activity="在意你的话",goal="听你说")
                target=choice.look if choice.look in ("user","desk","window","lamp") else "user"
                gesture=choice.gesture if choice.gesture not in dialogue.LARGE else ("tilt","pause","shake")[level-1]
                if level==3 and gesture=="smile":
                    gesture="pause"
                if level==3:
                    interaction.update(space_until=now+40,resume_at=now+7)
                if not boundary and interaction["kind"] not in ("fond","worry"):
                    threads.remember(s,history,now,choice.moment,line,interaction=interaction)
                if line:
                    self.say(line,"attitude",gesture,target,feeling_at_start=onset,stress=choice.stress,linger=choice.linger,pause_before=choice.pause_before,resume=choice.resume,rhythm=choice.rhythm,color=choice.color,force=choice.force,
                                pause_kind=choice.pause_kind,rests=choice.rests,deliberate=not proactive and voice.may_reflect(text,careful(text)))
                else:
                    self.acknowledge_by_gesture(history[-1]["id"],target,gesture)
                    self.last_choice="留白"
                self.save()
                return
            if revised:
                self.notice("plan","按实际情况重新斟酌了一次")
            if not proactive and history:
                item=history[-1]
                if self.cfg.test_controls and self.attention.requested:
                    choice.gesture=self.attention.requested
                    choice.look="user"
                word=choice.ask_word
                if (word and word in item["text"] and re.fullmatch(r"[\u3400-\u9fffA-Za-z]{2,15}",word)
                        and re.search(r"[？?]",choice.say) and not self.attention.stance and source=="model"):
                    self.attention.ask_word=word
                    self.attention.ask_until=now+120
                if s["phone_on"] and s["initiative"] and s["retain"] and choice.appraisal=="curious":
                    phone.wonder(s["phone"],phone.relevant(item["text"]),"刚才聊天时想到的疑问",now)
                self._remember_hint(item,choice.recall,now)
            if (not choice.moment and cue=="neutral" and not mind.coexisting(s) and not proactive and source=="model" and
                    not mind.asks_about_mood(history[-1]["text"]) and not experience.profile(s,now).get("tension") and
                    not (s["last_cue"] in ("limit","impatient","panic","soothe") and now-s["cue_at"]<12)):
                # Reappraise subtle content, but a model vote alone cannot create hurt,
                # lower trust, infer a user's mood, or overwrite a recent strong event.
                recent=mind.emotion(s,now).get("pulse",{})
                if choice.appraisal in ("curious","soothe","good_news","praise","loss","strain") and (
                        recent.get("value",0)<.54 or (recent.get("cue")=="good_news" and choice.appraisal=="loss")):
                    mind.react(s,choice.appraisal,now,.56)
            if choice.look == "object" and not self._object_visible(now):
                choice.look = "user"
            explicit=self.attention.requested if not proactive else ""
            if choice.gesture in dialogue.LARGE and choice.gesture!=explicit:
                choice.gesture="listen" if cue in ("loss","strain","hurt") else "nod"
            if not explicit and choice.gesture == "smile" and mind.emotion(s)["name"] in ("难过", "生气", "不耐烦", "担心", "慌张", "害怕"):
                choice.gesture = "pause"
            if not proactive and cue in ("loss", "strain", "hurt", "good_news", "praise"):
                choice.look = "user"
            if conversation:
                source=SOCIAL_TURNS[self.proactive_kind]
                if channel in ("contact","greeting") and s["last_topic"] and s["last_self"]>=s["last_user"]:
                    # Compare locally even after reconnecting, when we intentionally
                    # leave the previous visit out of the model's context.
                    if len(discovery.keywords(choice.say)&discovery.keywords(s["last_topic"]))>=5:
                        choice.say=""
                if (social.is_report(choice.say,reading=discovery.introduced(situation,choice.say)) or rapport.repeats(history,choice.say)
                        or channel!="beside" and social.self_commentary(choice.say)
                        or channel in ("contact","greeting","pursuit","gap","checkin") and
                            social.unprompted_continuation(history,choice.say,contact=channel in ("contact","greeting"))):
                    choice.say=""
                if choice.say:
                    if channel!="beside":
                        choice.look="user"
                    choice.next="listen"
                    if not choice.moment and choice.appraisal in ("curious","soothe") and s["last_cue"] not in ("loss","hurt","strain","panic"):
                        mind.react(s,choice.appraisal,now,.54)
            if proactive and (choice.say == s["last_topic"] or not conversation and self._repeats(history, choice.say)):
                choice.say = ""
            if proactive and self.considering:
                concern, self.considering = self.considering, None
                if choice.say:
                    self.topic = concern["slot"][5:]
                    if self.topic not in choice.say or re.search(r"一定|肯定|恭喜|失败了|通过了|没过|结束了|明天|打算去|准备好|哪一次|要去了吗|最近的事", choice.say):
                        choice.say = f"想起你之前提过的{self.topic}了。后来怎么样，你想聊聊吗？"
                        source = "grounded"
                    self.concerns.close(concern["memory_id"], "asked")
                else:
                    self.store.db.execute("UPDATE concern SET due=? WHERE memory_id=? AND status='open'",
                                          (now+7200,concern["memory_id"]))
            s.update(activity=ACTIVITY[choice.next], goal=GOALS[choice.next], last_activity=now)
            detail=""
            allow_more=(not social.space_wanted(choice.moment) and "换个话头" not in situation
                        and "刚才的口误已澄清" not in situation and not rapport.COMPLIMENT.fullmatch(text))
            if (not proactive and source=="model" and self.correspondence.route=="room"
                    and allow_more and not self.rhythm.departing and not self.attention.stance and not self.attention.ask_word
                    and choice.next!="rest" and "这段时间的感受" not in situation and "近来读到" not in situation):
                if "一起讨论" in situation and (not choice.moment or choice.moment.interest):
                    detail=dialogue.open_detail(item["text"],choice.say,choice.return_to)
                threads.remember(s,history,now,choice.moment,(heard_opening or "")+choice.say,selected=detail)
                if not any(o["ref"]==item["id"] for o in s.get("_openings",())):
                    detail=""
            if choice.say:
                if proactive:
                    s["last_event_kind"] = stimulus.kind if stimulus else ""
                    s["last_initiative"] = self.proactive_kind
                    s["last_topic"] = choice.say if s["retain"] else ""
                    if source=="greeting":
                        s["_greeted_at"]=now
                    s["topics"] = min(2,s["topics"]+1)
                    s["mood"]["connection"] = mind.clamp(s["mood"]["connection"] - .32)
                if (not proactive and source=="model" and "_reserve" in s and
                        "谈到心事" in situation["自己的感受"] and "当时的来源" in (situation.get("这段时间的感受") or {})):
                    phrase=situation["这段时间的感受"]["当时的来源"]["对方原话"]
                    if rapport.key(phrase) and rapport.key(phrase) in rapport.key(choice.say):
                        s["_reserve"]["shared"]=True
                if (not proactive and source=="model" and "一起讨论" in situation and cue=="neutral"
                        and choice.appraisal!="hurt" and len(history)>1):
                    self.experience.add(s,now,"discussion",item["id"])
                if source=="model" and trends.remember_use(s["phone"],situation.get("近来读到",{}),choice.say,now):
                    source="reading"
                spoken=self.say(choice.say,source,choice.gesture,choice.look,proactive,
                                feeling_at_start=onset,stress=choice.stress,linger=choice.linger,pause_before=choice.pause_before,resume=choice.resume,rhythm=choice.rhythm,color=choice.color,force=choice.force,
                                pause_kind=choice.pause_kind,rests=choice.rests,deliberate=not proactive and voice.may_reflect(text,careful(text)))
                if "上一回声音中断过" in situation and self.speaking and 0<len(choice.say)<=32:
                    self.practice.playing=(self.speaking,self.practice.basis("voice"))
                self.discovery.bind(situation,choice.say,self.speaking)
                if source=="model" and not proactive and not revised:
                    self.pocket.tried(gen,spoken)
                # A bid for company has a different clock from an unanswered
                # question. One opportunity, anchored to this pair of turns.
                if (not proactive and allow_more and source=="model" and self.speaking and self.listeners and not self.rhythm.departing
                        and (cue in ("loss","strain") or dialogue.DISTRESS.search(text) or
                             choice.moment and choice.moment.bids.get("倾诉",0)>.55)
                        and affect.reach_for_company(choice.moment,
                             situation.get("此刻想靠近的地方")=="希望有人陪着聊")
                        and not dialogue.SWITCH.search(text) and not dialogue.NO_QUESTIONS.search(text)
                        and not dialogue.REPORTED.search(text)
                        and choice.next!="rest" and not choice.ask_word and not self.attention.stance
                        and s["initiative"] and s["retain"] and not self.missing
                        and not mind.silence_reason(s,now,task=True)
                        and not threads.SENSITIVE.search(text+choice.say) and not social.OPT_OUT.search(text)):
                    asked=dialogue.question(choice.say)
                    wait=social.pause(s,choice.moment,False,self.contact_jitter)
                    wait*=affect.tempo(mind.feelings(s,now),asked)
                    wait=max(10,min(19,wait*1.25)) if asked else max(4.1,min(7.5,wait*.52))
                    self.followup=dict(care=spoken,ref=item["id"],wait=wait)
                elif self.speaking and detail and not self.rhythm.departing and s["initiative"] and s["retain"] and not mind.silence_reason(s,now,task=True):
                    wait=random.uniform(8,15)*(1.35-s["style"]["initiative"]*.6)
                    self.followup=dict(ref=item["id"],quote=detail,wait=wait)
                elif (allow_more and self.speaking and source in ("model","contact","revisit","followup") and choice.next!="rest"
                      and dialogue.question(choice.say) and not choice.ask_word and not self.rhythm.departing
                      and not dialogue.NO_QUESTIONS.search(text) and not dialogue.HESITATE.search(text)
                      and s["initiative"] and s["retain"] and s["topics"]<2
                      and not self.attention.stance and not self.missing and self.listeners
                      and not mind.silence_reason(s,now,task=True)
                      and not threads.SENSITIVE.search(text+choice.say) and not social.OPT_OUT.search(text)
                      and not dialogue.SWITCH.search(text)
                      and cue not in ("strain","loss","hurt") and not dialogue.DISTRESS.search(text)):
                    wait=social.pause(s,choice.moment,proactive,self.contact_jitter)
                    if choice.moment and choice.moment.aims:
                        wait=max(4,wait*affect.tempo(mind.feelings(s,now),True))
                    self.followup=dict(question=spoken,wait=wait)
                    # Her question does not erase the other person's unfinished story.
                    if not proactive and not dialogue.REPORTED.search(text):
                        clue=self.rhythm.expectation(text,choice.say,choice.moment,
                                speech=item["source"]=="speech",jitter=self.contact_jitter)
                        if clue:
                            self.followup["impression"]=clue["gap"]
                            self.followup["wait"]=(wait+clue["wait"])/2
            else:
                if proactive:
                    self.face(choice.look,choice.gesture)
                else:
                    self.acknowledge_by_gesture(item["id"],choice.look,choice.gesture)
                self.last_choice = "安静观察" if proactive else "留白"
                if not proactive and not (choice.moment and choice.moment.interest):
                    self.contact_after=max(self.contact_after,now+(180 if choice.next=="rest" else 48))
                self.notice("restraint", "暂时没有开口")
            if (not proactive and source=="model" and not self.followup and not boundary
                    and not revised and not interaction and "刚才的口误已澄清" not in situation and self.correspondence.route=="room"
                    and (self.speaking or not choice.say) and not choice.ask_word and choice.next!="rest"):
                self._notice_unfinished(item,choice,now)
            if self.enactment.plan:
                self.followup=self.rhythm.waiting=None
            elif not proactive and self.speaking and source=="model" and not (boundary or interaction or revised):
                self._stay_with_feeling(item,choice,now,self.speech_mid)
            self.save()

    def _remember_hint(self,item,hint,now):
        if self.attention.accept(item["text"],hint,now) and item["id"]>0 and self.s["retain"]:
            self.recall.index(item["id"],item["text"],hint)
            if hint.follow and hint.follow in hint.quote and self.concerns.track(
                    item["text"],item["id"],now,proposed=hint.follow):
                self.notice("memory","从明确说出的计划中记下一个问候机会")

    def _stay_with_feeling(self,item,choice,now,spoken):
        """A high-salience exchange has a short clock even after a one-line response."""
        rhythm=self.rhythm
        s=self.s
        if (not rhythm.exchange.marked(item["id"],now) or not choice.say or not spoken
                or choice.next=="rest" or choice.ask_word or choice.sing or choice.track
                or not s["initiative"] or not s["retain"] or not self.listeners or not self.engaged
                or s["topics"] or self.attention.holding or self.attention.stance or self.missing
                or self.correspondence.route!="room" or mind.silence_reason(s,now,task=True)
                or rhythm.departing or social.space_wanted(choice.moment)
                or dialogue.NO_QUESTIONS.search(item["text"]) or social.OPT_OUT.search(item["text"])
                or social.GIVES_TIME.search(choice.say) or threads.SENSITIVE.search(item["text"]+choice.say)
                or routine.drowsiness(s,now)>.69):
            return False
        pressure=rhythm.exchange.focus["priority"]
        # This is an opportunity, not a scheduled utterance. A new word,
        # owner change or failed playback cancels it before generation.
        delay=(8-3*pressure)*self.contact_jitter*affect.tempo(mind.feelings(s,now),True)
        self.followup=dict(gap="在意这句话",ref=item["id"],tail=spoken,again=True,personal=True,
                           wait=min(9.,max(4.2,delay)))
        if not self.speaking:
            at=rhythm.exchange.last_output
            if at is None or not item["at"]<=at<=now:
                self.followup=None
                return False
            self._start_wait(at)
        return True

    def _notice_unfinished(self,item,choice,now,*,spoken_id=None):
        """An unfinished story is not contingent on her having asked a question."""
        s=self.s
        text=item["text"]
        if (not s["initiative"] or not s["retain"] or not self.listeners or not self.engaged
                or s["topics"] or self.attention.holding or self.attention.stance or self.missing
                or mind.silence_reason(s,now,task=True) or self.rhythm.departing
                or dialogue.SWITCH.search(text) or dialogue.NO_QUESTIONS.search(text)
                or rapport.COMPLIMENT.fullmatch(text)
                or (dialogue.REPORTED.search(text) and not self.rhythm.exchange.marked(item["id"],now))
                or social.OPT_OUT.search(text) or threads.SENSITIVE.search(text+choice.say)):
            return
        if spoken_id and self._stay_with_feeling(item,choice,now,spoken_id):
            return
        gap=self.rhythm.expectation(text,choice.say,choice.moment,
                    speech=item["source"]=="speech",jitter=self.contact_jitter)
        if not gap:
            return
        ref=item["id"]
        gap["wait"]=max(4.2,gap["wait"]*affect.tempo(mind.feelings(s,now),False))
        self.followup=dict(**gap,ref=ref,tail=self.speech_mid if self.speaking else spoken_id or ref)
        if not self.speaking:
            self._start_wait(now)

    def _object_visible(self, now):
        if any(x["visible"] and not world.stale(x,"object",now) for x in self.s.get("objects",{}).values()):
            return True
        return any(k in self.s["world"] and self.s["world"][k].get("visible", True)
                   and not world.stale(self.s["world"][k], k, now) for k in ("object", "scene"))

    def start_journal(self, requested=False):
        """An optional private activity. Its input excludes people's records and sensor media."""
        if self.thinking or self.speaking or not self.s["retain"] or not self.cfg.model or not self.model.ready:
            return False
        if not requested and (not self.engaged or self.model.blocked):
            return False
        now = self.clock()
        self.last_journal_attempt = now
        s = self.s
        previous=self.store.journal()
        ideas=list(reflection.materials(self,now,previous))[:2]
        if not ideas:
            if requested:
                self.notice("restraint","这次没有新的经历值得写下")
                self.save()
            return False
        mood = mind.emotion(s,now)["name"]
        self.generation += 1
        self.phase = "writing"
        s.update(activity="写手记", goal="留住此刻", last_activity=now)
        self.face("desk", "look")
        self.notice("goal", "开始一篇房间手记")
        self.thinking = asyncio.create_task(self._journal(self.generation, now, ideas, mood, requested, previous))
        self.save()
        return True

    async def _journal(self, gen, now, ideas, mood, requested, previous):
        result=None
        try:
            for attempt,idea in enumerate(ideas):
                if gen!=self.generation or not self.s["retain"]:
                    return
                if not idea.current(self):
                    continue
                scene=reflection.prompt(self.s,now,idea,previous,retry=bool(attempt))
                result=await self.model.write_journal(scene,mood)
                if gen!=self.generation:
                    return
                if not result or not result.text:
                    break
                if not reflection.repeated(result.text,previous):
                    break
                result=None
        except asyncio.CancelledError:
            return
        except Exception:
            log.exception("journal generation failed")
            result = None
        if gen != self.generation:
            return
        with self.store.db:
            self.thinking = None
            self.phase = "idle"
            self.s.update(goal="安静陪伴", activity="小憩", last_activity=self.clock())
            self.s["mood"]["curiosity"] = mind.clamp(self.s["mood"]["curiosity"]-.25)
            if (result and result.text and self.s["retain"] and idea.current(self)
                    and not reflection.repeated(result.text,self.store.journal())):
                mid = self.store.write(now, mood, idea.subject, result.text)
                self.experience.add(self.s,now,"journal",ref=str(mid))
                if not requested and self.s["initiative"] and result.offer and not self.rhythm.waiting:
                    self.s["project"] = dict(journal_id=mid, stage="待分享", until=now+6*3600)
                    self.notice("plan", "等双方都有兴致，再问要不要听手记")
                self.notice("action", "写完一篇房间手记，收进了记忆")
            else:
                self.notice("uncertain", "暂时没有合适的新内容，未写入手记")
            self.save()

    @staticmethod
    def _repeats(history, text):
        from .store import terms
        keys = terms(text)
        return bool(keys) and any(len(terms(r["text"]) & keys) / len(keys) > .64
                                  for r in history[-6:] if r["role"] == "assistant")

    def _deliver(self, task, now):
        blocked = mind.silence_reason(self.s, now, task=True)
        if not self.listeners:
            blocked = "客户端离线，等下次连接"
        if blocked:
            if self.held_task != (task["id"], blocked):
                self.held_task = (task["id"], blocked)
                self.notice("restraint", "约定到期 · " + blocked)
                self.save()
            return
        if self.phase in ("initiating", "writing", "reading",*THINKING) or self.s["home"]["job"]:
            self.interrupt("先履行约定", False)
        if self.phase != "idle":
            return
        self.held_task = None
        self._wake(now)
        if self.store.set_task(task["id"], now, "delivered"):
            self.s.update(goal="履行约定", activity="提醒")
            self.say("刚才约好的，" + task["text"] + "。" if now-task["due"] < 60 else
                     "之前约好的提醒，等到现在才能告诉你。" + task["text"] + "。", source="task", proactive=True)
            self.save()

    def phone_feedback(self,event):
        with self.store.db:
            if not phone.find(self.s["phone"],event.bvid):
                return False
            if not self.store.once(event.id,self.clock()):
                return True
            phone.feedback(self.s["phone"],event.bvid,event.rating)
            self.discovery.record(phone.find(self.s["phone"],event.bvid))
            if event.rating=="doubt":self.practice.invalidate()
            self.notice("learn",{"doubt":"这条说法待核实，停止引用","less":"以后不主动选这个话题",
                "more":"下次可以再看看这个方向","reset":"恢复原先的兴趣权重"}[event.rating])
            self.save()
            return True

    def start_reading(self,topic="",*,requested=False,app="auto",private=False,project=None,chosen=False):
        s, now = self.s, self.clock()
        p=s["phone"]
        if self.phase!="idle" or self.attention.holding or self.floor_until>now or self.store.due(now):
            return "先等这轮说完，或处理到期的约定。"
        if s["life"]["mode"]!="awake":
            return "等我吃完或者醒了再翻手机吧。"
        if not s["retain"]:
            return "临时对话不做阅读笔记。开启保留记录后再试。"
        if not self.cfg.model or not self.model.ready:
            return "还没连上 DeepSeek。连上后我再翻翻。"
        parent=None if topic or chosen else phone.follow_up(p,now)
        if not topic and not requested and not project:
            spent=phone.used(p,now)
            # Preserve an existing line of inquiry. A busy day still leaves
            # room for a fresh newspaper and a look at changing expressions.
            if not parent and not p["want"] and spent in (1,6,10) and trends.due_posts(p,now):
                topic,parent=trends.POSTS,None
            elif (not parent and not p["want"] or spent in (2,4,6,9,11)) and (fresh:=trends.next_topic(p,now)):
                topic,parent=fresh,None
        if app in trends.SOURCES:
            topic=trends.NEWS if app=="news" else trends.SLANG
            parent=None
        if not topic:
            coverage=self.discovery.library().breadth(now) if not (parent or requested or project) else None
            topic=parent["topic"] if parent else phone.choose(p,now,coverage=coverage)
        basis=0
        if app=="auto" or topic in trends.DAYS:
            app=phone.select_app(p,parent,topic)
            if not (requested or parent or project or topic in trends.DAYS):
                app,basis=self.practice.alternative(app)
        if app not in phone.APPS:
            return "这款应用还没接入。"
        if not topic or topic not in phone.TOPICS:
            return "选一个我手机里有的兴趣吧。"
        if not requested:
            if not s["phone_on"] or not s["initiative"] or (not private and (mind.silence_reason(s,now) or not self.listeners)):
                return "现在不方便翻手机。"
            if phone.used(p,now)>=phone.LIMIT or now<phone.next_time(p,now):
                return "今天先看到这里。"
            def after_notice(when):
                # Departure rechecks the conversational floor on delivery.
                # Its own speech must not re-enter silence_reason or reselect
                # the topic, app, parent question or learning variant.
                if (not s["phone_on"] or not self.model.ready or self.model.blocked
                        or phone.used(p,when)>=phone.LIMIT or when<phone.next_time(p,when)):
                    self.notice("restraint","阅读条件变了，这次没有拿起手机")
                    return
                self._open_reading(when,topic,app,parent,requested,project,chosen,basis)
            if (not project and not phone.continuing(p,now) and
                    self.departure.consider("phone",now,after_notice)):
                return ""
        self._open_reading(now,topic,app,parent,requested,project,chosen,basis)
        return ""

    def _open_reading(self,now,topic,app,parent,requested,project,chosen,basis):
        s=self.s
        p=s["phone"]
        if not requested or chosen:
            phone.begin(p,s,now)
        if parent:
            parent["pursued"]=True
        if topic in trends.DAYS:
            trends.attempted(p,topic,now)
        p.update(last_attempt=now,error="",last_app=app)
        if not project:
            self.living.pause(now)
        home.move(s["home"],"sofa",now)
        self.screen=dict(app=app,cards=[],stage="search",cursor=0,at=now)
        self.generation+=1
        self.reading_topic=parent["focus"] if parent else topic
        self.phase="reading"
        s.update(goal="想弄明白一件事",activity="翻手机",last_activity=now)
        self.last_choice="翻手机 · "+self.reading_topic
        if now-s["cue_at"]>12:
            mind.react(s,"curious",now,.58)
        self.face("desk","tilt")
        s["focus"]="手机 · "+phone.source(app)
        self.notice("action","拿起手机 · 正在查找"+phone.source(app)+"的公开内容")
        self.notice("goal",parent["question"] if parent else phone.TOPICS[topic][0])
        self.thinking=asyncio.create_task(self._read_page(self.generation,topic,requested,parent,app,project,chosen,basis))
        if (not project and self.screens and (not requested or chosen and self.enactment.plan and not self.enactment.plan.report)):
            self.company.reader=self.thinking
        self.save()

    async def _read_page(self,gen,topic,requested,parent,app,project=None,chosen=False,basis=0):
        from .cloud import CloudError, Moderated
        note=None
        error=""
        async def glanced(items,index):
            # The visible list comes from the same query subsequently used for inference.
            # Don't retain unread excerpts or prolong browsing without a connected screen.
            if self.screens and not self.cfg.test_controls:
                if not self.company.owns(gen):
                    raise asyncio.CancelledError
                current=items[index-1] if index else items[0] if items else None
                self.screen=dict(app=app,stage="read" if index else "choose",cursor=0,at=self.clock(),
                                 cards=[] if not current else [dict(title=current["title"],snippet=current["text"][:120] if index else "")])
                self.publish()
            elif self.screens:
                cards=[dict(id=x["id"],title=x["title"],published=x.get("published",""),
                            snippet=x["text"].replace("\n"," ")[:118]) for x in items]
                for position in ([index-1] if index else range(len(cards))):
                    if not self.company.owns(gen):
                        raise asyncio.CancelledError
                    if not self.screens:
                        break
                    self.screen=dict(app=app,cards=cards,stage="read" if index else "scroll",cursor=position,at=self.clock())
                    self.publish()
                    await asyncio.sleep(2.3 if index else 1.33)
                if not index and self.company.owns(gen):
                    self.screen.update(stage="choose")
                    self.publish()
        try:
            if self.screens:
                await asyncio.sleep(.65)
            seen=self.discovery.seen()|{n["id"] for n in self.s["phone"]["notes"]}
            p=self.s["phone"]
            known=[n["term"] for n in p["notes"] if n.get("term")]
            variant=p.get("recent_reads",{}).get(topic,{}).get("tries",1)-1
            note=await phone.read(self.model.api,topic,seen,parent,app=app,progress=glanced,
                                  now=self.clock(),variant=variant,known=known)
            if note and gen==self.generation and self.thinking is asyncio.current_task():
                if receipt:=await self.android.visit(app,note,gen,discussion=app=="bili"):
                    views=receipt.pop("公开留言",[])
                    if views:
                        note["comments"]=views
                    note["device"]=receipt
        except asyncio.CancelledError:
            return
        except CloudError as err:
            error=str(err)
        except Exception as err:
            log.exception("public reading failed")
            error="阅读处理失败，未保存。"+type(err).__name__
        if not self.company.owns(gen):
            return
        with self.store.db:
            foreground=self.thinking is asyncio.current_task()
            if self.company.reader is asyncio.current_task():
                self.company.reader=None
            if foreground:
                self.thinking=None
            self.screen,self.reading_topic=None,""
            now=self.clock()
            s=self.s
            p=s["phone"]
            if self.phase=="reading":
                self.phase="idle"
            # The mic may already have released the reading phase before ASR finishes.
            if self.phase=="idle" and s["activity"]=="翻手机":
                s.update(activity="若有所思",goal="整理心情",last_activity=now)
            allowed=foreground and not self.attention.holding and not self.store.due(now) and not mind.silence_reason(s,now,task=True)
            if note and not trends.fresh(note,now):
                note,error=None,"阅读过程中已过期，未记入新消息。"
            leisure=(not project and (not requested or chosen and self.enactment.plan and not self.enactment.plan.report)
                     and s["initiative"] and s["retain"] and s["phone_on"] and (self.screens or s["background"])
                     and not s["quiet"] and not s["busy"] and not self.store.due(now))
            if not requested or chosen:
                phone.after_read(p,now,bool(note),bool(leisure))
            if not note:
                engagement.result(s,now,"phone",blocked=True)
                phone.missed(p,topic,now)
                browse.receipt(p,now,app,"未能核实",reason=error)
                if topic in trends.DAYS and p["want"]==topic:
                    p.update(want="",reason="")
                p["error"]=error
                self.notice("failure",error)
                self.last_choice="还没找到合适的材料"
                if chosen:
                    plan=self.enactment.finished(now,error=error)
                    requested=bool(plan and plan.report)
                if requested and allowed:
                    self.say("唔……刚才没找到能确认的内容。","reading","pause")
            else:
                note["at"]=now
                p.update(last_miss="",miss_count=0)
                p.get("rest_topic",{}).pop(topic,None)
                if note.get("corrected"):
                    self.notice("failure",note["corrected"]+"，仅重做记录后通过。")
                if note.get("skipped"):
                    self.notice("uncertain",note["skipped"])
                known=any(r["id"]==note["id"] or r["title"]==note["title"] for r in p["notes"])
                engagement.result(s,now,"phone",new=not known,repeat=known,meaningful=bool(parent or project or p["want"]==topic))
                phone.keep(p,note,now)
                self.discovery.record(note)
                browse.receipt(p,now,app,"已核对",count=1,ref=note["id"])
                p["pending"]=""
                if p["want"]==topic:
                    p.update(want="",reason="")
                s["mood"]["curiosity"]=mind.clamp(s["mood"]["curiosity"]-.19)
                self.last_choice="读完一段，留下疑问"
                felt=self.experience.reading(s,now,note)
                if felt and foreground and now-s["last_user"]>8:
                    mind.react(s,affect.READING[felt][1],now,.42,surprise=.72 if felt=="惊喜" else 0.,external=True)
                self.notice("learn","记下公开资料的出处 · "+topic)
                if chosen:
                    plan=self.enactment.finished(now,note=note)
                    requested=bool(plan and plan.report)
                if requested and allowed:
                    self._share_note(note,now,plan.report if chosen else "")
                else:
                    if foreground:
                        self.face("desk","nod")
                    if leisure:
                        self._linger(note,now)
            if not (requested or chosen or parent or project or topic in trends.DAYS):
                self.practice.record("page",bool(note),used=basis,subject=app,ref=note["id"] if note else "")
            if project:
                self.living.read_result(project,now,note,error)
            self.save()

    def _linger(self,note,now,*,requested=False):
        """Keep an actual article on screen between visits. The room clock remains interruptible."""
        s=self.s
        p=s["phone"]
        tired=routine.drowsiness(s,now)
        seconds=phone.reading_span(s,note,tired)
        receipt=note.get("device") or {}
        live=self.android.public()
        front=live.get("app","")
        device=bool(receipt.get("核对到同一标题") and live["connected"] and live["state"] in navigation.PUBLIC
                    and (front=="reader" or company.FEEDS.get(front)==note["app"])
                    and (not receipt.get("应用") or receipt["应用"]==android.LABELS.get(front)))
        if not requested and phone.continuing(p,now):
            # after_read already reserved the earliest next network visit.
            # A brief excerpt mustn't pull it forward or spawn a new lookup
            # just as the clock moves on to a meal.
            seconds=max(seconds,(p.get("next_auto") or now)-now)
            p["next_auto"]=now+seconds
        self.leisure=dict(until=now+seconds,look=now+min(32,seconds*.4) if device and not requested else 0,ref=note["id"],
                          front=front if device else "",**company.Company.schedule(now,seconds))
        if device and self.android.reading.rows:
            self.android.reading.bind(self.leisure,now,tired)
            self.leisure.update(flow=True,look=0)
        self.screen=dict(app=note["app"],stage="dwell",at=now,cursor=0,on_device=device,
                         cards=[dict(title=note["title"],snippet=note.get("quote","")[:120])])
        self.reading_topic=note["topic"]
        if self.phase in ("idle","reading") and self.floor_until<=now:
            self.phase="reading"
            s.update(activity="翻手机",goal="看一会儿"+phone.source(note["app"]),last_activity=now)

    def _put_down(self,now):
        self.company.drop(now)

    async def _turn_page(self,gen,app):
        try:
            result=await navigation.explore(self.android,app,gen)
            if gen==self.generation and self.leisure and result:
                now=self.clock()
                self.screen.update(at=now,stage="dwell",cursor=self.screen["cursor"]+1)
                if self.android.reading.rows:
                    self.leisure.update(flow=True,look=0)
                    self.android.reading.bind(self.leisure,now+.4,routine.drowsiness(self.s,now))
                elif self.screen["cursor"]<3 and now+34<self.leisure["until"]:
                    self.leisure["look"]=now+random.uniform(19,29)
                self.notice("sense","专用安卓操作后，已核对变化的画面")
        finally:
            if gen==self.generation and self.leisure:
                self.thinking=None
                self.publish()

    def _reading_clock(self,now):
        s,p,item=self.s,self.s["phone"],self.leisure
        stop=(not self.company.valid(now) or not self.listeners and not s["background"]
              or self.pending_stimulus or self.store.due(now)
              or s["routine_on"] and now-max(s["last_user"],s["last_spoke"],self.connected_at or self.boot_at)>=180
              and routine.schedule(s["life"],now))
        # A page expiring or becoming private must not cancel a real reply.
        if stop:
            if self.phase=="reading" or self.phase=="initiating" and self.proactive_kind==company.VISIT:
                self.interrupt("先放下手机",False)
            else:
                self._put_down(now)
            self.save()
            return
        watching=not (self.thinking or self.speaking or self.phase!="reading" or self.floor_until>now
                      or self.typing_until>now or self.attention.holding)
        if self.screen.get("on_device"):
            eyes=self.android.reading
            before=eyes.public(item,now)
            eyes.advance(item,now,watching,routine.drowsiness(s,now))
            path=eyes.public(item,now)
            if before!=path:
                self.publish()
            if path and item.get("ref") and self.screen["app"]!="document":
                item.update(flow=True,look=0)
                if (now>=path["end"]+.32 and item.get("chosen_page")!=path["page"]
                        and now+7<item["until"] and not self.followup and not self.rhythm.waiting):
                    # Re-check the very page that was read before selecting a gesture.
                    item.update(chosen_page=path["page"],look=now)
            elif item.get("flow"):
                item["look"]=0
        if not watching:
            return
        if now>=item["until"]:
            self._put_down(now)
            if (not item.get("manual") and not self._prefer_room(now) and phone.continuing(p,now) and now>=phone.next_time(p,now) and not self.model.blocked
                    and not self.followup and not self.rhythm.waiting and not self.attention.stance
                    and s["mood"]["curiosity"]>.14 and routine.drowsiness(s,now)<.9
                    and not self.start_reading(private=True)):
                return
            self.face("window","blink")
            self.save()
        elif not self.company.opportunity(now) and item["look"] and now>=item["look"]:
            item["look"]=0
            self.thinking=asyncio.create_task(self._turn_page(self.generation,self.screen["app"]))

    def _share_note(self,note,now,report=""):
        if report:
            self.s.update(goal="聊刚才那一段",activity="分享刚读到的事")
            line=phone.requested_line(note,report,now)
            self.say(line,"reading","tilt","user")
            if self.speaking and (report!="公开留言" or note.get("comments")):
                self.discovery.pending=(self.speaking,note["id"])
            return
        s=self.s
        s["phone"].update(pending="",last_shared=note["id"],shared_at=now)
        s.update(goal="想和你聊聊",activity="分享刚读到的事")
        self.say(phone.sentence(note,now-note["at"]<300,now=now),"reading","tilt","user")

    def _prefer_room(self,now):
        s=self.s
        h=s["home"]
        return (s["living_on"] and not h["plan"] and not h["job"] and not s["busy"]
                and not s["quiet"] and s["initiative"] and s["retain"] and s["life"]["mode"]=="awake"
                and now>=max(h["next_move"],h["paused_until"]) and engagement.change_of_scene(s))

    def _phone_idle(self,now,idle,project):
        s=self.s
        p=s["phone"]
        if (not (s["phone_on"] and s["retain"] and self.cfg.model and self.model.ready)
                or not (self.engaged or self.connected_at is not None and now-self.connected_at>=90)
                or self.model.blocked or project or self.attention.holding or mind.silence_reason(s,now,task=True)
                or (s["last_cue"] in ("strain","loss","hurt") and now-s["cue_at"]<600)):
            return False
        if (not self._prefer_room(now) and idle>=(22 if phone.continuing(p,now) else 42) and phone.free_to_read(s,now)
                and not self.rhythm.stay(self,now) and not self.followup and not self.rhythm.waiting):
            return not self.start_reading()
        return False

    def _phone_reply(self,text,now):
        p=self.s["phone"]
        recent=(phone.find(p,p["last_shared"]) or self.discovery.find(p["last_shared"])) if now-p["shared_at"]<480 else None
        if recent and self.s["retain"]:
            reaction=phone.rating(text)
            if reaction and (self.cfg.test_controls or reaction=="doubt"):
                if not phone.find(p,recent["id"]):
                    phone.keep(p,recent,now)
                phone.feedback(p,recent["id"],reaction)
                if reaction=="doubt":self.practice.invalidate()
                self.discovery.record(recent)
                self.notice("learn","调整后续选题或暂停引用")
                self.say({"doubt":"嗯，这个说法先打个问号。我再看到别的来源时对一对。",
                          "more":"我也想接着弄明白。下次再找找看。","less":"好，我就不再主动提这个了。"}[reaction],"reading")
                return True
            if re.fullmatch(r"(?:这是|你|你是|你从|你在哪|在)?(?:哪儿|哪|哪里|什么地方)(?:看的|看到的|刷到的|读到的|学的|看到|知道的)(?:呀|啊|呢)?|(?:给我)?(?:看看)?(?:出处|来源|链接)(?:呢|是什么|在哪|发我)?",text):
                when=recent.get("published","")
                self.say(phone.source(recent.get("app","bili"))+(" "+when+" 的" if when else "的")+"《"+
                         recent["title"][:48]+"》。"+("读了其中一段。" if recent["topic"]==trends.SLANG else "我看的是摘要。")+"链接还在我手机里。","reading","look","desk")
                return True
        if trends.want(text) or trends.select(p,text,now):
            return False
        if re.search(r"(?:你|刚才|最近|手机|今天|这两天).{0,8}(?:刷到|读到|看了啥|学到|看了什么|刷了什么|翻到|在看什么视频|学了什么|手机里有什么)",text):
            if not self.cfg.test_controls and self.model.ready:
                return False
            if p["notes"]:
                self._share_note(next((n for n in p["notes"] if trends.fresh(n,now)),p["notes"][0]),now)
            else:
                self.say("手机上还没有新笔记。","reading","pause","desk")
            return True
        if re.fullmatch(r"你(?:最|现在|最近|今天|还有)?(?:对什么好奇|在好奇什么|有什么(?:想知道的|好奇的|疑问)|好奇什么|想了解什么)(?:呀|啊|呢|吗)?",text):
            topic=p["want"] or phone.choose(p,now)
            question=(p["notes"][0]["question"] if not p["want"] and p["notes"]
                      else phone.TOPICS[topic][0] if topic else "")
            self.say("我在想，"+question if question else "这会儿我倒想放空一下。","curiosity","tilt")
            return True
        app=next((a for a,pattern in (("zhihu","知乎(?:专栏)?"),("science","科普中国"),("douyin","抖音")) if re.search(pattern,text)),"")
        browse=re.sub("知乎(?:专栏)?|科普中国|抖音","B站",text)
        if self.cfg.test_controls and phone.is_request(browse):
            topic=phone.relevant(text)
            if not topic and not phone.browse_any(browse):
                self.say("这个方向我手机里暂时搜不到。你是在哪儿听说的？","curiosity","tilt")
                return True
            if problem:=self.start_reading(topic,requested=True,app=app or ("bili" if re.search("[bB]站|哔哩哔哩",text) else "auto")):
                self.say(problem,"reading","pause")
            return True
        return False

    def _end_day_activity(self,now):
        life=self.s["life"]
        if life["mode"]=="meal":
            ended=now>=life["until"]
            state="已吃完" if ended else "已暂停"
            self.store.db.execute("""UPDATE intention SET state=? WHERE domain='画室'
                        AND state='正在用餐' AND at<=?""",(state,life["since"]))
            if hasattr(self,"enactment") and self.enactment.last.get("结果")=="正在用餐":
                self.enactment.last.update(at=min(life["until"],now),结果=state)
                if self.enactment.trace is not None and "activity" in self.enactment.trace:
                    self.enactment.trace["activity"]["result"]=state
        return routine.finish(life,now)

    def _wake(self,now,stop_meal=False):
        life=self.s["life"]
        if life["mode"]=="sleep" or stop_meal and life["mode"]=="meal":
            event=self._end_day_activity(now)
            home.move(self.s["home"],"rug",now)
            self.s.update(activity=event,goal="听你说",last_activity=now)
            self.notice("goal",event)

    def _begin_day_activity(self,mode,now,nap=False):
        life=self.s["life"]
        if mode=="meal" and (not self.s["routine_on"] or not routine.available(life,now)):
            self.notice("restraint","没有可取用的餐食" if self.s["routine_on"] else "作息已关闭")
            return False
        if life["mode"]!="awake":
            self._end_day_activity(now)
        self.living.pause(now)
        if self.leisure or self.company.reader:
            self._put_down(now)
        home.move(self.s["home"],"bed" if mode=="sleep" else "kitchen",now)
        label=routine.start(life,mode,now,nap)
        self.s.update(activity=label,goal="休息" if mode=="sleep" else "吃点东西",last_activity=now)
        self.pending_stimulus=None
        self.last_choice=label
        self.notice("goal",label+" · 模拟作息")
        self.face("desk","pause" if mode=="sleep" else "look")
        return True

    def _drowsy(self,now):
        """A non-verbal breath on screen, independent of the urge to chat."""
        s=self.s
        life=s["life"]
        if (not self.screens or not s["routine_on"] or self.phase!="idle" or life["mode"]!="awake"
                or self.enactment.plan or self.continuity.pending
                or self.attention.holding or self.typing_until>now or self.floor_until>now
                or s["presence"]!="here" or self.pending_stimulus or s["home"]["job"]
                or self.followup or self.missing or self.rhythm.waiting and self.rhythm.waiting["due"]<now+8
                or s["last_cue"] in ("loss","strain","panic","hurt") and now-s["cue_at"]<120):
            return False
        if now<self.yawn_until:
            return True
        if now<life.get("next_yawn",0) or now-max(s["last_user"],self.voice_ended)<3:
            return False
        tired=routine.needs(life,now)["tired"]
        if tired<.64 or now-max(self.connected_at or self.boot_at,life.get("last_wake",0))<9+74*(.94-tired):
            return False
        life.update(last_yawn=now,next_yawn=now+random.uniform(260,450)*(1.+4*(.94-tired)))
        routine.record(life,now,"打了个哈欠")
        self.last_air=now
        self.next_air=now+random.uniform(29,62)
        self.soft_yawn=tired>=.8 if self.soft_yawn is None else not self.soft_yawn
        self.yawn_until=now+DURATIONS["yawn"]
        self.face("user","yawn")
        self.notice("action","打了个哈欠")
        self.save()
        return True

    def _audible_breath(self,now,reflex="",gain=.83):
        """Sparse physical cues. Never take the floor or advance a chat clock."""
        s=self.s
        if (not self.screens or s["presence"]!="here" or s["quiet"] or s["busy"]
                or self.speaking or now<max(self.floor_until,self.typing_until,self.yawn_until)
                or self.attention.holding or self.enactment.plan or self.continuity.pending
                or self.followup or self.rhythm.waiting or now-self.last_air<12 or now-self.last_murmur<4):
            return
        if not reflex:
            if (now<self.next_air or self.phase!="idle" or not s["routine_on"] or s["home"]["job"]
                    or self.pending_stimulus or self.missing or now-max(s["last_user"],self.voice_ended)<6):
                return
            sleeping=s["life"]["mode"]=="sleep"
            depth=routine.drowsiness(s,now)
            gain=.39 if sleeping else .58+.34*depth
            options=("exhale","nose","cycle") if sleeping else ("nose","exhale","light","cycle") if depth>.61 else ("nose","exhale","light")
            name=random.choice([cue for cue in options if cue!=self.air_take])
            self.air_take=name
            self.next_air=now+random.uniform(43,91)*(1.-.38*depth)
        else:
            name=reflex
            self.next_air=max(self.next_air,now+26)
        self.last_air=now
        self.act("breath",name=name,gain=round(gain,2),rate=round(random.uniform(.953,1.043),3))
        self.publish()

    def _day_tick(self,now):
        s=self.s
        life=s["life"]
        if life["mode"]!="awake" and now>=life["until"]:
            was=life["mode"]
            self.experience.add(s,life["until"],was)
            label=self._end_day_activity(now)
            home.move(s["home"],"rug",now)
            s["home"]["paused_until"]=now+22
            if was=="sleep":
                s["mood"]["rest"]=.1
            if self.phase=="idle" and self.floor_until<=now and not self.attention.holding:
                s.update(activity=label,goal="安静陪伴",last_activity=now)
                self.face("window","blink" if was=="sleep" else "look")
            self.notice("goal",label+" · 模拟作息")
            self.save()
            return
        if (not s["routine_on"] or life["mode"]!="awake" or self.phase!="idle" or
            self.floor_until>now or self.attention.holding or self.missing or self.pending_stimulus
            or self.rhythm.stay(self,now) or self.store.due(now) or now-max(s["last_user"],s["last_spoke"],self.connected_at or self.boot_at)<180
            or self.attention.public(now)["stance"]=="倾听" or self.considering):
            return
        if mode:=routine.schedule(life,now):
            if self.departure.consider(mode,now,lambda t:self._begin_day_activity(mode,t)):
                return
            self._begin_day_activity(mode,now)
            self.save()

    def _daily_reply(self,action,now,text):
        s=self.s
        life=s["life"]
        active=life["mode"]
        needs=routine.needs(life,now)
        woke=0<=now-life["last_wake"]<90
        if action in ("sleep","meal"):
            if active==action:
                self.say("正吃着呢。你呢？" if action=="meal" else "嗯……", "routine","smile")
                return
            if not self._begin_day_activity(action,now,"会" in text or "午" in text):
                self.say("食盒里已经空了。" if s["routine_on"] else "现在没开模拟作息。","routine","pause")
                return
            if action=="meal":
                self.say("好，今天就吃"+life["food"]+"。","routine","smile","desk")
            else:
                self.say("那我先眯一会儿。你叫我就好。" if life["until"]-now<=1200 else
                         "嗯，我也有点困了。晚安。","routine","pause","desk")
            return
        if action=="wake":
            reply="嗯……醒了。刚才叫我啦？" if woke else "我醒着呢，怎么啦？"
        elif action=="food":
            if active=="meal":
                reply="我在吃"+life["food"]+"呢。"
            elif now-life["last_meal"]<5*3600:
                reply="吃过啦。刚吃的"+life["last_food"]+"。"
            elif "吃了什么" in text and life.get("last_food"):
                reply="上次吃的是"+life["last_food"]+"。"
            else:
                food=routine.available(life,now)
                reply=(("嗯，有点饿了。想吃" if needs["hungry"]>.45 else "还没吃。下一顿想试试")+food+"。") if food else "食盒里什么都没剩下。"
        elif action=="tired":
            reply="刚醒，还想再眯一会儿。" if woke else "嗯，有点犯困了。" if needs["tired"]>.61 else "还挺精神的呢。"
        elif woke:
            reply="刚醒……你刚才叫我了？"
        elif active=="meal":
            reply="正吃"+life["food"]+"呢。"
        else:
            reply="刚在翻手机，看到一半。怎么啦？"
        self.say(reply,"routine","blink" if woke else "listen")

    def _chat_ready(self,now,channel=""):
        """Check both before inference and before delivery. Keep the user's turn preemptible."""
        s=self.s
        after=channel in ("pursuit","checkin","care","gap")
        if (now<self.live_listening_until or self.connected_at is None or not self.listeners or not s["retain"] or self.correspondence.on_phone
                or self.rhythm.departing and now-self.rhythm.last<900
                or self.floor_until>now or self.typing_until>now or self.awaiting_light
                or now-self.voice_ended<(22 if channel=="checkin" and not self.rhythm.exchange.relevant(now) else 4 if after else 6)
                or self.missing or self.attention.holding or s["life"]["mode"]=="sleep"
                or (s.get("project") or {}).get("stage")=="等答复"
                or self.attention.public(now)["asking"] or self.attention.public(now)["stance"]=="倾听"
                or not self.model.ready or self.model.blocked
                or mind.silence_reason(s,now,conversation=True,after_question=after)):
            return False
        if after:
            return s["topics"]<2
        if channel=="greeting":
            return (not self.live_call and not self.rhythm.exchange.relevant(now)
                    and not self.continuity.awaiting_result(now) and social.greeting_due(s,now,self.contact_jitter))
        if (s["topics"] or self.continuity.awaiting_result(now)
                or channel in ("beside","contact","revisit") and self.rhythm.exchange.relevant(now)):
            return False
        tail=self.history(1)
        # Leave a question room to breathe before starting a different subject.
        if tail and tail[0]["role"]=="assistant" and dialogue.question(tail[0]["text"]):
            if now-max(tail[0]["at"],self.voice_ended)<50:
                return False
        return True

    def _continue_discussion(self,now):
        """An unspoken thought and a pause after a question have different causes."""
        item=self.followup
        if not item or "start" not in item:
            return False
        care="care" in item
        gap="gap" in item
        after="question" in item or care or gap
        if now>=item["until"]:
            self.followup=None
            return False
        if now<item["due"] and (not after or item.get("glanced") or now-item["start"]<min(4,item["wait"]*.55)):
            return False
        recent=self.history(3)
        # The opening and the rest of one reply have different delivery receipts,
        # but never let the opening displace the user who asked for company.
        if (len(recent)==3 and recent[-2]["source"]=="opening" and recent[-1]["source"]=="model"
                and recent[0]["role"]=="user"):
            recent.pop(1)
        recent=recent[-2:]
        if (not recent or (not gap and recent[-1]["role"]!="assistant") or
                (gap and (recent[-1]["id"]!=item["tail"] or not any(m["id"]==item["ref"] for m in recent))) or
                (after and not gap and recent[-1]["id"]!=item.get("question",item.get("care"))) or
                (care and (len(recent)<2 or recent[-2]["id"]!=item["ref"])) or
                (not after and (len(recent)<2 or recent[-2]["id"]!=item["ref"] or item["quote"] not in recent[-2]["text"]))):
            self.followup=None
            return False
        s=self.s
        if now<item["due"]:
            # She can look back without a cloud call or an invented line in the transcript.
            item["glanced"]=True
            if not mind.silence_reason(s,now,task=True) and not s["home"]["job"]:
                if gap and not self.speaking:
                    s.update(goal="还想听下文",activity="等你接着说")
                    if (item["gap"] in ("有下文","吊胃口") and not experience.profile(s,now).get("tension")
                            and s["last_cue"] not in ("loss","strain","panic","hurt")
                            and mind.emotion(s,now).get("pulse",{}).get("value",0)<.45):
                        mind.react(s,"curious",now,.26)
                self.face("user","tilt" if item["wait"]<10 else "blink")
                self.save()
            return False
        if not self._chat_ready(now,"pursuit" if after else "followup"):
            return False
        self.followup=None
        self.contact_tries+=1
        self.contact_after=now+82
        if after:
            self.rhythm.notice_gap(item,now)
        if gap:
            threads.consume(s,item["ref"])
            self.proactive_kind="话说到一半"
            if item.get("personal"):
                s.update(goal="想明白刚才的心意",activity="等了一小会儿",last_activity=now)
                self.notice("sense","刚才那句话还在心上")
                self._think("刚才的话对你有分量。你的第一反应过去了，细想还有哪一点特别想知道？只顺着两人这层意思往下聊，别再问同一个问题，也可以沉默。",True)
            else:
                s.update(goal="还想听下文",activity="等了几秒",last_activity=now)
                self.notice("sense","话头停了，原因还不清楚")
                self._think("刚才好像还有下文。顺着没说完的那点意思，你现在有什么想知道、想说的？",True)
        elif care:
            self.proactive_kind="惦记对方刚说的事"
            s.update(goal="想知道他怎么了",activity="还在听",last_activity=now)
            self.notice("goal","还惦记他刚才说的感受")
            self._think("他刚才想让你陪他聊。这会儿想多理解他一点。安静了几秒，原因还不知道。",True)
        elif after:
            self.proactive_kind="问完又想到"
            s.update(goal="还想聊几句",activity="若有所思",last_activity=now)
            self.notice("goal","想起刚才问题里的另一个细节")
            self._think("话停了一小会儿。对方还没回答。若对刚才的事有新的反应，可以补半句，没什么新意就让话停在那儿。",True)
        else:
            threads.consume(s,item["ref"])
            self.proactive_kind="接着刚才的话"
            s.update(goal="想弄清一个细节",activity="想起刚才的话",last_activity=now)
            self.notice("goal","刚才的讨论还留了一个疑问")
            self._think("有一处你还在想。若现在还有兴趣，可以顺着你们刚聊的事说说自己的新想法或问一句。"
                        "别问在不在、忙不忙。若已经有答案就不说。原话仅作资料「"+item["quote"]+"」",True)
        self.save()
        return True

    def _ask_again(self,now):
        """One chance to notice a long silence. A new word or a held floor always wins."""
        pending=self.rhythm.waiting
        if not pending:
            return False
        s=self.s
        if (now>pending["expires"] or not s["initiative"] or not s["retain"] or not self.listeners
                or s["topics"]>=2 or s["last_user"]>pending["start"] or s["quiet"] or s["busy"]
                or s["presence"]!="here" or s["life"]["mode"]!="awake"):
            self.rhythm.waiting=None
            return False
        if now<pending["due"] or self.followup or not self._chat_ready(now,"checkin"):
            return False
        history=self.history(4)
        source=next((i for i,row in enumerate(history) if row["id"]==pending["ref"]),None)
        if (source is None or any(r["role"]=="user" or r["source"] not in ("pursuit","gap") for r in history[source+1:])
                or (pending.get("gap") and not any(r["id"]==pending["origin"] for r in history))
                or (not pending.get("gap") and not dialogue.question(history[source]["text"]))
                or threads.SENSITIVE.search(history[source]["text"])):
            self.rhythm.waiting=None
            return False
        # One opportunity across the two clocks. The later clock can change her
        # own state without commissioning another line from the language model.
        waited=self.rhythm.unanswered
        personal=bool(pending.get("personal") and self.rhythm.exchange.marked(pending.get("origin"),now))
        if (pending.get("offered") or source+1<len(history) and not personal or waited and now-waited[-1]<410
                or routine.drowsiness(s,now)>.62 or not pending.get("gap") and not pending.get("impression")):
            moment=self.rhythm.withdraw(pending,now,mind.feelings(s,now),alone=not self.engaged)
            affect.waiting(s,now,moment)
            self.contact_after=max(self.contact_after,now+240+150*len(waited))
            self.face("window" if "生气" not in moment.felt else "desk","pause")
            self.last_choice="先做自己的事"
            self.notice("sense","一阵没听到回答，收回了注意力")
            s.update(goal="整理心情",activity="出神",last_activity=now)
            self.save()
            return True
        self.rhythm.notice_gap(pending,now)
        self.proactive_kind="等了好一会儿"
        self.contact_after=now+240
        self.notice("goal","刚才那句话还没听到回答")
        purpose=("你刚才表达过态度，又给了他一点时间。只有还没问过而且真想弄清的细节才开口。不要催，不借别的事试他。没有新意思就让他想想。"
                 if personal else "刚才的事还留在心里。没有新的回应，原因未知。心里还想听下去，才轻轻问一次。只想安静就不出声。")
        self._think(purpose,True)
        self.rhythm.waiting=None
        self.save()
        return self.thinking is not None

    def _revisit(self,now):
        """The thought can outlive a change of subject, a chore or an interrupted short follow-up."""
        s=self.s
        if (self.followup or self.rhythm.waiting or not s.get("_openings") or s["topics"] or now<self.contact_after
                or self.connected_at is None or (not self.engaged and now-self.connected_at<15)
                or now-max(s["last_user"],s["last_spoke"])<10
                or not any(i["due"]<=now for i in s["_openings"]) or not self._chat_ready(now)):
            return False
        opening=threads.choose(s,self.store,now,self.concerns.muted().values())
        if not opening:
            return False
        item,prompt=opening
        threads.consume(s,item["ref"])
        self.contact_tries+=1
        self.contact_after=now+95
        self.proactive_kind="还在惦记"
        s.update(goal="想听听你的想法",activity="想起之前的一件事",last_activity=now)
        self.notice("goal","之前聊过的事又有了想法")
        self._think("你自己又想起了这件事。这里没有新消息。你有点想听对方那一面，"
                    "从具体细节自然地聊起，或把你后来想到的事说出来。对方讲过原因就别再问。"
                    "不先寒暄，不复述提问，不总结。不感兴趣也可以安静。",True,opening=prompt)
        self.save()
        return True

    def _reach_out(self,now):
        """She can start a conversation without a task, a previous turn or a finished work."""
        s=self.s
        if (not self.cfg.model or self.connected_at is None or not self.listeners or self.followup
                or (s["home"]["plan"] or {}).get("asked") or now<s["home"]["paused_until"] and not self.engaged
                or now<self.contact_after or (s.get("project") or {}).get("stage")=="等答复"):
            return False
        greeting=social.greeting_due(s,now,self.contact_jitter)
        if s["topics"] and not greeting:
            return False
        first=s["last_user"]<self.connected_at or now-s["last_user"]>=4*3600
        gap=now-max(self.connected_at,s["last_user"],s["last_spoke"])
        threshold=20 if greeting else social.contact_delay(s,self.cfg.idle_seconds,first,self.contact_jitter)
        if inclination.stance(s,now).get("want") in inclination.SPACE:
            return False
        if not self.rhythm.fresh_subject(now) or gap<threshold or (s["last_cue"] in ("strain","loss","hurt","panic") and now-s["cue_at"]<180):
            return False
        if not self._chat_ready(now,"greeting" if greeting else "contact"):
            return False
        receipt=self.store.last_speech()
        if (receipt and receipt["status"] in ("failed","expired")
                and s["last_user"]<=receipt["at"] and 0<=now-receipt["at"]<540):
            # A failed playback is not a sign that the visitor wants a new topic.
            return False
        self.contact_tries+=1
        if greeting:
            # A declined greeting may be reconsidered later. Only a committed
            # message spends the daily opportunity, never a draft or an attempt.
            self.contact_after=now+2*3600
            self.proactive_kind=social.GREETING
            s.update(goal="想找你聊聊",activity="斟酌要不要开口",last_activity=now)
            self.notice("goal","隔了好几个小时没聊，想问问对方的近况")
            self._think("有段时间没聊了。想想你们的关系和现在的心情，你想知道他这会儿还在不在，或今天过得怎么样吗？"
                        "按此刻心情轻轻打个招呼，给他留点余地。只关心他这会儿，不重问旧事，不讲资讯，"
                        "不用数时间或猜他为什么没回。你想自己待着也可以留空。",True)
            self.save()
            return True
        # Declining to speak is not an unanswered message. Reconsider later,
        # spacing silent opportunities farther apart without locking the session.
        self.contact_after=now+min(1800,max(45,self.cfg.idle_seconds*.65)*2**min(4,self.contact_tries-1))
        self.proactive_kind="想找你聊聊"
        s.update(goal="想找你聊聊",activity="斟酌要不要开口",last_activity=now)
        self.notice("goal","想知道你这会儿有没有空" if first else "有一阵没说话，想听听你的想法")
        self._think(social.invitation(s,now,first),True)
        self.save()
        return True

    def _autonomous(self, now):
        s = self.s
        project = s.get("project")
        if project and now >= project["until"]:
            s.pop("project")
            project = None
        if self.phase!="idle" or self.workshop.task:
            return
        eating=s["life"]["mode"]=="meal"
        if s["home"]["job"]:
            if not eating:
                self.living.effect(now)
            return
        if self.missing and now>self.missing.until:
            self.missing=None
        if not eating and inclination.after_rest(self,now):
            return
        if not self.listeners:
            if not eating and not self.pocket.start(now):
                self.living.autonomy(now)
            return
        if self.typing_until>now:
            return
        if self.missing or self.attention.public(now)["stance"]=="倾听" or self.attention.public(now)["asking"]:
            self.pending_stimulus=None
            return
        if self.enactment.tick(now):
            return
        if self.continuity.reconsider(now):
            return
        if self.pending_stimulus:
            time_due, label, stimulus = self.pending_stimulus
            if now < time_due:
                return
            self.pending_stimulus = None
            if not mind.silence_reason(s, now,event=stimulus) and now-time_due < 9 and world.current(s, stimulus, now):
                self.proactive_kind = "环境变化"
                self._think(world.event_prompt(stimulus,label), True, stimulus)
                self.save()
                return
        idle = now - s["last_activity"]
        delay = self.cfg.idle_seconds * (1.5-s["style"]["initiative"])
        if not eating and not self.rhythm.waiting and idle>=12 and self.engaged and not s["topics"] and not self.followup and not mind.silence_reason(s,now):
            concern = self.concerns.find(now)
            if concern and self._chat_ready(now):
                self.considering = concern
                self.proactive_kind = "问候近况"
                s.update(goal="问候近况", last_activity=now)
                self.notice("goal", "上次提到的事到了可以关心的时间")
                self._think("对方之前提过的" + concern["slot"][5:] +
                            "已到了可以关心近况的时间。问问后来怎么样了，不确定是否如期发生，不假定任何结果。", True)
                self.save()
                return
        if project and project["stage"] == "等答复":
            return
        if s.get("exchange",{}).get("space_until",0)>now:
            if not eating:
                self.living.autonomy(now)
            return
        if self._continue_discussion(now) or self._ask_again(now) or self._revisit(now):
            return
        # A specific invitation she saved outranks a generic desire to talk.
        if (project and project["stage"]=="待分享" and self.connected_at is not None
                and s["last_user"]>=self.connected_at and self.engaged):
            # A private journal stays on the shelf when an ongoing conversation has priority.
            s.pop("project",None)
            project=None
        if (project and not self.rhythm.waiting and not eating and self.connected_at is not None
                and s["last_user"]<self.connected_at and now-s["last_user"]>=180 and not self.rhythm.stay(self,now)
                and idle>=delay and self._chat_ready(now)
                and not mind.silence_reason(s,now) and mind.goals(s,now)[0]["name"]=="主动聊聊"
                and s["mood"]["pleasure"]>=0
                and (s["last_cue"] not in ("loss","strain","hurt") or now-s["cue_at"]>600)):
            s["last_activity"]=now
            project.update(stage="等答复", until=now+150)
            s.update(goal="分享手记", activity="等你回应", last_initiative="分享手记", topics=s["topics"]+1)
            self.say("我写了一小段手记。嗯……你想听听吗？", "invitation", "tilt", proactive=True)
            self.save()
            return
        if (not eating and not self.engaged and not self.rhythm.waiting and not s["home"]["plan"]
                and now>=s["home"]["next_plan"] and self.living.autonomy(now)):
            return
        if eating or self.rhythm.waiting or self._reach_out(now):
            return
        if self.rhythm.stay(self,now):
            return
        if inclination.enact(self,now):
            return
        if not s["home"]["plan"] and self.living.desk.ready(now) and self.living.autonomy(now):
            return
        if self._prefer_room(now) and self.living.autonomy(now):
            return
        if not s["home"]["plan"] and self._phone_idle(now,idle,project):
            return
        if self.pocket.start(now):
            return
        if now>=s["home"]["next_plan"] and self.living.autonomy(now):
            return
        if (s["home"]["plan"] or idle<delay or not self.engaged or mind.silence_reason(s,now)) and self.living.autonomy(now):
            return
        if idle < delay:
            return
        s["last_activity"] = now
        ranked = mind.goals(s, now)
        goal = ranked[0]["name"]
        reason = mind.silence_reason(s, now)
        if (s["initiative"] and s["retain"] and s["presence"] == "here" and not project
                and ((goal in ("观察环境", "安静陪伴") and s["mood"]["curiosity"] > .48)
                     or s["goal"] == "整理心情")
                and now-self.last_journal_attempt > 1800):
            entries = self.store.journal()
            if not entries or now-entries[0]["at"] > 21600:
                if self.start_journal():
                    return
        if goal == "主动聊聊":
            goal = "安静陪伴" if reason else "观察环境"
        s["goal"] = goal
        if goal == "观察环境":
            target = "desk" if s["target"] == "window" else "window"
            s["activity"] = "翻看书桌" if target == "desk" else "望向窗外"
            s["mood"]["curiosity"] = mind.clamp(s["mood"]["curiosity"]-.26)
        else:
            target = "window"
            s["activity"] = "小憩" if goal == "整理心情" else "安静陪伴"
            s["mood"]["rest"] = mind.clamp(s["mood"]["rest"]-.1)
        self.face(target, "look" if target == "desk" else "pause")
        self.notice("goal", reason or s["activity"])
        self.save()

    def _weather(self,now):
        change=world.weather_step(self.s,now)
        if not change:
            return
        if change=="shower":
            self.store.mark_trigger("rain",now)
        if self.s["life"]["mode"]!="sleep" and change!="change":
            # Weather is a background influence. A tired or unsettled person
            # may experience even a familiar sound differently. Never interrupt.
            uneasy=bool(experience.profile(self.s,now).get("tension"))
            m=self.s["mood"]
            daylight=change=="clearing"
            m["energy"]=mind.clamp(m["energy"]+(.022 if daylight else -.018))
            m["pleasure"]=mind.clamp(m["pleasure"]+(.016 if daylight else -.009 if uneasy else .007),-1)
            engagement.result(self.s,now,"weather",new=True)
            self.experience.add(self.s,now,change)
        self.notice("sense","画室模拟天气 · "+self.s["climate"]["label"])
        self.save()

    def tick(self):
        """Advance independently of HTTP polling, including while no UI is open."""
        now = self.clock()
        with self.store.db:
            if now - self.last_tick >= 1:
                if self.last_interrupted and now-self.last_interrupted["at"]>90:
                    self.last_interrupted=None
                before=mind.emotion(self.s)
                mind.settle(self.s, now)
                elapsed=now-self.last_tick
                self.last_tick = now
                if self.listeners or self.s["background"]:
                    self._weather(now)
                    engagement.advance(self.s,now,elapsed,
                        reading=bool(self.leisure or self.phase=="reading"),
                        engaged=(self.speaking or self.live_listening_until>now or self.floor_until>now
                                 or 0<=now-self.s["last_user"]<32 and self.s["last_user"]>0),
                        working=self.phase in THINKING or bool(self.thinking))
                if self.listeners and before["name"]!=mind.emotion(self.s)["name"]:
                    self.publish()
            motion=self.s["world"].get("motion")
            if motion and world.stale(motion,"motion",now):
                self.s["world"].pop("motion")
                if self.s["target"]=="motion":
                    self.face("user","look")
                self.save()
            card=self.s["world"].get("marker")
            if card and world.stale(card,"marker",now):
                self.s["world"].pop("marker")
                if self.s["target"]=="marker":
                    self.face("user","pause")
                    self.notice("sense","定位超时，收回视线")
                self.save()
            if self.speaking and now >= self.speaking_until:
                self.departure.clear()
                opening=self.speaking==self.first_voice.action
                self.store.ack(self.speaking, "expired", "未收到播放回执")
                self.learning.outcome(self.speaking,"expired")
                self.continuity.outcome(self.speaking,"expired",now)
                self.enactment.heard(self.speaking,"expired",now)
                if self._singing():
                    self._song_result("failed")
                self.followup=None
                self._finished_turn(now,self._singing(),False)
                self.speaking, self.phase = None, "idle"
                if opening:
                    self.interrupt("首句未确认播放",False)
                self.save()
            if self.awaiting_light and now - self.awaiting_light[2] >= 7:
                self.acknowledge(Receipt(action_id=self.awaiting_light[0], status="failed", detail="timeout"))
            if self.yawn_until and now>=self.yawn_until:
                self.yawn_until=0.
                self.publish()
            if self.leisure or self.company.reader:
                self.company.resume(now)
            if self.leisure:
                self._reading_clock(now)
            self._day_tick(now)
            if now < max(self.floor_until,self.live_listening_until) or self.attention.holding:
                return
            task = self.store.due(now)
            if task:
                self._deliver(task, now)
            elif self.s["life"]["mode"] in ("awake","meal") and not self._drowsy(now):
                self._autonomous(now)
            self._audible_breath(now)
            s=self.s
            if (self.phase=="idle" and not self.thinking and not self.speaking and not self.live_call
                    and s["retain"] and s["initiative"] and s["phone_on"] and s["living_on"]
                    and not s["quiet"] and not s["busy"] and s["life"]["mode"]=="awake"
                    and (self.listeners or s["background"]) and now>=self.typing_until
                    and now-max(s["last_user"],s["last_spoke"])>=20):
                self.discovery.consolidate(now)
            if now - self.last_refresh >= 10:
                self.store.expire(now)
                self.last_refresh = now
                self.publish()

    async def run(self):
        # A single bad event must not silently terminate every future timer.
        # No saved utterance, tool call or external action is replayed here.
        while True:
            try:
                self.tick()
            except Exception as exc:
                count=(self.tick_fault or {}).get("count",0)+1
                delay=min(15,2**min(4,count-1))
                self.tick_fault=dict(kind=type(exc).__name__,count=count,delay=delay)
                if count==1 or count%8==0:
                    log.exception("Autonomous tick failed (%d), next independent tick in %ss",count,delay)
                self.publish()
                await asyncio.sleep(delay)
                continue
            if self.tick_fault:
                log.info("Autonomous clock resumed after %s failed ticks",self.tick_fault["count"])
                self.tick_fault=None
                self.publish()
            await asyncio.sleep(.25)

    def close(self):
        with self.store.db:
            self.workshop.stop()
            self.interrupt("服务已暂停", False)
            self.store.save(self.s)
        self.store.close()

