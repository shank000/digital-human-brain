"""Encrypted, tested recovery points for one SQLite life. Never copy a live WAL file."""
import asyncio
from contextlib import closing
from datetime import datetime
import logging
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import tempfile
import threading
import time
import zlib

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from . import protected

LOCAL=b"DigitalHuman-db-1\x00"
PORTABLE=b"DigitalHuman-export-1\x00"
KEY_NAME="DigitalHuman memory recovery"
log=logging.getLogger("digitalhuman")


def check(db):
    if db.execute("PRAGMA quick_check").fetchone()[0]!="ok":
        raise ValueError("记忆库完整性校验失败")
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"state","memory","episode","task","affect_event","journal"}<=tables:
        raise ValueError("不是完整的数字人记忆库")
    n=db.execute("SELECT COUNT(*) FROM episode WHERE active=1").fetchone()[0]
    if "episode_fts" in tables and db.execute("SELECT COUNT(*) FROM episode_fts").fetchone()[0]!=n:
        raise ValueError("对话与检索索引数量不一致")
    return dict(messages=n,facts=db.execute("SELECT COUNT(*) FROM memory").fetchone()[0],
                journals=db.execute("SELECT COUNT(*) FROM journal").fetchone()[0])


def image(path):
    # backup() sees all committed WAL pages. No unsynchronised main-file copy.
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=8)) as src, \
            closing(sqlite3.connect(":memory:")) as target:
        src.backup(target,pages=192,sleep=.025)
        return target.serialize(),check(target)


def unpack(data,output):
    """Never overwrite a live database. Verify before creating the destination."""
    output=Path(output)
    if any(Path(str(output)+s).exists() for s in ("","-wal","-shm","-journal")):
        raise FileExistsError("请选择一个不存在的新文件，不能覆盖当前记忆。")
    if not data.startswith(b"SQLite format 3\x00"):
        raise ValueError("未检测到 SQLite 记忆库。")
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        scratch=Path(tmp)/"validation.db"
        scratch.write_bytes(data)
        with closing(sqlite3.connect(scratch)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            counts=check(db)
        # Create with exclusive access even if another restore started meanwhile.
        with output.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    return counts


def encrypt(key,data,header):
    nonce=secrets.token_bytes(12)
    return header+nonce+AESGCM(key).encrypt(nonce,zlib.compress(data,3),header)


def decrypt(key,packet,header):
    if not packet.startswith(header):
        raise ValueError("备份版本或类型不符。")
    body=packet[len(header):]
    return zlib.decompress(AESGCM(key).decrypt(body[:12],body[12:],header))


def passkey(password,salt):
    if len(password)<12:
        raise ValueError("备份口令至少 12 位，丢失后无法解密。")
    return Scrypt(salt=salt,length=32,n=2**15,r=8,p=1).derive(password.encode("utf8"))


def export_copy(source,out,password):
    salt=os.urandom(16)
    data,counts=image(source)
    packet=encrypt(passkey(password,salt),data,PORTABLE+salt)
    with out.open("xb") as f:
        f.write(packet)
        f.flush()
        os.fsync(f.fileno())
    return counts


def import_copy(source,out,password):
    body=source.read_bytes()
    salt=body[len(PORTABLE):len(PORTABLE)+16]
    return unpack(decrypt(passkey(password,salt),body,PORTABLE+salt),out)


class Vault:
    """One Windows-user-protected recovery key. Forgetting retires the old key."""
    def __init__(self,db_path):
        self.db=Path(db_path).resolve()
        self.folder=self.db.with_name(self.db.name+".vault")
        self.keyfile=self.folder/"recovery.dpapi"
        self.enabled=sys.platform=="win32"
        self.lock=threading.Lock()
        self.generation=0
        self.status=dict(automatic=self.enabled,at=0,copies=0,error="")
        self.dirty=None

    def files(self):
        return sorted((p for p in self.folder.glob("*.lxm")
                       if p.is_file() and not p.is_symlink() and
                       re.fullmatch(r"(?:daily-[0-9]{8}|recent-[01])\.lxm",p.name)),
                      key=lambda p:p.stat().st_mtime_ns,reverse=True)

    def invalidate(self):
        """Called from the writer on forget/clear. A parallel copy can't resurrect a secret."""
        with self.lock:
            self.generation+=1
            self.dirty=None
            self.status=dict(automatic=self.enabled,at=0,copies=0,error="")
            if not self.folder.exists():
                return
            try:
                self.keyfile.unlink(missing_ok=True)
                for p in self.files():
                    p.unlink()
                self.status["error"]=""
            except OSError as exc:
                self.status["error"]="旧快照未能完全清理，请检查备份目录权限。"+type(exc).__name__
                raise

    def _key(self,create=False):
        if not self.keyfile.exists() and create:
            if self.files():
                raise ValueError("旧快照缺少恢复密钥，请先找回原 recovery.dpapi。")
            protected.atomic(self.keyfile,protected.protect(secrets.token_bytes(32),KEY_NAME))
        return protected.unprotect(self.keyfile.read_bytes(),KEY_NAME)

    def backup(self,now=None,expected=None):
        if not self.enabled:
            raise OSError("自动加密副本需要 Windows 用户密钥。可使用口令导出来迁移。")
        with self.lock:
            if expected is not None and expected!=self.generation:
                return False
            start=self.generation
            key=self._key(True)
        data,counts=image(self.db)
        packet=encrypt(key,data,LOCAL)
        if decrypt(key,packet,LOCAL)!=data:
            raise ValueError("备份校验失败。")
        with self.lock:
            # A separately launched backup CLI has its own Python lock. It
            # must also observe a key retired by a concurrent forget action.
            if self.generation!=start or not self.keyfile.exists() or self._key()!=key:
                return False
            now=now or time.time()
            day=datetime.fromtimestamp(now).strftime("%Y%m%d")
            # One recovery point per day and the latest two commits between days.
            dated=self.folder/("daily-"+day+".lxm")
            if not dated.exists():
                protected.atomic(dated,packet)
            a,b=(self.folder/f"recent-{i}.lxm" for i in (0,1))
            target=min((a,b),key=lambda p:p.stat().st_mtime_ns if p.exists() else 0)
            protected.atomic(target,packet)
            if decrypt(key,target.read_bytes(),LOCAL)!=data:
                raise ValueError("写入后的副本未通过校验。")
            for old in sorted((p for p in self.files() if p.name.startswith("daily-")),reverse=True)[7:]:
                old.unlink()
            self.status=dict(automatic=True,at=now,copies=len(self.files()),error="",**counts)
            return True

    def restore(self,out,which=0):
        choices=self.files()
        if not 0<=which<len(choices):
            raise ValueError("未找到这份备份。")
        return unpack(decrypt(self._key(),choices[which].read_bytes(),LOCAL),out)

    async def run(self,b):
        while True:
            if self.enabled and b.s["retain"] and b.store.db.total_changes!=self.dirty:
                await self.copy(b)
            await asyncio.sleep(300)

    async def copy(self,b):
        changes=b.store.db.total_changes
        try:
            if await asyncio.to_thread(self.backup,expected=self.generation):
                self.dirty=changes
                return True
        except Exception as exc:
            reason=str(exc) if isinstance(exc,ValueError) else type(exc).__name__
            self.status["error"]="副本未更新，原记忆仍在。请检查磁盘、目录权限和原 Windows 账户。"+reason
            log.warning("Memory recovery copy unavailable: %s",reason)
        return False
