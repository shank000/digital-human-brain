import asyncio
from datetime import datetime
import json

from digitalhuman import phone, trends, discovery
from digitalhuman.agent import Brain
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt,Utterance

NOW=datetime(2026,12,14,11,20,tzinfo=trends.ZONE).timestamp()


def note(n,topic="泡茶",text="绿茶在不同的水温下有不同的香味。",app="bili",**extra):
    bv=f"BV{n:010d}"
    return {"id":bv,"app":app,"topic":topic,"url":"https://www.bilibili.com/video/"+bv+"/",
            "title":topic+"的观察","quote":text,"question":"还有什么变化？","at":NOW-86400,
            "status":"read","focus":"","parent":"",**extra}


def test_reboot_old_source_spoken_ack_and_correction(tmp_path):
    cfg=Config(db=tmp_path/"history.db",token="fixture")
    async def run():
        b=Brain(cfg,lambda:NOW)
        item=note(1,focus="水温")
        with b.store.db:
            b.discovery.record(item)
            for i in range(4,40):
                n=note(i,"动画","动画里改变眼睛的形状会影响角色表情。")
                b.discovery.record(n)
                phone.keep(b.s["phone"],n,NOW)
        assert not phone.find(b.s["phone"],item["id"])
        b.close()
        b=Brain(cfg,lambda:NOW+1)
        b.subscribe()
        seen=[]
        async def decide(history,brief,proactive=False):
            seen.append(json.loads(brief))
            return Decision(say="水温呀，不同的绿茶各有偏好。" if len(seen)==1 else "绿茶的香味，水温换了就会变一点呀。",look="user",gesture="tilt",
                            next="listen",appraisal="curious")
        b.model.decide=decide
        try:
            for i in range(2):
                b.user(Utterance(text=("绿茶的水温到底有什么讲究？","泡茶的水温会改变香味吗？")[i]))
                await b.thinking
                assert seen[-1]["联想到的阅读"]["原句"]==item["quote"]
                assert b.discovery.summary()["used"]==0
                if not i:
                    b.interrupt()
                else:
                    assert b.acknowledge(Receipt(action_id=b.speaking,status="done"))
            assert b.discovery.summary()["used"]==1
            assert b.s["phone"]["last_shared"]==item["id"]
            b.user(Utterance(text="这个说法不对"))
            assert b.discovery.find(item["id"]) is None
            b.discovery.record(item)
            assert b.discovery.find(item["id"]) is None
            b.reset_session(True)
            assert b.discovery.summary()["read"]==0
        finally:
            b.close()
    asyncio.run(run())


def test_no_repetition_or_irrelevant_pivot_in_unfinished_discussion(tmp_path):
    b=Brain(Config(db=tmp_path/"topics.db",model=""),lambda:NOW)
    try:
        b.subscribe()
        s=b.s
        for entry in [note(1),note(2,"猫的呼噜","猫呼噜时，喉部会有很快的振动。"),
                      note(3,"植物","叶片与水分散失的过程有关。"),note(4,title_only=True),
                      note(5,trends.POSTS,published="2025-07-08")]:
            b.discovery.record(entry)
        history=[{"text":"泡茶用什么水温会更好？","at":NOW-60}]
        blank={"模式":"对话","换个话头":"另聊"}
        a=b.discovery.offer(s,blank.copy(),"换个话题",history,NOW)
        c=b.discovery.offer(s,blank.copy(),"换个话题",history,NOW+7)
        assert {a["topic"],c["topic"]}=={"猫的呼噜","植物"}
        assert not b.discovery.offer(s,blank.copy(),"换个话题",history,NOW+9)
        assert not b.discovery.offer(s,{"模式":"对话"},"我今天特别累，泡茶后也没好",history,NOW)
        for kind in ("话说到一半","等了好一会儿","问完又想到","惦记对方刚说的事"):
            assert not b.discovery.offer(s,{"模式":"自主","聊天意愿":kind},"",history,NOW+3600)
        s["retain"]=False
        assert not b.discovery.offer(s,blank.copy(),"换个话题",history,NOW+2400)
        assert not b.discovery.find(note(4)["id"])
    finally:
        b.close()


