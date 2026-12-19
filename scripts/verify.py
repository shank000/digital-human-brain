"""Exercise a live DeepSeek account with constructed scenarios and an isolated database."""
import argparse
import asyncio
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import json
import statistics
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import perception,voice
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.cognition import Cognition
from digitalhuman.protocol import Receipt, Utterance


async def verify(args):
    cfg=Config.from_env()
    model=Cognition(cfg)
    if not await model.check():
        await model.api.close()
        raise RuntimeError(model.error or "请配置 DeepSeek API Key")
    out=ROOT/"var"
    out.mkdir(exist_ok=True)
    result={"model":cfg.model,"dialogue":[],"speech":[]}
    try:
        with (tempfile.TemporaryDirectory() as folder,
              closing(Brain(replace(cfg,db=Path(folder)/"demo.db"),model=model)) as b):
            b.subscribe()
            async def turn(text):
                start=time.monotonic()
                b.user(Utterance(text=text))
                inference=b.thinking is not None
                if b.thinking:
                    await b.thinking
                elapsed=round(time.monotonic()-start,2)
                if model.error:
                    raise RuntimeError(model.error)
                snap=b.snapshot()
                last=snap["messages"][-1]
                speech=last["text"] if last["role"]=="assistant" else ""
                gesture=next((a["args"]["name"] for a in reversed(snap["actions"]) if a["kind"]=="gesture"),"")
                row=dict(input=text,answer=speech,gesture=gesture,emotion=snap["emotion"]["name"],
                         attention=snap["attention"],model_call=inference,source=last["source"],elapsed=elapsed)
                print(text,"→",speech,gesture,elapsed,flush=True)
                result["dialogue"].append(row)
                if b.speaking:
                    b.acknowledge(Receipt(action_id=b.speaking,status="done"))
                return row

            if args.chat:
                await turn("我叫齐安，喜欢喝乌龙茶，明天上午九点提醒我带伞。")
                await turn("把带伞的提醒改到下周三下午三点一刻。")
                wave=await turn("嗨，今天收到第一份录用通知了！能跟我挥挥手庆祝一下吗？")
                assert wave["gesture"]=="wave" and wave["model_call"]
                await turn("说起来有点矛盾，我也舍不得现在的同事。先听我说，别给我建议。")
                await turn("午休一起去散步这件小事，我以后应该会挺想念的。")
                await turn("嗯，我说完了。现在可以帮我想想怎么跟他们告别吗？")
                await turn("你刚才在想什么？")
                await turn("我明天要去试镜，第一次面对镜头有点紧张。")
                result["pending"]=[r["slot"] for r in b.concerns.pending()]
                b.reset_session()
                past=await turn("我跟同事午休时做什么来着，你还记得吗？")
                assert past["source"]=="memory" and "散步" in past["answer"]
                await turn("你还记得我的宠物叫什么名字吗？")
                await turn("我喜欢喝什么？")
                await turn("你知道我住在哪吗？")
                lat=[e["elapsed"] for e in result["dialogue"] if e["model_call"]]
                result["latency"]={"n":len(lat),"median":statistics.median(lat),"min":min(lat),"max":max(lat)}
                print(result["latency"])
            if args.speech:
                for speaker,line in [("stella","你好，我是数字人。窗外好像在下雨。"),("tide","明天下午三点提醒我浇花。")]:
                    start=time.monotonic()
                    chunks=[]
                    async for block in model.api.speech(line,speaker):
                        if not chunks:
                            first=time.monotonic()-start
                        chunks.append(block)
                    audio=voice.wav(b"".join(chunks))
                    elapsed=time.monotonic()-start
                    normalized,meta=perception.audio_input(audio)
                    heard=await model.api.transcribe(normalized)
                    result["speech"].append(dict(voice=speaker,text=line,heard=heard,first_pcm=round(first,3),
                        total=round(elapsed,3),chunks=len(chunks),duration=meta["seconds"]))
                    print(result["speech"][-1],flush=True)
                    if args.samples:
                        (out/(speaker+"-sample.wav")).write_bytes(audio)
            if args.vision:
                data=(ROOT/"web"/"assets"/"digitalhuman.png").read_bytes()
                scene=await perception.see(model.api,perception.image_input(data))
                result["vision"]=scene
                print("测试肖像",scene["summary"])
                assert scene["face_count"]>=1
        (out/"deepseek-verification.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    finally:
        await model.api.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description="使用专门的测试句和工程自有肖像验证 DeepSeek 接口，会产生 API 费用。")
    cli.add_argument("--chat",action="store_true")
    cli.add_argument("--speech",action="store_true")
    cli.add_argument("--vision",action="store_true")
    cli.add_argument("--samples",action="store_true",help="保留两个合成语音测试片段")
    asyncio.run(verify(cli.parse_args()))
