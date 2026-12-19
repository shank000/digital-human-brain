"""Intention, consent and actual outcomes across interruptions and retrieval."""
import asyncio
from datetime import datetime
import json

import pytest

from digitalhuman import song
from digitalhuman.agent import Brain
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt,Setting,Utterance

START=datetime(2026,12,14,13,20).timestamp()
ASK="你快哼吧，童谣《小星星》，我喜欢这首歌。"
WORDS="我不是要你哼，我是要你唱，你连带歌词一起唱出来。"


def act(line="",track="",progress=""):
    return Decision(say=line,track=track,progress=progress,look="user",gesture="nod",next="listen",appraisal="neutral")


def room(folder,t):
    b=Brain(Config(db=folder/"test.db",token="test"),lambda:t[0])
    b.screen_listener=b.subscribe(screen=True)
    b.cases=[]
    b.prompts=[]
    async def decide(history,situation,proactive,**kw):
        scene=json.loads(situation)
        b.prompts.append(scene)
        if b.cases:
            return b.cases.pop(0)
        if choices:=scene.get("曲库"):
            return act(track=choices[0]["id"])
        return act("想先听听你的想法。")
    b.model.decide=decide
    return b


def say(b,text):
    async def run():
        b.user(Utterance(text=text))
        if b.thinking:
            await b.thinking
    asyncio.run(run())


def finish(b,status="done"):
    assert b.speaking
    song_action=b._singing()
    if song_action:
        b.last_song["rendered"]=True
    assert b.acknowledge(Receipt(action_id=b.speaking,status=status,
        detail="audio-ended" if song_action and status=="done" else ""))


def advance(b,t,delay):
    t[0]+=delay
    async def run():
        b.tick()
        if b.thinking:
            await b.thinking
    asyncio.run(run())


@pytest.fixture
def studio(tmp_path):
    t=[START]
    b=room(tmp_path,t)
    try:
        yield b,t
    finally:
        b.close()


def test_screenshot_music_and_version_inherit_user_choice_not_the_last_model_title(studio):
    b,t=studio
    say(b,ASK)
    assert b.last_song["track"]=="h-star" and b.continuity.visible()["state"]=="播放中"
    assert not b.acknowledge(Receipt(action_id=b.speaking,status="done"))
    finish(b)
    assert b.continuity.visible()["state"]=="已播完"
    b.record("assistant","怎么突然想到《发如雪》了？要不我重来一遍？","model")
    t[0]+=32
    say(b,"你重来一遍。")
    assert b._singing() and b.last_song["track"]=="h-star"
    finish(b)
    t[0]+=11
    say(b,WORDS)
    assert b.prompts[-1]["点的歌"]==["小星星"]
    assert b.prompts[-1]["想听的版本"]=="带歌词"
    assert b._singing() and b.last_song["track"]=="star"
    assert not b.last_song["item"].get("hum") and b.last_song["item"]["cues"]
    finish(b)
    assert b.continuity.visible()["state"]=="已播完"
    say(b,"我不是让你唱，是让你哼。")
    assert b._singing() and b.last_song["track"]=="h-star"
    finish(b)
    say(b,"好的。")
    assert not b._singing()


def test_silence_returns_once_to_original_request_without_creating_another_user(studio):
    b,t=studio
    b.cases=[act("等我想一想。",progress="待继续")]
    say(b,ASK)
    finish(b)
    assert b.continuity.visible()["state"]=="待继续"
    assert b.continuity.pending
    advance(b,t,5)
    assert not b.speaking
    advance(b,t,4)
    assert b._singing() and b.last_song["track"]=="h-star"
    assert len([r for r in b.history() if r["role"]=="user"])==1
    assert "停顿后继续" in b.prompts[-1] and b.prompts[-1]["对方原先想做的事"]["原意"]==ASK
    finish(b)
    advance(b,t,11)
    assert not b._singing() and not b.continuity.pending


@pytest.mark.parametrize("event",["stop","busy","quiet","away","different","decline","cut","muted","reply","clear"])
def test_no_auto_replay_across_boundaries(studio,event):
    b,t=studio
    b.cases=[act("今天不想唱了。",progress="暂不做") if event=="decline" else
             act(track="h-star") if event in ("cut","muted") else act("让我想一下。",progress="待继续")]
    say(b,ASK)
    finish(b,{"cut":"interrupted","muted":"deferred"}.get(event,"done"))
    if event=="stop":b.stop()
    if event in ("quiet","busy"):b.s[event]=True
    if event=="away":b.unsubscribe(b.screen_listener)
    if event=="different":say(b,"换个话题吧。")
    if event=="reply":say(b,"不用了，别唱了。")
    if event=="clear":b.reset_session(True)
    advance(b,t,11)
    assert not b._singing() and not b.continuity.pending


