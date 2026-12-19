"""Speech is not evidence. No cookware is present in the rendered studio."""
import asyncio
from datetime import datetime

import pytest
from digitalhuman import enactment,grounding,habitat,home,routine
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt,Utterance

NOW=datetime(2026,12,15,11,50).timestamp()
USER="有，你不用担心我了，你去吃饭吧"
FICTION="我这边水开了，等面下锅。等的时候想起来之前看到一个说法。"


@pytest.fixture
def room(tmp_path):
    t=[NOW]
    b=Brain(Config(db=tmp_path/"studio.db",token="test"),lambda:t[0])
    b.subscribe(screen=True)
    b.s["life"]["since"]=NOW-12600
    b.s["home"].update(next_move=NOW+600,next_plan=NOW+600)
    b.advance=lambda n:t.__setitem__(0,t[0]+n)
    yield b
    b.close()


@pytest.mark.parametrize("line",[
    FICTION,"我去弄碗热的，你别等。","我这就去煮面。","我把汤端过来了，关火了。","锅里的水已经烧开了。",
    "我这儿有口锅。","厨房里放了个烤箱。","我打开冰箱找点吃的。","我去用微波炉热饭。",
    "我锅里还炖着汤。","这边有一个电饭锅。","我刚刚把花浇好了。","我已经喝完这杯茶了。",
    "我刚浇了花。","我在吃一碗热汤面。","我手里端着热茶。",
    "我有一只猫。","我把窗户推开了。","我刚泡了杯茶。","我正在吃饭呢。",
    "你说你有，我这边水开了，等面下锅。","如果你饿，我这边已经下锅了。",
])
def test_unsupported_own_claims(room,line):
    assert grounding.problem(line,room.s,NOW,"你说",True)


@pytest.mark.parametrize("line",[
    "我想吃碗热汤面。","真馋那碗热汤面。","要是有厨房，我就想试试煮面。",
    "你那边的水开了吗？","你锅里在煮什么呀？","我这边没锅，更没灶。","我这儿哪来的锅啊。",
    "我没开火。","我刚才说错了，没煮过面。","我哪有锅？","我想来碗面，可惜做不了。",
    "要是你在煮面，记得看着火。","视频里水开了。","书里说，冬天煮面最好。",
    "我想你了。","我心里像一锅粥。","我有个想法。","我手里没有杯子。",
])
def test_can_talk_naturally_without_transferring_ownership(room,line):
    assert not habitat.conflict(line,room.s,NOW)


def test_finite_inventory_and_clock(room):
    life=room.s["life"]
    box=routine.provisions(life,NOW)
    assert len(box)==4 and box==room.snapshot()["state"]["home"]["inventory"]["food"]
    for i in range(4):
        t=NOW+i*800
        food=routine.available(life,t)
        assert food and food in box.values()
        assert routine.start(life,"meal",t)
        assert food not in routine.provisions(life,t)
        assert not habitat.conflict("我在吃"+food+"。",room.s,t)
        assert habitat.conflict(FICTION,room.s,t)
        assert "吃完" in routine.finish(life,t+790)
    assert not routine.available(life,t+800)
    assert not routine.start(life,"meal",t+800)
    assert life["mode"]=="awake" and not routine.schedule(life,t+800)
    assert len(routine.provisions(life,NOW+86400))==4


def test_only_current_successful_action_counts(room):
    s=room.s;h=s["home"]
    line="我刚泡了杯茶。"
    home.begin(h,"tea",NOW)
    assert habitat.conflict(line,s,NOW)
    assert home.apply(h,NOW+11,False,"bright")["ok"]
    assert not habitat.conflict(line,s,NOW+11)
    assert habitat.conflict("我刚刚喝了茶。",s,NOW+11)
    home.begin(h,"taste",NOW+12)
    assert not home.apply(h,NOW+20,False,"bright")["ok"]
    assert habitat.conflict("我刚刚喝了茶。",s,NOW+20)
    assert habitat.conflict(line,s,NOW+990)


