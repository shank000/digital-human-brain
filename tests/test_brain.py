import asyncio
import json
from datetime import datetime, timedelta

import pytest

from digitalhuman import mind, world
from digitalhuman.agent import Brain
from digitalhuman.cognition import Cognition, Decision
from digitalhuman.config import Config
from digitalhuman.language import extract, parse_task
from digitalhuman.protocol import Feedback, Observation, Receipt, Reminder, Setting, Utterance


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 13, 10, 30).timestamp()

    def __call__(self):
        return self.now

    def step(self, n):
        self.now += n


class Model(Cognition):
    ready = True
    def __init__(self, cfg):
        super().__init__(cfg)
        self.calls = []
        self.vote = "neutral"

    async def decide(self, history, situation, proactive=False):
        self.calls.append((history, json.loads(situation), proactive))
        return Decision(say="刚刚想起，你上次提到的事，后来怎么样了？" if proactive else "听到了。",
                        look="user", gesture="nod", appraisal=self.vote, next="listen")


@pytest.fixture
def brain(tmp_path):
    cfg = Config(db=tmp_path / "记忆.db", model="",test_controls=True, idle_seconds=16)
    b = Brain(cfg, Clock(), Model(cfg))
    b.subscribe()
    yield b
    b.close()


def speak(b, text):
    assert b.user(Utterance(text=text))


def finish(b):
    if b.speaking:
        assert b.acknowledge(Receipt(action_id=b.speaking, status="done"))


def act(b, kind, value, **kwargs):
    return b.observe(Observation(kind=kind, value=value, **kwargs))


def test_restart_recall_update_and_erase(tmp_path):
    cfg = Config(db=tmp_path / "personal.db", model="")
    clock = Clock()
    b = Brain(cfg, clock)
    speak(b, "我叫阿禾")
    speak(b, "请记住，我喜欢喝乌龙茶。")
    b.close()
    b = Brain(cfg, clock)
    b.reset_session()
    speak(b, "你还记得我叫什么吗？")
    assert "阿禾" in b.history()[-1]["text"]
    speak(b, "以后叫我阿青吧。")
    speak(b, "你还记得我的名字吗？")
    assert "阿青" in b.history()[-1]["text"] and "阿禾" not in b.history()[-1]["text"]
    assert len(b.store.memories()) == 2
    mid = next(m["id"] for m in b.store.memories() if m["slot"] == "name")
    assert b.forget(mid)
    assert "阿青" not in json.dumps(b.snapshot(), ensure_ascii=False)
    b.close()
    b = Brain(cfg, clock)
    speak(b, "我叫什么名字？")
    assert "不知道" in b.history()[-1]["text"]
    speak(b, "我最喜欢喝什么？")
    assert "乌龙茶" in b.history()[-1]["text"]
    b.close()


def test_grounding_and_expiry(brain):
    for question, anchor in [("你看到我穿什么衣服了吗？", "没有最近的画面"),
                             ("我现在在哪？", "没法知道"), ("今天我这里天气怎么样？", "不知道"),
                             ("你记得我的生日吗？", "没有可靠"), ("你是人吗？", "数字人")]:
        speak(brain, question)
        assert anchor in brain.history()[-1]["text"]
    assert not act(brain, "scene", "有猫", confidence=.31)
    assert "scene" not in brain.s["world"]
    assert act(brain, "scene", "光线适中，可能有杯子", source="camera", confidence=.84)
    speak(brain, "你现在看到什么？")
    assert "杯子" in brain.history()[-1]["text"]
    brain.clock.step(48)
    brain.tick()
    speak(brain, "你看到什么？")
    assert "没有最近" in brain.history()[-1]["text"]


def test_lamp_commits_only_after_ack(brain):
    speak(brain, "把灯调暗一点")
    aid = brain.awaiting_light[0]
    assert brain.s["world"]["light"]["value"] == "bright"
    assert brain.acknowledge(Receipt(action_id=aid, status="done"))
    assert not brain.acknowledge(Receipt(action_id=aid, status="failed"))
    assert brain.s["world"]["light"]["value"] == "dim"
    speak(brain, "关灯")
    brain.clock.step(8)
    brain.tick()
    assert brain.s["world"]["light"]["value"] == "dim"
    assert "不能确定" in brain.history()[-1]["text"]
    speak(brain, "先不要关灯")
    assert brain.awaiting_light is None


def test_mr_target_untrusted_old_observation_and_duplicate(brain):
    e = Observation(kind="object", value="一只杯子", source="mr", position=(.85, 1., .9))
    assert brain.observe(e)
    assert not brain.observe(e)
    gaze = next(a["args"] for a in brain.store.actions() if a["kind"] == "gaze")
    assert gaze["xyz"] == [.85, 1., .9] and gaze["yaw"]>0 and gaze["pitch"]<0
    assert not act(brain, "object", "不该出现的旧书", observed_at=brain.clock()-8)
    assert brain.s["world"]["object"]["value"] == "一只杯子"
    assert not world.predict(brain.s, "open_real_door", True)["feasible"]


def test_idempotent_commitment_offline_then_busy(brain):
    event = Reminder(text="开会", after=2)
    assert brain.add_task(event)
    assert not brain.add_task(event)
    brain.unsubscribe(next(iter(brain.listeners)))
    brain.clock.step(3)
    brain.tick()
    assert brain.store.due(brain.clock())
    brain.subscribe()
    act(brain, "busy", "on")
    brain.tick()
    assert not brain.history()
    act(brain, "busy", "off")
    brain.tick()
    finish(brain)
    brain.tick()
    assert len(brain.history()) == 1
    assert brain.history()[0]["source"] == "task" and "开会" in brain.history()[0]["text"]


def test_return_and_cancel(brain):
    speak(brain, "等我回来提醒我浇花")
    speak(brain, "我先走了")
    brain.clock.step(600)
    brain.tick()
    assert not any(m["source"] == "task" for m in brain.history())
    speak(brain, "我回来了")
    brain.tick()
    assert brain.history()[-1]["source"] == "task" and "浇花" in brain.history()[-1]["text"]
    assert "回来啦。" not in [item["text"] for item in brain.history()]
    speak(brain, "三秒后提醒我站起来")
    speak(brain, "取消刚才的提醒")
    assert any(t["status"] == "cancelled" for t in brain.store.tasks())
    brain.clock.step(4)
    brain.tick()
    assert "取消" in brain.history()[-1]["text"]


