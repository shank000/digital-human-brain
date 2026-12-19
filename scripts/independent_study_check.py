"""Real cloud study with a private throwaway library. Does not open personal devices."""
import argparse
import asyncio
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman import study


async def run(out):
    with tempfile.TemporaryDirectory() as temp:
        cfg=replace(Config.from_env(),db=Path(temp)/"desk.db",test_controls=False)
        if not cfg.token:
            raise RuntimeError("请先配置 DeepSeek 凭据。")
        clock=[datetime(2026,12,14,15,0).timestamp()]
        b=Brain(cfg,lambda:clock[0])
        b.subscribe()
        results=[]
        try:
            desk=b.living.desk
            # Only the first decision is unconstrained. Later steps test real
            # source retrieval, submissions and reviews with prescribed subjects.
            for kind,topic in [("自主",""),("查资料","月相变化的原因"),("查资料","等高线疏密与坡度"),("练编程",""),("复习","")]:
                if kind!="自主":
                    async def choose(api,now):
                        due=b.store.rows("SELECT * FROM study_entry WHERE due<=? ORDER BY due,id LIMIT 1",now)
                        count=b.store.rows("SELECT id FROM study_entry WHERE kind='编程'")
                        return study.Plan(mode=kind,topic=topic),due[0] if due else None,len(count)
                    desk.choose=choose
                desk.begin(clock[0])
                await b.thinking
                book=desk.public()
                row=dict(mode=kind,activity=b.last_choice,total=book["total"],error=b.s["home"].get("study_error",""))
                if book["items"] and book["items"][0]["at"]==clock[0]:
                    row["note"]=book["items"][0]
                results.append(row)
                out.parent.mkdir(exist_ok=True,parents=True)
                out.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf8")
                print(kind,row["activity"],book["total"],row["error"],flush=True)
                clock[0]+=3600
            if any(r["error"] or r["mode"]!="自主" and "note" not in r for r in results):
                raise RuntimeError("有练习未完成，请检查具体结果。")
        finally:
            await b.model.api.close()
            b.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",required=True)
    parser.add_argument("--out",type=Path,required=True)
    asyncio.run(run(parser.parse_args().out))
