"""The agent can choose to sing, the speaker has to actually do it."""
import asyncio
import json
import math

import numpy as np
import pytest

from digitalhuman import song, voice
from digitalhuman.agent import Brain
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt, Utterance

LYRICS="雨落窗棂，灯暖画屏。"
TUNE=[0,4,7,9,7,4,2,0]


def syllables(n):
    t=np.arange(7200)/voice.RATE
    v=np.sin(2*np.pi*230*t)*.16+.05*np.sin(2*np.pi*460*t)
    v*=np.minimum(1,t/.02)*np.minimum(1,(.3-t)/.03)
    unit=(v*32767).astype("<i2").tobytes()
    return bytes(6000)+bytes(9000).join([unit]*n)+bytes(6000)


@pytest.fixture
def singer(tmp_path):
    b=Brain(Config(db=tmp_path/"song.db",token="test",test_controls=False))
    b.subscribe(screen=True)
    b.s["home"]["motif"]=TUNE.copy()
    b.queue=[]
    b.briefs=[]
    async def decide(history,situation,proactive):
        b.briefs.append(json.loads(situation))
        if "可选择清唱" in b.briefs[-1] and "邀你创作" not in b.briefs[-1]:
            return Decision(say="",look="user",gesture="nod",appraisal="neutral",next="listen",track="farewell")
        return Decision(say="",look="user",gesture="nod",appraisal="neutral",next="listen",
                        sing=b.queue.pop(0) if b.queue else ["雨落窗棂","灯暖画屏"])
    b.model.decide=decide
    try:
        yield b
    finally:
        b.close()


async def ask(b,text="唱一首你自己写的歌吧。"):
    b.user(Utterance(text=text))
    if b.thinking:
        await b.thinking


def test_lyrics_are_not_an_audio_receipt_and_muted_playback_can_be_requested(singer):
    b=singer
    asyncio.run(ask(b))
    mid=b.history()[-1]["id"]
    assert b.history()[-1]["text"]==LYRICS
    a=b.store.actions()[-1]
    assert a["kind"]=="sing" and a["args"]["notes"]==TUNE
    assert not b.acknowledge(Receipt(action_id=a["id"],status="done",detail="web"))
    assert not b.acknowledge(Receipt(action_id=a["id"],status="done",detail="audio-ended"))
    assert b.acknowledge(Receipt(action_id=a["id"],status="deferred"))
    assert b.history()[-1]["source"]=="song_wait"
    assert not b.recall.spoken("latest","唱了什么",1,b.history(),[])
    b.s["home"]["motif"].reverse()
    assert b.replay(mid)
    assert len(b.history())==2 and b.store.actions()[-1]["args"]["notes"]==TUNE
    assert b.speaking!=a["id"]
    assert not b.acknowledge(Receipt(action_id=a["id"],status="done",detail="audio-ended"))
    assert not b.replay(mid)
    b.last_song["rendered"]=True
    assert b.acknowledge(Receipt(action_id=b.speaking,status="done",detail="audio-ended"))
    assert b.history()[-1]["source"]=="song_done"
    assert b.recall.spoken("latest","唱了什么",1,b.history(),[])[0]["text"]==LYRICS
    b.reset_session()
    assert not b.replay(mid) and not b.last_song


def test_a_requested_retry_after_silence_has_a_score_and_a_cut_never_finishes(singer):
    b=singer
    asyncio.run(ask(b,"不是，这不对吧，你不是要给我唱歌吗"))
    for line in ["怎么半天不唱啊","唱啊，我怎么听不到你唱歌？"]:
        assert b.acknowledge(Receipt(action_id=b.speaking,status="failed"))
        assert b.history()[-1]["source"]=="song_failed"
        asyncio.run(ask(b,line))
        assert b.store.actions()[-1]["kind"]=="sing"
        assert b.history()[-1]["text"]==song.TAKES["farewell"]["text"]
        assert b.store.actions()[-1]["args"]["track"]=="farewell"
    assert len(b.briefs)==3  # each invitation went back through decision-making
    old=b.speaking
    b.floor(True,playing=old,played_ms=820)
    assert b.history()[-1]["source"]=="song_cut"
    assert b.snapshot()["emotion"]["name"]=="惊讶"
    assert not b.acknowledge(Receipt(action_id=old,status="done",detail="audio-ended"))
    assert not b.recall.spoken("latest","唱了什么",1,b.history(),[])


def test_a_model_cannot_trigger_singing_during_a_refusal_or_an_unrelated_turn(singer):
    async def run(b):
        for text in ["不要唱了","我不是要你唱歌，我是问为什么喜欢唱歌。","你平常怎么画树？"]:
            await ask(b,text)
            assert not b.speaking
            assert "可选择清唱" not in b.briefs[-1]
        assert not any(a["kind"]=="sing" for a in b.store.actions())
    asyncio.run(run(singer))


