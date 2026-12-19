"""Signal-level and delivery checks; no user recording, cloud account or local model."""
import asyncio
import base64
import json

import numpy as np
import pyworld as pw
import pytest
from fastapi.testclient import TestClient

from digitalhuman import melody, scores, song, voice
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.server import create_app

SCORE=[(51,320),(55,290),(56,340),(60,415),(58,493),(55,540),
       (0,248),(53,387),(58,325),(56,320),(55,450),(53,403),(51,841)]


def example(steps=SCORE):
    pcm=[]
    for p,ms in steps:
        t=np.arange(ms*24)/24000.
        f=440.*2**((p-69+.142*np.sin(2*np.pi*5.33*t))/12)
        phase=2*np.pi*np.cumsum(f)/24000
        envelope=np.clip(np.minimum(t*22,(t[-1]-t)*17),0,1)
        pcm.append(.15*envelope*(np.sin(phase)+.4*np.sin(2*phase)+.12*np.sin(3*phase)) if p else t*0.)
    return voice.wav(np.int16(np.concatenate(pcm)*32767).tobytes())


def test_new_melody_keeps_intervals_timing_rests_but_not_register():
    notes=melody.from_audio(example())
    assert len(notes)==len(SCORE)
    assert all((p==0)==(orig==0) and abs(d-ms)<38 for (p,d),(orig,ms) in zip(notes,SCORE))
    transpositions={p-orig for (p,d),(orig,ms) in zip(notes,SCORE) if p}
    assert len(transpositions)==1 and 0 not in transpositions
    for problem in [example([(48,1720)]),voice.wav(bytes(48000)),b"not audio",example([(0,500),(55,220)])]:
        with pytest.raises(ValueError):
            melody.from_audio(problem)
    original=melody.notation("《青石》速度 120，简谱： 13/5/ 6- 0 5 3 1")
    assert original[:5]==[[60,500],[64,250],[67,250],[69,1000],[0,500]]
    with pytest.raises(ValueError,match="字"):
        melody.song_info(original,"歌词：四个字",source="简谱")
    assert melody.notation("我的生日是 12 月 3 号，今天不聊简谱。") is None


def test_partial_music_request_remembers_the_title_not_an_unrelated_topic():
    table=song.catalogue({})
    def candidates(text,earlier=None):
        return [p["id"] for p in song.offer(text,earlier or [],None,450,catalog=table).get("曲库",[])]
    thread=[dict(role="user",text="能唱一首吗？",source="text",at=393),
            dict(role="assistant",text="想听哪首？",source="model",at=398)]
    assert candidates("《送别》",thread)==["farewell"]
    assert not candidates("《送别》",thread+[dict(role="user",text="其实是我昨天看了本书",at=444)])
    assert not candidates("《送别》")
    assert candidates("只哼这个旋律，《送别》。")==["h-farewell"]
    assert candidates("唱《两只老虎》")==["tiger"]
    assert candidates("能不能给我哼两只老虎？")==["h-tiger"]
    assert all((table.get(k) or scores.metadata(k))["hum"] for k in candidates("给我哼一段"))
    assert not melody.TEACH.search("给我哼一段")
    assert melody.TEACH.search("我给你哼一段，你听听。")
    assert not candidates("念一下《送别》的歌词")
    assert not candidates("我要听你唱莫须有的《远洋流星二十九》")
    # A wordless MIDI rendition does not fulfil an invitation to sing.
    assert not candidates("给我唱周杰伦的晴天")
    assert candidates("给我哼周杰伦的晴天")==["pop-516"]
    assert not candidates("周杰伦的晴天要带词唱")
    assert not candidates("别唱《送别》")
    assert candidates("别念歌词了，唱出来")
    scene={"可选择清唱":True}
    assert song.spoken_instead("♪啦啦啦啦啦♪",scene,"唱一段")
    assert song.spoken_instead("我给你来一段，唱完你再说。",scene,"哼一下")
    assert song.spoken_instead(song.TAKES["farewell"]["text"][:17],scene,"唱一小段")
    assert not song.spoken_instead("这两句的歌词写得真漂亮。",scene,"我想听你唱")
    assert not song.spoken_instead("我这会儿不想唱。",scene,"唱歌")


