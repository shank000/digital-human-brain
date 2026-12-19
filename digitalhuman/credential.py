"""Protect the API credential with Windows user DPAPI, outside all distributions."""
import os
import sys
from pathlib import Path

KEYFILE = Path(__file__).resolve().parents[1] / "var" / "deepseek.dpapi"


def get_key():
    if "DEEPSEEK_API_KEY" in os.environ:
        return os.environ["DEEPSEEK_API_KEY"].strip()
    if sys.platform != "win32" or not KEYFILE.is_file():
        return ""
    import win32crypt
    try:
        return win32crypt.CryptUnprotectData(KEYFILE.read_bytes(), None, None, None, 1)[1].decode("ascii")
    except (win32crypt.error, UnicodeError, OSError) as exc:
        raise RuntimeError("不能解开本机 DeepSeek 凭据，请使用原 Windows 账户或重新运行 scripts/connect.py。") from exc


def save_key(value):
    if sys.platform != "win32":
        raise RuntimeError("请通过 DEEPSEEK_API_KEY 环境变量设置凭据。")
    import win32crypt
    encrypted = win32crypt.CryptProtectData(value.encode("ascii"), "DigitalHuman DeepSeek", None, None, None, 1)
    KEYFILE.parent.mkdir(exist_ok=True)
    tmp = KEYFILE.with_suffix(".dpapi.new")
    tmp.write_bytes(encrypted)
    tmp.replace(KEYFILE)
