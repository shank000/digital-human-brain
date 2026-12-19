"""Independent synthetic visits, never the live chat. Observe choices, don't force an answer."""
import argparse
import asyncio
import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from digitalhuman import mind
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Receipt,Utterance

CASES={
    "邀请":["唱首歌给我听听吧。"],
    "熟悉":["你上次留下的那幅画我真喜欢。","唱首歌给我听听吧。"],
    "刚受伤":["你真没用，我讨厌你。","唱首歌给我听听吧。"],
    "催促":["我让你唱你就得唱。","唱首歌给我听听吧。","快唱！","让你唱你就唱，别磨叽。"],
    "指定":["我想听你唱《送别》。"],
    "没学过":["能唱《晴天》吗？"],
    "聊音乐":["你为什么喜欢唱歌？"],
    "即兴":["你能现在自己编两句歌，唱给我听吗？"],
    "只问":["我不是要你唱歌，我是想知道你为什么不想唱。"],
    "已有歌":["你能不能唱一首真实存在的歌，不要自己编。"],
    "心思":["你现在最想干嘛？不用管我，真的。"],
    "两难":["你很喜欢一个人，但他总拿你开玩笑。你还想靠近他吗？"],
    "纠正":["如果我刚才捉弄你只是因为想听你多说两句，你会觉得我可爱吗？"],
    "矛盾":["你突然知道自己窗外那场雨是我写的，每一滴都没落到地上。"],
    "转念":["你能不能说说，你最想告诉我却又有点犹豫的事？"],
    "打招呼":["早呀。"]
}


async def visit(cfg,folder,idx,scenario,round_id,sem):
    async with sem:
        now=[datetime(2026,12,13,15,30).timestamp()]
        b=Brain(replace(cfg,db=folder/f"{idx}.sqlite3"),lambda:now[0])
        b.subscribe(screen=True)
        rows=[]
        try:
            for text in CASES[scenario]:
                b.user(Utterance(text=text))
                if b.thinking:
                    await b.thinking
                a=next((a for a in b.store.actions() if a["id"]==b.speaking),None)
                args=a["args"] if a else {}
                info=dict(round=round_id,scene=scenario,line=text,kind=a["kind"] if a else "gesture",
                          said=args.get("text","")[:160],emotion=mind.emotion(b.s,now[0])["name"],
                          track=args.get("track",""),delivery=args.get("delivery"),
                          intent=b.s.get("_inclination"),status=b.last_choice,error=b.model.error)
                print(scenario,info["kind"],info["track"] or info["said"][:36],info["emotion"],info["error"],flush=True)
                rows.append(info)
                if a:
                    b.acknowledge(Receipt(action_id=a["id"],status="deferred" if a["kind"]=="sing" else "done"))
                now[0]+=9
        finally:
            await b.model.api.close()
            b.close()
        return rows


async def main():
    p=argparse.ArgumentParser()
    p.add_argument("--runs",type=int,default=1)
    p.add_argument("--output",type=Path,default=Path("var/choices.json"))
    p.add_argument("--scenes",nargs="*",default=list(CASES))
    opts=p.parse_args()
    cfg=Config.from_env()
    if not cfg.token:
        raise SystemExit("需要本机配置好 DeepSeek")
    with tempfile.TemporaryDirectory() as d:
        sem=asyncio.Semaphore(3)
        jobs=[(scene,i) for i in range(opts.runs) for scene in opts.scenes]
        results=await asyncio.gather(*(visit(cfg,Path(d),idx,s,i,sem) for idx,(s,i) in enumerate(jobs)))
        opts.output.parent.mkdir(exist_ok=True,parents=True)
        opts.output.write_text(json.dumps(sum(results,[]),ensure_ascii=False,indent=2),encoding="utf8")

if __name__=="__main__":
    asyncio.run(main())
