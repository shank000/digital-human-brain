"""The actor must keep concurrent pulls without mistaking them for user facts."""
import json
import pytest

from digitalhuman import affect, dialogue, grounding, mind, voice
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Setting
from digitalhuman.threads import Moment


def response(**overrides):
    defaults=dict(feeling="担心",strength=.72,felt={"心疼":.74,"委屈":.49,"牵挂":.36},
                  aims={"陪伴":.84,"设限":.51,"了解":.65},bids={"求陪伴":.75,"埋怨":.49},
                  agency="处境",certainty=.7,control=.35)
    return Moment(**{**defaults,**overrides})


def test_vocabulary_covers_playback_and_face():
    assert set(affect.BASE)==set(voice.DELIVERY)==set(mind.EMOTION)
    assert affect.VALENCE.keys()==affect.NOTES.keys()
    for label,(_,_,tau,pull,color) in affect.NOTES.items():
        channels=affect.expressive(label)
        assert len(channels)==2 and sum(channels.values())==pytest.approx(1)
        assert channels.keys()<=mind.EMOTION.keys()
        assert tau>0 and pull in affect.AIMS and color in voice.prosody.COLOR


def test_layers_can_coexist_and_decay_independently():
    s=mind.initial(100)
    s["_feelings"]=[affect.frame(response(),100)]
    initial=mind.feelings(s,100)
    assert initial["feelings"].keys()>={"心疼","委屈","牵挂"}
    # Concern looks warm but is not joy. Actual ambivalence is covered below.
    assert initial["positive"]<.14 and initial["negative"]>.45
    assert {"陪伴","设限"}==set(initial["conflict"])
    assert "了解" in initial["aims"]
    assert {"concern","warm","firm","sad"}<=mind.outward(s,101)["expressions"].keys()
    assert "心疼"==mind.delivery(s,101)["shade"]
    mind.contact(s,"那幅画画得怎么样？",109)
    assert "委屈" in mind.feelings(s,111)["feelings"]
    assert mind.feelings(s,160)["feelings"]["委屈"]<initial["feelings"]["委屈"]
    assert not mind.feelings(s,11000)["feelings"]


def test_character_mood_modulates_traits_and_wait_without_overwriting_preferences():
    s=mind.initial(200)
    base=s["style"].copy()
    s["_feelings"]=[affect.frame(response(aims={"了解":.94}),200)]
    eager=mind.feelings(s,200)
    s["_feelings"]=[affect.frame(response(aims={"保留":.93,"倾听":.84}),200)]
    s["mood"]["rest"]=.97
    cautious=mind.feelings(s,200)
    assert cautious["traits"]["玩心"]<eager["traits"]["玩心"]
    assert cautious["traits"]["敏感"]>eager["traits"]["敏感"]
    assert affect.tempo(cautious,True)>affect.tempo(eager,True)
    assert affect.performance(cautious)["reserved"]>.5
    assert s["style"]==base


def test_model_does_not_write_hypotheses_or_unknown_commands():
    m=response(felt={"被冤枉的秘密":.9,"内疚":.55,"兴奋":float("nan")},
               bids={"求陪伴":.71,"UNKNOWN":.9},aims={"帮我支付":1,"倾听":.7,"保留":1.2},
               possible="这是没有证据的推测",agency="猜测内容",control=float("inf"),certainty=-8)
    record=affect.frame(m,100)
    assert record["felt"]=={"内疚":.55} and record["aims"]=={"倾听":.7}
    assert record["agency"]=="未知" and record["control"]==record["certainty"]==.5
    assert "bids" not in record and "possible" not in record and "推测" not in str(record)
    assert not affect.reach_for_company(response(bids={"求陪伴":.82,"希望安静":.79}),True)
    assert not affect.reach_for_company(response(aims={"独处":.85}),True)


def test_interpretation_has_an_origin_and_obeys_private_mode(tmp_path):
    cfg=Config(db=tmp_path/"mem.db",model="")
    b=Brain(cfg,lambda:1000)
    with b.store.db:
        origin=b.record("user","今天有点累。","text")
        b.experience.register(b.s,1000,response(),origin)
        b.experience.register(b.s,1001,response(),origin)
        b.save()
    assert len(b.s["_feelings"])==1
    assert not any(k in b.store.get() or k in b.snapshot()["state"] for k in ("_affect","_feelings"))
    assert "bids" not in json.dumps(b.snapshot()["psyche"])
    b.close()
    b=Brain(cfg,lambda:1007)
    assert "心疼" in b.snapshot()["psyche"]["feelings"]
    b.settings(Setting(retain=False))
    assert not b.s["_feelings"]
    b.experience.register(b.s,1009,response(),-1)
    assert len(b.store.rows("SELECT id FROM affect_event WHERE cue='appraisal'"))==1
    b.settings(Setting(retain=True))
    with b.store.db:
        b.store.hide_exchange(origin)
        b.experience.refresh(b.s,1010)
    assert not b.s["_feelings"]
    assert not b.store.rows("SELECT id FROM affect_event WHERE cue='appraisal'")
    b.close()


