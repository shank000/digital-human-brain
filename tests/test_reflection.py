"""A private journal needs a fresh experience, not another caption of the room."""
import asyncio
from datetime import datetime
import json

import pytest

from digitalhuman import home, phone, reflection
from digitalhuman.agent import Brain
from digitalhuman.cognition import Journal
from digitalhuman.config import Config
from digitalhuman.protocol import Setting

NOW=datetime(2026,12,15,13,0).timestamp()


@pytest.fixture
def b(tmp_path):
    room=Brain(Config(db=tmp_path/"journal.db",token="no-api"),lambda:NOW)
    room.subscribe(screen=True)
    room.engaged=True
    room.drafts=[]
    room.calls=[]
    async def write(material,mood):
        room.calls.append(json.loads(material))
        return Journal(text=room.drafts.pop(0))
    room.model.write_journal=write
    try:yield room
    finally:room.close()


def action(b,operation,at):
    h=b.s["home"]
    job=home.begin(h,operation,at-11)
    assert job["until"]<at
    home.apply(h,at,False,"bright")


def test_handwritten_spelling_differences_do_not_make_a_new_subject():
    old=[dict(text="雨停后，台灯亮着，窗玻璃上还有水珠，把灯光折得一片片。")]
    assert reflection.repeated("雨停了。我打开台灯，水珠挂在窗上还没往下滑。",old)
    assert reflection.repeated("雨停后台灯亮着。窗玻璃上还有水珠，把灯光折得一片片。",old)
    assert not reflection.repeated("今天试了好几次，最后一个音总算不着急了。",old)


def test_duplicate_gets_a_different_event_without_disclosing_an_old_paragraph(b):
    original="窗外的雨停了，玻璃上还挂着几滴水珠，台灯有点晃眼。"
    b.store.write(NOW-300,"好奇","雨停后，台灯亮了",original)
    b.record("user","我的收件人是小满。","text")
    b.s["world"]["scene"]=dict(value="相机拍到了秘密便签",source="camera",at=NOW)
    action(b,"plant",NOW-75)
    action(b,"music",NOW-15)
    b.drafts=["雨点在窗玻璃上亮晶晶的，灯亮了。","我还以为盆土得浇了呢，再看看。"]
    async def run():
        assert b.start_journal()
        await b.thinking
    asyncio.run(run())
    assert len(b.calls)==2 and b.calls[0]["经历"]!=b.calls[1]["经历"]
    sent=str(b.calls)
    assert all(t not in sent for t in (original,"小满","秘密便签"))
    entries=b.store.journal()
    assert len(entries)==2 and entries[1]["text"]==original and entries[0]["scene"]=="画室 · 绿植"
    assert not b.start_journal() and not b.thinking


def test_writing_nothing_is_allowed_and_no_promise_is_created(b):
    action(b,"tea",NOW-1)
    b.drafts=[""]
    async def run():
        assert b.start_journal()
        await b.thinking
    asyncio.run(run())
    assert not b.store.journal() and "project" not in b.s and b.phase=="idle"
    assert len(b.calls)==1


def test_disputed_experience_is_withdrawn_before_save(b):
    item=dict(id="BV0000000214",url="https://www.bilibili.com/video/BV0000000214/",app="bili",
              topic="泡茶",status="read",title="有趣的饮料",quote="只读文字材料",reaction=["好奇"],at=NOW-1)
    b.discovery.record(item)
    phone.keep(b.s["phone"],item,NOW)
    async def write(material,mood):
        assert "泡茶" in material and "只读文字材料" not in material
        b.discovery.record(dict(item,status="questioned"))
        return Journal(text="今天看了泡茶的事。")
    b.model.write_journal=write
    async def run():
        assert b.start_journal()
        await b.thinking
    asyncio.run(run())
    assert not b.store.journal()
    b.settings(Setting(retain=False))
    assert not b.start_journal()


def test_one_cup_is_one_experience_and_not_three_sensor_logs(b):
    for i,op in enumerate(("tea","fan","taste")):
        action(b,op,NOW-65+i*23)
    choices=list(reflection.materials(b,NOW,[]))
    item=next(x for x in choices if "喝茶" in x.subject)
    assert sum("茶" in x.subject for x in choices)==1
    assert "扇" in item.event and "喝完" in item.event and not any(v.isdigit() for v in item.event)
    b.store.write(NOW,"好奇",item.subject,"喝完，杯子里还留一点香。")
    assert not list(reflection.materials(b,NOW+1,b.store.journal()))
