"""Keep hypotheses, people and room objects in their respective places."""
from digitalhuman import social_mind, world, mind
from digitalhuman.protocol import Observation
from digitalhuman.config import Config
from digitalhuman.agent import Brain

NOW=1797307100.


def see(source,item,name,x,at=NOW,visible=True):
    return Observation(kind="object",source=source,entity=item,value=name,position=(x,1.,2.),
                       visible=visible,observed_at=at)


def test_vision_tracks_more_than_the_last_visible_item_and_respects_source_and_age(tmp_path):
    b=Brain(Config(db=tmp_path/"fixture.db"),lambda:NOW)
    try:
        before=b.s["mood"]["trust"]
        b.observe(see("mr","cup","水杯",.5))
        b.observe(see("camera","plate","盘子",.3))
        assert b.s["mood"]["trust"]==before
        sight=world.visible(b.s,NOW)
        assert {x["物体"] for x in sight["各自的观察"]}=={"水杯","盘子"}
        assert not next(x for x in sight["各自的观察"] if x["物体"]=="盘子")["有空间定位"]
        assert "盘子" not in str(world.visible(b.s,NOW,camera=False))
        b.camera_off()
        assert b._object_visible(NOW) and "盘子" not in str(world.visible(b.s,NOW))
        assert b.s["objects"]["cup"]["source"]=="mr"
        assert not world.visible(b.s,NOW+91).get("各自的观察")
        # A new observation of the same id after expiry has no measured displacement.
        world.observe(b.s,see("mr","cup","水杯",1.5,NOW+92),NOW+92)
        assert "moved" not in b.s["objects"]["cup"]
        world.observe(b.s,see("mr","cup","水杯",.5,NOW+95),NOW+95)
        assert b.s["objects"]["cup"]["moved"]==1.
        world.observe(b.s,see("camera","cup","水杯",.2,NOW+96),NOW+96)
        assert "moved" not in b.s["objects"]["cup"]
    finally:b.close()


def msg(text,by="user",n=1):
    return {"role":by,"source":"text" if by=="user" else "model","at":NOW-n,"text":text}


def test_shared_scope_blocks_disclosure_and_unrelated_asides():
    s=mind.initial(NOW)
    view=lambda rows:social_mind.perspective(s,rows,NOW,rows[-1]["text"])
    subject=msg("你知道我的世界吗？")
    assert "还没弄明白" in view([subject])
    assert "游戏" in view([msg("我最近在玩《我的世界》")])["语境"]
    assert "亲口提过" in view([msg("我这边的生活，你知道我的世界吗？")])["能知道的"]
    assert "还没弄明白" in view([subject,msg("不知道呢。","assistant"),msg("你可以一边刷手机一边聊")])
    topic=view([subject,msg("你可以一边刷手机一边聊"),msg("一起看星星吧","assistant"),msg("你在说什么？")])
    assert topic["对方本来在聊"]==subject["text"]
    assert "尚未约定" in view([msg("这里还有谁")])["了解对方的程度"]
    for text in ("别问我是谁","我的密码是123","你觉得我应该怎么调色","我们换个话题","你先看会儿手机"):
        assert not view([msg(text)])


def test_curiosity_has_a_source_and_is_not_another_timer():
    s=mind.initial(NOW)
    cue=msg("你对我的世界了解多少")
    def opinion(*rows):
        return social_mind.perspective(s,rows,NOW,"",fresh=True)
    assert opinion(cue)["来由"]==cue["text"]
    assert not opinion(cue,msg("我不想说"))
    assert not opinion(cue,msg("你怎么称呼？","assistant"))
    assert not opinion(msg("我刚去玩游戏《我的世界》"))
    assert not opinion(msg("你知道我的世界吗",n=3600))
    s["topics"]=1
    assert not opinion(cue)
