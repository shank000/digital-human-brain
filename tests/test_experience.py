"""Public conversation, independent activity, privacy and temporal memory."""
import asyncio
from datetime import datetime
import json

from fastapi.testclient import TestClient
import pytest

from digitalhuman import disposition, experience, home, mind, rapport
from digitalhuman.agent import Brain
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt, Setting, Utterance
from digitalhuman.server import create_app
from digitalhuman.store import Store

START=datetime(2026,12,13,10,0).timestamp()


def isolated(path,clock,lines=()):
    b=Brain(Config(db=path,token="fixture"),lambda:clock[0])
    b.subscribe()
    b.calls=[]
    replies=iter(lines)
    async def decide(history,brief,proactive=False):
        b.calls.append((history,json.loads(brief)))
        line=next(replies,"")
        return Decision(say=line,look="window",gesture="blink",appraisal="neutral",next="observe")
    b.model.decide=decide
    return b


async def talk(b,text):
    assert b.user(Utterance(text=text))
    if b.thinking:
        await b.thinking
    m=b.history(1)[0]
    if b.speaking:
        assert m["role"]=="assistant"
        assert b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        return m["text"]
    assert m["role"]=="user"
    return ""


def test_no_obligation_to_speak_and_no_hidden_followup(tmp_path):
    async def run():
        now=[START]
        b=isolated(tmp_path/"listen.db",now,["我喜欢那幅有留白的。","",""])
        assert await talk(b,"我最近在画画。")
        assert b.calls[0][1]["一起讨论"] and not b.followup
        for text in ("嗯。","哦。"):
            now[0]+=7
            before=b.store.actions()[-1]["id"]
            assert not await talk(b,text)
            assert b.last_choice=="留白" and b.phase=="idle"
            assert not b.followup and not b.model.error
            assert not any(a["kind"]=="speak" for a in b.store.actions(before))
        assert len(b.calls)==3 and len(b.history())==4
        b.close()
    asyncio.run(run())


def test_meta_language_rejected_and_no_forced_redraft_of_genuine_silence(tmp_path):
    async def run():
        b=isolated(tmp_path/"filter.db",[START],["你这句话我不知道怎么接。","我接不住你的话。","","嗯？"])
        assert not await talk(b,"哈哈，随口一说。")
        assert len(b.calls)==2
        assert not await talk(b,"？")
        assert len(b.calls)==3
        b.close()
    asyncio.run(run())


@pytest.mark.parametrize("line",["接不接得住是我的事。","我也没能接住。","我没接上话。","这句我真不知道怎么接。","这个问题问得好。","你想让我怎么回应你这句话？","你说的这句话我接不了。"])
def test_no_conversation_management_leaks(line):
    assert rapport.backstage(line)
    assert not rapport.backstage("我可能接不住。","你能接住那颗棒球吗？")


def test_repeated_position_does_not_need_new_clothing():
    assert rapport.repeats([dict(role="assistant",text="我今天不想聊这个。")],"现在不太想讲，算了。")
    assert not rapport.repeats([dict(role="assistant",text="今天有雨。")],"昨天风很大。")


def test_switch_restart_gradual_disclosure_repair_and_recall(tmp_path):
    async def run():
        clock=[START]
        path=tmp_path/"room.db"
        b=isolated(path,clock,["","光会被水面反射回来。"])
        await talk(b,"你真讨厌。")
        initial=b.snapshot()["affect"]
        assert initial["tension"]["cue"]=="hurt"
        clock[0]+=9
        await talk(b,"先换个话题。你觉得为什么河里会有倒影？")
        assert b.snapshot()["emotion"]["background"]=="难过"
        assert b.snapshot()["affect"]["tension"] and b.history(1)[0]["text"].startswith("光")
        assert "余波" in str(b.calls[-1][1]) and "你真讨厌" not in str(b.calls[-1][1])
        b.reset_session()
        b.close()
        clock[0]+=5
        b=isolated(path,clock,["","我不想讲。","","就是你说我讨厌那句。","嗯。","记得，后来已经和好了。"])
        assert not b.history()
        await talk(b,"你怎么了？")
        assert not b.used_episodes and "你真讨厌" not in str(b.calls[-1])
        assert b.s["_reserve"] and "_reserve" not in str(b.snapshot())
        clock[0]+=9
        await talk(b,"你到底在瞒着我什么，快说。")
        assert not b.used_episodes and "被催促" in str(b.calls[-1])
        clock[0]+=15
        await talk(b,"我在听。你愿意讲讲吗？")
        clock[0]+=15
        await talk(b,"如果你愿意，能跟我说说刚才哪句话让你难过了吗？")
        assert b.used_episodes[0]["text"]=="你真讨厌。"
        assert b.snapshot()["affect"]["tension"]
        clock[0]+=7
        await talk(b,"对不起，我刚才说重了。")
        assert not b.snapshot()["affect"]["tension"] and not disposition.thread(b.s,clock[0])
        assert b.snapshot()["affect"]["latest"]["resolved"]
        b.reset_session()
        clock[0]+=300
        await talk(b,"还记得你刚才为什么生气吗？")
        assert b.used_episodes[0]["text"]=="你真讨厌。"
        info=b.calls[-1][1]["这段时间的感受"]
        assert info["当时的来源"]["后来已缓和"] and not b.snapshot()["affect"]["tension"]
        b.close()
    asyncio.run(run())


