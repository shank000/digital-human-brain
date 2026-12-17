"""Local-only secret files. Managed independently of exports and of agent context."""
import os
from pathlib import Path
import sys
import tempfile
from contextlib import suppress


def atomic(path:Path,data:bytes):
    path.parent.mkdir(exist_ok=True,parents=True)
    fd,name=tempfile.mkstemp(prefix=path.name+".",suffix=".tmp",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name,path)
    finally:
        with suppress(FileNotFoundError):
            Path(name).unlink()


def protect(secret:bytes,purpose:str):
    if sys.platform!="win32":
        raise OSError("本机没有 Windows 用户密钥保护，未写入凭据。")
    import win32crypt
    return win32crypt.CryptProtectData(secret,purpose,purpose.encode(),None,None,1)


def unprotect(data:bytes,purpose:str):
    if sys.platform!="win32":
        raise OSError("需要原 Windows 用户账户。")
    import win32crypt
    return win32crypt.CryptUnprotectData(data,purpose.encode(),None,None,1)[1]
