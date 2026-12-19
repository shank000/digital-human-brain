import asyncio
import base64
import json
import logging
import os
from contextlib import aclosing, asynccontextmanager, suppress
from anyio import CancelScope
from urllib.parse import urlsplit
from typing import Literal

from fastapi import APIRouter, FastAPI, Form, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import craft, creator, documents, hearing, library, melody, mind, perception, pocket, qwen_voice, qwen_singing, song, toolbox, voice
from .agent import Brain
from .handset import Handset, addresses
from .mobile import Mobile, SnapshotUpdates
from . import mobile_audio
from .cloud import CloudError, DeepSeek, validate_key
from .config import Config, ROOT
from .protocol import HomeAction, SiteChoice, Feedback, Hearing, Observation, ReadRequest, ReadingFeedback, Receipt, Reminder, Setting, Utterance

log = logging.getLogger("digitalhuman")
MAX_MEDIA = 8*1024*1024


class VoiceStream(StreamingResponse):
    async def stream_response(self,send):
        # A client may leave between two packets, while the ASGI send is
        # pending. Close nested TTS iterators before the event loop exits.
        try:
            await super().stream_response(send)
        finally:
            with CancelScope(shield=True):
                await self.body_iterator.aclose()


class SyncPost(BaseModel,extra="forbid",strict=True):
    ticket:str=Field(min_length=24,max_length=64)
    sync:bool


class Beat(BaseModel):
    cut: int = Field(ge=1,le=419)
    seconds: float = Field(ge=.12,le=30.)
    resume: str = Field(default="",max_length=12)


class Speech(BaseModel):
    text: str = Field(min_length=1, max_length=420)
    mood: str = Field(default="平静", max_length=12)
    performance: int | None = Field(default=None,gt=0)
    singer: Literal["studio","voice"] = "studio"
    speech_action: int | None = Field(default=None,gt=0)
    voice_id: Literal["stella","tide","lingxin"] = "stella"
    intensity: float = Field(default=0.,ge=0.,le=1.)
    mixed: bool = False
    settle: str = Field(default="",max_length=12)
    accent: int = Field(default=-1,ge=-1,le=419)
    accent_width: int = Field(default=0,ge=0,le=6)
    hold: int = Field(default=-1,ge=-1,le=419)
    blend: dict[str,float] = Field(default_factory=dict,max_length=5)
    nuance: dict[str,float] = Field(default_factory=dict,max_length=5)
    reserved: float = Field(default=0.,ge=0.,le=1.)
    strength: float = Field(default=1.,ge=0.,le=1.3)
    pace: float = Field(default=1.,ge=.87,le=1.13)
    drowsiness: float = Field(default=0.,ge=0.,le=1.)
    beat: Beat | None = None
    cues: bool = False
    timing: bool = False
    rests: list[int] = Field(default_factory=list,max_length=3)
    schedule_pause: bool = False
    preview: bool = False
    murmur: bool = False
    rhythm: str = Field(default="",max_length=12)
    color: str = Field(default="",max_length=12)

    def render(self,api):
        return voice.express(self,api)


def allowed(request):
    origin = request.headers.get("origin")
    if not origin:
        return True
    info = urlsplit(origin)
    return info.scheme in ("http", "https") and info.netloc == request.headers.get("host")