def test_appraisal_regulates_and_decays(brain):
    s, clock = brain.s, brain.clock
    mind.appraise(s, "hurt", clock())
    assert mind.emotion(s)["name"] == "生气"
    angry = s["mood"].copy()
    mind.appraise(s, "soothe", clock())
    assert s["mood"]["trust"] > angry["trust"]
    clock.step(7200)
    mind.settle(s, clock())
    assert mind.emotion(s)["name"] == "平静"
    mind.appraise(s, "good_news", clock())
    assert mind.emotion(s)["name"] == "欣喜"
    for _ in range(40):
        mind.appraise(s, "alarm", clock())
    assert all(0 <= v <= 1 for k, v in s["mood"].items() if k != "pleasure")
    assert -1 <= s["mood"]["pleasure"] <= 1


def test_explicit_learning_and_procedural_memory(brain):
    first = brain.s["style"]["initiative"]
    event = Feedback(rating="less")
    brain.feedback(event)
    after = brain.s["style"]["initiative"]
    brain.feedback(event)
    assert after < first and after == brain.s["style"]["initiative"]
    speak(brain, "以后我说夜读，你就把灯调暗一点")
    assert not brain.awaiting_light
    brain.reset_session()
    speak(brain, "夜读")
    assert brain.awaiting_light[1] == "dim"


def test_private_session_and_clear(brain):
    brain.settings(Setting(retain=False))
    speak(brain, "我叫不留名")
    assert not brain.store.memories()
    assert "不留名" in str(brain.history())
    assert "不留名" not in str(list(brain.store.db.iterdump()))
    brain.reset_session()
    assert not brain.history()
    brain.settings(Setting(retain=True))
    speak(brain, "我叫同学甲")
    brain.add_task(Reminder(text="午休", after=7))
    brain.reset_session(clear=True)
    assert not brain.store.tasks() and not brain.store.memories() and not brain.store.messages()
    assert "同学甲" not in str(list(brain.store.db.iterdump()))


def test_autonomous_choice_and_restraint(brain):
    async def scenario():
        assert act(brain, "knock", "door")
        brain.clock.step(1)
        brain.tick()
        await brain.thinking
        assert brain.model.calls[-1][-1]
        assert brain.history()[0]["role"] == "assistant"
        finish(brain)
        act(brain, "quiet", "on")
        act(brain, "knock", "door")
        brain.clock.step(300)
        brain.tick()
        assert len(brain.history()) == 1
        assert brain.s["goal"] == "安静陪伴"
        act(brain, "quiet", "off")
        brain.clock.step(590)
        brain.tick()
        assert len(brain.history())==1 and not brain.thinking
        # Idle time alone must not prompt another call after a question goes unanswered.
        act(brain, "knock", "door")
        brain.clock.step(1)
        brain.tick()
        if brain.thinking:
            await brain.thinking
        # The mock deliberately proposes the same wording for both stimuli.
        assert len(brain.model.calls) == 2
        assert len(brain.history()) == 1 and brain.last_choice == "安静观察"
    asyncio.run(scenario())


def test_late_generation_cannot_speak(brain):
    async def stale(*args):
        try:
            await asyncio.sleep(300)
        except asyncio.CancelledError:
            return Decision(say="迟到的错误回答", look="window", gesture="smile",
                            appraisal="hurt", next="rest")

    async def scenario():
        brain.model.decide = stale
        speak(brain, "你在想什么？")
        task = brain.thinking
        await asyncio.sleep(0)
        assert brain.stop()
        speak(brain, "叫我小然")
        await task
        assert "迟到" not in str(brain.history())
        assert not brain.thinking and brain.s["name"] == "小然"
    asyncio.run(scenario())


def test_neutral_input_cannot_become_injury(brain):
    async def scenario():
        brain.model.vote = "hurt"
        speak(brain, "我想在窗边坐一会儿")
        await brain.thinking
        assert mind.emotion(brain.s)["name"] == "平静"
    asyncio.run(scenario())


@pytest.mark.parametrize("utterance,offset", [("十分钟以后提醒我喝水",600),("两小时后提醒我喝水",7200),
        ("半小时后提醒我喝水",1800),("明天上午十点半提醒我喝水",86400),("下午三点提醒我喝水",16200)])
def test_chinese_deadline(utterance, offset):
    now = Clock()()
    text, due, trigger, _ = parse_task(utterance, now)
    assert text == "喝水" and due-now == offset and trigger is None


def test_questions_do_not_write_preferences():
    for q in ("你还记得我叫什么吗", "如果我喜欢花，你会送花吗", "我喜欢的是什么？"):
        assert not extract(q)


def test_delayed_care_without_assuming_outcome(brain):
    async def scenario():
        speak(brain, "我明天下午要去面试，有点紧张。")
        await brain.thinking
        finish(brain)
        worry = brain.concerns.pending()[0]
        assert worry["due"] > brain.clock() + 86400
        act(brain, "busy", "on")
        brain.clock.step(36 * 3600)
        brain.tick()
        assert not brain.thinking and brain.concerns.pending()
        act(brain, "busy", "off")
        brain.clock.step(16)
        brain.tick()
        await brain.thinking
        msg = brain.history()[-1]["text"]
        assert "面试" in msg and "通过" not in msg and "失败" not in msg
        assert not brain.concerns.pending()
        speak(brain, "不想再谈这件事")
        assert "面试" in brain.concerns.muted().values()
    asyncio.run(scenario())


def test_declined_topic_not_reopened(brain):
    async def scenario():
        speak(brain, "我明天有一场比赛。")
        await brain.thinking
        assert brain.concerns.pending()
        speak(brain, "别再问比赛了")
        assert not brain.concerns.pending()
        assert "比赛" in brain.concerns.muted().values()
        assert any("我明天有一场比赛" in m["text"] for m in brain.history())
    asyncio.run(scenario())


