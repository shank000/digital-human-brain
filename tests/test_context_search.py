"""A dialogue can ask to retry or to explain a search. Those are different acts."""
import asyncio
import json
from datetime import datetime

import pytest

from digitalhuman import browse,discovery
from digitalhuman.agent import Brain
from digitalhuman.cloud import TemporaryFailure,Moderated
from digitalhuman.cognition import Decision
from digitalhuman.config import Config
from digitalhuman.protocol import Utterance,Receipt

CLOCK=datetime(2026,12,15,14).timestamp()


def prior(text="你知道刘晓燕老师吗？",source="text",**extras):
    return dict(role="user",source=source,text=text,id=12,at=CLOCK,**extras)


def test_search_words_are_grounded_in_the_last_relevant_user_subject():
    name=prior()
    h=[name,dict(role="assistant",text="你说的是哪个领域的？",at=CLOCK+3)]
    found=browse.request("你上网搜搜看呢？",h,CLOCK+9)
    assert found["query"]=="刘晓燕 老师" and found["subject"]==12
    for q in ("你告诉我你是怎么搜索的？","关键词是什么？","你怎么查的","你搜的是什么？"):
        assert not browse.request(q,h,CLOCK+12)
    h.extend([prior("你上网搜搜看呢？"),dict(role="assistant",text="我输入了某个错误的名字。"),
              prior("你告诉我你是怎么搜索的？"),prior("关键词是什么？")])
    assert browse.request("那你倒是重新搜索啊。",h,CLOCK+151)["retry"]
    assert browse.request("你再查一下。",[prior("你知道量子纠缠吗")],CLOCK+5)["anchor"]=="量子纠缠"
    assert browse.request("你上网搜搜看呢？",[prior("《海底两万里》是哪年写的")],CLOCK+4)["anchor"]=="海底两万里"
    assert browse.request("你上网搜搜看呢？",[prior("你知道天狼星吗",source="speech")],CLOCK+10)["query"]=="天狼星"
    assert browse.request("搜索一下光的色散",[],CLOCK)["query"]=="光的色散"


@pytest.mark.parametrize("more",["不查了","我的朋友李四老师","换个话题吧","我同事的电话号码",
                                  "其实我想问的是别的事","我叫张三，能帮我搜搜吗","算了"])
def test_implicit_search_does_not_use_superseded_or_private_text(more):
    assert not browse.request("再搜搜看吧",[prior(),prior(more)],CLOCK+13)


def test_never_send_assistant_suggestions_or_old_or_hidden_topics_to_search():
    for history in ([],[dict(role="assistant",text="你认识张三老师吗")],
            [prior(background=True)],[prior(source="wechat")],[prior(session=1),prior("重新搜索啊",session=2)]):
        assert not browse.request("重新搜索啊",history,CLOCK+1)
    assert not browse.request("再搜一下",[prior()],CLOCK+1200)
    for msg in ("你先别再搜了","你不能上网搜刘晓燕老师","你问过我要不要搜索吗？","不用上网","你上网搜搜看呢？"):
        assert not browse.request(msg,[],CLOCK)


def test_empty_result_drives_one_changed_attempt_and_no_fabricated_web_read():
    class API:
        def __init__(self):self.calls=[]
        async def search(self,q,**_):
            self.calls.append(q)
            return [dict(title="搜看的释义",content="查找的含义",url="https://example.org/words")]
    api=API()
    result=asyncio.run(browse.investigate(api,browse.request("重新搜索啊",[prior()],CLOCK+1)))
    assert len(api.calls)==len(set(api.calls))==2
    assert all("刘晓燕" in q and "搜看" not in q for q in api.calls)
    assert result["state"] not in browse.SUCCESS and result["state"]=="检索无匹配"
    assert not result["sources"] and not result["summary"]
    scene={"当前实况":{},"本轮外部资料":{"状态":result["state"],"实际检索":result["attempts"]}}
    assert browse.contradiction("我已经搜到了。",scene)


def test_search_recovers_a_transient_error_but_never_retries_moderation():
    class API:
        calls=0
        async def search(self,q,**_):
            self.calls+=1
            if self.calls==1:raise TemporaryFailure("网络连接超时",504)
            return [dict(title="刘晓燕老师简介",content="刘晓燕老师在大会讲解数学原理",url="https://example.org/school"),
                    dict(title="刘晓艳老师",content="刘晓燕老师",url="https://example.org/other")]
    api=API()
    req=browse.request("重新搜索啊",[prior()],CLOCK)
    result=asyncio.run(browse.investigate(api,req))
    assert result["fallback"] and api.calls==2
    assert len(result["sources"])==1 and result["sources"][0]["title"]=="刘晓燕老师简介"
    async def moderated(q,**_):
        api.calls+=1
        raise Moderated("不允许",422)
    api.search=moderated
    with pytest.raises(Moderated):asyncio.run(browse.investigate(api,req))
    assert api.calls==3


