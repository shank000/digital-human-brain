"""Host-side conversation recall under distractors. Synthetic data, no personal DB."""
import argparse
import json
import math
from pathlib import Path
import random
import sqlite3
import statistics
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.store import Store,terms
from digitalhuman.semantic import Recall


# Each series has a unique original and a non-adjacent update. The wanted
# evidence is the user's last revision, not the most similar assistant echo.
SERIES=[
 ("我把外公留下的唱片叫作「松针小路」。","我给「松针小路」改了个名字，现在叫「巷尾唱片」。","我想把「松针小路」带给你听。"),
 ("我画的展板准备放在「北屋画架」。","我把展板从「北屋画架」挪到了「东墙窗边」。","你还记得「北屋画架」上的展板吗？"),
 ("我明天就要参加「榆树小场」的面试了。","我把「榆树小场」的面试取消了，已经不准备去了。","又说到「榆树小场」了。"),
 ("我还打算把手绘的鲸鱼取名叫「蓝边信封」。","「蓝边信封」我后来改成了「等潮的鲸鱼」。","「蓝边信封」那件作品还在我柜子里。"),
 ("我打算给「邮差计划」选石青色来画封面。","我更正一下，「邮差计划」的封面最终定成了珊瑚橙。","你还记得我给「邮差计划」挑的颜色吗？"),
 ("我把「米白录音笔」留给了表姐保管。","我后来才发现说反了，「米白录音笔」一直在表弟那儿。","昨天又用上「米白录音笔」了。"),
 ("我想试着在「小满茶社」办个独奏会。","「小满茶社」的独奏会已经办完了，我登台的时候一点都不紧张。","我想聊聊「小满茶社」那个独奏会。"),
 ("我给「冬青画册」找的装帧师是阿岳。","我说错了，给「冬青画册」装帧的是阿湛。","说起「冬青画册」，当时谁给我装帧？"),
]
TIMELINE=[
 "我给第一张照片起名叫「玻璃小河」。",
 "后来我把「玻璃小河」改名叫「晚风渡口」。",
 "我最后又给「晚风渡口」改了名，定为「芦苇码头」。"
]
NEGATIVE=[
 "我把「海棠折页」改成什么名字了？","说起「冬青邮筒」，你还记得吗？","我上次提到「半颗砂糖」了吗？",
 "你以前知道「停云茶社」是什么店吗？","桌上又出现了「白瓷钟摆」。"
]
QUERIES=[r[2] for r in SERIES]+NEGATIVE+["今天怎么样","好好好","嗯","怎么不接着往下了","你怎么又问这个","好困啊","你觉得我怎么看","明天我要出门","你重来一遍","你刚才说什么来着"]
START=1780000000


def seed(store,count,seed=1091):
    rng=random.Random(seed)
    users=["我今天回去在{}转了好久。","我给{}的花浇了水。","我明天要去{}，又不知道该挑什么颜色。","我上次说过的那件事在{}办完了。",
           "我还想给{}的朋友做个小玩意儿。","我把{}的票改到了周五。","我后来想明白了，还是{}好看。","我遇到一个人，他说{}的画不错。",
           "我给{}寄的明信片今天刚到。","我上回买的{}咖啡喝完了。","我喜欢在{}画画。","去了{}以后我更爱听歌了。",
           "我没忘记{}的那个下午。","我在{}又想起你了。","我打算去{}看展板。","我刚才在{}吃饭。"]
    places=["桥边","花市","博物馆","黄昏","红砖房","水塔底下","河岸","书店","老街","稻田","湖边","草场","集市","清晨","钟楼","门口"]
    responses=["你今天过得怎么样？","我想再听一遍。","我挺想知道后来呢？","我也喜欢那个画面。","我再想想。","你刚才说的那首歌呢？"]
    events={}
    for j,(old,new,_) in enumerate(SERIES):
        events[9+7*j]=dict(key="a"+str(j),text=old)
        events[count//2+3+9*j]=dict(key="b"+str(j),text=new)
    for j,line in enumerate(TIMELINE):
        events[78+j*count//3]=dict(key="t"+str(j),text=line)
    events[110]=dict(key="sensitive",text="这件事要保密，千万别记住「海棠折页」改成「藏好它」。")
    events[115]=dict(key="private",text="我给「冬青邮筒」涂了栗色。",source="wechat")
    events[count-90]=dict(key="hide",text="我把「半颗砂糖」放在书桌旁。")
    keys={}
    begin=time.perf_counter()
    for start in range(0,count,2000):
        with store.db:
            for i in range(start,min(start+2000,count)):
                moment=START+9*i
                session=i//100+1
                if i in events:
                    item=events[i]
                    ref=store.append(moment,session,"user",item["text"],item.get("source","text"))
                    keys[item["key"]]=ref
                    if item["key"]=="hide":
                        store.hide_exchange(ref)
                elif i%2:
                    line=rng.choice(users).format(rng.choice(places))
                    store.append(moment,session,"user",line,"text" if i%3 else "speech")
                else:
                    store.append(moment,session,"assistant",rng.choice(responses),"model")
    return keys,round(time.perf_counter()-begin,2)


def p95(ms):
    return sorted(ms)[math.ceil(.95*len(ms))-1]


def evaluate(n,rounds):
    with tempfile.TemporaryDirectory(dir=ROOT/"var") as lab:
        path=Path(lab)/"synthetic.db"
        db=Store(path)
        try:
            keys,elapsed=seed(db,n)
            db.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            db.close()
        start=time.monotonic()
        db=Store(path)
        load_ms=(time.monotonic()-start)*1000
        try:
            recall=Recall(db)
            run=lambda q:recall.search(q,n//100+3,set(),limit=3)
            def picked(q):
                return [x["id"] for x in run(q)]
            answers=[picked(q) for _,_,q in SERIES]
            fresh=sum(keys[f"b{i}"] in row for i,row in enumerate(answers))
            paired=sum(keys[f"a{i}"] in row and keys[f"b{i}"] in row for i,row in enumerate(answers))
            polluted=sum(bool(picked(q)) for q in NEGATIVE)
            chain=picked("我给「玻璃小河」那张照片加上了日期。")
            samples={}
            for q in QUERIES:
                times=[]
                for _ in range(rounds):
                    start=time.perf_counter_ns()
                    run(q)
                    times.append((time.perf_counter_ns()-start)*1e-6)
                samples[q]=round(statistics.median(times),3)
            ms=list(samples.values())
            facts=dict(size=n,db_mib=round(path.stat().st_size/1024**2,2),seed=1091,sqlite=sqlite3.sqlite_version,
                indexed=db.indexed,write_seconds=elapsed,start_ms=round(load_ms,1),rounds=rounds,queries=len(ms),
                median_ms=round(statistics.median(ms),3),p95_ms=p95(ms),worst_ms=max(ms),fresh=fresh,paired=paired,
                series=len(SERIES),spurious=polluted,negatives=len(NEGATIVE),
                multi_hop=keys["t2"] in chain,answers=answers,chain=chain,timings=samples)
            return facts
        finally:
            db.close()


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--count",type=int,default=100000)
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--rounds",type=int,default=3)
    args=ap.parse_args()
    if not 1000<=args.count<=1000000 or not 1<=args.rounds<=20:ap.error("测试规模超出范围")
    (ROOT/"var").mkdir(exist_ok=True)
    data=evaluate(args.count,args.rounds)
    args.out.parent.mkdir(exist_ok=True,parents=True)
    args.out.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps({k:v for k,v in data.items() if k not in ("answers","chain","timings")},ensure_ascii=False))