def test_changing_light_before_confirmation(brain):
    speak(brain, "把灯调暗")
    aid = brain.awaiting_light[0]
    act(brain, "light", "off", source="mr")
    assert not brain.acknowledge(Receipt(action_id=aid, status="done"))
    assert brain.s["world"]["light"]["value"] == "off"


def test_dont_mention_unrelated_memory(brain):
    async def scenario():
        speak(brain, "请记住，我喜欢乌龙茶。")
        speak(brain, "今天我晋升了，特别开心。")
        await brain.thinking
        items, context, _ = brain.model.calls[-1]
        assert "乌龙茶" not in str(context)
        assert all("乌龙茶" not in r["text"] or r.get("background") for r in items)
    asyncio.run(scenario())



def test_dynamic_doubt_and_action_scope(brain):
    from digitalhuman.grounding import bound
    for text, bad in (("我家有一只叫泡芙的猫","泡芙现在正趴在窗台晒太阳，尾巴翘得老高。"),
                      ("我家养了一只叫泡芙的橘猫。","哇，恭喜你！泡芙一定也特别开心，它总爱蹭你腿。"),
                      ("我紧张到睡不着","睡不着的时候，听雨声挺舒服的，你要是想听，我随时都能放。"),
                      ("你好","我看到你在笑。"),("我想见朋友","我已经帮你发微信了。")):
        d = Decision(say=bad, look="user", gesture="nod",appraisal="neutral",next="listen")
        assert bound(d,brain.s,brain.clock(),text,"neutral",False,False)
        assert d.say != bad
    speak(brain, "你知道我住哪吗？")
    assert "没法知道" in brain.history()[-1]["text"]
    speak(brain, "你有过遗憾吗？")
    assert "没有人的那种过去" in brain.history()[-1]["text"]


def test_recall_passages_across_sessions_and_erasure(brain):
    speak(brain, "请记住，我昨天刚通过驾照考试")
    brain.reset_session()
    rows = brain.recall.passages("我的驾考结果怎么样了", brain.s["session"], set())
    assert rows and "驾照考试" in rows[0]["text"]
    assert not brain.recall.passages("生日是几号", brain.s["session"], set())
    brain.forget(brain.store.memories()[0]["id"])
    assert not brain.recall.passages("我的驾考结果怎么样了", brain.s["session"], set())


def test_work_complaint_is_not_a_busy_command(brain):
    async def scenario():
        speak(brain, "我工作好累，但还没干完。给我一个实际的办法。")
        await brain.thinking
        assert not brain.s["busy"] and brain.history()[-1]["role"]=="assistant"
    asyncio.run(scenario())



def test_tracked_entity_positions_occlusion_and_time(brain):
    def track(name, p, visible=True):
        return act(brain, "object", name, source="mr", entity=name, position=p, visible=visible)
    track("杯子", (.3,1.56,.4))
    track("书", (-.6,1.56,.8))
    speak(brain,"杯子和书哪个离你更近？")
    assert "更近的是杯子" in brain.history()[-1]["text"]
    gaze=next(a for a in brain.store.actions()[::-1] if a["kind"]=="gaze")
    assert gaze["args"]["xyz"]==[.3,1.56,.4]
    brain.clock.step(2)
    track("杯子", (-.5,1.56,.4))
    speak(brain, "杯子移动了多远？")
    assert "0.80" in brain.history()[-1]["text"]
    track("杯子", None, False)
    speak(brain, "杯子在哪？")
    assert "不能确定" in brain.history()[-1]["text"]
    brain.clock.step(95)
    speak(brain,"书在哪？")
    assert "不能确定" in brain.history()[-1]["text"]


def test_foreground_speech_cannot_be_preempted_by_reminder(brain):
    brain.add_task(Reminder(text="读书",after=1))
    brain.floor(True)
    brain.clock.step(5)
    brain.tick()
    assert not brain.history()
    brain.floor(False)
    brain.tick()
    assert "读书" in brain.history()[-1]["text"]



def test_statement_in_past_tense_does_not_ask_for_recall(brain):
    async def scenario():
        speak(brain,"今天我晋升了，特别开心。")
        await brain.thinking
        brain.reset_session()
        speak(brain, "我昨天刚通过驾照考试。")
        assert brain.thinking
        await brain.thinking
        assert not brain.used_episodes
        brain.reset_session()
        candidates = brain.recall.passages("我的驾考结果怎么样了？",brain.s["session"],set())
        assert any("通过驾照考试" in c["text"] for c in candidates)
    asyncio.run(scenario())


def test_no_extra_pet_history(brain):
    speak(brain,"我家养了一只叫泡芙的橘猫。")
    assert brain.history()[-1]["source"] == "local"
    brain.reset_session()
    speak(brain,"我家的宠物叫什么名字？")
    assert "泡芙" in brain.history()[-1]["text"] and brain.history()[-1]["source"] == "memory"



def test_temporary_facts_shadow_without_overwriting_and_reach_motion(brain):
    speak(brain, "我叫小夏")
    finish(brain)
    brain.settings(Setting(retain=False))
    speak(brain, "我叫阿枫")
    speak(brain, "我叫什么名字？")
    reply = brain.history()[-1]
    assert "阿枫" in reply["text"] and "小夏" not in reply["text"]
    speech = brain.store.actions()[-1]["args"]
    assert speech["text"] == "" and speech["message"] == reply["id"]
    speak(brain, "我喜欢乌龙茶")
    speak(brain, "我喜欢喝什么？")
    assert "乌龙茶" in brain.history()[-1]["text"]
    disk = str(list(brain.store.db.iterdump()))
    assert "阿枫" not in disk and "乌龙茶" not in disk
    brain.reset_session()
    speak(brain, "我叫什么名字？")
    assert "小夏" in brain.history()[-1]["text"]


def test_forget_does_not_leak_through_sibling_evidence(brain):
    speak(brain, "请记住，我叫小星，我喜欢听民谣。")
    name = next(m for m in brain.store.memories() if m["slot"] == "name")
    brain.forget(name["id"])
    assert "小星" not in str(brain.snapshot())
    assert "民谣" in str(brain.store.memories())