def test_success_and_farewell_are_not_collapsed_into_an_average():
    s=mind.initial(20)
    mind.contact(s,"我终于考上了！但想到要离开一起长大的朋友，又有点舍不得。",21)
    v=mind.feelings(s,21)
    assert "欣喜" in v["feelings"] and "难过" in v["feelings"]
    assert min(v["positive"],v["negative"])>.45
    assert mind.signal("我不是难过，只是有点疲惫。")=="strain"
    assert mind.signal("你今天很累吗？")!="strain"
    assert mind.signal("要是能考上就好了。")!="good_news"
    assert mind.signal("我没考上。")=="loss"


def test_no_invented_shared_biography_and_yield_after_a_request_to_wait():
    s=mind.initial(100)
    assert grounding.problem("以前在画室收拾东西准备搬，一边高兴一边难过。",s,101,"你有过吗？",True)
    att=dialogue.Attention()
    for i,t in enumerate(["我委屈，听我说完，不要打断我。","我没说完呢。","说完了。现在你可以问了。"]):
        att.enter(s,101+i,t)
        assert att.floor(t)==("wait" if i<2 else "yield")
    assert not att.holding and not att.stance

def test_room_weather_is_deliberately_small_and_never_overrides_sensors(tmp_path):
    from digitalhuman import world
    from digitalhuman.protocol import Observation
    t=[1797170000]
    b=Brain(Config(db=tmp_path/"weather.db",model=""),lambda:t[0])
    b.subscribe()
    try:
        with b.store.db:
            mind.contact(b.s,"我好难过",t[0])
            first=b.s["response"]
            previous=b.s["mood"]["pleasure"]
            b.s["climate"].update(label="细雨",until=t[0]+1)
            for i in range(8):
                t[0]=b.s["climate"]["until"]+1
                b._weather(t[0])
                if b.s["world"]["rain"]["value"]=="off":
                    break
            assert b.s["world"]["rain"]["value"]=="off"
            assert b.s["response"]==first
            assert 0<b.s["mood"]["pleasure"]-previous<.04
            assert not b.history() and not b.speaking
            b.observe(Observation(kind="rain",source="mr",value="on"))
            assert b.s["climate"]["source"]=="空间引擎"
            assert world.weather_step(b.s,t[0]+86400)==""
            assert b.s["world"]["rain"]["source"]=="mr"
    finally:
        b.close()

def test_repair_applies_to_the_disagreement_only(tmp_path):
    b=Brain(Config(db=tmp_path/"time.db",model=""),lambda:200)
    try:
        s=b.s
        with b.store.db:
            first=b.record("user","你一点都不好","text")
            b.experience.conversation(s,100,"你一点都不好",first,"hurt")
            second=b.record("user","先不说刚才的事了","text")
            b.experience.register(s,109,response(felt={"委屈":.84,"心疼":.50},
                    aims={"设限":.9,"陪伴":.46}),second)
            before=mind.feelings(s,110)
            assert before["feelings"]["委屈"]>.8
            fixed=b.record("user","刚才我说重了，对不起","text")
            b.experience.conversation(s,111,"刚才我说重了，对不起",fixed,"neutral")
            after=mind.feelings(s,112)
            assert after["feelings"]["委屈"]<.25
            assert after["feelings"]["心疼"]>.45
            assert after["aims"]["设限"]<before["aims"]["设限"]*.35
            later=b.record("user","你真没用","text")
            b.experience.conversation(s,122,"你真没用",later,"hurt")
            b.experience.register(s,124,response(felt={"委屈":.91}),later)
            assert mind.feelings(s,125)["feelings"]["委屈"]>.9
    finally:
        b.close()


def test_two_turn_mixed_news_counts_each_cause_once(tmp_path):
    b=Brain(Config(db=tmp_path/"mix.db",model=""),lambda:100)
    try:
        with b.store.db:
            for t,text in [(100,"我考上了！"),(110,"但也有点舍不得。")]:
                origin=b.record("user",text,"text")
                mind.contact(b.s,text,t)
                b.experience.conversation(b.s,t,text,origin,mind.signal(text))
        assert b.s["blend"]["feelings"]==["欣喜","难过"]
        assert b.store.rows("select cue from affect_event order by id")==[{"cue":"good_news"},{"cue":"loss"}]
    finally:
        b.close()