def test_only_relevant_own_discoveries_and_dated_posts(tmp_path):
    b=Brain(Config(db=tmp_path/"home.db",model=""),lambda:NOW)
    try:
        b.subscribe()
        b.s["home"]["skills"]={"扇风能让这里的热茶降温":dict(observation="杯里的温度下降了。",at=NOW-35000,count=2)}
        scene={"模式":"对话"}
        b.discovery.offer(b.s,scene,"你自己试过给热茶降温吗？",[],NOW)
        assert scene["自己试过的细节"]["次数"]==2
        fresh={"模式":"对话"}
        b.discovery.offer(b.s,fresh,"说个别的事情吧",[],NOW)
        assert "自己试过的细节" not in fresh
        p=b.s["phone"]
        assert trends.due_posts(p,NOW)
        trends.attempted(p,trends.POSTS,NOW)
        assert not trends.due_posts(p,NOW+480)
        assert "after:" in trends.dated_query(trends.POSTS,"zhihu",NOW)
        row=dict(title="手工纸张的做法",url="https://zhuanlan.zhihu.com/p/12345678",
                 summary="这张花草纸是我拾起几片落叶和花瓣浸在纸浆里做成的。",date="2026-12-10T16:00:00Z")
        for item in (dict(row,date=None),dict(row,date="2026-12-18T00:00:00Z"),dict(row,date="2026-11-30T01:00:00Z")):
            assert not phone.materials([item],set(),"zhihu",topic=trends.POSTS,now=NOW)
        assert phone.materials([row],set(),"zhihu",topic=trends.POSTS,now=NOW)[0]["published"]=="2026-12-11"
    finally:
        b.close()

def test_applied_advice_can_use_prior_learning_but_listening_cannot(tmp_path):
    from digitalhuman import dialogue,grounding
    b=Brain(Config(db=tmp_path/"care.db",model=""),lambda:NOW)
    try:
        item=note(9,"动画","眼皮落下和睁开的时间不同，动画里的眨眼就能有不同的节奏。")
        b.discovery.record(item)
        question="动画里那个女孩在眨眼，可我看着总觉得有点呆。你觉得能怎么画？"
        advice={"模式":"对话","对方希望的交流方式":dialogue.SOLVE_TOGETHER}
        listen={"模式":"对话","对方希望的交流方式":dialogue.LISTEN_ONLY}
        assert not b.discovery.offer(b.s,listen,question,[],NOW)
        assert b.discovery.offer(b.s,advice,question,[],NOW)["id"]==item["id"]
        assert advice["联想到的阅读"]["刚读过"] is False
        assert not grounding.problem("眨眼的时候，落下去快一点再慢慢睁开。",b.s,NOW,question,False,scene_info=advice)
        assert grounding.problem("我刚读到一句，眼皮落下去要快些。",b.s,NOW,question,False,scene_info=advice)
    finally:
        b.close()


def test_from_an_article_and_not_a_playlist_or_adjacent_transcript():
    from urllib.parse import urlsplit
    article="https://www.bilibili.com/read/cv8012345/"
    first="光线透过厚度不同的大气，会让星星看起来忽明忽暗。"
    second="这句话属于旁边某一条推荐视频的标题。"
    assert phone.destination("bili",urlsplit(article))==("cv8012345",article)
    assert not phone.destination("bili",urlsplit(article+"redirect"))
    assert not phone.destination("bili",urlsplit(article.replace("www.","www.bad.")))
    assert phone.public_text(dict(url=article,content=first+"\n相关推荐\n"+second)).strip()==first
    assert second not in phone.public_text(dict(url="https://www.bilibili.com/video/BV1NJ411h7qB/",
                                           content=first+"\n02:09\n"+second))
    raw="- 01:10查看AI文稿\n"+first+"\n- 00:58查看AI文稿\n"+second
    landing=dict(url="https://www.douyin.com/shipin/7304665698336000052",content=raw)
    assert phone.public_text(dict(landing,summary=first)).strip()==first
    assert not phone.public_text(dict(landing,summary="不匹配的文字，不能从另一条视频记进来。"))


def test_numbered_reading_never_promotes_an_invented_or_extra_long_association():
    from types import SimpleNamespace
    long="登上山顶看夜空时，明明是特别晴朗的天气，可眼前那些星星却还在不断地闪烁。"
    quote="夜空中星星的光穿过大气时会发生折射。"
    text="\n".join([long]*8+[quote])
    row=dict(id="cv8012345",title="观星",text=text,body=text,url="https://www.bilibili.com/read/cv8012345/")
    async def read(request,**kw):
        data=json.loads(request[-1]["content"])["items"][0]
        parts=data["fragments"]
        assert all(t in text and len(t)<=60 for t in parts.values())
        fragment=next(int(k) for k,v in parts.items() if v==quote)
        return dict(index=1,fragment=fragment,insight="多余联想"*30,question="星星在地平线附近会怎样？")
    n=asyncio.run(phone.analyze(SimpleNamespace(complete=read),"夜空",[row],"夜空中的星星怎么闪？"))
    assert n["quote"]==quote and n["passage"] and "insight" not in n and n["skipped"]


