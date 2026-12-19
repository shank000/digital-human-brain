"""Cross-source lookup, exact versions and receipts. All sung text is synthetic."""
import asyncio
from datetime import datetime
import hashlib
import json

import httpx
import pytest

from digitalhuman import browse, melody, qwen_singing, scores, song, songstudy as study
from digitalhuman.agent import Brain
from digitalhuman.cloud import CloudError
from digitalhuman.config import Config


TITLE="墨点旅行日志"
ARTIST="白纸"
WORDS="橡皮滚过书脊边铅笔跟着画了一个圈"
ROW={"id":10,"trackName":TITLE,"artistName":ARTIST,"plainLyrics":WORDS}


def segment():
    pitches=[60,62,63,65,66,67,69,68,64,60,58,64,60,64,61,54,57][:len(WORDS)+1]
    return dict(word=list(WORDS),pitch2word=[0,*range(len(WORDS))],pitch=pitches,pitch_dur=[.33]*len(pitches))


def candidate():
    return study.annotated(TITLE,"m4singer",12,ROW,json.dumps(segment()).encode())


@pytest.mark.parametrize("text,title,artist",[
    ("我要听花海","花海",""),("我就要听花海","花海",""),
    ("还是唱一首青花瓷吧。","青花瓷",""),("你给我唱一首起风了吧","起风了",""),
    ("唱一首特别的爱给特别的你","特别的爱给特别的你",""),
    ("给我唱首周杰伦的七里香","七里香","周杰伦"),("那唱个稻香，带词的","稻香",""),
    ("我想听周杰伦的稻香","稻香","周杰伦"),("能不能唱一下孤勇者","孤勇者",""),
    ("去网上查一下《花海》的曲谱，学会了带词唱给我听。","花海",""),
])
def test_spoken_request_can_reach_lyrics(text,title,artist):
    scene=song.offer(text,[],None,35)
    assert scene["点的歌"]==[title] and scene.get("点的歌手","")==artist
    assert scene.get("可查词谱") and scene["想听的版本"]=="带歌词" and scene["曲库"]==[]
    assert not browse.request(text,[],35)
    assert "可查词谱" not in song.offer(text,[],None,35,network=False)


@pytest.mark.parametrize("line",["我想听你的想法","你想听我说话吗","给我唱首歌","随便挑首带歌词的",
    "不要唱《花海》了","为什么唱一首歌这么难","你喜欢唱歌吗？","你给我唱一首你喜欢的歌","会唱歌吗"])
def test_not_a_public_title(line):
    assert not song.offer(line,[],None,35).get("可查词谱")


def test_search_without_an_invitation_keeps_its_channel():
    assert browse.request("你去B站搜一下《花海》",[],35)
    assert browse.request("上网搜一下《花海》是谁唱的",[],35)


def test_pop_match_needs_several_consistent_boundaries():
    words=["橡皮滚过","蓝色书脊","铅笔跟着","画了个圈","我在圆里","涂了个点"]
    lines="\n".join(f"[00:{2*i:02}.00]"+word for i,word in enumerate(words))
    notes=[(i*.5,i*.5+.45,60+i%6) for i in range(24)]
    good=study.align(TITLE,ARTIST,"pop-11",notes,[dict(ROW,syncedLyrics=lines)])
    assert good and len(good["steps"])==len(good["words"])
    assert good["words"] in "".join(words)
    assert not study.align(TITLE,ARTIST,"pop-11",notes,[dict(ROW,syncedLyrics=lines.replace("]","]额外"))])
    assert not study.align(TITLE,ARTIST,"pop-11",notes,[ROW])


@pytest.mark.parametrize("fault",["","bad-hash","no-range","bad-range","short","foreign","one-match","429","timeout","wrong-title","cover"])
def test_only_matched_words_and_verified_notation_can_reach_voice(monkeypatch,fault):
    obj=segment()
    if fault=="foreign":obj["word"][1]="猫"
    raw=json.dumps(obj).encode()
    keys=[study.fingerprint(WORDS[i:i+8]) for i in (0,8)]
    if fault=="one-match":keys.pop()
    index=["m4singer",12,len(raw),hashlib.sha256(raw).hexdigest(),keys]
    monkeypatch.setattr(study,"_index",lambda:([index],set()))
    log=[]
    def web(request):
        assert not {"authorization","cookie","referer"}&set(request.headers)
        log.append(request.url.host)
        if len(log)==1:
            assert dict(request.url.params)==dict(track_name=TITLE,artist_name=ARTIST)
            if fault=="429":return httpx.Response(429)
            if fault=="timeout":raise httpx.ReadTimeout("timeout")
            item=dict(ROW)
            if fault=="cover":item["artistName"]="另一位"
            if fault=="wrong-title":item["trackName"]+="翻唱"
            return httpx.Response(200,json=[item])
        assert log==["lrclib.net","huggingface.co"]
        interval=f"12-{len(raw)+11}"
        assert request.headers["range"]=="bytes="+interval
        data=raw[:-1]+b"!" if fault=="bad-hash" else raw[:-4] if fault=="short" else raw
        reply_range="bytes "+interval+"/8888" if fault!="bad-range" else "bytes 5-8/9999"
        return httpx.Response(200 if fault=="no-range" else 206,content=data,headers={"content-range":reply_range})
    result=study.study(TITLE,ARTIST,transport=httpx.MockTransport(web))
    if fault:
        with pytest.raises(CloudError):asyncio.run(result)
        assert len(log)==(1 if fault in ("cover","one-match","wrong-title","429","timeout") else 2)
    else:
        item=asyncio.run(result)
        assert item["words"]==WORDS and item["spans"]==[2]+[1]*(len(WORDS)-1)
        assert item["evidence"]==dict(lyrics=10,score="m4singer@12")


