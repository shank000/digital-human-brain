"""Run a public-interest reading and one possible follow-up in an empty room."""
import asyncio
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import tempfile
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman import phone
from digitalhuman.protocol import Receipt,Setting,Utterance


async def reading():
    with tempfile.TemporaryDirectory() as folder:
        now=[datetime(2026,12,13,9,25).timestamp()]
        b=Brain(replace(Config.from_env(),db=Path(folder)/"test.db",idle_seconds=1800),lambda:now[0])
        if not b.model.ready:
            raise RuntimeError("请先连接 DeepSeek")
        history=[]
        def done():
            if b.speaking:
                b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        try:
            # Leave the room empty while she reads. With a visitor, she can
            # legitimately start a conversation or a project before reaching for her phone.
            b.settings(Setting(routine_on=False))
            p=b.s["phone"]
            phone.wonder(p,"夜空","房间里的测试话题")
            for i in range(2):
                now[0]+=110 if i==0 else 7250
                start=time.monotonic()
                b.tick()
                if b.phase!="reading":
                    raise AssertionError((b.phase,b.last_choice))
                q=b.reading_topic
                await b.thinking
                elapsed=time.monotonic()-start
                thing=dict(query_term=q,elapsed_s=round(elapsed,2),attempts=p["attempts"],error=p["error"])
                history.append(thing)
                if p["error"]:
                    print(q,p["error"],flush=True)
                    break
                n=p["notes"][0]
                thing.update({k:n[k] for k in ("title","topic","url","take","question","focus","parent","studied")})
                assert not b.speaking
                now[0]+=32
                visitor=b.subscribe()
                assert not b.speaking
                b.user(Utterance(text="你刚才读到了什么？"))
                if b.thinking:
                    await b.thinking
                assert b.speaking and p["last_shared"]==n["id"]
                done()
                thing["shared"]=b.history()[-1]["text"]
                print(q,n["title"],thing["shared"],n["focus"],flush=True)
                if not n["focus"]:
                    break
                b.user(Utterance(text="这个话题我挺喜欢",modality="text"))
                if b.thinking:
                    await b.thinking
                done()
                b.unsubscribe(visitor)
                if b.model.error:
                    print(b.model.error)
                    break
            out=ROOT/"var"/"study_check.json"
            out.parent.mkdir(exist_ok=True)
            out.write_text(json.dumps(history,ensure_ascii=False,indent=2),encoding="utf-8")
        finally:
            b.close()
            await b.model.api.close()

if __name__=="__main__":
    asyncio.run(reading())
