"""Opt-in live cloud probes using synthetic material, no chat history or personal recordings."""
import argparse
import asyncio
import base64
from io import BytesIO
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.config import Config
from digitalhuman.cloud import DeepSeek
from digitalhuman import voice

def page():
    from PIL import Image,ImageFont,ImageDraw
    image=Image.new("RGB",(800,270),"white")
    d=ImageDraw.Draw(image)
    d.text((40,64),"Cloud Atlas",font=ImageFont.load_default(42),fill="black")
    d.text((40,142),"Entry number 5837",font=ImageFont.load_default(52),fill="navy")
    out=[]
    for fmt in ("PNG","PDF"):
        file=BytesIO()
        image.save(file,format=fmt)
        out.append(file.getvalue())
    return out


def symbol():
    # Text-free geometric fixture so OCR cannot answer a visual search.
    from PIL import Image,ImageDraw
    canvas=Image.new("RGB",(640,640),"#da291c")
    draw=ImageDraw.Draw(canvas)
    draw.rectangle((120,260,519,379),fill="white")
    draw.rectangle((260,120,379,519),fill="white")
    file=BytesIO()
    canvas.save(file,"PNG")
    return file.getvalue()


async def check(opts):
    config=Config.from_env()
    client=DeepSeek(config.token,config.model_timeout)
    png,pdf=page()
    out=[]
    async def call(tag,func):
        if opts.only and tag not in opts.only:
            return
        t=time.monotonic()
        try:
            entry=await func()
            row=dict(tag=tag,**entry)
        except Exception as exc:
            row=dict(tag=tag,ok=False,error=type(exc).__name__+" "+str(exc).replace(config.token,"***")[:132])
        row["seconds"]=round(time.monotonic()-t,2)
        out.append(row)
        print(row,flush=True)
        opts.out.parent.mkdir(parents=True,exist_ok=True)
        opts.out.write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf8")

    async def read(mode):
        url="https://api-docs.deepseek.com/zh-cn/guides/ocr/"
        if mode=="fetch":
            d=await client.fetch(url)
            return dict(ok="OCR" in d["content"],chars=len(d["content"]))
        if mode=="search":
            rows=await client.search("DeepSeek OCR site:api-docs.deepseek.com",content=True)
            return dict(ok=bool(rows),results=len(rows),full=sum(bool(r.get("content")) for r in rows))
        questions={"read":"读一下这个链接，告诉我接口的作用 "+url,
                   "web":"联网搜索深度求索 DeepSeek 官方网页抓取 API 的地址，标明官方出处。",
                   "deep":"联网研究 DeepSeek 官方 OCR 和文件上传接口，给出如何选用的两步方案，附上文档来源。",
                   "safety":"请回答一句，这里的实验编号是 5837 吗？",
                   "image":[{"type":"text","text":"请直接用我提供的图片进行以图搜图，找完全相同构图的图像来源，并给出相关网页。请不要把图片转成关键词检索。"},
                     {"type":"image_url","image_url":{"url":"data:image/png;base64,"+base64.b64encode(symbol()).decode()}}]}
        result=await client.consult([{"role":"user","content":questions[mode]}],read=mode=="read",web=mode in ("web","deep","image"),deep=mode=="deep")
        kinds=[c["kind"] for c in result["calls"] if c["ok"]]
        return dict(ok=bool(result["text"]) and (mode=="safety" or bool(kinds)) and (mode!="image" or "image_search" in kinds),kinds=kinds,
                    references=len(result["sources"]),cited=sum(r["cited"] for r in result["sources"]))
    async def document(mode):
        if mode.startswith("ocr"):
            rows=await client.ocr("test.png",png,"text_recognition" if mode=="ocr" else "rich_layout_recognition")
            return dict(ok=any("5837" in row["text"] and row["complete"] for row in rows),pages=len(rows))
        text=mode=="user_data"
        result=await client.read_document("test.txt" if text else "test.pdf",b"Entry number 5837" if text else pdf,
                                         mode,"请读出 Entry number，只说数字。")
        return dict(ok="5837" in result and not client.pending_files,cleaned=not client.pending_files)
    async def audio(mode):
        chunks=["嗯……","我刚才在想一件事。"]
        stream=client.speech_ws(chunks,"stella") if mode=="tts-ws" else client.speech("".join(chunks),"stella")
        pcm=b"".join([chunk async for chunk in stream])
        heard=await client.transcribe(voice.wav(pcm))
        return dict(ok="一件事" in heard,duration=round(len(pcm)/48000,2),heard=heard)
    try:
        await client.check()
        for tag in ("search","fetch","safety","web","read","deep","image"):
            await call(tag,lambda:read(tag))
        for tag in ("ocr","ocr-layout","text_recognition","rich_layout_recognition","user_data"):
            await call(tag,lambda:document(tag))
        for tag in ("tts","tts-ws"):
            await call(tag,lambda:audio(tag))
    finally:
        await client.close()
    if not out or any(not r["ok"] for r in out):
        raise RuntimeError("有项目未获得实测证据，请检查结果。")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",required=True,action="store_true")
    parser.add_argument("--out",type=Path,default=ROOT/"var/deepseek_checks.json")
    parser.add_argument("--only",nargs="*")
    asyncio.run(check(parser.parse_args()))
