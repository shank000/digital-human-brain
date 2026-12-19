"""Mask the input, check the exact model and persist only a verified credential."""
import asyncio
import getpass
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from digitalhuman.credential import save_key
from digitalhuman.cloud import DeepSeek, CloudError


async def configure():
    secret = getpass.getpass("DeepSeek API Key (hidden): ").strip()
    api = DeepSeek(secret)
    try:
        await api.check()
        save_key(secret)
        print("DeepSeek V4.1 Flash 已核对，密钥仅供当前 Windows 用户解密。重启数字人后生效。")
    except (CloudError, RuntimeError) as err:
        raise SystemExit(str(err))
    finally:
        await api.close()


if __name__ == "__main__":
    asyncio.run(configure())
