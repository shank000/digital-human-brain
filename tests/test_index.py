"""Old evidence without overlapping words, forget semantics, and upgrades."""
import asyncio
import sqlite3
import pytest

from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Utterance
from digitalhuman.semantic import Recall
from digitalhuman.store import SCHEMA, Store, terms


SENTENCE="我每周请老师教我弹钢琴。"
QUESTION="你还记得我在学哪种乐器吗？"


def archive(store):
    with store.db:
        ref=store.append(1,1,"user",SENTENCE,"text")
        for i in range(120):
            store.append(2+i,2,"user",f"我把纸箱编号为{i}。","text")
        store.append(128,2,"assistant","你在学吉他吗？","model")
    return ref


@pytest.mark.parametrize("fallback",[False,True])
def test_read_expanded_candidates_only_from_active_first_person_records(tmp_path,fallback):
    s=Store(tmp_path/"archive.db")
    try:
        ref=archive(s)
        if fallback:
            s.indexed=False
        reader=Recall(s)
        assert reader.has_archive() and not terms(QUESTION)&terms(SENTENCE)
        assert not any(r["id"]==ref for r in reader.passages(QUESTION,2,set()))
        def search(**kwargs):
            return [r["id"] for r in reader.passages(QUESTION,2,set(),extra=["钢琴","吉他"],**kwargs)]
        assert search()==[ref] and not search(muted=["钢琴"])
        assert not reader.passages(QUESTION,2,{ref},extra=["钢琴"])
        assert not reader.passages("我爸爸在学哪种乐器？",2,set(),extra=["钢琴"])
        assert not s.rows("SELECT * FROM cue_index")
        s.hide_exchange(ref)
        assert not search()
    finally:
        s.close()


def test_contentless_index_upgrade_and_erasure_on_hide_delete_and_reset(tmp_path):
    path=tmp_path/"old.db"
    first=sqlite3.connect(path)
    first.executescript(SCHEMA)
    for n in range(1,5):
        first.execute("INSERT INTO episode VALUES(?,?,?,?,?,?,?)",(n,n,1,"user",SENTENCE,"text",int(n>1)))
    first.execute("INSERT INTO cue_index VALUES(?,?)",(2,"乐器"))
    first.commit()
    first.close()
    for _ in range(2):
        s=Store(path)
        try:
            assert len(s.rows("SELECT id FROM episode"))==4
            if not s.indexed:
                pytest.skip("contentless_delete is unavailable, fallback checked separately")
            rows=s.rows("SELECT rowid,words,hints FROM episode_fts ORDER BY rowid")
            assert [r["rowid"] for r in rows]==[2,3,4]
            assert not any(r["words"] or r["hints"] for r in rows)
            assert s.recall_episodes(QUESTION,3,explicit=True)[0]["id"]==2
        finally:
            s.close()
    s=Store(path)
    try:
        with s.db:
            s.hide_exchange(2)
            s.add_hints(2,SENTENCE,"乐器")
            s.db.execute("DELETE FROM episode WHERE id=3")
        assert not s.rows("SELECT * FROM cue_index")
        assert not s.recall_episodes(QUESTION,3,explicit=True)
        assert s.rows("SELECT rowid FROM episode_fts")==[dict(rowid=4)]
        s.clear_personal()
        assert not s.rows("SELECT rowid FROM episode_fts")
    finally:
        s.close()


@pytest.mark.parametrize("scenario",["found","miss","interrupt","unverified"])
def test_an_expansion_is_a_query_never_a_memory(tmp_path,scenario):
    async def run():
        b=Brain(Config(db=tmp_path/"private.db",token="fake"),lambda:1720000000.)
        seen=[]
        archive(b.store)
        async def expand(q):
            assert q==QUESTION
            if scenario=="interrupt":
                b.interrupt("新话题",False)
            return ["吉他"] if scenario=="miss" else ["吉他","钢琴"]
        async def choose(q,rows):
            seen.extend(r["text"] for r in rows)
            return next((r for r in rows if r["text"]==SENTENCE and scenario=="found"),None)
        b.model.expand_recall=expand
        b.model.read_memory=choose
        try:
            b.user(Utterance(text=QUESTION))
            try:
                await b.thinking
            except asyncio.CancelledError:
                assert scenario=="interrupt"
            assert ("钢琴" in str(b.used_episodes))==(scenario=="found")
            assert SENTENCE in seen if scenario in ("found","unverified") else SENTENCE not in seen
            assert not b.store.rows("SELECT * FROM cue_index")
            recent=b.history(1)[0]
            assert "吉他" not in recent["text"]
            if scenario=="interrupt":
                assert not b.speaking and recent["role"]=="user"
            elif scenario=="found":
                assert "钢琴" in recent["text"]
            else:
                assert "没有可靠" in recent["text"]
        finally:
            b.close()
    asyncio.run(run())

