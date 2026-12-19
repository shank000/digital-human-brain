"""The recovery archive belongs to the active person, including the right to forget."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import secrets
import sys
import threading

import pytest
from cryptography.exceptions import InvalidTag

from digitalhuman import vault
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.threads import Moment

windows=pytest.mark.skipif(sys.platform!="win32",reason="DPAPI requires Windows")
NOW=1797120000
KEYWORD="海棠钮扣"


@pytest.fixture
def brain(tmp_path):
    b=Brain(Config(db=tmp_path/"only.db",model=""),lambda:NOW)
    with b.store.db:
        mid=b.record("user","我把展览那只叫海棠钮扣。","text")
        b.store.memorize(NOW,"档案","称呼",KEYWORD,KEYWORD,mid)
        b.experience.register(b.s,NOW,Moment(feeling="欣喜",felt={"感动":.6}),mid)
        b.correspondence.add("wechat","今天的事","还想聊海棠钮扣吗？")
        b.s["phone"]["desk"]={"entries":[dict(title="纽扣",app="wish",body=KEYWORD),
                                         dict(title="保留",app="memo",body="青山")],
                                "seen":{"wish":{"title":KEYWORD}}}
        b.save()
    yield b
    b.close()


def test_portable_copy_sees_wal_refuses_overwrite_or_wrong_password(brain,tmp_path):
    archive=tmp_path/"only.recovery"
    target=tmp_path/"new.db"
    password=secrets.token_urlsafe(24)
    assert vault.export_copy(brain.cfg.db,archive,password)==dict(facts=1,messages=1,journals=0)
    assert KEYWORD.encode() not in archive.read_bytes()
    with pytest.raises(InvalidTag):
        vault.import_copy(archive,target,password+"x")
    assert not target.exists()
    stats=vault.import_copy(archive,target,password)
    assert stats["messages"]==1
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("select value from memory").fetchone()==(KEYWORD,)
        assert vault.check(db)==stats
    with pytest.raises(FileExistsError):
        vault.import_copy(archive,target,password)
    with pytest.raises(FileExistsError):
        vault.export_copy(brain.cfg.db,archive,password)
    with pytest.raises(ValueError):
        vault.passkey("short",bytes(16))


@windows
def test_snapshot_rotation_and_corruption_are_detectable(brain,tmp_path):
    v=brain.vault
    for i in range(11):
        assert v.backup(NOW+i*86400)
    assert len(v.files())==9
    assert sum(p.name.startswith("recent-") for p in v.files())==2
    target=tmp_path/"same.db"
    assert v.restore(target)["facts"]==1
    name=v.files()[0]
    payload=name.read_bytes()
    assert KEYWORD.encode() not in payload
    name.write_bytes(payload[:-1]+bytes([payload[-1]^1]))
    with pytest.raises(InvalidTag):
        v.restore(tmp_path/"bad.db")
    assert not (tmp_path/"bad.db").exists()
    assert v.restore(tmp_path/"another.db",1)["messages"]==1


@windows
def test_forget_retires_old_key_and_prevents_late_writes(brain,tmp_path,monkeypatch):
    v=brain.vault
    assert v.backup(NOW)
    secret=v.keyfile.read_bytes()
    barrier,proceed=threading.Event(),threading.Event()
    real=vault.image
    def pause_before_commit(p):
        result=real(p)
        barrier.set()
        assert proceed.wait(timeout=8)
        return result
    monkeypatch.setattr(vault,"image",pause_before_commit)
    with ThreadPoolExecutor(1) as pool:
        late=pool.submit(v.backup,NOW+1)
        try:
            assert barrier.wait(timeout=8)
            assert brain.forget(brain.store.memories()[0]["id"])
        finally:
            proceed.set()
        assert late.result() is False
    assert not v.files() and not v.keyfile.exists()
    assert not brain.correspondence.rows()
    assert KEYWORD not in str(brain.s["phone"]["desk"])
    assert "青山" in str(brain.s["phone"]["desk"])
    assert not brain.s["_feelings"]
    assert v.backup(NOW+3)
    assert v.keyfile.read_bytes()!=secret
    assert v.restore(tmp_path/"clean.db")["messages"]==0
    brain.reset_session(clear=True)
    assert not v.files() and not v.keyfile.exists()
    assert not brain.store.memories()