def test_a_decline_is_allowed_and_a_promise_without_a_score_is_repaired(singer):
    b=singer
    async def run():
        async def decide(history,situation,proactive):
            return Decision(look="user",gesture="nod",appraisal="neutral",next="listen",
                            say="我今天想留点嗓子。" if b.briefs else "好，这回真唱，不飘了。")
        async def record(history,situation,proactive):
            choice=await decide(history,situation,proactive)
            b.briefs.append(json.loads(situation))
            return choice
        b.model.decide=record
        await ask(b)
        assert len(b.briefs)==2 and "本轮措辞" in b.briefs[-1]
        assert b.history()[-1]["text"]=="我今天想留点嗓子。"
        assert b.store.actions()[-1]["kind"]=="speak"
    asyncio.run(run())


def test_no_private_lyric_in_persisted_action_or_memory(singer):
    b=singer
    b.s["retain"]=False
    asyncio.run(ask(b))
    a=b.store.actions()[-1]
    assert a["kind"]=="sing" and a["args"]["text"]==""
    assert not b.store.messages() and "窗棂" not in str(b.store.get())
    assert b.history()[-1]["text"]==LYRICS


def test_score_follows_notes_on_both_voice_ranges_without_an_instrument_substitute():
    import pyworld as pw
    for voice_id in ["stella","tide"]:
        data=song.render([syllables(4),syllables(4)],TUNE,voice_id,"好奇")
        x=np.frombuffer(data,dtype="<i2")/32768.
        assert 3.8<len(x)/voice.RATE<6
        f0,t=pw.dio(x,voice.RATE,f0_floor=68,f0_ceil=640)
        start=0.
        for i,(hz,duration,gap) in enumerate(song.notes(TUNE,voice_id,"好奇")):
            middle=f0[(t>=start+duration*.34)&(t<start+duration*.7)&(f0>0)]
            assert len(middle)>6 and abs(1200*math.log2(np.median(middle)/hz))<50
            start+=duration+(.145 if gap else -.021)
    with pytest.raises(song.CloudError):
        song.render([bytes(48000)]*2,TUNE,"stella","平静")

def test_web_song_requires_correct_id_lyrics_rendered_pcm_and_end_receipt(tmp_path,monkeypatch):
    import base64
    from fastapi.testclient import TestClient
    from digitalhuman.server import create_app
    calls=[]
    async def tts(text,voice_id):
        calls.append((text,voice_id))
        yield syllables(4)
    with TestClient(create_app(Config(db=tmp_path/"song.db",model=""))) as client:
        b=client.app.state.brain
        monkeypatch.setattr(b.model.api,"speech",tts)
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            async def choose():
                with b.store.db:
                    b.say(LYRICS,"song_ready",score=TUNE)
                    b.save()
            client.portal.call(choose)
            active=ws.receive_json()
            action=active["actions"][-1]
            assert action["kind"]=="sing"
            aid=action["id"]
            mid=action["args"]["message"]
            def ack(status,detail):
                return client.post("/api/ack",json=[dict(action_id=aid,status=status,detail=detail)]).json()["accepted"]
            assert ack("deferred","web")
            assert not calls
            assert client.post(f"/api/song/{mid}/play").status_code==200
            assert client.post(f"/api/song/{mid}/play").status_code==409
            body=dict(text=LYRICS,voice_id="stella",performance=aid)
            assert client.post("/api/voice/stream",json=body).status_code==409
            aid=body["performance"]=b.speaking
            assert not ack("done","audio-ended")
            assert client.post("/api/voice/stream",json=dict(body,text="这是别人的歌词")).status_code==409
            pcm=client.post("/api/voice/stream",json=body)
            packets=[json.loads(row) for row in pcm.iter_lines()]
            assert packets[-1]=={"done":True}
            data=b"".join(base64.b64decode(r["pcm"]) for r in packets[:-1])
            assert len(data)>voice.RATE*7 and len(calls)==2
            assert not ack("done","web")
            assert ack("done","audio-ended")
            assert client.get("/api/state").json()["messages"][-1]["source"]=="song_done"
            assert client.post("/api/voice/stream",json=body).status_code==409

def test_title_is_not_a_command_to_stop_singing():
    from digitalhuman import song
    for line in ("我想听你唱《送别》，愿意唱一段吗？","送别你能唱吗","那首送别唱给我听好吗","《送别》这首歌来一段吧"):
        offer=song.offer(line,[],None,100)
        assert [r["id"] for r in offer["曲库"]]==["farewell"]
    for line in ("先别唱《送别》","送别别唱了","我不想听你唱送别","我想唱歌，你别唱。"):
        assert not song.offer(line,[],None,100)