def test_discussion_returns_to_the_unsaid_part(studio):
    b,t=studio
    b.cases=[act("我得捋一捋。",progress="待继续"),act("我更想从那道光讲起。")]
    say(b,"我想听听你怎么看那幅画。")
    finish(b)
    advance(b,t,12)
    assert b.prompts[-1]["对方原先想做的事"]["类别"]=="讨论"
    assert b.history()[-1]["text"]=="我更想从那道光讲起。"
    finish(b)
    assert b.continuity.visible()["state"]=="已回应"


def test_no_silent_resume_after_restart_but_explicit_reference_survives(tmp_path):
    t=[START]
    b=room(tmp_path,t)
    b.cases=[act("我再想想。",progress="待继续")]
    say(b,ASK)
    finish(b)
    with b.store.db:
        for i in range(120):
            b.store.append(t[0],b.s["session"],"user","下午看见一朵小花"+str(i),"text")
    b.reset_session()
    b.close()
    t[0]+=90000
    b=room(tmp_path,t)
    try:
        assert not b.continuity.pending
        say(b,"接着昨天我点的那首歌，再哼一遍吧。")
        assert b.prompts[-1]["对方原先想做的事"]["点名"]==["小星星"]
        assert b.last_song["track"]=="h-star"
        finish(b)
        b.reset_session(True)
        assert b.store.rows("SELECT * FROM intention")==[]
        assert b.store.rows("SELECT * FROM turn_learning")==[]
        say(b,"你重来一遍。")
        assert not b._singing()
    finally:
        b.close()


def test_no_denial_or_sensitive_context_revival(studio):
    b,t=studio
    say(b,ASK)
    finish(b)
    say(b,"别再唱了。")
    say(b,"你重来一遍。")
    assert not b._singing()
    b.settings(Setting(retain=False))
    assert b.continuity.visible() is None
    before=len(b.store.rows("SELECT * FROM intention"))
    say(b,"能哼一下《发如雪》吗？")
    finish(b)
    assert before==len(b.store.rows("SELECT * FROM intention"))


def test_missing_lyric_version_cannot_be_replaced_with_random_song(studio):
    b,t=studio
    clip=song.offer("带歌词一起唱。",[dict(id=9,role="user",text="想听你哼《晴天》。",at=t[0],source="text")],None,t[0])
    assert clip["点的歌"]==["晴天"] and not clip["曲库"] and "缺少" in clip["演唱条件"]


@pytest.mark.parametrize("follow",["那随便来一首","你随便随机唱首歌吧。","你挑一首你会的吧","那就换一首","你自己选","随机。"])
def test_song_change_releases_only_title(tmp_path,follow):
    t=[START]
    b=room(tmp_path,t)
    try:
        b.cases=[act("我只有《花海》的调，词唱不了。"),act("想听有词的啊。《送别》行吗？")]
        say(b,"你给我唱一段周杰伦的《花海》。")
        assert not b.prompts[-1]["曲库"] and b.continuity.visible()["state"]=="条件不足"
        if b.speaking:finish(b)
        t[0]+=20
        say(b,"我要的是带歌词的唱，不是哼。")
        assert b.prompts[-1]["想听的版本"]=="带歌词" and b.prompts[-1]["点的歌"]==["花海"]
        if b.speaking:finish(b)
        t[0]+=14
        say(b,follow)
        scene=b.prompts[-1]
        assert scene["想听的版本"]=="带歌词" and not scene.get("点的歌")
        assert "换歌不换要求" in scene and b.speaking and b.last_song
        assert not b.last_song["item"].get("hum") and b.last_song["item"]["title"]!="花海"
        if "随机" in follow or "随便" in follow:
            assert song.studio(b.last_song["item"])
    finally:b.close()


def test_free_choice_requires_music_in_scope():
    assert not song.offer("随便",[],None,START)
    assert not song.offer("随便刷手机吧",[],None,START)
    for text in ("给我唱首歌", "你唱一段《花海》","随机来首歌"):
        view=song.offer(text,[],None,START)
        assert view["想听的版本"]=="带歌词" and not any("哼" in v["version"] and v["id"]!="snow" for v in view["曲库"])
    prev=[dict(role="user",source="text",text="给我唱《花海》",at=START-8),
          dict(role="user",source="text",text="算了不听了",at=START-6)]
    assert not song.offer("那随便吧",prev,None,START)