def test_expired_sensory_cue_cannot_become_current_scene(brain):
    from digitalhuman.cognition import context
    act(brain,"knock","door")
    brain.clock.step(11)
    info=json.loads(context(brain.s,brain.clock(),[],[],"test",False))
    assert "knock" not in info["现场"]


def test_stale_proactive_generation_rechecks_evidence(brain):
    async def scenario():
        act(brain, "rain", "off")
        brain.clock.step(1)
        brain.tick()
        pending = brain.thinking
        assert pending
        act(brain, "rain", "on")
        await asyncio.gather(pending, return_exceptions=True)
        assert not brain.history()
        assert brain.s["world"]["rain"]["value"] == "on"
        act(brain, "knock", "door")
        brain.clock.step(1)
        brain.tick()
        pending=brain.thinking
        assert pending
        brain.clock.step(10)
        await pending
        assert not brain.history() and brain.phase=="idle"
    asyncio.run(scenario())



def test_learned_event_action_waits_for_the_next_edge_and_ack(tmp_path):
    cfg = Config(db=tmp_path / "condition.db", model="",test_controls=True)
    clock = Clock()
    b = Brain(cfg,clock)
    speak(b, "以后下雨时，你就把台灯调暗一点。")
    assert not b.awaiting_light
    rule = b.store.memories()[0]
    assert rule["slot"] == "event:rain"
    b.close()
    b = Brain(cfg,clock)
    b.subscribe()
    assert not act(b, "rain","on")
    assert not b.awaiting_light
    act(b, "rain", "off")
    act(b, "rain", "on")
    action = b.awaiting_light
    assert action and action[1]=="dim" and b.s["world"]["light"]["value"]=="bright"
    assert not b.speaking and not b.pending_stimulus
    assert not act(b,"rain","on")
    assert b.awaiting_light == action
    assert b.acknowledge(Receipt(action_id=action[0],status="done"))
    assert b.s["world"]["light"]["value"]=="dim"
    b.forget(rule["id"])
    act(b,"light","bright")
    act(b,"rain","off")
    act(b,"rain","on")
    assert not b.awaiting_light
    b.close()


def test_event_habits_respect_focus_and_capabilities(brain):
    speak(brain, "以后我回来时，你就把台灯打开。")
    assert brain.s["presence"]=="here" and not brain.awaiting_light
    finish(brain)
    act(brain,"busy","on")
    act(brain,"light","off")
    act(brain,"presence","away")
    act(brain,"presence","here")
    assert not brain.awaiting_light and brain.s["world"]["light"]["value"]=="off"
    act(brain,"busy","off")
    act(brain,"presence","away")
    act(brain,"presence","here")
    assert brain.awaiting_light and brain.awaiting_light[1]=="bright"
    speak(brain,"以后有人敲门时，你就给我发微信")
    assert all(m["slot"]!="event:knock" for m in brain.store.memories())
    assert "没有" in brain.history()[-1]["text"]


def test_vision_is_not_a_proactive_prompt_without_consent(brain):
    from digitalhuman.cognition import context
    act(brain,"scene","光线适中，可能有背包",source="camera")
    assert not brain.pending_stimulus
    assert "背包" not in context(brain.s,brain.clock(),[],[],"test",True)
    assert "背包" in context(brain.s,brain.clock(),[],[],"test",False)
    brain.settings(Setting(report_camera=True))
    assert "背包" in context(brain.s,brain.clock(),[],[],"test",True)


def test_emotion_does_not_reverse_negative_news():
    for line in ["我没考过","我今天有点不太开心","这次面试没通过","我今天心情不好"]:
        assert mind.signal(line) == "loss"
    assert mind.signal("没想到我居然考过了") == "good_news"
    assert mind.signal("我一点都不紧张了") != "strain"



def test_character_project_survives_restart_then_waits_for_consent(tmp_path):
    async def scenario():
        cfg=Config(db=tmp_path / "private-writing.db",model="fixture",idle_seconds=16)
        clock=Clock()
        b=Brain(cfg,clock,Model(cfg))
        async def write(scene,mood):
            from digitalhuman.cognition import Journal
            assert "窗外" in scene and "小满" not in scene+mood
            return Journal(text="我把今天的雨写进了本子。",offer=True)
        b.model.write_journal=write
        b.subscribe()
        speak(b, "我叫小满")
        finish(b)
        act(b, "busy","on")
        clock.step(60)
        b.tick()
        assert b.phase=="writing"
        await b.thinking
        assert b.s["project"]["stage"]=="待分享"
        assert len(b.store.journal())==1
        assert not [m for m in b.history() if m["source"]=="invitation"]
        b.close()
        b=Brain(cfg,clock,Model(cfg))
        b.subscribe()
        clock.step(200)
        b.tick()
        assert b.s["project"]["stage"]=="待分享"
        act(b,"busy","off")
        b.s["mood"]["connection"]=.9
        clock.step(40)
        b.tick()
        invitation=b.history()[-1]
        assert invitation["source"]=="invitation" and "本子" not in invitation["text"]
        finish(b)
        speak(b, "好呀")
        assert b.history()[-1]["source"]=="journal"
        assert "本子" in b.history()[-1]["text"]
        assert not b.s.get("project")
        b.close()
    asyncio.run(scenario())


def test_decline_or_timeout_never_means_permission(brain):
    for answer in ("不了", "好呀"):
        with brain.store.db:
            mid=brain.store.write(brain.clock(),"平静","窗外有雨","我试着数了数雨滴。")
            brain.s["project"]={"journal_id":mid,"stage":"等答复","until":brain.clock()+30}
        if answer=="好呀":
            brain.clock.step(31)
            brain.tick()
        async def run():
            speak(brain, answer)
            if brain.thinking:
                await brain.thinking
            assert "雨滴" not in brain.history()[-1]["text"]
            assert not brain.s.get("project")
        asyncio.run(run())
        finish(brain)



def test_related_information_is_not_the_missing_fact(brain):
    speak(brain,"我叫小川")
    speak(brain,"我家养了一只叫泡芙的橘猫。")
    for line in ["我家小猫几岁了？", "我爸爸的名字是什么？", "我家猫喜欢吃什么？"]:
        speak(brain,line)
        assert "没有可靠" in brain.history()[-1]["text"]


