"""Qwen Live entitlement preflight. Never opens a microphone or sends audio."""
import asyncio
import getpass
import json
import os
import re
import sys
import uuid

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

FRONT = "qwen-audio-4.0-realtime-preview"
BACKING = "qwen-audio-3.1-live"


def settings():
    url = f"wss://maas.qianwenaiapi.com/api-ws/v1/live?model={BACKING}"
    session = {
        "model": FRONT, "modalities": ["text", "audio"],
        "turn_detection": {"type": "duplex"}, "delegation": {"type": "client"},
        "instructions": "数字人本机权限验收。只建立会话，不使用麦克风或任务。",
    }
    return url, session


async def run(key):
    url, session = settings()
    if not key or key.startswith("sk-sp-"):
        raise ValueError("需要千问 AI 平台的按量付费 API Key；不能用 Token Plan 密钥。")
    async with asyncio.timeout(18):
        async with connect(url, additional_headers={"Authorization": "Bearer " + key},
                           open_timeout=8, close_timeout=2, max_size=262144) as socket:
            await socket.send(json.dumps({
                "type": "session.update", "event_id": uuid.uuid4().hex, "session": session,
            }))
            while True:
                event = json.loads(await socket.recv())
                kind = event.get("type")
                if kind == "session.updated":
                    actual = event.get("session") or {}
                    turn = actual.get("turn_detection") or {}
                    delegation = actual.get("delegation") or {}
                    if actual.get("model") == FRONT and turn.get("type") == "duplex" and delegation.get("type") == "client":
                        print("已确认：千问 Audio 4.0、原生 duplex、客户端委派。未发送音频。")
                        return 0
                    print("会话已更新，但未完整回显目标模式；需要复核，不能视为通过。")
                    return 2
                if kind in ("error", "session.closed"):
                    e = event.get("error") or {}
                    code = re.sub(r"[^a-zA-Z0-9_-]", "", str(e.get("code", "")))[:60]
                    print("未启用：", code or kind)
                    return 2


if __name__ == "__main__":
    key = os.getenv("DIGITALHUMAN_QWEN_LIVE_KEY", "").strip()
    if sys.stdin.isatty():
        key = key or getpass.getpass("千问 AI 平台按量付费 API Key（输入不显示）：").strip()
    try:
        sys.exit(asyncio.run(run(key)))
    except ValueError as exc:
        sys.exit(str(exc))
    except InvalidStatus as exc:
        sys.exit(f"会话未建立：HTTP {exc.response.status_code}；核对按量付费密钥及该密钥的模型权限。")
    except Exception as exc:
        sys.exit("未确认会话：" + type(exc).__name__)
