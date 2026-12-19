"""Same-room progress, bounded recall and revoked source access."""
import asyncio
from datetime import datetime
import json
from pathlib import Path

import pytest
from digitalhuman import library,toolbox,voice,routine,timeline
from digitalhuman.agent import Brain
from digitalhuman.adaptation import feedback
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt,Setting,Utterance
from digitalhuman.semantic import Recall
from digitalhuman.store import Store


DAY=datetime(2026,12,12,15).timestamp()
OLD="我把参加展览的第一张照片起名叫「玻璃小河」。"
CHANGED="我给「玻璃小河」改名叫「晚风渡口」。"
LATEST="我最后又给「晚风渡口」改了名，正式的名字是「芦苇码头」。"


def seed(store):
    ids=[]
    with store.db:
        for i,line in enumerate([OLD,CHANGED,LATEST]):
            ids.append(store.append(DAY+i*86400,i+1,"user",line,"text" if i!=1 else "speech"))
            store.append(DAY+i*86400+2,i+1,"assistant","你不是叫它「玻璃小河」吗？","model")
            for j in range(40):
                store.append(DAY+i*86400+5+j,i+1,"user","我在看两片花瓣。","text")
    return ids


@pytest.mark.parametrize("indexed",[False,True])
def test_alias_changes_survive_reopen_but_not_lost_evidence(tmp_path,indexed):
    file=tmp_path/"line.db"
    store=Store(file)
    ids=seed(store)
    store.close()
    store=Store(file)
    try:
        if not indexed:store.indexed=False
        r=Recall(store)
        for title in ("玻璃小河","晚风渡口","芦苇码头"):
            for mention in ("「"+title+"」",title):
                query="我想把"+mention+"放在展厅里。"
                results=r.search(query,8,set(),limit=3)
                assert [q["id"] for q in results]==ids
                assert results[-1]["revision"]
        assert [v["id"] for v in r.search("我又看了「玻璃小河」。",4,set())]==[ids[0],ids[-1]]
        assert [v["id"] for v in r.search("我又看了「玻璃小河」。",4,set(),muted=["晚风渡口"])]==[ids[0]]
        store.hide_exchange(ids[1])
        assert [v["id"] for v in r.search("我又看了「玻璃小河」。",4,set())]==[ids[0]]
        store.hide_exchange(ids[0])
        assert not r.search("我又看了「玻璃小河」。",4,set())
    finally:store.close()