def test_evidence_reader_rejects_fabricated_and_out_of_range_quotes(brain):
    from digitalhuman.cognition import Selection
    model=Cognition(Config(db=brain.cfg.db))
    async def scenario():
        for index,quote in ((1,"家里有只狗"),(2,"我家的猫"),(0,"")):
            async def propose(*args,**kwargs):
                return Selection(index=index,quote=quote)
            model._generate=propose
            assert not await model.read_memory("我家有宠物吗？",[{"text":"我家的猫叫橘子。"}])
    asyncio.run(scenario())


def test_stop_during_evidence_selection_never_revives_old_reply(tmp_path):
    async def scenario():
        cfg=Config(db=tmp_path/"recall.db",model="fixture")
        model=Model(cfg)
        b=Brain(cfg,Clock(),model)
        try:
            async def late(query,candidates):
                try:
                    await asyncio.sleep(200)
                except asyncio.CancelledError:
                    return candidates[0]
            model.read_memory=late
            speak(b,"请记住，我昨晚在河边拍了照片。")
            b.reset_session()
            speak(b,"你还记得我昨晚在河边拍了什么吗？")
            assert b.thinking
            await asyncio.sleep(0)
            task=b.thinking
            b.stop()
            speak(b,"我叫小荷")
            await task
            if b.thinking:
                await b.thinking
            # The replacement turn uses the model. The stale quotation never appears.
            assert b.s["name"]=="小荷" and b.history()[-2]["text"]=="我叫小荷"
            assert (b.history()[-1]["source"],b.history()[-1]["text"])==("model","听到了。")
            assert not b.used_episodes
        finally:
            b.close()
    asyncio.run(scenario())



def test_the_rain_outside_the_avatar_is_not_the_users_weather(brain):
    from digitalhuman.cognition import context
    from digitalhuman.grounding import bound
    text="我昨天刚通过驾照考试。"
    info=json.loads(context(brain.s,brain.clock(),[],[],"回应",False,text))
    assert "rain" not in info["现场"]
    assert "rain" in json.loads(context(brain.s,brain.clock(),[],[],"雨停了",True))["现场"]
    d=Decision(say="哇，真的吗？那今天出门记得带伞，别被雨淋着。",look="window",
               gesture="nod",appraisal="neutral",next="listen")
    assert bound(d,brain.s,brain.clock(),text,"good_news",False,False)
    assert "伞" not in d.say



def test_asking_for_mood_does_not_change_the_answer(brain):
    mind.appraise(brain.s,"hurt",brain.clock())
    assert mind.emotion(brain.s)["name"]=="生气"
    speak(brain,"你还在生气吗？")
    assert "生气" in brain.history()[-1]["text"]
    assert mind.emotion(brain.s)["name"]=="生气"
    mind.appraise(brain.s,"soothe",brain.clock())
    speak(brain,"你现在心情怎么样？")
    assert "松了口气" in brain.history()[-1]["text"]
    for _ in range(5):
        mind.appraise(brain.s,"good_news",brain.clock())
    mind.appraise(brain.s,"loss",brain.clock())
    assert mind.emotion(brain.s)["name"]=="难过"


def test_cannot_presume_future_capabilities_from_an_achievement(brain):
    from digitalhuman.grounding import bound
    d=Decision(say="哇，真的吗？那明天早上你就能开车去兜风了，不急着赶路。",look="user",
               gesture="smile",appraisal="good_news",next="listen")
    assert bound(d,brain.s,brain.clock(),"我昨天刚通过驾照考试。","good_news",False,False)
    assert "明天" not in d.say


@pytest.mark.parametrize("line,when",[
    ("请提醒我十分钟后喝水",(13,10,40)),
    ("一个半小时后提醒我喝水",(13,12,0)),
    ("1小时20分钟后提醒我喝水",(13,11,50)),
    ("晚上八点一刻提醒我喝水",(13,20,15)),
    ("下周三上午十点提醒我喝水",(16,10,0)),
    ("明晚八点三刻提醒我喝水",(14,20,45)),
    ("后天中午十二点提醒我喝水",(15,12,0)),
    ("周六下午2:05提醒我喝水",(19,14,5)),
])
def test_spoken_calendar(line,when):
    task=parse_task(line,Clock()())
    assert task and task[0]=='喝水'
    assert datetime.fromtimestamp(task[1])==datetime(2026,12,*when)


@pytest.mark.parametrize("line",[
    "每天下午三点提醒我跑步","昨天三点提醒我写信","上周五九点提醒我开会",
    "一百百分钟后提醒我喝水","2十分钟后提醒我读书","今天早上七点提醒我出门",
    "我问的是如果八点提醒我会如何","下午三点和四点提醒我喝水","你没提醒我三点开会",
])
def test_unclear_or_impossible_reminder_is_not_scheduled(line):
    assert parse_task(line,Clock()()) is None


def test_multi_intent_and_named_changes(brain):
    speak(brain,"我叫阿禾，喜欢喝乌龙茶，十分钟后提醒我喝水。")
    assert brain.s["name"]=="阿禾"
    assert any("乌龙茶" in r["value"] for r in brain.known_facts())
    speak(brain,"半小时后提醒我浇花")
    speak(brain,"把喝水的提醒改到明天下午三点")
    todo=lambda:[t for t in brain.store.tasks() if t["status"]=="pending"]
    assert len(todo())==2
    due=next(t['due'] for t in todo() if t["text"]=="喝水")
    assert datetime.fromtimestamp(due)==datetime(2026,12,14,15,0)
    speak(brain,"不用提醒我喝水了")
    assert [t["text"] for t in todo()]==["浇花"]
    speak(brain,"取消买菜的提醒")
    assert len(todo())==1
    speak(brain,"取消浇花的提醒")
    assert not todo()


