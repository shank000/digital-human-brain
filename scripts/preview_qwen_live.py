"""One bounded Qwen 4.0 listening sample: text only in, local audio out."""
import asyncio
from array import array
import base64
import getpass
import json
import os
import sys
import time
import uuid
import winsound
import tempfile
import wave
import re
import numpy as np
from pathlib import Path
from contextlib import suppress

from probe_qwen_live import settings
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

def synthetic_input():
    path = Path(tempfile.gettempdir()) / "digitalhuman-voice-diagnostic-20261215-0848" / "utterance.wav"
    if not path.is_file():
        raise ValueError("找不到上一轮测试使用的合成试句，未连接计费。")
    with wave.open(str(path),"rb") as wav:
        rate = wav.getframerate()
        if wav.getsampwidth() != 2 or not 8000 <= rate <= 96000 or wav.getnchannels() not in (1,2):
            raise ValueError("合成试句不是支持的 PCM 格式，未连接计费。")
        raw = np.frombuffer(wav.readframes(min(wav.getnframes(),8*rate)),dtype="<i2")
        x = raw.reshape(-1,wav.getnchannels()).mean(axis=1)
    if len(x)<rate//4 or np.max(np.abs(x))<100:
        raise ValueError("合成试句没有有效声音，未连接计费。")
    y = np.interp(np.arange(int(len(x)*16000/rate))*rate/16000, np.arange(len(x)), x)
    return y.astype("<i2").tobytes() + bytes(32000*2)


async def sample(key):
    url, session = settings()
    session["instructions"] = "This is a voice audition. After the input ends, give a natural spoken Mandarin reply lasting about 10 to 12 seconds, in three or four short sentences. Use a warm friend's tone, a brief natural pause, and subtle changes of emphasis. Respond yourself to the input, do not delegate, and do not mention this test."
    clip = synthetic_input()
    samples = bytearray()
    async with asyncio.timeout(35):
        async with connect(url, additional_headers={"Authorization": "Bearer " + key},
                           open_timeout=6, close_timeout=1, max_size=1048576) as ws:
            async def send(kind, **fields):
                await ws.send(json.dumps({"type": kind, "event_id": uuid.uuid4().hex, **fields}))

            sender = None
            try:
                await send("session.update", session=session)
                while True:
                    event = json.loads(await ws.recv())
                    kind = event.get("type")
                    if kind == "session.updated":
                        received = event.get("session") or {}
                        if received.get("model") != session["model"] or (received.get("turn_detection") or {}).get("type") != "duplex":
                            raise ValueError("未确认 Audio 4.0 原生 duplex，已停止试听。")
                        break
                    if kind in {"error", "session.closed"}:
                        raise ValueError("语音服务未接受试听会话。")
                async def feed():
                    start = time.monotonic()
                    for offset in range(0,len(clip),640):
                        await asyncio.sleep(max(0, start + offset/32000 - time.monotonic()))
                        await send("session.input_audio.append",
                                   audio=base64.b64encode(clip[offset:offset+640]).decode("ascii"))
                sender = asyncio.create_task(feed())
                quiet = 0
                began = False
                deadline = time.monotonic() + len(clip)/32000 + 16
                while time.monotonic() < deadline and len(samples) < 48000 * 14:
                    try:
                        event = json.loads(await asyncio.wait_for(ws.recv(), min(3.0, max(.01, deadline-time.monotonic()))))
                    except TimeoutError:
                        if began:
                            break
                        continue
                    kind = event.get("type")
                    if kind == "session.output_audio.delta":
                        pcm = base64.b64decode(event["delta"], validate=True)
                        if not pcm or len(pcm) % 2:
                            continue
                        frame = array("h", pcm)
                        is_loud = max(map(abs, frame), default=0) >= 240
                        if is_loud:
                            began = True
                            quiet = 0
                        elif began:
                            quiet += len(pcm)
                        if began:
                            samples.extend(pcm)
                        if quiet >= 48000 * 2.5:
                            break
                    elif kind == "session.delegation.created":
                        break
                    elif kind == "error":
                        code=re.sub(r"[^a-zA-Z0-9_-]", "", str((event.get("error") or {}).get("code","")))[:60]
                        raise ValueError("语音服务拒绝试听：" + (code or "未返回错误码"))
                    elif kind == "session.closed":
                        break
            finally:
                if sender is not None:
                    sender.cancel()
                    with suppress(asyncio.CancelledError):
                        await sender
                try:
                    await send("session.close")
                    async with asyncio.timeout(1):
                        while json.loads(await ws.recv()).get("type") != "session.closed":
                            pass
                except Exception:
                    pass
    return bytes(samples[:48000 * 14])


def main():
    import io
    import wave
    key = os.getenv("DIGITALHUMAN_QWEN_LIVE_KEY", "").strip()
    print("合成试句试听（音频输入）。不使用麦克风、不保存密钥。若无免费额度，会话按时长收费。")
    key = key or getpass.getpass("输入刚才通过验证的按量 Key；不想试听可直接回车：").strip()
    if not key or key.startswith("sk-sp-"):
        return
    try:
        pcm = asyncio.run(sample(key))
    except InvalidStatus as e:
        print("试听会话未建立：HTTP", e.response.status_code)
        return
    except ValueError as e:
        print(e)
        return
    except Exception as e:
        print("未完成试听：", type(e).__name__)
        return
    if not pcm:
        print("服务未返回可试听的声音，连接已关闭，没有自动重试。")
        return
    wav = io.BytesIO()
    with wave.open(wav,"wb") as f:
        f.setparams((1,2,24000,0,"NONE","not compressed"))
        f.writeframes(pcm)
    print(f"收到约 {len(pcm)/48000:.1f} 秒语音，云端已断开。")
    input("准备好后按回车播放；也可以关掉窗口。")
    winsound.PlaySound(wav.getvalue(), winsound.SND_MEMORY)
    print("试听结束。")


if __name__ == "__main__":
    main()