def test_floor_instructions_dont_replace_the_subject_or_change_the_record():
    lines=["我挺委屈的。听我说完，不用回答也别追问。","我没说完呢。","说完了。现在你可以问了。"]
    history=[{"role":"user","text":t} for t in lines]
    assert dialogue.held_story(history)==["我挺委屈的"]
    assert dialogue.held_story([{"role":"user","text":"我去公司讲完了一个项目，我说完了。"}])==["我去公司讲完了一个项目"]
    assert [r["text"] for r in history]==lines
    s=mind.initial(100)
    assert grounding.problem("我昨天好像……画了两张呢。",s,102,"我把你昨天的画丢了",True)
    assert not grounding.problem("你说你画了几张？",s,102,"我画了好多张画",True)

def test_emotional_memory_is_attached_to_evidence_not_replayed_as_a_live_hurt(tmp_path):
    cfg=Config(db=tmp_path/"echo.db",model="")
    b=Brain(cfg,lambda:1000)
    with b.store.db:
        origin=b.record("user","你真烦人。","text")
        b.experience.conversation(b.s,1000,"你真烦人。",origin,"hurt")
        b.experience.register(b.s,1002,response(felt={"委屈":.83,"失落":.66},aims={"表达":.68},
                                        possible="私下的猜测",bids={"求关注":.9}),origin)
        repaired=b.record("user","对不起，我说重了。","text")
        b.experience.conversation(b.s,1100,"对不起，我说重了。",repaired,"neutral")
        b.save()
    b.close()
    b=Brain(cfg,lambda:1000+40*86400)
    try:
        assert "委屈" not in mind.feelings(b.s,b.clock())["feelings"]
        evidence=b.experience.then(b.s,origin)
        assert evidence["当时我的感受"]==["委屈","失落"] and "缓和" in evidence["后来"]
        assert "私下" not in str(evidence) and "求关注" not in str(evidence)
        b.settings(Setting(retain=False))
        assert not b.experience.then(b.s,origin)
        b.settings(Setting(retain=True))
        with b.store.db:
            b.store.hide_exchange(origin)
        assert not b.experience.then(b.s,origin)
    finally:
        b.close()


def test_concurrent_goals_change_allowed_actions_without_authorizing_impossible_ones(tmp_path):
    from digitalhuman import home
    class Options:
        def choices(self,names,values):
            self.weights=dict(zip(names,values))
            return ["listen"]
    b=Brain(Config(db=tmp_path/"plans.db",model=""),lambda:800)
    try:
        state=b.s["home"]
        state.update(soil=.91,soil_at=800)
        before,after=Options(),Options()
        home.choose(state,800,True,before)
        home.choose(state,800,True,after,aims={"创作":.7,"照料":.9,"独处":.55})
        for action in ("music","mix","plant","listen","write"):
            assert before.weights[action]<after.weights[action]
        assert after.weights["water"]==after.weights["taste"]==0
    finally:
        b.close()

def test_room_state_alone_is_not_an_autobiographical_event():
    s=mind.initial(100)
    s["home"]={"ajar":False,"episodes":[]}
    def check(line):
        return grounding.problem(line,s,300,"我想听你自己的故事。",True)
    claim="比如刚才把窗合上，光就收窄了一寸。"
    assert check(claim) and check("我刚刚把窗户打开了。")
    assert not check("如果我把窗合上了，声音会不会小一点？")
    s["home"]["episodes"]=[dict(op="shut",at=275,ok=False)]
    assert check(claim)
    s["home"]["episodes"][0]["ok"]=True
    assert not check(claim) and not check("我刚才把窗户关上了。")
    assert check("我刚才把窗户打开了。")
    assert check("我刚才把窗户关上了。我已经帮你发微信了。")
    s["home"]["episodes"][0]["at"]=-1000
    assert check(claim)

def test_weather_and_window_sensor_cannot_support_other_observations(tmp_path):
    from digitalhuman import grounding
    from digitalhuman.config import Config
    from digitalhuman.agent import Brain
    b=Brain(Config(db=tmp_path/"room.db",model=""))
    try:
        def check(text):
            return grounding.problem(text,b.s,b.clock(),"你陪我看日出好不好？",False)
        assert check("我这儿窗帘还关着呢。")
        assert check("我这边太阳已经升起来了。")
        assert not check("我有点困，可是还想陪你看看。")
        assert not check("要是我这边的窗帘能拉开就好了。")
        assert not check("我不知道你那边太阳出来了没有。")
    finally:
        b.close()


@pytest.mark.parametrize("name",[*affect.BASE,*affect.NOTES])
def test_strength_is_continuous_between_the_six_named_anchors(name):
    seen=[affect.degree(name,x) for x in (.1,.25,.42,.59,.76,.96)]
    assert [k["level"] for k in seen]==list(range(1,7))
    assert len({k["word"] for k in seen})==6
    assert affect.degree(name,.34)["level"]==affect.degree(name,.46)["level"]
    assert Moment(felt={name:.34}).felt!=Moment(felt={name:.46}).felt