def test_humming_is_real_pitch_control_with_a_sustained_final_note():
    score=melody.validate(SCORE[:-1]+[(51,3005)])
    item=melody.song_info(score,"《青石》",source="听到的示范")
    async def go(offset):
        return b"".join([p async for p in melody.perform(None,item,"stella","平静",offset=offset)])
    pcm=asyncio.run(go(0))
    x=np.frombuffer(pcm,"<i2")/32768.
    assert len(pcm)==sum(ms for p,ms in score)*48
    assert np.std(x[-19000:-5800])>.03
    f,t=pw.dio(x,24000,f0_floor=90,f0_ceil=650)
    at=0
    cents=[]
    for bar in melody.bars(score,"stella","平静"):
        if type(bar) is int:
            assert not x[at*24:(at+bar)*24].any()
            at+=bar
            continue
        for p,d in bar:
            center=f[(t>=(at+d*.29)/1e3)&(t<=(at+d*.7)/1e3)&(f>0)]
            cents.append(abs(6900+1200*np.log2(np.median(center)/440)-100*p))
            at+=d
    assert max(cents)<44
    assert len(asyncio.run(go(2290)))==len(pcm)-2290*48


def test_learning_through_browser_api_survives_restart_and_never_sends_listener_audio_to_lyrics_tts(tmp_path):
    db=tmp_path/"song.db"
    cfg=Config(db=db,token="test",test_controls=False)
    for visit in (1,2):
        with TestClient(create_app(cfg)) as c,c.websocket_connect("/ws") as socket:
            socket.receive_json()
            b=c.app.state.brain
            async def choose(history,situation,proactive):
                ctx=json.loads(situation)
                return Decision(say="",look="user",gesture="nod",appraisal="neutral",next="listen",
                                track=ctx["曲库"][0]["id"])
            b.model.decide=choose
            if visit==1:
                args=dict(data=dict(id="demo-talk",text="帮我学一学《新旋律》，你听到了吗？"),
                          files={"file":("secret_title.wav",example(),"audio/wav")})
                assert c.post("/api/music/learn",**args).json()["notes"]==12
                assert not c.post("/api/music/learn",**args).json()["accepted"]
            else:
                assert c.post("/api/say",json=dict(text="把《新旋律》哼给我听听。")).json()["accepted"]
            async def finish():
                if b.thinking:
                    await b.thinking
            c.portal.call(finish)
            a=c.get("/api/state").json()["actions"][-1]
            assert a["kind"]=="sing"
            aid=a["id"]
            body=dict(text=a["args"]["text"],performance=aid,cues=True)
            assert c.post("/api/voice/stream",json=dict(text=body["text"])).status_code==409
            r=c.post("/api/voice/stream",json=body)
            assert r.headers["X-DigitalHuman-Audio"]=="song"
            frames=[json.loads(row) for row in r.iter_lines()]
            assert frames[-1]=={"done":True}
            assert sum(len(base64.b64decode(row["pcm"])) for row in frames if "pcm" in row)>190000
            assert len([a for a in c.get("/api/music").json() if a["title"]=="新旋律"])==1
            if visit==1:
                turn=c.post(f"/api/floor?active=true&playing={aid}&played_ms=2812").json()["turn"]
                assert c.get("/api/state").json()["messages"][-1]["source"]=="song_cut"
                assert c.post(f"/api/say?audio_turn={turn}",json=dict(text="接着刚才那段继续唱")).json()["accepted"]
                c.portal.call(finish)
                assert b.last_song["offset"]>0
                assert not c.post("/api/ack",json=[dict(action_id=aid,status="done",detail="audio-ended")]).json()["accepted"]
            else:
                assert c.post("/api/ack",json=[dict(action_id=aid,status="done",detail="audio-ended")]).json()["accepted"]
                assert c.get("/api/state").json()["messages"][-1]["source"]=="song_done"
    assert b"secret_title.wav" not in db.read_bytes()


def test_only_notes_and_words_are_learnt_and_private_scores_are_temporary(tmp_path):
    from digitalhuman.store import Store
    store=Store(tmp_path/"private.db")
    try:
        book=melody.Book(store)
        tune=melody.song_info(melody.notation("简谱：1234"),"《纸船》歌词：水面微光",source="简谱")
        book.learn(tune,1,False)
        assert len(book.entries(False))==2 and not book.list(True)
        assert not melody.Book(store).list(False)
        with store.db:
            book.learn(tune,2,True)
            assert len(book.list(True))==1
            store.clear_personal()
            assert not book.list(True)
    finally:
        store.close()
