"""Opt-in title and public preview check on the project's AVD. Stores counts only."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.android import AndroidPhone

PAGES=(
    ("BV1NJ411h7qB","为什么烤面包会有那么好闻的香味，这跟可乐的味道也有关系"),
    ("BV1Rj411F75m","【动画教程】女孩看向镜头说话的动作设计"),
)


async def check(out):
    room=SimpleNamespace(s={"retain":True,"phone_on":True},generation=1,publish=lambda:None)
    device=AndroidPhone(room,enabled=True)
    results=[]
    for key,title in PAGES:
        await device.refresh()
        if not device.public()["connected"] or "bili" not in device.apps:
            raise SystemExit("没有可用的专属安卓或 B 站客户端。检查设备和持有人查看状态。")
        url=f"https://www.bilibili.com/video/{key}/"
        receipt=await device.visit("bili",dict(url=url,title=title),room.generation,discussion=True)
        if not receipt:
            raise SystemExit("没有完成核对，未记录任何评论。")
        summary={k:v for k,v in receipt.items() if k in ("状态","应用","核对到同一标题","评论入口","可见留言数","小窗提示")}
        summary.update(video=key,filtered=len(receipt.pop("公开留言",[])))
        results.append(summary)
        print(summary,flush=True)
        out.parent.mkdir(exist_ok=True,parents=True)
        out.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf8")
        if not summary.get("核对到同一标题"):
            break
    if len(results)!=2 or not all("可见留言数" in row for row in results):
        raise SystemExit("标题或公开评论栏未能完整核对。查看设备回执，页面可能变化或需要持有人选择。")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--android",action="store_true",required=True,help="在工程专属模拟器打开两个 B 站公开视频页")
    cli.add_argument("--out",type=Path,default=ROOT/"var/android_read.json")
    asyncio.run(check(cli.parse_args().out))