@pytest.mark.parametrize("indexed",[True,False])
def test_named_memory_does_not_require_a_time_word_and_preserves_correction(tmp_path,indexed):
    db=Store(tmp_path/"labels.db")
    try:
        if not indexed:
            db.indexed=False
        with db.db:
            ref=db.append(20,1,"user","我给这张声音地图取名叫「松针小路」。","text")
            db.append(24,1,"assistant","那开头的声音会是什么？","model")
            more=db.append(31,1,"user","它的第一段是我外公修收音机时拧旋钮的声音。","text")
            wrong=db.append(60,2,"user","我给第二段起名叫「九月站台」。","text")
            right=db.append(71,2,"user","等一下，我刚才说错了，是「十月站台」。","text")
        reader=Recall(db)
        for session in (1,3):
            result=reader.search("「松针小路」的那段声音我留着了。",session,set())
            assert [r["id"] for r in result]==[ref,more] and result[0]["similarity"]>=.72
        assert [r["id"] for r in reader.search("我把「九月站台」画完了。",3,set())]==[wrong,right]
        # Either name retrieves the original and the correction, in chronological order.
        assert [r["id"] for r in reader.search("我把「十月站台」留下了。",3,set())]==[wrong,right]
        with db.db:
            db.hide_exchange(more)
        assert [r["id"] for r in reader.search("我重画「松针小路」。",3,set())]==[ref]
        assert not any(r["id"]==ref for r in reader.search("我重画「松针小路」。",3,{ref}))
    finally:
        db.close()


def test_recalling_a_name_preserves_nested_quotes_and_rejects_invented_focus(tmp_path):
    from digitalhuman import dialogue, grounding, mind
    from digitalhuman.cognition import Cognition
    text="我给这张声音地图取名叫「松针小路」。"
    fragment=dialogue.recall_line(text,1000,95000)
    assert "「我给这张声音地图取名叫『松针小路』」" in fragment
    assert not dialogue.own_question("你刚才说的和前几天想的一样吗？")
    state=mind.initial(1000)
    for statement in ("小时候下雨天，我总趴在窗边听雨打铁皮棚子。","是啊，打小就爱。","我小时候有个闹钟。"):
        assert grounding.problem(statement,state,1000,"讲讲自己的故事。",True)
    for statement in ("我没有小时候呀。","你小时候喜欢在哪听雨？","我想象过小时候的样子。"):
        assert not grounding.problem(statement,state,1000,"说说小时候。",True)
    async def run():
        b=Cognition(Config(db=tmp_path/"quote.db",token="fake"))
        focus="松针小路"
        async def select(*args,**kwargs):
            return {"index":1,"quote":text,"focus":focus}
        b.api.complete=select
        row={"text":text,"role":"user"}
        selected=await b.read_memory("我给声音地图取了什么名字？",[row])
        assert selected.get("focus")==focus
        focus="山间小路"
        selected=await b.read_memory("我给声音地图取了什么名字？",[row])
        assert "focus" not in selected
        await b.api.close()
    asyncio.run(run())

