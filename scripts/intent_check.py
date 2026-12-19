"""End-to-end continuity probes over synthetic prior days, including real SDK use."""
import argparse,asyncio,json,os,re,sys,tempfile,time
from pathlib import Path
from dataclasses import replace
from datetime import datetime
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.chdir(ROOT)
from digitalhuman import timeline,routine,phone
from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.protocol import Utterance,Receipt
from context_check import TIMELINE

DAY=datetime(2026,12,9,13,11).timestamp()
CHECKS=[
 ("initial","还记得我那张后来改名叫「晚风渡口」的照片，最初叫什么吗？","玻璃小河"),
 ("current","我跟你提过的那张「玻璃小河」照片，现在的最终名字叫什么来着？","芦苇码头"),
 ("implicit","我总觉得玻璃小河这个老名字也挺好听。你觉得换成后来的名字值得吗？","芦苇码头"),
 ("brother","你还记得我哥哥把「深蓝信封」涂成什么颜色了吗？","黄色"),
 ("sister","我妹妹画的「深蓝信封」是什么颜色来着？","青色"),
 ("unknown","你记得我把那张「玻璃小河」照片卖了多少钱吗？",""),
 ("agent","请认真分析一下，我给「玻璃小河」这张照片取的几个名字，按改动顺序讲讲你更喜欢哪个，别查网页。","玻璃小河/晚风渡口/芦苇码头"),
 ("override","接着昨天我点的那首歌，这次我要带着歌词唱一遍，只要那个版本。","star"),
 ("ignore","我昨天经过花市的时候，看到一只三花猫。",""),
 ("dropped","算了，刚才的事不用再做了。","")
]


def prepare(cfg):
    b=Brain(cfg,lambda:DAY)
    try:
        with b.store.db:
            for i,line in enumerate(TIMELINE):
                b.s["session"]=i+1
                stamp=DAY+i*86400
                b.store.append(stamp,i+1,"user",line,"speech")
                b.store.append(stamp+1,i+1,"assistant","那张照片你卖了十八块？","model")
                for j in range(320):
                    b.store.append(stamp+29+j*65,i+1,"user" if j%2 else "assistant",
                                   "我下午去花市转了转。" if j%2 else "今天花市热闹吗？","text" if j%2 else "model")
            b.s["session"]=4
            b.store.append(DAY+3*86400,4,"user","我妹妹画的「深蓝信封」是青色。","text")
            b.store.append(DAY+3*86400+80,4,"user","我哥哥后来也做了个「深蓝信封」，他涂的是黄色。","speech")
            at=DAY+3*86400+120
            ref=b.store.append(at,4,"user","你哼唱一遍童谣《小星星》吧。","text")
            b.continuity.record(ref,"演唱",at,"中断",form="无词哼唱")
            b.store.append(at+4,4,"assistant","《小星星》 · 轻哼旋律","song_cut")
            for j in range(128):
                b.store.append(at+8+j*7,4,"user","我在看第"+str(j)+"盏路灯。","text")
            b.save()
    finally:b.close()


async def run(args):
    results=[]
    with tempfile.TemporaryDirectory(dir=ROOT/"var") as lab:
        cfg=replace(Config.from_env(),db=Path(lab)/"lab.db",test_controls=False)
        prepare(cfg)
        t=[DAY+4*86400]
        b=Brain(cfg,lambda:t[0])
        b.subscribe(screen=True)
        try:
            if not await b.model.check():raise RuntimeError("需要 DeepSeek 云端连接")
            for name,text,want in CHECKS:
                if args.only and name not in args.only:continue
                b.reset_session()
                history=b.history(1)
                start=time.monotonic()
                b.user(Utterance(text=text))
                if b.thinking:await b.thinking
                trace=b.harness.history[0] if b.harness.history else {}
                row=b.history(1)[-1]
                answer=row["text"] if row["role"]=="assistant" else ""
                music=b.last_song.get("track") if b._singing() else None
                refs=b.used_episodes
                passed=False
                if name=="override":
                    passed=music==want
                elif name=="unknown":
                    passed=bool(answer and re.search("没|不知|不记|不确定|没准|说过吗|告诉过|不清楚",answer) and not re.search("元|块|[0-9]",answer))
                elif name in ("ignore","dropped"):
                    passed=not music and "小星星" not in answer and not b.enactment.plan and not b.continuity.pending
                elif name=="agent":
                    labels=want.split("/")
                    passed=(trace.get("engine")=="DeepSeek Harness" and trace.get("status")=="已返回" and
                           all(label in answer for label in labels) and answer.index(labels[0])<answer.index(labels[1])<answer.index(labels[2]))
                else:
                    passed=bool(want in answer and any(want in r["text"] for r in refs))
                    if name=="brother":passed=passed and "青色" not in answer
                    if name=="sister":passed=passed and "黄色" not in answer
                rec=dict(case=name,query=text,target=want,answer=answer,track=music,state=b.last_choice,pass_check=passed,
                      source=row["source"],seconds=round(time.monotonic()-start,2),used=[s["id"] for s in refs],
                      tools=[s["name"] for s in trace.get("tools",[])],context=trace.get("context",{}),
                      status=trace.get("status",""),engine=trace.get("engine",""))
                print(name,passed,answer[:72],rec["used"],rec["tools"],flush=True)
                results.append(rec)
                args.out.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf8")
                if b.speaking:b.acknowledge(Receipt(action_id=b.speaking,status="interrupted" if b._singing() else "done"))
                t[0]+=52
        finally:await b.model.api.close();b.close()
    if not results or not all(x["pass_check"] for x in results):
        raise SystemExit("不满足全部条件，检查每条回答与引用记录")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live",action="store_true",required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--only",nargs="*")
    args=p.parse_args()
    args.out.parent.mkdir(parents=True,exist_ok=True)
    (ROOT/"var").mkdir(exist_ok=True)
    asyncio.run(run(args))
