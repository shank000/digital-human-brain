"""One cloud ASR provider shared by microphone, Android and Weixin voice messages.

Codec conversion and signal detection are local. Neither audio nor device
identifiers are in the character's long-term memory.
"""
import asyncio
from io import BytesIO
import time

from . import hearing, perception, voice
from .cloud import CloudError


def decode_voice(data,codec=0,rate=0):
    if not data or len(data)>8*1024*1024:
        raise ValueError("语音为空或超过 8 MB。")
    if data.startswith((b"\x02#!SILK_V3",b"#!SILK_V3")) or codec==6:
        if not data.startswith((b"\x02#!SILK_V3",b"#!SILK_V3")):
            raise ValueError("微信语音头不完整。")
        # Validate packet sizes and cap time before handing bytes to the codec.
        i=10 if data[0]==2 else 9
        duration=0
        while i+2<=len(data):
            n=int.from_bytes(data[i:i+2],"little")
            i+=2
            if n==65535 and i==len(data):
                break
            if n>1500 or n==0 or i+n>len(data):
                raise ValueError("微信语音数据不完整，无法解码。")
            i+=n
            duration+=20
            if duration>60000:
                raise ValueError("微信语音请控制在 60 秒内。")
        if i!=len(data) or not duration:
            raise ValueError("微信语音缺少完整的声音片段。")
        try:
            import pysilk
            output=BytesIO()
            pysilk.decode(BytesIO(data),output,16000)
        except ImportError as exc:
            raise ValueError("微信语音解码器未安装，请更新 requirements.txt。") from exc
        except Exception as exc:
            raise ValueError("无法解码微信语音，请重发一条短语音。") from exc
        data=output.getvalue()
        rate=16000
        codec=1
    if codec==1:
        if rate not in (8000,12000,16000,24000,32000,44100,48000) or len(data)%2:
            raise ValueError("原始语音的采样参数不受支持。")
        return voice.wav(data,rate)
    return data


class CloudRecognizer:
    name="DeepSeek ASR"

    def __init__(self,brain):
        self.brain=brain
        self.last={}
        self.calls=0

    def info(self):
        return dict(name=self.name,configured=self.brain.model.ready,processed=self.calls,
                    last=self.last,sources=["网页麦克风","安卓语音","微信语音"])

    async def recognize(self,data,*,source="网页麦克风",mode="continuous",codec=0,rate=0):
        t=time.monotonic()
        self.calls+=1
        try:
            data=await asyncio.to_thread(decode_voice,data,codec,rate)
            raw=mode=="file"
            prepared=await asyncio.to_thread(perception.audio_input,data,not raw,
                                             60 if source=="微信语音" else 40)
            if raw:
                result={**prepared[1],"text":await self.brain.model.api.transcribe(prepared[0])}
            else:
                result=await hearing.hear(self.brain.model.api,prepared,mode)
            self.last=dict(source=source,kind=result.get("kind","speech"),
                           elapsed_ms=round((time.monotonic()-t)*1000),seconds=result.get("seconds",0))
            return result
        except (CloudError,ValueError) as exc:
            self.last=dict(source=source,kind="error",message=str(exc))
            if isinstance(exc,ValueError):
                raise CloudError(str(exc),422) from exc
            raise
        except (OSError,RuntimeError,ImportError) as exc:
            self.last=dict(source=source,kind="error",message="请检查音频解码依赖。")
            raise CloudError("语音处理失败，请检查音频解码依赖。",503) from exc
