"""End to end selection/receipts with a synthetic provider, never a live account."""
import asyncio
from contextlib import aclosing
import json

from fastapi.testclient import TestClient
import numpy as np
import pytest

from digitalhuman import melody, qwen_singing as singer, qwen_voice as q, song, voice
from digitalhuman.cloud import CloudError
from digitalhuman.config import Config
from digitalhuman.server import create_app


def syllables(n):
    sec=np.arange(7200)/voice.RATE
    envelope=np.minimum(1,sec/.018)*np.minimum(1,(.3-sec)/.018)
    vowel=.16*np.sin(2*np.pi*239*sec)+.052*np.sin(2*np.pi*478*sec)
    return bytes(1024)+bytes(1700).join([(vowel*envelope*32767).astype("<i2").tobytes()]*n)+bytes(1200)


@pytest.fixture
def calls(monkeypatch):
    logs=[]
    async def source(account,speaker,style,text,**kw):
        logs.append((speaker,text,kw["pronunciation"]))
        yield syllables(len(song.HAN.findall(text)))
    monkeypatch.setattr(q,"stream",source)
    return logs


def test_existing_scores_align_one_syllable_to_one_or_more_notes():
    for key,item in song.catalogue({}).items():
        plan,total=singer.arrange(item,"平静")
        assert plan and abs(total-1000*item["seconds"])<100
        assert sum(len(p.notes) for p in plan)==len(item["notes"])
        if item.get("hum"):assert not any(p.line for p in plan)
        for p in plan:
            assert not p.line or len(p.spans)==len(p.line) and sum(p.spans)==len(p.notes)
            assert "《" not in p.line and "轻哼" not in p.line
    with pytest.raises(CloudError):
        singer.arrange(dict(words="三个字",steps=[[60,304],[62,315]]),"平静")
    assert singer.centers([{"text":"[f]","begin_time":40,"end_time":120},
                           {"text":"[à]","begin_time":120,"end_time":310}],"发")==pytest.approx([.1858])


def test_qwen_is_the_actual_source_for_song_replay_and_library(tmp_path,calls,monkeypatch):
    app=create_app(Config(db=tmp_path/"s.db",model=""))
    with TestClient(app) as c:
        b=app.state.brain
        app.state.qwen.account=q.Account("sk-unit-test-speech-singing")
        monkeypatch.setattr(b.model.api,"speech",lambda *a:pytest.fail("wrong voice"))
        monkeypatch.setattr(song,"recorded",lambda *a,**k:pytest.fail("wrong recording"))
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()
            # Synthetic fixture for the legacy mixed lyrics-to-humming layout.
            item=dict(id="snow",title="看星星",kind="原创",text="《看星星》 · 练习",
                      version="短句",engine="test",notes=[60,62,64,60,67,65,60,62,64,67,69,67,65],
                      onsets=[0,.32,.64,.96,1.28,1.60,1.92,2.24,2.56,3.6,3.92,4.24,4.56],
                      seconds=5.04,cues=[dict(line="长街灯亮我在看星星",at=0),dict(line="轻哼",at=3.6)])
            monkeypatch.setitem(song.TAKES,item["id"],item)
            async def start():
                with b.store.db:
                    b.say(item["text"],"song_ready",score=item["notes"],track=item["id"])
                    b.last_song["item"]=item
                    b.save()
            c.portal.call(start)
            mid,aid=b.speech_mid,b.speaking
            params=dict(text=item["text"],performance=aid,cues=True)
            assert c.post("/api/voice/stream",json={**params,"text":"别的文字"}).status_code==409
            assert c.post("/api/voice",json={"text":item["text"]}).status_code==409
            assert not calls
            def ack():
                return c.post("/api/ack",json=[dict(action_id=b.speaking,status="done",detail="audio-ended")]).json()["accepted"]
            assert not ack()
            r=c.post("/api/voice/stream",json=params)
            assert r.headers["x-digitalhuman-audio"]=="song" and q.MODEL in r.headers["x-digitalhuman-voice"]
            events=[json.loads(line) for line in r.iter_lines()]
            assert events[-1]=={"done":True} and any("pcm" in v for v in events)
            assert b.last_song["rendered"] and "longanlingxin" in b.last_song["provider"] and ack()
            assert all(k==q.DEFAULT and "《" not in line for k,line,p in calls)
            assert any(p and {"长街":"chang2 jie1"} in p for k,line,p in calls)
            assert any(line.startswith("嗯") for k,line,p in calls)
            assert c.post(f"/api/song/{mid}/play").status_code==200
            assert c.post("/api/voice/stream",json=params).status_code==409
            assert not ack()
            r=c.post("/api/voice",json={**params,"performance":b.speaking,"voice_id":"lingxin"})
            assert r.content.startswith(b"RIFF") and q.MODEL in r.headers["x-digitalhuman-voice"]
            assert ack()
            r=c.get("/api/music/star?voice_id=lingxin")
            assert r.status_code==200 and q.MODEL in r.headers["x-digitalhuman-voice"] and r.content.startswith(b"RIFF")