@pytest.mark.parametrize("text",["都行","那你定","你来决定","你自己看着选","那就随意吧","来一首别的"])
def test_free_pick_has_conversational_scope(text):
    turns=[dict(id=1,role="user",source="text",text="你唱《花海》吧。",at=START-25),
           dict(id=2,role="assistant",source="model",text="只会哼，要不换一首？",at=START-11)]
    view=song.offer(text,turns,None,START)
    assert view["曲库"] and view["想听的版本"]=="带歌词" and "点的歌" not in view
    assert not song.offer(text,turns,None,START+240)
    assert not song.offer(text,turns+[dict(id=3,role="assistant",source="contact",text="你晚上吃什么？",at=START-1)],None,START)


def test_talking_about_singing_keeps_the_mic_free():
    for text in ("你喜欢随便唱歌吗？","你是会随便唱歌的人吗","你平时经常唱歌吗？"):
        assert not song.offer(text,[],None,START)
    turns=[dict(id=1,role="user",source="text",text="你哼《花海》",at=START-25)]
    view=song.offer("我说的是唱，不要哼",turns,None,START)
    assert view["点的歌"]==["花海"] and view["想听的版本"]=="带歌词" and not view["曲库"]


def test_an_hour_alone_after_missing_lyrics_no_unsolicited_lesson(studio,monkeypatch):
    """Reproduce 12:30 → 12:37 → 12:43, including reconnect and later reopening."""
    b,t=studio
    b.s.update(phone_on=False,routine_on=False)
    b.s["home"].update(next_plan=t[0]+5000,study_at=t[0]+5000,next_move=t[0]+60)
    # Simple in-room activities are live; no network jobs or song catalogue changes.
    b.last_journal_attempt=t[0]+5000
    monkeypatch.setattr(b.pocket,"start",lambda *args:False)
    monkeypatch.setattr(b.living.desk,"ready",lambda *args:False)
    b.cases=[act("这首我只会哼一段。"),act("我记不全词，怕唱错。")]
    say(b,"你给我唱一段周杰伦的《花海》。")
    if b.speaking:finish(b)
    t[0]+=11
    say(b,"我要的是带歌词的唱，不是哼。")
    if b.speaking:finish(b)
    assert b.continuity.awaiting_result(t[0])
    before=len(b.history()),len(b.prompts)
    activities=set()
    start=t[0]
    for ts in sorted({*range(10,3601,30),376,753,960,3600}):
        if ts==960:
            b.unsubscribe(b.screen_listener)
            b.screen_listener=b.subscribe(screen=True)
        advance(b,t,ts-(t[0]-start))
        activities.add(b.s["activity"])
        assert not b.speaking and (len(b.history()),len(b.prompts))==before,ts
    assert len(activities)>2
    say(b,"那就随便唱一首。")
    assert b.prompts[-1]["想听的版本"]=="带歌词"
    assert b.speaking and b._singing() and not b.last_song["item"].get("hum")
    finish(b)
    assert b.history()[-1]["source"]=="song_done"


def test_unavailable_words_can_be_explained_without_a_second_room_audit(studio):
    b,t=studio
    line="《花海》我这儿只有旋律谱，词唱不下来。要是换成《送别》，我能带词唱给你听。"
    b.cases=[act(line)]
    say(b,"给我唱《花海》，要有词的，别哼。")
    assert len(b.prompts)==1 and b.history()[-1]["text"]==line and b.speaking
    assert b.continuity.visible()["state"]=="条件不足" and not b.last_song
    finish(b)
    assert not b._reach_out(t[0]+377)


def test_singing_offer_and_false_promise_have_different_evidence():
    from digitalhuman import habitat
    view={"可选择清唱":"邀请","演唱条件":"缺少带词版","可换的带词曲目":["送别"],"曲库":[]}
    assert not song.empty_promise("《花海》我还没法唱一整段。",view)
    assert not song.empty_promise("如果换成《送别》，我可以直接带词唱给你听。",view)
    assert song.empty_promise("要是换成《花海》，我可以直接带词唱给你听。",view)
    assert song.empty_promise("如果换成《送别》，我能唱给你。等着，我这就唱。",view)
    assert song.spoken_instead("我只能哼调子。啦啦啦啦啦啦啦！",view,"给我唱一首")
    assert not habitat.physical("《花海》我这儿只有旋律谱。",music=True)
    assert habitat.physical("我这儿有旋律谱和一把吉他。",music=True)
    assert habitat.impossible("我这儿只有旋律。刚把吉他拿过来。")
    assert habitat.impossible("我这儿只有曲谱。刚把锅放上去。")
    assert not habitat.impossible("你刚把吉他拿过来吗？")