def test_degree_language_preserves_the_feeling_not_just_its_face_channel():
    assert set(affect.GRADES)==affect.BASE.keys()|affect.NOTES.keys()
    assert "感激" in affect.degree("感激",.94)["word"]
    assert "无助" in affect.degree("无助",.95)["word"]
    assert "笑" in affect.degree("好笑",.6)["word"]
    assert "认真" in affect.degree("郑重",.97)["word"]
    assert affect.degree("恐惧",.99)["word"]=="极度恐惧"


def test_different_control_over_similar_fear_changes_what_comes_out():
    def feeling(control,**raw):
        s=mind.initial(20)
        m=Moment(felt=raw,aims={"自护":.87},control=control)
        s["_feelings"]=[affect.frame(m,20)]
        return mind.delivery(s,20)
    alert=feeling(.83,害怕=.95)
    locked=feeling(.08,害怕=.95)
    hopeless=feeling(.08,绝望=.92,害怕=.51)
    assert alert["color"]=="惊惧" and locked["color"]=="僵住"
    assert alert["nuance"]["alarm"]==locked["nuance"]["alarm"]>.9
    assert hopeless["color"]=="无力" and hopeless["nuance"]["hollow"]>.88
    assert hopeless["nuance"]["alarm"]<.54 and hopeless["nuance"]["control"]==.08
    assert .09<=Moment(feeling="微微恐").strength<.17
    assert Moment(feeling="中度恐惧").feeling=="害怕"
    assert Moment(felt={"极度惊恐":.5}).felt["惊恐"]>.9
    assert Moment(felt={"恐惧":.47,"窃喜":.61,"不存在的词":.55}).felt=={"窃喜":.61,"害怕":.47}


def test_intonation_controls_move_the_voice_differently():
    import numpy as np
    from digitalhuman.prosody import bearing
    dry=bearing(1.7,.45,"反讽",{},1.,0)
    stern=bearing(1.7,.45,"严肃",{},1.,0)
    assert np.ptp(dry[0])>np.ptp(stern[0])*2
    assert dry[2].max()>stern[2].max() and dry[1].mean()<stern[1].mean()
    rush=bearing(1.7,.45,"惊惧",{"alarm":.95,"control":.8},1.,0)
    freeze=bearing(1.7,.45,"僵住",{"alarm":.95,"control":.08},1.,0)
    assert rush[2].mean()<0<freeze[2].mean()
    assert freeze[1].mean()<rush[1].mean()
    for name in voice.prosody.COLOR:
        for power in (0.,.04,.5,1.):
            for lane in bearing(1.7,.45,name,{"alarm":.72,"hollow":.5},power,2):
                assert np.isfinite(lane).all()
                if power==0:assert np.all(lane==0)


def test_acting_a_scare_does_not_turn_it_into_an_experience():
    s=mind.initial(200)
    before=mind.delivery(s,200)
    spoken=mind.delivery(s,200)
    mind.intonation(spoken,"僵住",.91)
    assert spoken["expression"]=="fear" and spoken["nuance"]["alarm"]==.91
    assert spoken["name"]=="害怕" and spoken["intensity"]==.91
    assert mind.delivery(s,200)==before
    assert not s.get("_feelings") and not s.get("response")


def test_sarcasm_needs_the_right_context_and_words():
    choose=voice.prosody.intent
    assert choose("我迟到了两个小时。","你可真准时。","打趣",None)==("反讽",.74)
    assert choose("我准点来了！","你可真准时。","打趣",None)==("打趣",None)
    assert choose("我又迟到了，对不起。","你可真准时。","",None)==("",None)
    assert choose("我迟到了。","有没有淋到雨？","轻声",.41)==("轻声",.41)
    assert choose("我说真的，很重要。","我会认真听。","",None)==("严肃",.83)
    assert choose("用反讽的语气说给我听。","哟，时间掐得真准。","打趣",.81)==("反讽",.81)
    assert choose("不要用反讽的语气说了。","你可真准时。","",None)==("",None)


def test_an_invitation_to_act_is_different_from_talking_about_the_voice():
    recognize=voice.prosody.acting_request
    for text in ("演一下当时那一句。","用很认真的语气跟我说一句。","用极度惊恐的语气说给我听。"):
        assert recognize(text)
    for text in ("你刚才怎么用这种语气说话？","别再演了。","我有点害怕。","用平常的语气聊天我喜欢。","如果是你，心里什么滋味？"):
        assert not recognize(text)