def create_app(config=None, *, live_key="", **brain_args):
    cfg = config or Config.from_env()
    speech_client=qwen_voice.Realtime(enabled=cfg.db==Config.db and not cfg.test_controls)

    def brain_keys():
        return (cfg.token,getattr(brain.model.api,"_token",""))

    @asynccontextmanager
    async def lifespan(app):
        nonlocal brain
        brain = Brain(cfg, **brain_args)
        app.state.brain = brain
        brain.early_audio.qwen=speech_client
        app.state.handset=Handset(brain)
        app.state.mobile=Mobile(app,cfg)
        await app.state.mobile.start()
        clock = asyncio.create_task(brain.run())
        reviewer = asyncio.create_task(brain.style_review.run())
        practicing = asyncio.create_task(brain.practice.run())
        pursuing = asyncio.create_task(brain.pursuit.run())
        connected = asyncio.create_task(check_model())
        copies = asyncio.create_task(brain.vault.run(brain))
        device = asyncio.create_task(brain.android.watch())
        try:
            yield
        finally:
            await app.state.mobile.stop()
            workers=(clock,connected,copies,device,reviewer,practicing,pursuing)
            for task in workers:
                task.cancel()
            for result in await asyncio.gather(*workers,return_exceptions=True):
                if isinstance(result,Exception):
                    log.error("Background worker exited before shutdown",exc_info=result)
            await app.state.handset.stop()
            pending_turn={t for t in (brain.thinking,brain.company.reader,brain.workshop.task) if t}
            with brain.store.db:
                brain.workshop.stop()
                brain.interrupt("服务已暂停",False)
                brain.store.save(brain.s)
            if pending_turn:
                await asyncio.gather(*pending_turn,return_exceptions=True)
            if brain.vault.enabled and brain.s["retain"] and brain.vault.dirty!=brain.store.db.total_changes:
                await brain.vault.copy(brain)
            brain.close()
            await brain.model.api.close()

    brain: Brain | None = None
    camera_generation = 0
    app = FastAPI(title="数字人 · 数字人大脑", version="3.25.2", lifespan=lifespan)
    app.state.qwen=speech_client
    # External embodiments (the local UE bridge) are the sole action owners
    # while connected; browser screens stay visible but must not acknowledge
    # the same actions through their fallback animation/audio path.
    app.state.motion_clients = 0
    fixtures=APIRouter()
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])

    @app.middleware("http")
    async def local(request: Request, call_next):
        if not allowed(request):
            return JSONResponse({"detail": "只接受同源请求"}, 403)
        if request.headers.get("content-length", "0").isdigit() and int(request.headers.get("content-length", "0")) > MAX_MEDIA+16384:
            return JSONResponse({"detail": "上传文件超过 8 MB"}, 413)
        res = await call_next(request)
        res.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api") else "no-cache"
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["Referrer-Policy"] = "no-referrer"
        res.headers["X-Frame-Options"] = "DENY"
        return res

    @app.exception_handler(CloudError)
    async def cloud_error(request, error):
        return JSONResponse({"detail":str(error)}, error.status)

    def snapshot():
        speech=speech_client.public()
        label,voices="DeepSeek TTS",voice.VOICES
        if speech["configured"]:
            available={k:v["label"] for k,v in speech["voices"].items()}
            voices={**voices,**available}
            label="Qwen Realtime · "+available[speech["default"]]
        return {**brain.snapshot(), "voice":label,"voices":voices,"qwen":speech,"live":live_voice.status(live_key,brain.live_call),
                "asr":"DeepSeek ASR", "vision":"DeepSeek V4.1 Flash",
                "file_cleanup":len(getattr(brain.model.api,"cleanup_required",()))}

    @app.get("/api/state")
    async def state():
        return snapshot()

    @app.get("/api/studio/asset/{identifier}")
    async def studio_asset(identifier:int):
        asset=brain.workshop.asset(identifier) if 0<identifier<2**63 else None
        if not asset:raise HTTPException(404,"作品没有通过校验、已清除或当前没有访问权限。")
        op,data,digest=asset
        return Response(data,media_type=craft.MEDIA[op],headers={
              "X-Content-Type-Options":"nosniff","Cache-Control":"private, no-store",
              "Cross-Origin-Resource-Policy":"same-origin","ETag":'"'+digest+'"'})

    @app.exception_handler(creator.Issue)
    async def creator_error(request,error):
        return JSONResponse({"detail":str(error)},409)

    def operator(request):
        if (not request.headers.get("origin") or request.headers.get("x-digitalhuman-creator")!="owner"
                or request.headers.get("sec-fetch-site","same-origin")!="same-origin"):
            raise HTTPException(403,"请在此电脑上的创作页操作。")

    @app.get("/api/creator")
    async def creator_state():
        return brain.creator.status()

    @app.post("/api/creator/preview/{identifier}")
    async def creator_preview(identifier:int,request:Request):
        operator(request)
        return await brain.creator.preview(identifier)

    @app.post("/api/creator/submit")
    async def creator_submit(body:SyncPost,request:Request):
        operator(request)
        return await brain.creator.publish(body.ticket,body.sync)

    @app.get("/api/android/frame")
    async def android_frame(live:bool=False,after:int=-1):
        data=await brain.android.frame(live)
        if not data:
            return Response(status_code=204)
        seq=brain.android.frame_id
        if live and after==seq:
            return Response(status_code=304)
        eyes=brain.android.reading
        shift=eyes.change if eyes.rows and brain.leisure and brain.phase=="reading" else None
        return Response(data,media_type="image/jpeg" if data[:2]==b"\xff\xd8" else "image/png",
                        headers={"Cross-Origin-Resource-Policy":"same-origin","X-Frame-Id":str(seq),
                                 "X-Reading-Page":str(eyes.page if eyes.rows else 0),
                                 "X-Reading-From":str(shift["previous"] if shift else 0),
                                 "X-Reading-Shift":str(shift["delta"] if shift else 0)})

    @app.post("/api/android/reconnect")
    async def android_reconnect():
        if not brain.android.allowed():
            raise HTTPException(409,"仅可重连已启用、且未由持有人查看的专属安卓。")
        return await brain.android.reconnect()

    @app.post("/api/android/restart")
    async def android_restart(request:Request):
        if (not request.headers.get("origin") or request.headers.get("x-digitalhuman-android")!="restart"
                or request.headers.get("sec-fetch-site","same-origin")!="same-origin"
                or getattr(request.state,"paired_mobile",False)):
            raise HTTPException(403,"请在本机的专用安卓面板操作。")
        if not brain.android.public()["restart"]:
            raise HTTPException(409,"当前无需重启，或专用安卓正在由持有人使用。")
        try:
            return await brain.android.reconnect(restart=True)
        except ValueError as exc:
            raise HTTPException(409,str(exc)) from exc

    @app.get("/api/memory/vault")
    async def vault_status():
        return brain.vault.status

    @app.post("/api/memory/vault")
    async def vault_copy():
        if not brain.s["retain"]:
            raise HTTPException(409,"临时对话不制作新的记忆副本。")
        if not await brain.vault.copy(brain):
            raise HTTPException(503,brain.vault.status["error"] or "数据刚刚变化，请重新备份。")
        return brain.vault.status

    @app.get("/api/mobile")
    async def mobile_status():
        return app.state.mobile.status()

    @app.post("/api/mobile/pair")
    @app.delete("/api/mobile/pair")
    async def mobile_pair(request:Request):
        if (not request.headers.get("origin") or request.headers.get("x-digitalhuman-device")!="mobile"
                or request.headers.get("sec-fetch-site","same-origin")!="same-origin"):
            raise HTTPException(403,"从这台电脑的手机版设置操作。")
        link=app.state.mobile
        if request.method=="DELETE":
            link.forget()
            brain.publish()
            return link.status()
        return link.invite()

    @app.get("/api/handset")
    async def device_status():
        return dict(**app.state.handset.status(),networks=await asyncio.to_thread(addresses))

    @app.post("/api/handset/pair")
    async def device_pair(ip:str,request:Request):
        if request.headers.get("X-DigitalHuman-Device")!="pair":
            raise HTTPException(403,"请从本机连接设置启动。")
        return await app.state.handset.open(ip)

    @app.delete("/api/handset")
    async def device_off():
        await app.state.handset.stop()
        return {"online":False}

    @app.post("/api/moments/prepare")
    async def prepare_post():
        return await brain.correspondence.prepare()

    @app.get("/api/skills")
    async def skills():
        return {"skills":library.describe(),"tools":toolbox.TOOLS}

    @app.post("/api/model/check")
    async def check_model():
        await brain.model.check()
        brain.publish()
        return brain.model.info()

    @app.post("/api/model/connect")
    async def connect(request: Request):
        # Plain text avoids returning a rejected secret in an automatic validation error.
        if request.headers.get("x-digitalhuman-key")!="session":
            raise HTTPException(400, "请从本机设置页发起连接。")
        body = await request.body()
        if len(body)>256 or not body.isascii():
            raise HTTPException(400, "请核对密钥格式。")
        if speech_client.account.key and body.decode().strip()==speech_client.account.key:
            raise HTTPException(400, "请勿在 DeepSeek 设置中填写百炼语音凭据。")
        candidate = DeepSeek(validate_key(body.decode().strip()),cfg.model_timeout)
        try:
            await candidate.check()
        except BaseException:
            await candidate.close()
            raise
        previous = brain.model.api
        brain.stop()
        brain.model.api = candidate
        brain.practice.invalidate()
        brain.model.status, brain.model.error = "已连接", ""
        await previous.close()
        brain.publish()
        return brain.model.info()

    @app.post("/api/say")
    async def say(turn: Utterance, audio_turn: int | None = None):
        if audio_turn is not None and (audio_turn != brain.audio_turn or brain.clock() >= brain.floor_until):
            return {"accepted": False,"id": turn.id}
        try:
            steps=melody.notation(turn.text)
            lesson=melody.song_info(steps,turn.text,source="简谱") if steps else None
        except ValueError as err:
            raise HTTPException(422,str(err)) from err
        return {"accepted":brain.user(turn,lesson=lesson),"id":turn.id}

    @app.post("/api/stop")
    async def stop(playing:int|None=Query(None,ge=1),played_ms:int=Query(0,ge=0,le=240000),
                   in_pause:bool=False,heard:int=Query(0,ge=0,le=420),displayed:int=Query(0,ge=0,le=420)):
        return {"interrupted": brain.stop(playing=playing,played_ms=played_ms,in_pause=in_pause,heard=heard,displayed=displayed)}

    @app.post("/api/composing")
    async def composing():
        brain.composing()
        return {"accepted": True}

    @app.post("/api/floor")
    async def floor(active: bool, turn: int | None = None, playing: int | None = Query(None,ge=1),
                    played_ms: int = Query(0,ge=0,le=240000),in_pause:bool=False,heard:int=Query(0,ge=0,le=420),displayed:int=Query(0,ge=0,le=420)):
        brain.floor(active, turn, playing=playing,played_ms=played_ms,in_pause=in_pause,heard=heard,displayed=displayed)
        return {"listening": brain.floor_until > brain.clock(), "turn": brain.audio_turn}

    @app.post("/api/hearing")
    async def heard(event: Hearing):
        return {"accepted": brain.heard(event)}

    @app.post("/api/listen")
    async def listen(file: UploadFile, mode: Literal["continuous","review"]="review",
                     turn: int | None = None, part: int = Query(0,ge=0), group: int | None = Query(None,ge=0)):
        if turn is not None and (turn!=brain.audio_turn or brain.clock()>=brain.floor_until):
            raise HTTPException(409,"这一轮语音已结束")
        result=await brain.recognizer.recognize(await read_file(file),mode=mode)
        if turn is not None and mode=="continuous":
            brain.acoustic(turn,part,result,group=group)
        return result

    @app.post("/api/observe")
    async def observe(event: Observation):
        if not cfg.test_controls and event.source in ("room","control") and event.kind not in ("quiet","busy","presence"):
            raise HTTPException(403,"日常界面不接受模拟事件。实景设备请标明传感器来源。")
        return {"changed": brain.observe(event)}

    @app.post("/api/ack")
    async def ack(receipts: list[Receipt]):
        if len(receipts) > 64:
            raise HTTPException(422, "一次最多 64 条动作回执")
        return {"accepted": [r.action_id for r in receipts if brain.acknowledge(r)]}

    @app.get("/api/actions")
    async def actions(after: int = 0):
        return {"actions": brain.store.actions(after, 120)}

    @app.get("/api/history")
    async def history(before: int | None = None):
        return {"messages": brain.store.messages(100, before=before)}

    @fixtures.post("/api/tasks")
    async def tasks(task: Reminder):
        return {"id": brain.add_task(task)}

    @app.delete("/api/tasks/{tid}")
    async def cancel_task(tid: int):
        if not brain.cancel_task(tid):
            raise HTTPException(404, "没有这条待办的约定")
        return {"cancelled": True}

    @app.delete("/api/memories/{mid}")
    async def forget(mid: int):
        if not brain.forget(mid):
            raise HTTPException(404, "记忆已不存在")
        return {"forgotten": True}

    @app.patch("/api/settings")
    async def settings(data: Setting):
        if not cfg.test_controls and data.model_fields_set-{"retain","report_camera","phone_on","background"}:
            raise HTTPException(403,"只能修改个人数据权限、联网与后台权限。")
        brain.settings(data)
        if not brain.s["retain"]:app.state.mobile.pause()
        return {"saved": True}

    @fixtures.post("/api/feedback")
    async def feedback(item: Feedback):
        brain.feedback(item)
        return {"style": brain.s["style"]}

    @app.post("/api/session")
    async def session():
        brain.reset_session()
        return {"session": brain.s["session"]}

    @fixtures.post("/api/home/action")
    async def home_action(item: HomeAction):
        with brain.store.db:
            if not brain.store.once(item.id,brain.clock()):
                return {"accepted":False}
            if problem:=brain.living.command(item.action):
                raise HTTPException(409,problem)
            return {"accepted":True}

    @fixtures.post("/api/home/wish")
    async def site_choice(item: SiteChoice):
        with brain.store.db:
            request=next((r for r in brain.s["home"]["requests"]
                          if r["platform"]==item.platform and r["status"]==("manual" if item.choice=="reported" else "pending")),None)
            if request is None:
                raise HTTPException(404,"没有待处理的申请。")
            request["status"]=item.choice
            status={"manual":"由你接手，未登录","decline":"已搁置","reported":"你反馈已处理，平台状态未核实"}
            brain.notice("setting",item.platform+"申请"+status[item.choice])
            brain.save()
            return {"status":item.choice}

    @fixtures.post("/api/phone/read")
    async def phone_read(request: ReadRequest):
        with brain.store.db:
            problem=brain.start_reading(request.topic,requested=True,app=request.app)
            if problem:
                raise HTTPException(409,problem)
            return {"reading":True}

    @fixtures.post("/api/phone/feedback")
    async def phone_feedback(item: ReadingFeedback):
        if not brain.phone_feedback(item):
            raise HTTPException(404,"没有这条笔记")
        return {"saved":True}

    @fixtures.post("/api/journal")
    async def journal():
        with brain.store.db:
            if not brain.start_journal(requested=True):
                raise HTTPException(409, "请稍候再试。需要启用语言模型、保留记录并结束当前话轮。")
        return {"writing": True}

    @app.delete("/api/personal")
    async def clear(confirm: str):
        if confirm != "DELETE":
            raise HTTPException(400, "请先确认清空个人数据")
        await app.state.handset.stop()
        app.state.mobile.forget()
        brain.reset_session(True)
        return {"cleared": True}

    async def read_file(file):
        data = await file.read(MAX_MEDIA+1)
        if len(data) > MAX_MEDIA:
            raise HTTPException(413, "文件超过 8 MB")
        return data

    async def infer(fn, *args):
        try:
            return await asyncio.to_thread(fn, *args)
        except ValueError as err:
            raise HTTPException(422, str(err)) from err
        except (OSError, RuntimeError, ImportError) as err:
            log.error("Media preparation failed: %s", type(err).__name__)
            raise HTTPException(503, "媒体解码失败，请检查格式和依赖。") from err

    @app.post("/api/music/learn")
    async def learn(file: UploadFile, text:str=Form(min_length=1,max_length=1200),
                    id:str=Form(min_length=1,max_length=96),audio_turn:int|None=None):
        if not text.strip() or not id.strip():
            raise HTTPException(422,"缺少这次分享的内容。")
        if not brain.model.ready:
            raise HTTPException(409,"请先连接 DeepSeek 再分享旋律。")
        before=brain.audio_turn
        steps=await infer(melody.from_audio,await read_file(file))
        try:
            study=melody.song_info(steps,text,source="听到的示范")
        except ValueError as err:
            raise HTTPException(422,str(err)) from err
        if before!=brain.audio_turn or (audio_turn is not None and (
                audio_turn!=brain.audio_turn or brain.clock()>=brain.floor_until or brain.clock()>=brain.lesson_until)):
            raise HTTPException(409,"已经开始下一次交流，没把这段录音记成曲谱。")
        turn=Utterance(text=text,id=id,modality="speech" if audio_turn is not None else "text")
        accepted=brain.user(turn,lesson=study)
        return {"accepted":accepted,"id":id,"title":study["title"],"seconds":study["seconds"],
                "notes":sum(1 for p,d in steps if p)}

    @app.post("/api/document")
    async def document(file: UploadFile, mode: documents.Mode=Form("read"),
                       text:str=Form(min_length=1,max_length=1200),id:str=Form(min_length=1,max_length=96)):
        if not brain.model.ready:
            raise HTTPException(409,"请先连接 DeepSeek 再分享附件。")
        if not text.strip() or not id.strip():
            raise HTTPException(422,"缺少这次分享的内容。")
        if mode.endswith("image_search") and not brain.s["phone_on"]:
            raise HTTPException(409,"目前没有开启公开检索。")
        attachment=await infer(documents.Attachment.prepare,file.filename,await read_file(file),mode,text.strip())
        turn=Utterance(text=text,id=id)
        return {"accepted":brain.user(turn,attachment=attachment),"id":turn.id}

    @app.delete("/api/document")
    async def cleanup_documents():
        remaining=await brain.model.api.clean_documents()
        brain.publish()
        return {"remaining":remaining}

    @app.delete("/api/vision/camera")
    async def camera_off():
        nonlocal camera_generation
        camera_generation += 1
        brain.camera_off()
        return {"closed":True}

    @app.post("/api/vision")
    async def vision(file: UploadFile, camera: bool = False):
        nonlocal camera_generation
        generation = camera_generation
        at = brain.clock()
        prepared = await infer(perception.image_input, await read_file(file))
        if camera and generation != camera_generation:
            raise HTTPException(409,"摄像头已关闭")
        result = await perception.see(brain.model.api, prepared)
        if camera and generation != camera_generation:
            raise HTTPException(409,"摄像头已关闭，忽略较早的画面")
        source = "camera" if camera else "upload"
        point = None
        if result["objects"] and result["objects"][0]["confidence"] >= .55:
            x, y = result["objects"][0]["center"]
            # A normalized image ray, NOT a measured metric depth.
            point = ((x-.5)*1.8, 1.56+(.5-y)*1.2, 1.65)
        brain.observe(Observation(kind="scene", source=source, value=result["summary"],
                                  observed_at=at, confidence=result["confidence"], position=point))
        return result

    @app.post("/api/asr")
    async def asr(file: UploadFile):
        return await brain.recognizer.recognize(await read_file(file),mode="file")

    @app.get("/api/recognition")
    async def recognition_status():
        return brain.recognizer.info()

    @app.post("/api/voice/qwen")
    async def setup_voice(request:Request):
        # Parse an opaque request body, so FastAPI cannot echo secrets in a validation error.
        if request.headers.get("X-DigitalHuman-Key")!="qwen":
            raise HTTPException(400,"请从本机的声音设置发起连接。")
        raw=await request.body()
        try:
            body=json.loads(raw) if len(raw)<1024 else None
        except (ValueError,UnicodeError):
            body=None
        if (not isinstance(body,dict) or not isinstance(body.get("voice"),str) or
            set(body)-{"voice","token","workspace","persist"}):
            raise HTTPException(400,"百炼配置格式不正确，原音色未变。")
        result=await speech_client.configure(body.get("token",""),body.get("workspace",""),body["voice"],
                                             body.get("persist",False),brain_keys())
        brain.publish()
        return result

    @app.delete("/api/voice/qwen")
    async def disconnect_voice(request:Request):
        if request.headers.get("X-DigitalHuman-Key")!="qwen":
            raise HTTPException(400,"请从本机的声音设置移除密钥。")
        await speech_client.disconnect()
        brain.publish()
        return speech_client.public()

    async def render_voice(request):
        if "voice_id" not in request.model_fields_set and speech_client.account.key:
            request.voice_id=qwen_voice.DEFAULT
        if request.performance is None:
            if request.speech_action is not None and request.speech_action!=brain.speaking:
                raise HTTPException(409,"这次发言已结束，不再合成。")
            # Never let an omitted/stale action ID turn the currently selected score into narration.
            if brain._singing() and any(m["id"]==brain.last_song["message"] and m["text"]==request.text
                                       for m in brain.history(2)):
                raise HTTPException(409,"这段演唱缺少播放编号，请从歌曲重新播放。")
            if request.voice_id in qwen_voice.SPEAKERS:
                speech_client.account.check(brain_keys())
                take=await speech_client.short_audio(request)
                if take is not None:
                    async def sample():
                        yield take
                    return sample(),"Qwen sample "+qwen_voice.MODEL+" "+request.voice_id
                return speech_client.speak(request,brain_keys()),voice_source(request)
            return request.render(brain.early_audio.claim(request) or brain.model.api),voice_source(request)
        if request.performance!=brain.speaking or not brain._singing():
            raise HTTPException(409,"这次清唱已经结束")
        item=next((m for m in brain.history() if m["id"]==brain.last_song["message"]),None)
        if not item or item["text"]!=request.text:
            raise HTTPException(409,"歌词与当前表演不一致")
        performance=brain.last_song
        qwen=request.voice_id in qwen_voice.SPEAKERS
        item=performance.get("item") or song.TAKES.get(performance.get("track"),{})
        studio=song.studio(item) if request.singer=="studio" else ""
        if qwen and not studio:speech_client.account.check(brain_keys())
        def current():
            return brain.speaking==request.performance and performance is brain.last_song
        async def audio():
            offset=performance.get("offset",0)
            if studio:
                output=song.recorded(item["id"],cues=request.cues,offset=offset)
            elif qwen:
                take=item or qwen_singing.sketch(request.text,performance["notes"],request.mood)
                output=qwen_singing.perform(speech_client,request.voice_id,take,request.mood,
                                             cues=request.cues,offset=offset,active=current)
            elif item.get("steps"):
                output=melody.perform(brain.model.api,item,request.voice_id,request.mood,cues=request.cues,offset=offset)
            elif performance["track"]:
                output=song.recorded(performance["track"],cues=request.cues,offset=offset)
            else:
                output=song.sing(brain.model.api,request.text,performance["notes"],request.voice_id,request.mood)
            async with aclosing(output):
                async for chunk in output:
                    if not current():return
                    yield chunk
            if current():
                performance["rendered"]=True
                performance["provider"]=voice_source(request)
        return audio(),voice_source(request)

    @app.get("/api/music")
    async def music_list():
        return pocket.music(brain.repertoire())

    @app.get("/api/music/{name}")
    async def listen_to_recording(name:str,voice_id:Literal["stella","tide","lingxin"]|None=None,
                                  singer:Literal["studio","voice"]|None=None):
        take=brain.repertoire().get(name)
        if not take:
            raise HTTPException(404,"没有找到录音")
        speaker=voice_id or (qwen_voice.DEFAULT if speech_client.account.key else "stella")
        # A legacy explicit voice preview still demonstrates that specific synthesizer.
        prepared=song.studio(take) if singer=="studio" or singer is None and voice_id is None else ""
        if prepared:
            output=song.recorded(name)
            source=prepared
        elif speaker in qwen_voice.SPEAKERS:
            speech_client.account.check(brain_keys())
            output=qwen_singing.perform(speech_client,speaker,take,"平静")
            source=qwen_voice.song_source(speaker)
        else:
            output=(melody.perform(brain.model.api,take,speaker,"平静") if take.get("steps") else song.recorded(name))
            source=take["engine"].split()[0]
        async with aclosing(output):
            pcm=b"".join([part async for part in output])
        return Response(content=voice.wav(pcm),media_type="audio/wav",headers={
            "X-DigitalHuman-Voice":source,"X-DigitalHuman-Audio":"song","Cache-Control":"no-store"})

    @app.post("/api/song/{mid}/play")
    async def replay_song(mid:int):
        if not brain.replay(mid):
            raise HTTPException(409,"当前无法重播这段清唱")
        return {"accepted":True}

    def voice_source(request):
        take=brain.last_song if request.performance else None
        if take and request.singer=="studio":
            if source:=song.studio(take.get("item") or song.TAKES.get(take.get("track"),{})):
                return source
        if take and request.voice_id in qwen_voice.SPEAKERS:
            return qwen_voice.song_source(request.voice_id)
        if take and (take.get("item") or take.get("track")):
            return (take.get("item") or song.TAKES[take["track"]])["engine"].split()[0]
        if request.voice_id in qwen_voice.SPEAKERS:
            return "Qwen Realtime "+qwen_voice.MODEL+" "+request.voice_id
        return "DeepSeek "+request.voice_id

    @app.put("/api/native-voice/key")
    @app.delete("/api/native-voice/key")
    async def live_credential(request:Request):
        """This optional key lives only until this local service exits."""
        nonlocal live_key
        if (request.headers.get("x-digitalhuman-key")!="native" or not live_voice.allowed_socket(request)
                or request.headers.get("sec-fetch-site","same-origin")!="same-origin"):
            raise HTTPException(403,"只能在本机画室设置全双工连接。")
        if brain.live_call:
            raise HTTPException(409,"通话中不能更换密钥。")
        if request.method=="DELETE":
            live_key=""
        else:
            raw=await request.body()
            value=raw.decode("ascii","ignore").strip() if raw.isascii() and len(raw)<=512 else ""
            if not live_voice.valid_key(value) or value in brain_keys() or value==speech_client.account.key:
                raise HTTPException(400,"请检查千问全双工的独立按量密钥。")
            live_key=value
        brain.publish()
        return {"configured":bool(live_key)}

    @app.post("/api/voice/prepare")
    async def prepare_voice(voice_id:Literal["stella","tide"]):
        await brain.model.api.prepare_voice(voice_id)
        return {"ready":True}

    @app.post("/api/voice")
    async def tts(request: Speech):
        request.schedule_pause=False
        output,source=await render_voice(request)
        pcm = b"".join([chunk async for chunk in output if isinstance(chunk,bytes)])
        return Response(content=voice.wav(pcm), media_type="audio/wav",
                        headers={"X-DigitalHuman-Voice":source,"X-DigitalHuman-Audio":"song" if request.performance else "speech"})

    @app.post("/api/voice/stream")
    async def voice_stream(request: Speech, http: Request):
        # A completion frame distinguishes a clean end from a truncated HTTP body.
        output,source=await render_voice(request)
        opus=None
        if getattr(http.state,'paired_mobile',False) and http.headers.get('accept')=='application/x-ndjson; codec=opus':
            opus=mobile_audio.negotiated(mobile_audio.Speaker)
        async def packets():
            try:
                async for chunk in output:
                    if isinstance(chunk,dict):
                        if not request.cues:
                            continue
                        if opus:
                            for frame in opus.finish():
                                yield json.dumps(frame,separators=(',',':'))+"\n"
                        if chunk.get("mood") in mind.EMOTION:
                            chunk["expression"]=mind.EMOTION[chunk["mood"]][1]
                        yield json.dumps({"cue":chunk})+"\n"
                    else:
                        marks=getattr(chunk,"marks",()) if request.timing and request.cues else ()
                        if opus:
                            for frame in opus.push(chunk,marks):
                                yield json.dumps(frame,separators=(',',':'))+"\n"
                            continue
                        extra=b',"ends":'+json.dumps(marks,separators=(',',':')).encode() if marks else b""
                        yield b'{"pcm":"' + base64.b64encode(chunk) + b'"'+extra+b'}\n'
                if opus:
                    for frame in opus.finish():
                        yield json.dumps(frame,separators=(',',':'))+"\n"
                yield b'{"done":true}\n'
            except CloudError as err:
                yield json.dumps({"error":str(err)})+"\n"
            except RuntimeError as err:
                if not str(err).startswith("语气引擎加载失败"):
                    raise
                yield json.dumps({"error":str(err)})+"\n"
            finally:
                await output.aclose()
        return VoiceStream(packets(),media_type="application/x-ndjson",headers={
            "X-Voice-Codec":"opus" if opus else "pcm",
            "X-PCM-Rate":str(voice.RATE),"X-Voice-Rate":str(1. if request.intensity or request.performance or request.voice_id in qwen_voice.SPEAKERS else voice.RATES.get(request.mood,1.)),
            "X-DigitalHuman-Voice":source,"X-DigitalHuman-Audio":"song" if request.performance else "speech"})

    # A secondary view must not trigger a second TTS session. Keep each
    # display's preferences so they can be restored without a reconnect.
    capabilities={}
    def sync_playback():
        prior=bool(brain.voice_clients)
        for client,(mobile,status) in capabilities.items():
            if app.state.mobile.elsewhere(brain,client,mobile):status="voice-off"
            brain.early_audio.speakers.pop(client,None)
            brain.early_audio.qwen_clients.discard(client)
            brain.caption_clients.discard(client)
            brain.voice_clients.discard(client)
            if status=="captions-ready":brain.caption_clients.add(client)
            if status.startswith("voice-ready"):
                brain.voice_clients.add(client)
                speaker=status.partition(":")[2]
                if speaker in voice.VOICES:brain.early_audio.speakers[client]=speaker
                elif speaker in qwen_voice.SPEAKERS:brain.early_audio.qwen_clients.add(client)
        if prior and not brain.voice_clients:brain.early_audio.clear()

    @app.websocket("/ws")
    @app.websocket("/ws/motion")
    async def stream(ws: WebSocket):
        if not allowed(ws):
            await ws.close(code=1008)
            return
        await ws.accept()
        motion = ws.url.path.endswith("/motion")
        if motion:
            app.state.motion_clients += 1
            brain.publish()
        pulse = brain.subscribe(screen=not motion)
        mobile=ws.scope.get("state",{}).get("paired_mobile")
        updates=SnapshotUpdates() if mobile else None
        viewers=app.state.mobile.foreground
        def viewing(active):
            if not mobile:return
            if active and pulse not in viewers:
                viewers.append(pulse)
                brain.publish()
            elif not active:
                app.state.mobile.release(pulse)

        async def read():
            while True:
                status=await ws.receive_text()
                if pulse in brain.screens and status in ("thought-on","thought-off"):
                    if status=="thought-on":brain.first_voice.hint_clients.add(pulse)
                    else:brain.first_voice.hint_clients.discard(pulse)
                    continue
                if pulse in brain.screens and (status in ("voice-ready","voice-ready:stella","voice-ready:tide","voice-off","captions-ready")
                        or status.startswith("voice-ready:") and status.partition(":")[2] in qwen_voice.SPEAKERS):
                    viewing(status!="voice-off")
                    capabilities[pulse]=(mobile,status)
                    sync_playback()

        async def write():
            cursor = 0
            while True:
                await pulse.wait()
                pulse.clear()
                if ws.url.path == "/ws":
                    sync_playback()
                    data=snapshot()
                    data["listening_elsewhere"]=app.state.motion_clients>0 or app.state.mobile.elsewhere(brain,pulse,mobile)
                    await ws.send_json(updates.next(data) if updates else data)
                    continue
                # External embodiments need only commands, not user memories or the transcript.
                actions = brain.store.actions(cursor, 120)
                if actions:
                    cursor = actions[-1]["id"]
                pending = [a for a in actions if a["status"]=="pending"]
                for a in pending:
                    if a["kind"] in ("speak","sing") and not a["args"]["text"]:
                        a["args"]["text"] = next((m["text"] for m in reversed(brain.history())
                                                  if m["id"] == a["args"]["message"]), "")
                if pending or cursor == 0:
                    await ws.send_json({"now":brain.clock(), "actions":pending})

        workers = [asyncio.create_task(read()), asyncio.create_task(write())]
        try:
            done, _ = await asyncio.wait(workers, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (WebSocketDisconnect, OSError, asyncio.CancelledError):
            pass
        finally:
            viewing(False)
            capabilities.pop(pulse,None)
            brain.unsubscribe(pulse)
            if motion:
                app.state.motion_clients = max(0, app.state.motion_clients - 1)
                brain.publish()
            sync_playback()
            for task in workers:
                task.cancel()
            with suppress(asyncio.CancelledError):
                await asyncio.gather(*workers, return_exceptions=True)

    if cfg.test_controls:
        app.include_router(fixtures)
    from . import live_voice
    app.include_router(live_voice.router(lambda: brain,lambda:live_key))
    @app.get("/full-duplex.html",include_in_schema=False)
    async def old_audio_page():
        return RedirectResponse("/")
    app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="ui")
    return app


# A separate, process-only Live key must not reach the browser, child tools or TTS.
app = create_app(live_key=os.environ.pop("DIGITALHUMAN_QWEN_LIVE_KEY",""))