@pytest.fixture
def room(tmp_path):
    b=Brain(Config(db=tmp_path/"visitor.db",token="temporary-for-checks"),lambda:datetime(2026,12,15,12).timestamp())
    b.subscribe(screen=True)
    b.s.update(phone_on=True)
    yield b
    b.close()


@pytest.mark.parametrize("case",["learn","cancel","unplug","disabled","decline","private","forgotten","error","session"])
def test_learned_material_is_a_capability_not_an_automatic_playback(room,monkeypatch,case):
    b=room
    log=[]
    async def learn(title,artist):
        assert title==TITLE and b.pursuit.checking==(b.generation,TITLE)
        log.append(title)
        if case=="error":raise CloudError("这次查谱超时。")
        if case=="unplug":b.s["phone_on"]=False
        if case=="cancel":b.generation+=1
        if case=="forgotten":b.s["retain"]=False
        if case=="session":b.s["session"]+=1
        return candidate()
    monkeypatch.setattr(study,"study",learn)
    line="给我唱《"+("我的地址" if case=="private" else TITLE)+"》吧"+("，别联网" if case=="decline" else "")
    b.record("user",line,"text")
    scene=song.offer(line,[],None,b.clock())
    assert not scene["曲库"]
    if case=="disabled":b.s["phone_on"]=False
    asyncio.run(b.pursuit.prepare(scene,line,b.history(),b.generation))
    assert not b.speaking and not b.pursuit.checking and not b.last_song
    assert len(log)==(0 if case in ("private","disabled","decline") else 1)
    assert WORDS not in str(scene)+str(b.history())+str(b.store.traces())
    if case!="learn":
        assert not b.music.list(True) and not scene["曲库"]
        if case=="error":assert scene["演唱条件"]=="这次查谱超时。"
        return
    assert len(b.music.list(True))==1 and len(scene["曲库"])==1 and "可换的带词曲目" not in scene
    key=scene["曲库"][0]["id"]
    book=melody.Book(b.store)
    track=book.entries(True)[key]
    assert track["artist"]==ARTIST and track["words"]==WORDS and not track["hum"]
    assert book.entries(True)["h-"+key]["hum"]
    plan,duration=qwen_singing.arrange(track,"平静")
    assert "".join(p.line for p in plan)==WORDS and duration==round(track["seconds"]*1000)
    assert plan[0].spans[0]==2
    happy,faster=qwen_singing.arrange(track,"欣喜")
    assert "".join(p.line for p in happy)==WORDS and .94*duration<faster<duration
    assert song.resume(dict(position=350),track,{"可以续唱":key})==0
    again=song.offer(line,[],None,b.clock(),catalog=b.repertoire,network=False)
    assert again["曲库"][0]["id"]==key and "可查词谱" not in again


def test_shared_excerpt_does_not_steal_the_specific_match(monkeypatch):
    marks=[study.fingerprint(WORDS[i:i+8]) for i in (0,8)]
    index=["m4singer",12,120,"abc",marks]
    monkeypatch.setattr(study,"_index",lambda:([index],set()))
    other=dict(ROW,id=11,plainLyrics=WORDS[:8]+"后来我把橡皮捡起来")
    assert study.locate([other, ROW])[-1] is ROW
    assert study.locate([other,dict(ROW,plainLyrics=WORDS[8:])]) is None
    assert not list(study.tracks([dict(ROW,syncedLyrics=["bad"])],TITLE,ARTIST))


def test_missing_catalogue_does_not_turn_an_explicit_title_into_a_random_song(tmp_path,monkeypatch):
    study._index.cache_clear()
    monkeypatch.setattr(study,"INDEX",tmp_path/"not-here.json")
    assert not study.known_title("我想听的故事")
    scene=song.offer("给我唱一首墨点旅行日志吧",[],None,35)
    assert scene["点的歌"]==[TITLE] and not scene["曲库"]
    assert not song.named("我想听你的看法")
    with pytest.raises(CloudError,match="请从同版源码恢复"):
        study.locate([ROW])


@pytest.mark.parametrize("text",["给我唱一首你喜欢的歌","唱首歌哄我睡觉吧","唱一段民谣","哼一小段随意的","我想听好消息","唱一首伤感的情歌","唱首好听的情歌","唱一首情歌"])
def test_generic_singing_or_listening_does_not_become_a_search(text):
    assert not song.offer(text,[],None,35).get("可查词谱")


def test_conversation_recalls_performance_without_presenting_a_browser_log():
    results={src:song.receipt(dict(source=src,text="《墨点旅行日志》 · 带词片段")) for src in song.CUES}
    assert len(set(results.values()))==len(song.CUES)
    for src,message in results.items():
        assert "墨点旅行日志" in message and "浏览器" not in message and "故障反馈" not in message
        assert ("唱完" in message)==(src=="song_done")