def test_focus_is_not_accidentally_released(brain):
    speak(brain,"等我忙完提醒我喝水")
    speak(brain,"我现在很忙")
    speak(brain,"我还没忙完")
    brain.clock.step(100)
    brain.tick()
    assert brain.s["busy"] and not brain.speaking
    assert brain.store.tasks()[0]["status"]=="pending"
    speak(brain,"我忙完了")
    brain.tick()
    assert not brain.s["busy"] and "喝水" in brain.history()[-1]["text"]
    speak(brain,"我想一个人静一静")
    assert brain.s["quiet"]
    speak(brain,"可以说话了")
    assert not brain.s["quiet"]
    speak(brain,"我今天不想说话")
    assert brain.s["quiet"]


def test_future_event_can_move_and_resolve(brain):
    async def scenario():
        async def turn(text):
            speak(brain,text)
            if brain.thinking:
                await brain.thinking
            finish(brain)
        await turn("我明天要去面试，有点紧张")
        original=brain.concerns.pending()[0]
        await turn("面试推迟到下周三上午十点了")
        revised=brain.concerns.pending()
        assert len(revised)==1 and revised[0]["due"]>original["due"]
        assert datetime.fromtimestamp(revised[0]["due"]).day==16
        brain.clock.step(38*3600)
        assert not brain.concerns.find(brain.clock())
        await turn("面试取消了")
        assert not brain.concerns.pending()
        await turn("我明天晚上九点有一场演出")
        assert datetime.fromtimestamp(brain.concerns.pending()[0]["due"])>datetime.fromtimestamp(brain.clock()).replace(hour=21)+timedelta(days=1)
    asyncio.run(scenario())


@pytest.mark.parametrize("line",["我叫你帮我看看","我害怕明天面试会失败","如果我喜欢咖啡","我叫他出门了"])
def test_inference_is_not_a_fact(line):
    assert not extract(line)


def test_attention_survives_aside_and_blocks_uninvited_advice(brain):
    async def scenario():
        speak(brain,"今天又加班到十一点，我只想你听我说，别分析。")
        await brain.thinking
        finish(brain)
        speak(brain,"刚才门口有声音吗？")
        await brain.thinking
        finish(brain)
        speak(brain,"接着刚才的事，我实在有点烦。")
        await brain.thinking
        finish(brain)
        _,ctx,_=brain.model.calls[-1]
        assert "加班" in ctx["刚才共同关注的原话"]
        assert "先听" in ctx["对方希望的交流方式"]
        brain.clock.step(140)
        brain.tick()
        assert not brain.thinking and not brain.speaking
        speak(brain,"你现在可以帮我想想办法吗？")
        await brain.thinking
        assert "解决" in brain.model.calls[-1][1]["对方希望的交流方式"]
        brain.reset_session()
        assert not brain.snapshot()["attention"]["topic"]
    asyncio.run(scenario())


def test_previous_public_attention_precedes_current_input(brain):
    async def scenario():
        speak(brain,"看看窗外")
        assert brain.s["focus"]=="窗外"
        speak(brain,"你刚才在做什么？")
        await brain.thinking
        before=brain.model.calls[-1][1]["对方开口之前你的公开状态"]
        assert before=={"goal":"观察环境","activity":"观察","focus":"窗外"}
        assert "思维链" not in str(brain.snapshot())
    asyncio.run(scenario())


def test_cloud_hints_are_only_an_index_and_share_erasure(brain):
    from digitalhuman.cognition import RecallHint
    async def scenario():
        async def propose(*args):
            return Decision(say="嗯，路上慢点。",look="user",gesture="listen",appraisal="neutral",
                next="listen",recall=RecallHint(quote="我明天要去试镜",keys=["选角","影视拍摄"],follow="试镜"))
        brain.model.decide=propose
        speak(brain,"我明天要去试镜，第一次有点紧张。")
        await brain.thinking
        assert brain.concerns.pending()[0]["slot"]=="life:试镜"
        assert "选角" not in str(brain.known_facts())
        brain.reset_session()
        with brain.store.db:
            for i in range(85):
                brain.store.append(brain.clock()+i,brain.s["session"],"user",f"我想尝尝第{i}种水果","text")
        brain.reset_session()
        rows=brain.recall.passages("之前我说的选角是什么？",brain.s["session"],set())
        assert "试镜" in rows[0]["text"]
        assert "选角" not in str(rows)
        brain.forget(brain.concerns.pending()[0]["memory_id"])
        assert not brain.store.rows("SELECT * FROM cue_index")
        assert not brain.concerns.pending()
        speak(brain,"我去书店买了一本书。")
        await brain.thinking
        assert not brain.store.rows("SELECT * FROM cue_index")
        assert not brain.concerns.pending()
    asyncio.run(scenario())


def test_topic_specific_learning_cross_session_and_forget(brain):
    async def scenario():
        speak(brain,"以后我跟你诉苦时，先听我说，别给建议。")
        learned=next(m for m in brain.known_facts() if m["kind"]=="相处偏好")
        brain.reset_session()
        speak(brain,"我今天真的好累，方案又被打回来了。")
        await brain.thinking
        assert "先听" in brain.model.calls[-1][1]["对方希望的交流方式"]
        speak(brain,"现在能给我一点建议吗？")
        await brain.thinking
        assert "一起解决" in brain.model.calls[-1][1]["对方希望的交流方式"]
        brain.reset_session()
        speak(brain,"今天收到好消息了！")
        await brain.thinking
        assert "对方希望的交流方式" not in brain.model.calls[-1][1]
        brain.forget(learned["id"])
        brain.reset_session()
        speak(brain,"我最近真是好累。")
        await brain.thinking
        assert "对方希望的交流方式" not in brain.model.calls[-1][1]
    asyncio.run(scenario())


def test_mixed_feelings_recover_and_keep_both_signals(brain):
    async def scenario():
        speak(brain,"我终于被录取了，特别开心，可是也舍不得老同事。")
        await brain.thinking
        assert set(brain.snapshot()["emotion"]["coexisting"])=={"欣喜","难过"}
        assert "欣喜" in str(brain.model.calls[-1][1]["同时存在的感受"])
        speak(brain,"你现在什么心情？")
        answer=brain.history(1)[-1]["text"]
        assert "高兴" in answer and "舍不得" in answer
        brain.clock.step(7200)
        brain.tick()
        assert not brain.snapshot()["emotion"]["coexisting"]
    asyncio.run(scenario())


