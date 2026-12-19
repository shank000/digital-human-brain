"""Regression for the unfinished invitation + named title + 快哼吧 turn."""
import asyncio
import json

import pytest
from digitalhuman import melody,scores,song
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Utterance


def selection(text,previous=()):
    return song.offer(text,list(previous),None,30,catalog=lambda:song.catalogue({})).get("曲库",[])


def test_single_music_entry_point_handles_multipart_asr_and_no_swapping():
    history=[]
    def add(text):
        history.extend([dict(id=len(history)+1,text=text,at=12,role="user",source="speech"),
                        dict(id=len(history)+2,text="嗯，行吧。",at=16,role="assistant",source="model")])
    add("帮我哼个童谣《小星星》。")
    for text in ("好的。","没问题，你快哼吧。","我不再最后一次了，你快哼吧，童谣《小星星》，因为我喜欢这首歌，我觉得很好听。","快哼吧。"):
        choices=selection(text,history)
        assert [v["id"] for v in choices]==["h-star"]
        add(text)
    assert not selection("别哼了。",history)
    assert not selection("能说说为什么喜欢《小星星》吗？")
    assert not selection("我想听你哼《没写过的歌三一二》。",history)
    for title,who in (("晴天","周杰伦"),("简单爱","周杰伦"),("十年","陈奕迅"),("小幸运","田馥甄")):
        for text in ("可以哼小半段"+who+"的"+title+"吗，想听那个旋律。","你会哼《"+title+"》吗？"):
            options=selection(text,history)
            assert len(options)==1 and options[0]["title"]==title
            assert options[0]["id"] in scores.CATALOG
    for line in ("那你哼一首随便的流行歌吧","哼首网上已经有的流行曲","选首华语歌哼给我听听"):
        assert selection(line) and all("轻哼" in r["version"] for r in selection(line))


def test_nonperformance_promises_and_stage_directions_are_never_playable():
    for line in ("行行行，这就来。","嗯……那就一小段啊。","好啊，我哼两句。","说好了，哼完这段就睡。","行吧，就冲你这句喜欢。"):
        assert song.spoken_instead(line,{"可选择清唱":True},"快哼吧")
    assert not song.spoken_instead("我刚才不想哼，真的有点儿困。",{"可选择清唱":True},"快哼吧")


def test_catalogue_and_signal_integrity():
    assert len(scores.CATALOG)==909
    assert scores.metadata("../invalid") is None
    with pytest.raises(ValueError,match="指纹"):
        scores.extract("pop-516",b"unsafe")
    steps=scores.highlight([(i*.38,i*.38+.3,60+i%7) for i in range(117)])
    assert sum(ms for p,ms in steps)>7100
    assert len({p for p,ms in steps if p})>=5
    if scores.BUNDLE.is_file():
        for name in ("晴天","花海","十年"):
            audio=scores.from_bundle(scores.TITLES[name])
            assert len(audio["notes"])>7 and 7.<audio["seconds"]<19.


def test_real_routing_of_small_half_phrase_and_consent(tmp_path):
    async def scenario():
        b=Brain(Config(db=tmp_path/"song.db",token="test"))
        b.subscribe(screen=True)
        prompts=[]
        async def consent(messages,**kwargs):
            prompts.append(messages)
            return {"act":"唱","track":"h-star","requested_title":"小星星","want":"很想跟他分享一段自己熟悉的旋律"}
        b.model.api.complete=consent
        try:
            b.user(Utterance(text="可以哼小半段童谣小星星吗，想听那个旋律。"))
            await b.thinking
            assert len(prompts)==1
            assert b._singing() and b.last_song["item"]["steps"] and b.last_song["track"]=="h-star"
            assert b.store.actions()[-1]["kind"]=="sing"
        finally:
            b.close()
    asyncio.run(scenario())


def test_missing_lyric_version_one_call_without_leaked_track(tmp_path):
    async def scenario():
        b=Brain(Config(db=tmp_path/"voice.db",token="test"))
        b.subscribe(screen=True)
        calls=[]
        async def refusal(messages,**kwargs):
            calls.append(messages)
            return {"act":"没学过","track":"h-star","requested_title":"晴天",
                    "want":"我也很想给他唱可我只记得一点点旋律",
                    "say":"这首带词的我还没学会。"}
        b.model.api.complete=refusal
        try:
            b.user(Utterance(text="你唱一段周杰伦的《晴天》，要带歌词的。"))
            await b.thinking
            assert len(calls)==1 and not b._singing()
            assert b.history()[-1]["text"]=="这首带词的我还没学会。"
            assert not any(a["kind"]=="sing" for a in b.store.actions())
        finally:
            b.close()
    asyncio.run(scenario())