def test_keyword_answer_requires_a_real_receipt_not_a_plausible_reconstruction():
    scene={"当前实况":{},"上次实际查阅":{"关键词":["刘晓燕 老师"]}}
    assert browse.contradiction("我输的是“刘晓燕搜看”。",scene)
    assert not browse.contradiction("关键词是刘晓燕 老师，名字放前面。",scene)
    scene["上次实际查阅"]={}
    assert browse.contradiction("我输入的是刘晓燕老师。",scene)
    assert not browse.contradiction("这回记不清了。",scene)
    asked={"当前实况":{},"搜索目标":{"主题":"刘晓燕"}}
    assert browse.contradiction("行行行，这次只搜刘晓燕三个字。",asked)
    assert not browse.contradiction("我现在不想搜。",asked)


def test_request_through_mcp_recall_and_research_do_not_trust_an_assistant_guess(tmp_path):
    now=[CLOCK]
    b=Brain(Config(db=tmp_path/"room.db",token="mocked"),lambda:now[0])
    b.subscribe(screen=True)
    b.engaged=True
    origin=b.record("user","你知道刘晓燕老师吗？","text")
    b.record("assistant","还不确定你说的是哪位。","model")
    calls=[]
    scenes=[]
    async def search(query,**_):
        calls.append(query)
        return [dict(title="刘晓燕老师",url="https://example.org/math",snippet="刘晓燕老师在数学系开设了课程。")]
    async def decide(history,brief,proactive=False,**kw):
        scene=json.loads(brief)
        scenes.append(scene)
        assert "delegate" not in kw
        answer="检索结果里有个教数学的。" if len(calls)==1 else "这次查出来的还是数学系那位。" 
        if "上次实际查阅" in scene:answer="搜的是刘晓燕 老师。"
        return Decision(say=answer,look="user",gesture="nod",appraisal="neutral",next="listen")
    async def no_extra_model(*a,**kw):pytest.fail("unplanned cloud call")
    b.model.api.complete=no_extra_model
    b.model.decide=decide
    b.model.api.search=search
    async def run():
        for text in ("你上网搜搜看呢？","刚刚的关键词是什么？","那你倒是重新搜索啊。"):
            now[0]+=10
            b.user(Utterance(text=text))
            assert b.thinking
            await b.thinking
            assert b.speaking,(text,len(calls),len(scenes),scenes[-1].get("本轮措辞"),b.last_choice)
            b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        assert len(scenes)==3 and len(calls)==2
        assert calls==["刘晓燕 老师",'"刘晓燕" 老师']
        assert scenes[1]["上次实际查阅"]["关键词"]==[calls[0]]
        assert "本轮外部资料" not in scenes[1]
        assert scenes[2]["本轮外部资料"]["实际检索"][0]["关键词"]==calls[1]
        assert b.continuity.visible()["state"]=="已读到"
        assert b.harness.history[0]["tools"][-1]["via"]=="mcp"
        b.store.db.execute("UPDATE episode SET active=0 WHERE id=?",(origin,))
        assert b.store.db.execute("SELECT count(*) FROM intention WHERE domain='查阅'").fetchone()[0]==0
    try:asyncio.run(run())
    finally:b.close()


def test_receipt_and_topic_transition_use_identical_matching_features():
    item=dict(id="test",at=100,quote="显示器发射彩色光线，墨水吸收部分颜色",title="色彩基础",focus="颜色",topic="调色",app="bili")
    scene={"阅读转场":"现场没有新的话题依据"}
    discovery.Discovery.attach(scene,item,800,"","与上一件事无关")
    line="屏幕是发光的，颜料是吸光的。那颜色一混，为什么一个往白走，一个往黑走？"
    assert discovery.match(item,line) and discovery.transition_issue(scene,line)
    assert not discovery.transition_issue(scene,"以前读到篇文章，讲颜色怎么混，你对这个有兴趣吗？")


def test_android_market_needs_a_checked_file_before_claiming_download():
    scene={"当前实况":{},"这次安卓操作":"检索 F-Droid 目录 · 节拍器",
           "本轮外部资料":{"状态":"安卓操作已核对","当前应用":"F-Droid"}}
    assert browse.contradiction("我下好了。",scene)
    assert browse.contradiction("已经装好了。",scene)
    assert not browse.contradiction("有这么个应用，还没下载。",scene)