def test_hunger_is_not_a_command():
    assert enactment.invitation(USER)=="meal"
    for text in ("我去吃饭吧","他去吃饭了","别去吃饭","我饿了","我先去吃饭","你吃饭了吗","你煮碗面吧","不要去吃饭吧"):
        assert not enactment.invitation(text)


def test_model_must_choose_actual_meal_before_saying_so(room):
    b=room
    b.record("assistant","你有吃的吗？","model")
    calls=[]
    async def complete(messages,**kw):
        calls.append(messages)
        assert "食盒" in str(messages)
        return dict(when="现在",say=FICTION if len(calls)==1 else "那我去拿饭团。",gesture="nod",felt={"满足":.7})
    b.model.api.complete=complete
    async def run():
        b.user(Utterance(text=USER))
        await b.thinking
        assert len(calls)==2 and b.history()[-1]["text"]=="那我去拿饭团。"
        assert b.enactment.plan.op=="meal" and b.s["life"]["mode"]=="awake"
        b.tick()
        assert b.s["life"]["mode"]=="awake"
        assert b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        b.advance(2)
        b.tick()
        assert b.s["life"]["mode"]=="meal"
        assert b.enactment.last["结果"]=="正在用餐"
        assert "饭团" in b.s["life"]["food"]
        assert "午饭" not in b.snapshot()["state"]["home"]["inventory"]["food"]
        b.advance(721)
        b.tick()
        assert b.s["life"]["mode"]=="awake" and b.enactment.last["结果"]=="已吃完"
        assert b.continuity.visible()["state"]=="已吃完"
    asyncio.run(run())


def test_two_unfounded_plans_leave_no_speech_or_effect(room):
    async def fake(*_a,**_kw):
        return dict(when="现在",say="我去煮碗面。",gesture="nod",felt={"满足":.7})
    room.model.api.complete=fake
    async def run():
        room.user(Utterance(text=USER))
        await room.thinking
        assert not room.speaking and not room.enactment.plan
        assert room.s["life"]["mode"]=="awake" and room.history()[-1]["role"]=="user"
    asyncio.run(run())


def test_scoped_receipts_and_song_words(room):
    from digitalhuman import song
    assert not song.offer("你看看桌上有没有唱片机，放张唱片吧",[],None,NOW)
    assert song.offer("那你给我唱吧",[],None,NOW)
    s=room.s
    assert not habitat.physical("书桌上只有纸笔、画板和台灯。",s,NOW)
    assert habitat.physical("我把桌上的八音盒打开了。",s,NOW)
    assert habitat.physical("书桌上有纸笔和一只猫。",s,NOW)
    assert habitat.physical("我手里拿着芝麻饭团。",s,NOW)
    assert routine.start(s["life"],"meal",NOW)
    assert not habitat.physical("我手里拿着芝麻饭团。",s,NOW)
    assert habitat.physical("食盒里还有芝麻饭团。",s,NOW)
    assert not habitat.impossible("所以我说，那句煮面就是嘴上馋的。")
    assert habitat.mistaken_side("你那边也没锅，那你不是还饿着？",True)
    assert not habitat.mistaken_side("你那边有锅啊。",False,[dict(role="user",text="我这边有锅。")])


def test_box_does_not_mean_in_hand(room):
    assert routine.start(room.s["life"],"meal",NOW)
    assert habitat.conflict("我在吃全麦面包。",room.s,NOW)
    assert habitat.conflict("食盒里有全麦面包和芝麻饭团。",room.s,NOW)
    assert not habitat.impossible("要真有厨房，我先把刚才那碗热汤面补上。烧一锅水，站在灶前看水泡。")
    assert habitat.impossible("要真有厨房就好了。我这边水开了。")

def test_figures_of_speech_do_not_call_a_second_model_for_objects():
    assert not habitat.physical("还没想好，先把觉补够吧。")
    assert not habitat.physical("我刚把话说完。")
    assert habitat.physical("先把觉补够，再把桌上的咖啡壶收走。")
    assert habitat.physical("先把觉补够再把床上的吉他收好。")
    assert habitat.physical("先把锅拿过来。")