def test_model_silence_defers_concern(brain):
    async def scenario():
        speak(brain,"我明天要参加演讲。")
        await brain.thinking
        finish(brain)
        brain.clock.step(36*3600)
        async def silent(*args):
            return Decision(say="",look="window",gesture="listen",appraisal="neutral",next="observe")
        brain.model.decide=silent
        brain.tick()
        await brain.thinking
        assert not brain.speaking
        assert brain.concerns.pending()[0]["due"]>brain.clock()+3500
    asyncio.run(scenario())


def test_partial_task_uses_only_the_adjacent_answer(brain):
    speak(brain,"提醒我浇花。")
    assert "什么时候" in brain.history(1)[0]["text"] and not brain.store.tasks()
    brain.clock.step(12)
    speak(brain,"那就二十分钟后吧。")
    assert len(brain.store.tasks())==1
    task=brain.store.tasks()[0]
    assert task["text"]=="浇花" and task["due"]-brain.clock()==1200
    speak(brain,"明天早上八点提醒我")
    assert not brain.snapshot()["attention"].get("topic") and "什么" in brain.history(1)[0]["text"]
    speak(brain,"带上合同。")
    task=next(t for t in brain.store.tasks() if t["text"]=="带上合同")
    assert datetime.fromtimestamp(task["due"])==datetime(2026,12,14,8,0)
    speak(brain,"提醒我睡前读书")
    speak(brain,"算了，不用了")
    assert not brain.snapshot()["attention"].get("missing")
    assert len(brain.store.tasks())==2


def test_partial_task_expires_and_cannot_swallow_unrelated_turn(brain):
    async def scenario():
        speak(brain,"明天下午三点提醒我")
        speak(brain,"我叫于安")
        assert not brain.store.tasks() and brain.s["name"]=="于安"
        speak(brain,"明天九点提醒我")
        brain.clock.step(200)
        speak(brain,"带水")
        await brain.thinking
        assert not brain.store.tasks()
        speak(brain,"提醒我联系同事")
        brain.reset_session()
        speak(brain,"下午四点")
        await brain.thinking
        assert not brain.store.tasks()
    asyncio.run(scenario())


def test_counterfactual_does_not_perform_the_action(brain):
    speak(brain,"如果我正在开会，到点了你还会提醒我吗？")
    assert not brain.store.tasks() and not brain.s["busy"]
    assert "开会" in brain.history(1)[-1]["text"] and "等" in brain.history(1)[-1]["text"]
    speak(brain,"如果把灯调暗会怎样？")
    assert not brain.awaiting_light
    assert brain.s["world"]["light"]["value"]=="bright"
    assert "虚拟" in brain.history(1)[-1]["text"]


def test_ambiguous_cancellation_does_not_remove_a_random_reminder(brain):
    speak(brain,"五分钟后提醒我喝水")
    speak(brain,"十分钟后提醒我喝水")
    speak(brain,"取消喝水的提醒")
    assert all(t["status"]=="pending" for t in brain.store.tasks())
    speak(brain,"取消刚才的提醒")
    assert [t["status"] for t in brain.store.tasks()].count("pending")==1


@pytest.mark.parametrize("request_text,expected",[
    ("可以眨眨眼吗？","blink"),("数字人，轻轻点个头吧。","nod"),("你笑一下","smile"),
    ("歪一下头看看","tilt"),("摇一下头","shake")])
def test_explicit_micro_reaction_without_inference(brain,request_text,expected):
    speak(brain,request_text)
    actions=brain.snapshot()["actions"]
    assert [a["args"]["name"] for a in actions if a["kind"]=="gesture"]==[expected]
    assert not brain.speaking and not brain.thinking and not brain.model.calls


@pytest.mark.parametrize("answer",["停","暂停","别说了","看看窗外","眨一下眼","算了"])
def test_draft_does_not_schedule_an_interruption(brain,answer):
    async def run():
        speak(brain,"二十分钟后提醒我")
        assert brain.missing
        speak(brain,answer)
        if brain.thinking:
            await brain.thinking
        assert not brain.missing and not brain.store.tasks()
    asyncio.run(run())


def test_floor_survives_pauses_and_events_until_a_user_yield(brain):
    async def scenario():
        brain.store.task(brain.clock(),"喝水",brain.clock()+7,None)
        speak(brain,"看看窗外")
        speak(brain,"我分几条讲，等我说完再回答")
        assert brain.snapshot()["attention"]["holding"]
        speak(brain,"我演出结束了，朋友都在台下")
        act(brain,"knock","door")
        brain.clock.step(60)
        brain.tick()
        assert not brain.thinking and not brain.speaking and not brain.pending_stimulus
        assert brain.s["target"]=="user" and brain.store.tasks()[0]["status"]=="pending"
        speak(brain,"可我有点难过，最后还是没见到想见的人")
        assert brain.snapshot()["emotion"]["name"]=="难过"
        assert not brain.model.calls and all(m["role"]=="user" for m in brain.history())
        speak(brain,"我说完了，你怎么看？")
        assert not brain.snapshot()["attention"]["holding"]
        await brain.thinking
        assert len(brain.model.calls)==1
        history,info,proactive=brain.model.calls[0]
        assert not proactive and "把话说完" in info["缘由"]
        assert all("窗外" not in m["text"] for m in history)
        assert "演出" in history[-3]["text"] and "想见的人" in history[-2]["text"]
        finish(brain)
        brain.tick()
        assert brain.store.tasks()[0]["status"]=="delivered"
    asyncio.run(scenario())


def test_floor_cannot_be_inferred_from_stories_and_has_exit(brain):
    from digitalhuman.dialogue import Attention
    att=Attention()
    for line in ["如果我说等我说完，你会等吗","她说‘不要回答’，我愣住了","不用等我说完","等我讲完再说这句话是什么意思？"]:
        assert not att.floor(line)
    assert att.floor("我还没说完")=="wait"
    assert att.floor("好啦，换个话题")=="drop"
    assert not att.holding
    speak(brain,"等我说完再回答")
    assert brain.attention.holding
    brain.reset_session()
    assert not brain.attention.holding