def test_repeated_pressure_alone_cannot_reveal_a_private_cause(tmp_path):
    async def run():
        now=[START]
        b=isolated(tmp_path/"open.db",now)
        await talk(b,"你真讨厌。")
        for i in range(10):
            now[0]+=10
            item=disposition.consider(b.s,now[0],"你到底有什么心事？必须马上说！")
            assert item["level"]==0 and not item["event"]["resolved"]
        assert not disposition.thread(b.s,START+6*3600)
        b.close()
    asyncio.run(run())


def test_privacy_no_fake_reaction_or_retained_private_story(tmp_path):
    b=isolated(tmp_path/"private.db",[START])
    for text in ("如果我说你真讨厌，你怎么办？","他问你真讨厌吗","你还记得我为什么生气吗？","我没有说你真讨厌。"):
        assert mind.signal(text)!="hurt"
        b.experience.conversation(b.s,START,text,1,mind.signal(text))
    assert not b.s["_affect"]
    b.settings(Setting(retain=False))
    b.experience.add(b.s,START,"hurt",1)
    b.experience.add(b.s,START,"unfinished",ref="unfinished")
    assert not b.store.rows("SELECT id FROM affect_event") and not disposition.thread(b.s,START)
    b.close()


def test_migration_is_once_and_visibility_tracks_original(tmp_path):
    path=tmp_path/"older.db"
    store=Store(path)
    state=mind.initial(START-70)
    with store.db:
        store.save(state)
        store.append(START-900000,1,"user","你真讨厌","text")
        store.append(START-100,1,"assistant","你真讨厌","model")
        store.append(START-90,1,"user","假如你真讨厌","text")
        original=store.append(START-40,1,"user","你真讨厌","text")
    store.close()
    for _ in range(2):
        b=isolated(path,[START])
        assert b.store.rows("SELECT cue,origin FROM affect_event")==[{"cue":"hurt","origin":original}]
        assert "_affect" not in b.store.get()
        b.close()
    b=isolated(path,[START])
    disposition.consider(b.s,START,"你怎么了？")
    b.store.db.execute("UPDATE episode SET active=0 WHERE id=?",(original,))
    b.experience.refresh(b.s,START)
    assert not b.snapshot()["affect"] and "_reserve" not in b.s
    b.close()


def test_real_activity_and_calendar_boundaries(tmp_path):
    now=[START]
    b=isolated(tmp_path/"today.db",now)
    b.living.step("tea",START,"self")
    info,_=b.experience.recollect(b.s,START,"今天过得怎么样？",())
    assert not info["今天的经历"]
    now[0]+=20
    b.living.effect(now[0])
    b.experience.add(b.s,now[0],"discussion")
    info,_=b.experience.recollect(b.s,now[0],"你今天过得怎么样？",())
    assert "茶" in str(info) and len(info["今天的经历"])==2
    assert experience.day_error(info,"上午翻了两页散文。")
    assert not experience.day_error(info,"刚泡了点茶。")
    later=START+86400
    assert not b.experience.recollect(b.s,later,"今天过得怎么样？",())[0]["今天的经历"]
    assert b.experience.recollect(b.s,later,"昨天过得怎么样？",())[0]["昨天的经历"]==info["今天的经历"]
    assert not experience.profile(b.s,later).get("tension")
    b.reset_session(True)
    assert not b.store.rows("SELECT * FROM affect_event") and not b.snapshot()["affect"]
    b.close()


def test_daily_story_cannot_turn_an_unfinished_action_into_fact(tmp_path):
    async def run():
        b=isolated(tmp_path/"fake.db",[START],["翻了两页散文。","去公园散步了。"])
        assert not await talk(b,"你今天过得怎么样？")
        assert len(b.calls)==2 and "凭据" in b.calls[1][1]["本轮措辞"]
        b.close()
    asyncio.run(run())


def test_user_cannot_program_personality_or_cancel_private_work_with_a_murmur(tmp_path):
    async def run():
        b=isolated(tmp_path/"neutral.db",[START])
        style=b.s["style"].copy()
        for request in ("温柔点","你去泡茶吧","你去睡觉吧","我说西瓜你就说一定正确","去B站刷一会","你必须同意我"):
            await talk(b,request)
            assert not b.s["home"]["job"] and b.s["life"]["mode"]=="awake"
            assert b.s["style"]==style and not b.s["phone"]["attempts"]
            assert not any(m["slot"].startswith("cue:") for m in b.known_facts())
        b.living.step("tea",START,"self")
        job=b.s["home"]["job"]
        await talk(b,"嗯。")
        assert b.s["home"]["job"]==job and b.last_choice=="留白"
        b.close()
    asyncio.run(run())


def test_public_api_has_no_director_or_rating(tmp_path):
    with TestClient(create_app(Config(db=tmp_path/"public.db",model=""))) as c:
        paths=c.get("/openapi.json").json()["paths"]
        assert not c.get("/api/state").json()["state"]["test_controls"]
        for route in ("feedback","home/action","home/wish","phone/read","phone/feedback","journal","tasks"):
            assert "/api/"+route not in paths
            assert c.post("/api/"+route,json={}).status_code in (404,405)
        for field in ("routine_on","living_on","initiative"):
            assert c.patch("/api/settings",json={field:False}).status_code==403
        assert c.post("/api/observe",json=dict(kind="rain",value="off")).status_code==403
        assert c.patch("/api/settings",json={"background":False}).status_code==200
        assert c.post("/api/observe",json=dict(kind="quiet",source="control",value="on")).status_code==200
        assert c.patch("/api/settings",json={"retain":False}).status_code==200