def test_owners_similar_labels_hypotheses_and_other_channels_do_not_cross(tmp_path):
    db=Store(tmp_path/"owners.db")
    try:
        records=[
            ("我妹妹的手作「山间月」是青色。","text"),
            ("我哥哥也做了一个「山间月」，他喜欢黄色。","speech"),
            ("我给「山间月」改名叫「我不该出现」。","wechat"),
            ("我就是打个比方，如果把「山间月」改名成「旧山门」。","text"),
            ("「山间月」我改成了「山月」，这件事先保密。","text"),
            ("自己特别喜欢的「山间月色」今天展出了。","text"),
        ]
        with db.db:
            for i,(line,medium) in enumerate(records):
                db.append(DAY+i,i//2,"user",line,medium)
            db.append(DAY+9,1,"assistant","你妹妹做的「山间月」我记得是橘色。","model")
        recall=Recall(db)
        for who,x in (("妹妹",0),("哥哥",1)):
            got=recall.search("说起我"+who+"的「山间月」。",7,set())
            assert [r["text"] for r in got]==[records[x][0]]
        assert not recall.search("看过「山间风」吗？",7,set())
    finally:db.close()


def test_current_room_tool_never_offers_deleted_episodes_or_late_receipts(tmp_path):
    b=Brain(Config(db=tmp_path/"turn.db",token="test"),lambda:DAY+3*86400)
    b.subscribe(screen=True)
    ids=seed(b.store)
    b.s["session"]=4
    calls=[]
    async def decide(history,brief,proactive,**opts):
        calls.append(json.loads(brief))
        return Decision(say="那张照片呀，我想看。",look="user",gesture="nod",next="listen",appraisal="neutral")
    b.model.decide=decide
    async def run():
        b.user(Utterance(text="我又想起那张「玻璃小河」了。"))
        await b.thinking
        assert calls[0]["按时间回看的变化"][-1]["对方原话"]==LATEST
        view=b.harness.memory
        assert view.available("episode_evidence") and "episode_evidence" in b.harness.allowed(False)
        assert "episode_evidence" not in b.harness.allowed(True)
        assert [v["记录号"] for v in view.episodes()["对方曾说"]]==ids
        with b.store.db:
            b.store.hide_exchange(ids[2])
        assert LATEST not in str(view.episodes())
        b.generation+=1
        assert not view.episodes()["对方曾说"]
        assert b.harness.history[0]["context"]["evidence"]==3
        b.reset_session(True)
        assert not view.available("episode_evidence")
    try:asyncio.run(run())
    finally:b.close()


def test_long_held_turn_keeps_its_start_corrections_and_end(tmp_path):
    b=Brain(Config(db=tmp_path/"held.db",token="test"),lambda:DAY)
    b.subscribe(screen=True)
    calls=[]
    async def decide(history,brief,proactive,**opts):
        calls.append((history,json.loads(brief)))
        return Decision(say="我也偏爱蓝色。",look="user",gesture="nod",next="listen",appraisal="neutral")
    b.model.decide=decide
    async def run():
        parts=["你先听我说完。","开头我想给妹妹做一张卡片。"]+["路上经过第"+str(i)+"棵树。"
                for i in range(28)]+["重点是我想听你选颜色。","我说完了。"]
        parts[14]="我更正一下，改成送给姐姐了。"
        for line in parts[:-1]:
            b.user(Utterance(text=line))
            assert not b.thinking and not b.speaking
        b.user(Utterance(text=parts[-1]))
        await b.thinking
        history,scene=calls[-1]
        packet=scene["刚听完的叙述"]
        assert len(packet)<=10 and len(history)<=18
        assert all(x in str(packet) for x in ["做一张卡片","改成送给姐姐","选颜色"])
        assert "合并分段"==b.harness.history[0]["context"]["reason"]
    try:asyncio.run(run())
    finally:b.close()


def test_feedback_is_specific_decays_and_cannot_repeat_or_promote_unrelated_skills(tmp_path):
    path=tmp_path/"days.db"
    t=[DAY]
    b=Brain(Config(db=path,token="test"),lambda:t[0])
    b.subscribe(screen=True)
    assert feedback("快哼吧。")==feedback("他说你怎么还不唱")==feedback("？")==""
    assert feedback("我之前已经说过了，你又忘了吗？")=="记忆"
    with b.store.db:
        root=b.record("user","我想给你说件事。","text")
        before=b.learning.policy(t[0])
        assert before.window==10
        b.learning.selected(root,"speech",library.choose("这句话",{"speech"}),10)
        b.say("嗯。","model")
        b.acknowledge(Receipt(action_id=b.speaking,status="done",detail="字幕已显示"))
        b.record("user","你又忘了吗？","text")
        assert b.learning.summary(t[0])["delivered"]==0
        b.record("user","你语速太快了。","speech")
        b.record("user","你的语气有点机械。","text")
        b.record("user","你怎么都不问我。","speech")
        style=b.learning.policy(t[0])
        assert style.window>10 and style.pace<0 and style.warmth>0 and style.curiosity>0
        assert not library.choose("",set(),style.weights)
        assert b.learning.summary(t[0])["feedback"]==4
        b.save()
    b.close()
    t[0]+=86400
    b=Brain(Config(db=path,token="test"),lambda:t[0])
    try:
        assert b.learning.summary(t[0])["today"]==0
        assert b.learning.policy(t[0]).window>10
        b.s["retain"]=False
        assert b.learning.summary(t[0]) is None and not b.learning.policy(t[0]).weights
        b.s["retain"]=True
        b.store.hide_exchange(root)
        b.learning.changed()
        assert not b.store.rows("SELECT * FROM turn_learning WHERE target=? OR origin=?",root,root)
        t[0]+=15*86400
        assert b.learning.policy(t[0]).window==10 and not b.learning.policy(t[0]).labels
    finally:b.close()

def test_repeated_questions_and_guesses_do_not_evict_first_person_evidence(tmp_path):
    from digitalhuman.semantic import Recall
    from digitalhuman.store import Store
    s=Store(tmp_path/"mixed.db")
    try:
        with s.db:
            original=s.append(1,1,"user","我把备用钥匙藏在门口的蓝碗里。","text")
            creation=s.append(2,1,"user","我给照片起名叫「玻璃小河」。","text")
            correction=s.append(3,1,"user","我给「玻璃小河」改名叫「晚风渡口」。","text")
            for i in range(280):
                if i%2:
                    s.append(i+4,2,"user","我的备用钥匙放在哪里？","speech")
                    s.append(i+4,2,"user","现在「玻璃小河」这张照片的最终名字叫什么？","text")
                else:
                    s.append(i+4,2,"assistant","你把备用钥匙藏在门口的红碗里？","model")
                    s.append(i+4,2,"user","我又想起「玻璃小河」那张照片了。","text")
            # Crossing the rowid threshold is sufficient to exercise wide lookup.
            s.db.execute("INSERT INTO episode VALUES(16001,600,3,'user','放学了。','text',1)")
        r=Recall(s)
        assert r.passages("我的备用钥匙放在哪里？",3,set())[0]["id"]==original
        title=r.passages("我给「玻璃小河」起的新名字还记得吗？",3,set())
        assert {creation,correction}<={d["id"] for d in title}
        s.hide_exchange(original)
        assert not r.passages("我的备用钥匙放在哪里？",3,set(),extra=["备用钥匙"])
    finally:s.close()