def test_outcome_supersedes_a_plan_and_is_attributed_across_sessions(brain):
    async def scenario():
        async def say(text):
            speak(brain,text)
            if brain.thinking:
                await brain.thinking
            finish(brain)
        await say("我明天上午要去面试。")
        await say("我的面试结果怎么样？")
        assert "不知道" in brain.history()[-1]["text"]
        assert brain.concerns.pending()
        await say("我担心面试没过。")
        assert brain.concerns.pending()
        await say("面试通过了。")
        assert not brain.concerns.pending()
        brain.reset_session()
        await say("你还记得我的面试结果怎么样吗？")
        last=brain.history()[-1]
        assert last["source"]=="memory" and "面试通过了" in last["text"]
        fact=next(m for m in brain.known_facts() if m["slot"]=="life:面试")
        assert "明天" not in fact["value"] and fact["id"] in brain.last_recall
        brain.forget(fact["id"])
        assert not brain.concerns.report("我的面试结果怎么样？")
    asyncio.run(scenario())


def test_marker_coordinates_are_not_meters_and_expire(brain):
    import pydantic
    with pytest.raises(pydantic.ValidationError):
        Observation(kind="marker",value="left",source="mr",position=(.3,1.3,.5))
    with pytest.raises(pydantic.ValidationError):
        Observation(kind="marker",value="left",source="camera")
    assert act(brain,"marker","right",source="mr")
    assert not brain.pending_stimulus and not brain.thinking
    gaze=next(a for a in brain.snapshot()["actions"] if a["kind"]=="gaze")
    assert "xyz" not in gaze["args"] and gaze["args"]["yaw"]>0
    speak(brain,"关注卡离你多远？")
    assert "量不出" in brain.history()[-1]["text"]
    finish(brain)
    brain.clock.step(6)
    brain.tick()
    assert brain.s["target"]=="user" and "marker" not in brain.snapshot()["state"]["world"]
    speak(brain,"关注卡在哪里？")
    assert "没定位到" in brain.history()[-1]["text"]

@pytest.mark.parametrize("text,cue",[
    ("我收到了第一份录用通知。","good_news"),("终于拿到offer了","good_news"),
    ("这次我没被录用。","loss"),("我还没收到录用通知。","neutral"),
    ("要是能拿到录用通知就好了","neutral"),("你觉得我会被录取吗？","curious")])
def test_job_news_does_not_celebrate_uncertainty(text,cue):
    assert mind.signal(text)==cue

def test_actor_remembers_her_own_words_separately_from_user_claims(brain):
    speak(brain,"我叫禾禾")
    response=brain.history()[-1]
    speak(brain,"你刚才说了什么来着？")
    assert response["text"] in brain.history()[-1]["text"]
    assert brain.used_episodes[0]["role"]=="assistant"
    assert brain.used_episodes[0]["id"]==response["id"]
    brain.reset_session()
    speak(brain,"你刚才说了什么？")
    assert "没找到" in brain.history()[-1]["text"]
    speak(brain,"你上次聊天说了什么？")
    assert response["text"] in brain.history()[-1]["text"]
    brain.forget(brain.known_facts()[0]["id"])
    brain.reset_session()
    speak(brain,"你上次说了什么？")
    assert "禾禾" not in brain.history()[-1]["text"]


def test_suggested_actions_are_not_evidence_of_follow_through(brain):
    from dataclasses import replace
    async def run():
        brain.cfg=replace(brain.cfg,model="deepseek-flash")
        fake="你明明说过，你替我买了票。"
        brain.record("user",fake,"text")
        line="可以先在纸上列出两件最想说的事。"
        mid=brain.record("assistant",line,"model")
        brain.reset_session()
        async def choose(q,rows):
            assert all(r["role"]=="assistant" for r in rows)
            return rows[0] if "演讲" in q else None
        brain.model.read_memory=choose
        speak(brain,"你上次建议我怎么准备演讲的来着？")
        await brain.thinking
        assert brain.used_episodes[0]["id"]==mid
        assert line in brain.history()[-1]["text"]
        speak(brain,"你之前说过替我买了什么票吗？")
        await brain.thinking
        assert "没找到" in brain.history()[-1]["text"]
    asyncio.run(run())


def test_holding_retains_mixed_emotion_and_drops_unrelated_prior_action(brain):
    async def run():
        speak(brain,"看看窗外")
        speak(brain,"我分几条说，等我说完再回答。")
        speak(brain,"今天我收到录用通知了！")
        assert brain.snapshot()["emotion"]["name"]=="欣喜"
        speak(brain,"但我也有点舍不得现在的同事。")
        speak(brain,"我说完了，你怎么看？")
        await brain.thinking
        assert brain.snapshot()["emotion"]["coexisting"]==["欣喜","难过"]
        history,prompt,_=brain.model.calls[-1]
        assert len(history)==3 and "窗外" not in str(history)
        assert prompt["同时存在的感受"]==["欣喜","难过"]
    asyncio.run(run())

def test_venting_after_a_request_for_help_is_not_another_request(brain):
    async def scenario():
        speak(brain,"我明天要告别同事，你能帮我想想怎么做吗？")
        await brain.thinking
        assert "一起解决" in brain.model.calls[-1][1]["对方希望的交流方式"]
        speak(brain,"我明天还要试镜，第一次面对镜头有点紧张。")
        await brain.thinking
        info=brain.model.calls[-1][1]
        assert "本轮分寸" in info and "对方希望的交流方式" not in info
        assert not brain.attention.stance
        speak(brain,"我很紧张，先听我说，别给建议。")
        await brain.thinking
        assert "先听" in brain.model.calls[-1][1]["对方希望的交流方式"]
        speak(brain,"那现在怎么办？")
        await brain.thinking
        info=brain.model.calls[-1][1]
        assert "一起解决" in info["对方希望的交流方式"] and "本轮分寸" not in info
        speak(brain,"我吃到了一块特别好吃的蛋糕。")
        await brain.thinking
        assert "本轮分寸" not in brain.model.calls[-1][1]
        assert not any(row["slot"]=="style:distress" for row in brain.known_facts())
    asyncio.run(scenario())