def test_lyrics_and_wordless_scores_keep_the_chosen_voice(calls):
    async def run():
        client=q.Realtime()
        client.account=q.Account("sk-unit-test-speech-singing")
        for item in [dict(title="小曲",words="地上的花",steps=[[60,350],[62,310],[64,315],[60,369]]),
                     song.compose({},"月色皎洁，听见花开。",["月色皎洁","听见花开"],["1234","5321"],"平静")[1],
                     singer.sketch("窗边一盏，风里一盏。",[0,2,5,4,0,2,4,2],"平静"),
                     song.catalogue({})["h-tiger"]]:
            _,total=singer.arrange(item,"平静")
            raw=b"".join([part async for part in singer.perform(client,q.DEFAULT,item,"平静",offset=120)])
            assert len(raw)==(total-120)*48 and any(raw)
        assert sum(line.startswith("嗯") for _,line,p in calls)==1
    asyncio.run(run())


def test_interrupted_voice_releases_lookahead_and_provider_error_is_not_spoken(monkeypatch):
    async def run():
        client=q.Realtime()
        client.account=q.Account("sk-unit-test-speech-singing")
        cancelled=asyncio.Event()
        opened=[]
        async def stream(account,speaker,style,text,**kw):
            opened.append(text)
            if len(opened)>1:
                try:await asyncio.Event().wait()
                finally:cancelled.set()
            yield syllables(len(song.HAN.findall(text)))
        monkeypatch.setattr(q,"stream",stream)
        async with aclosing(singer.perform(client,q.DEFAULT,song.TAKES["star"],"平静")) as score:
            await anext(score)
        assert cancelled.is_set() and not client.verified
        async def failed(*a,**kw):
            raise CloudError("百炼未连接")
            yield b""
        monkeypatch.setattr(q,"stream",failed)
        with pytest.raises(CloudError,match="百炼未连接"):
            async for data in singer.perform(client,q.DEFAULT,song.TAKES["star"],"平静"):
                pytest.fail("partial results")
    asyncio.run(run())


def test_singing_model_routing_and_data_isolation(tmp_path,calls):
    app=create_app(Config(db=tmp_path/"test.db",model=""))
    with TestClient(app) as client:
        app.state.qwen.account=q.Account("sk-unit-test-speech-singing")
        for name in ("moon","moon-air","street-q"):
            take=song.TAKES[name]
            assert song.studio(take).startswith("SoulX-Singer")
            assert not song.studio({**take,"text":"另一段歌词"})
            r=client.get("/api/music/"+name+"?voice_id=lingxin&singer=studio")
            assert r.status_code==200 and r.headers["x-digitalhuman-voice"]=="SoulX-Singer + Qwen longanlingxin"
            x=np.frombuffer(r.content[44:],"<i2")/32768
            assert .07<np.std(x)<.17 and abs(len(x)/voice.RATE-take["seconds"])<.01
            assert np.max(np.abs(x))<.96
        assert not calls
        r=client.get("/api/music/teacup-does-not-exist?singer=studio")
        assert r.status_code==404
        r=client.get("/api/music/moon?voice_id=lingxin&singer=voice")
        assert calls and q.MODEL in r.headers["x-digitalhuman-voice"]
        assert not any(a.get("kind")=="sing" for a in client.get("/api/state").json()["actions"])