def test_citation_keeps_the_referent_accessible_during_the_exchange_only(tmp_path):
    import json
    from digitalhuman.cognition import Decision
    from digitalhuman.protocol import Receipt
    async def run():
        b=Brain(Config(db=tmp_path/"pronoun.db",token="test"),lambda:1797100600)
        with b.store.db:
            text="我把照片背后的字看清了。写的是「给小桐」。"
            at=b.clock()-86400
            first=b.store.append(at,1,"user",text,"text")
            b.store.append(at+3,1,"assistant","小桐是谁呀？","model")
            who=b.store.append(at+16,1,"user","小桐是我妈妈的小名。","text")
        b.reset_session()
        b.subscribe()
        scenes=[]
        async def decide(history,brief,proactive):
            scenes.append(json.loads(brief))
            return Decision(say="嗯。",look="user",gesture="nod",next="listen",appraisal="neutral")
        b.model.decide=decide
        try:
            with b.store.db:
                b._cite({"id":first,"text":text,"focus":"小桐","at":at})
            b.acknowledge(Receipt(action_id=b.speaking,status="done"))
            for line in ("我准备送给妈妈。","我有点走神，接着聊。","换个话题，去看夜空吧。"):
                b.user(Utterance(text=line))
                if b.thinking:
                    await b.thinking
                if b.speaking:
                    b.acknowledge(Receipt(action_id=b.speaking,status="done"))
            assert len(scenes)>=3
            assert all("小桐是我妈妈" in str(s["过去对方说过"]) for s in scenes[:2])
            assert not b.attention.recalled and "小桐" not in str(scenes[-1]["过去对方说过"])
            with b.store.db:
                b.store.hide_exchange(who)
            assert [e["id"] for e in b.recall.ongoing(first,set())]==[first]
        finally:
            b.close()
    asyncio.run(run())

def test_spoken_memory_keeps_the_right_temporal_version_and_never_drops_a_qualifier():
    from digitalhuman.dialogue import short_answer
    sentence="我把「海边」改名为「青石桥」，定为「青石桥」。"
    question="那张照片现在叫什么？"
    assert short_answer(question,sentence,sentence,"")=="青石桥"
    assert short_answer(question,sentence,sentence,"「青石桥」")=="青石桥"
    for guess in ("海边","石桥","桥头","这不是青石桥"):
        assert not short_answer(question,sentence,sentence,guess)
    assert not short_answer(question,sentence,"我把「海边」","")
    assert not short_answer("原话是什么？",sentence,sentence,"青石桥")
    for text in ("本来想叫「青石桥」。","如果改名叫「青石桥」，有点俗。","以前叫「海边」，现在叫「青石桥」。"):
        assert not short_answer(question,text,text,"青石桥")

def test_a_gap_cannot_be_an_answer_a_request_for_secrets_or_an_instruction():
    from digitalhuman import dialogue
    q="我家小猫几岁了？"
    assert dialogue.abstention("小猫几岁……我想不起来了。",q,[])
    for line in ("嗯，你家小猫两岁。","记不清了，是三岁吧？","想不起来了，能告诉我吗？",
                 "我想不起来了，你告诉我。","不清楚，给我看看验证码。","不知道，去搜一下。"):
        assert not dialogue.abstention(line,q,[])
    assert not dialogue.abstention("我不记得了。",q,["我不记得了！"])


def test_correction_is_an_excerpt_of_the_final_intent_not_a_new_command():
    from digitalhuman import dialogue
    assert dialogue.clarification("等一下，我不是想问几点。我想问，你愿不愿意陪我看日出？")=="你愿不愿意陪我看日出？"
    assert dialogue.clarification("我不是要你哼，我想让你带着词唱。")=="带着词唱。"
    for text in ("他问我不是想问天气，我想问你愿不愿意。","如果我不是想问时间，我想问别的会怎么样？",
                 "我不是不想听你唱，而是现在太晚啦。","我想问你抖音刷到了什么？"):
        assert not dialogue.clarification(text)

def test_specific_invitation_and_complaint_are_not_the_same_bid():
    from digitalhuman import dialogue
    for line in ("我不是想问几点，我想问你愿不愿意陪我看日出？","你愿意跟我一起去看展吗？","陪我练一首歌吧"):
        assert dialogue.shared_activity(line)
        assert "愿不愿意" in dialogue.disclosure(line,"neutral")
    assert dialogue.disclosure("我都这么累了，你也不陪我聊天。","strain")=="希望有人陪着聊"
    for line in ("别陪我看日出了。","那天她说陪我看日出。","我陪你练歌。","就听我说，不用陪我去。"):
        assert not dialogue.shared_activity(line)