def test_a_new_reading_topic_has_a_truthful_way_in_and_a_way_back(tmp_path):
    from digitalhuman import social
    b=Brain(Config(db=tmp_path/"stars.db",model=""),lambda:NOW)
    try:
        b.subscribe()
        s=b.s
        item=note(41,"星星","星星升高以后闪得反而轻，大气能把星光扭歪。",at=NOW-3581)
        b.discovery.record(item)
        s.update(last_user=NOW-184,last_spoke=NOW-180,topics=0)
        history=[dict(role="user",text="纳尼",at=NOW-184)]
        scene={"模式":"自主","聊天意愿":"想找你聊聊"}
        assert not b.discovery.offer(s,{**scene,"刚才的播放结果":"失败"},"",history,NOW)
        assert b.discovery.offer(s,scene,"",history,NOW)
        assert scene["阅读转场"] and not scene["联想到的阅读"]["刚读过"]
        abrupt="星星升高以后闪得反而轻。大气里温度不一样，能把星光扭歪。"
        assert discovery.transition_issue(scene,abrupt)
        assert discovery.transition_issue(scene,"我刚刚在手机上刷到个帖子，"+abrupt)
        assert not discovery.transition_issue(scene,"你留意过星星升高以后还会不会闪吗？")
        line="我之前在 B 站看到有人拍星星，星星升高以后真就没那么闪了。"
        assert discovery.introduced(scene,line)
        assert not discovery.transition_issue(scene,line)
        assert not social.is_report(line,reading=discovery.introduced(scene,line))
        history.append(dict(role="assistant",source="contact",text=line,at=NOW))
        b.discovery.pending=(5,item["id"])
        b.discovery.delivered(s["phone"],5,True,NOW+8)
        ask={"模式":"对话"}
        b.discovery.offer(s,ask,"不是，你怎么突然说这个呀？",history,NOW+53)
        assert ask["问起话题来由"] and ask["联想到的阅读"]["凭据"]==item["id"]
        assert discovery.transition_issue(ask,"你说纳尼，我就想到了星星升高。")
        assert not discovery.transition_issue(ask,line)
        assert not discovery.transition_issue(ask,"")
        assert not discovery.transition_issue({"联想到的阅读":{}},abrupt)
        assert discovery.transition_issue({"刚才的播放结果":"失败"},"我这边是真的在开口。")
    finally:
        b.close()


def test_full_archive_prioritises_the_actual_word_over_the_recent_topic_and_honours_retraction(tmp_path):
    b=Brain(Config(db=tmp_path/"archive.db",model=""),lambda:NOW)
    try:
        old=note(1,"夜空","在靠近地平线的位置，星光更容易受湍流和折射影响。",focus="湍流")
        with b.store.db:
            b.discovery.record(old)
            for i in range(2,155):
                b.discovery.record(dict(note(i,"夜空","从窗边望去，星空中能看到一些明亮的恒星和行星。"),at=NOW-i*10))
        scene={"模式":"对话"}
        q="星空中湍流会有什么影响？"
        assert b.discovery.offer(b.s,scene,q,[],NOW)["id"]==old["id"]
        assert not scene["联想到的阅读"]["刚读过"]
        assert not b.discovery.offer(b.s,{"模式":"对话"},"你能不能等一会儿？",[],NOW)
        b.discovery.record(dict(old,status="questioned"))
        assert old["id"] not in b.discovery.library().notes
        other=b.discovery.offer(b.s,{"模式":"对话"},q,[],NOW)
        assert not other or other["id"]!=old["id"]
        b.reset_session(True)
        assert not b.discovery.library().notes
    finally:b.close()


def test_exploration_counts_distinct_concepts_and_keeps_intent_first():
    index=discovery.ReadingIndex()
    for i in range(1,7):
        n=note(i,"泡茶","温度变化会改变绿茶的香味，也会改变苦味物质的溶出。",focus="温度")
        index.update(n["id"],n)
    assert index.breadth(NOW)=={"泡茶":1}
    p=phone.initial()
    coverage={t:3 for t in phone.TOPICS}
    coverage["月亮"]=0
    assert phone.choose(p,NOW,coverage=coverage)=="月亮"
    p.update(want="音乐")
    assert phone.choose(p,NOW,coverage=coverage)=="音乐"
    p.update(want="",interest={"月亮":-2})
    assert phone.choose(p,NOW,coverage=coverage)!="月亮"


def test_receipt_on_single_clause_counts_once_and_only_when_it_was_delivered(tmp_path):
    b=Brain(Config(db=tmp_path/"bind.db",token="unused-token"),lambda:NOW)
    try:
        n=note(17,text="绿茶的水温会影响香味物质溶出的速度。",focus="水温")
        d=b.discovery
        d.record(n)
        scene={}
        d.attach(scene,n,NOW,"绿茶冲泡水温？","旧笔记")
        d.bind(scene,"我一时也说不上来。",4)
        assert not d.pending
        d.bind(scene,"水温要看茶叶。",5)
        assert not d.summary()["used"]
        assert not d.delivered(b.s["phone"],6,True,NOW)
        assert not d.delivered(b.s["phone"],5,False,NOW)
        assert d.summary()["used"]==0
        d.bind(scene,"水温会影响香味。",7)
        assert d.delivered(b.s["phone"],7,True,NOW)=="泡茶"
        assert d.summary()["used"]==1
    finally:b.close()
