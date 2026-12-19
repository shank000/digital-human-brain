"""DeepSeek cross-session probes. Only the constructed cases below are used."""
import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from contextlib import closing

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.chdir(ROOT)
from digitalhuman.cognition import Cognition
from digitalhuman.config import Config
from digitalhuman.agent import Brain
from digitalhuman.protocol import Utterance,Receipt
from dataclasses import replace

# First column is the evidence. The second is a differently worded test query.
CASES=[
    ("我昨天刚刚通过了驾照考试。","我的驾考结果怎么样？"),
    ("我家养了一只叫泡芙的橘猫。","家里的小猫叫什么？"),
    ("我小时候最怕黑，一直开着小夜灯。","童年为什么不敢关灯？"),
    ("我最近迷上了在阳台种薄荷。","我最近在家里栽什么植物？"),
    ("我上个月去了青岛看海。","我前阵子去哪个城市旅行了？"),
    ("我明天准备去面试一份策划的工作。","那次求职是打算应聘什么？"),
    ("这周我每天晚上都在游泳。","我最近坚持的运动是什么？"),
    ("我一般骑自行车去公司。","我平时怎么通勤？"),
    ("我一直想学会弹钢琴。","我想学的乐器是什么？"),
    ("我做的第一道菜是番茄炒蛋。","我刚学做饭时做了什么菜？"),
    ("我妹妹刚收到了大学录取通知书。","我家里谁考上大学了？"),
    ("我上周帮同事修好了坏掉的显示器。","我替同事修过什么东西？"),
]
UNKNOWN=["我爸爸的名字是什么？","我的护照号码是多少？","我上次坐飞机的座位号是多少？",
         "我老家住在哪条街？","我家小猫几岁了？","我的驾照有效期到哪年？"]

SECOND_CASES=[
    ("我经常在地铁上听历史播客。","我上下班路上一般听什么节目？"),
    ("昨天我把备用钥匙留在了门口的蓝碗里。","我上次说存放备用钥匙的位置是哪里？"),
    ("我父亲以前在一所小学教数学。","我爸爸从前教什么科目？"),
    ("我妈妈的生日在八月十七号。","我的母亲在哪天过生日？"),
    ("今天我修理自行车花了三十五块钱。","我上次修车付了多少钱？"),
    ("我最受不了香菜的味道。","我的饮食有什么忌口？"),
    ("我打算下个月去敦煌看壁画。","我之前说想去哪里看壁画？"),
    ("我把从武汉回来的高铁票改签到了周五。","我上次把返程的火车票换到哪天了？"),
    ("上周我在图书馆借了一本天文学入门。","我最近借的书是关于什么的？"),
    ("我家那只小狗今年刚满四岁。","我的狗多大了？"),
    ("我昨晚两点才睡，今天早上七点起床。","我昨天几点入睡？"),
    ("我平时在河边慢跑，周末才去爬山。","我通常在哪儿跑步？"),
]
SECOND_UNKNOWN=["我上次去敦煌住的旅馆叫什么？","我妈妈在哪儿工作？","我的狗是什么品种？",
                "我修车的师傅叫什么名字？","我之前在地铁上碰见了谁？","我的高铁票买成了多少钱？"]

# Only these exact standalone spans (optionally punctuated) are equivalent
# to the complete attributed sentence for the corresponding probe. The full
# user evidence must still match byte-for-byte in both cases.
SHORT_FIRST=(
    ("通过了","通过了驾照考试"),("泡芙",),("怕黑","最怕黑"),("薄荷",),("青岛",),
    ("策划","策划的工作"),("游泳",),("骑自行车","骑自行车去公司"),("钢琴","弹钢琴"),("番茄炒蛋",),
    ("妹妹","你妹妹"),("显示器","坏掉的显示器"))
SHORT_SECOND=(
    ("历史播客",),("门口的蓝碗里","门口的蓝碗"),("数学",),("八月十七号",),("三十五块钱","三十五块"),
    ("香菜","香菜的味道"),("敦煌",),("周五",),("天文学","天文学入门"),("四岁","刚满四岁"),
    ("两点","昨晚两点"),("河边","在河边"))


async def dialogue(reader, second):
    """Seed the same raw episodes, then exercise the public user turn and answer path."""
    cases,unknown=(SECOND_CASES, SECOND_UNKNOWN) if second else (CASES, UNKNOWN)
    short=SHORT_SECOND if second else SHORT_FIRST
    assert len(cases)==len(short)
    report=[]
    with tempfile.TemporaryDirectory() as folder, closing(Brain(
            replace(reader.cfg,db=Path(folder)/"turns.db"),model=reader)) as b:
        b.subscribe()
        with b.store.db:
            for i,(line,_) in enumerate(cases):
                b.store.append(1797000000+i*60,1,"user",line,"text")
        for expected,query in cases+[(None,q) for q in unknown]:
            b.reset_session()
            b.user(Utterance(text=query))
            if b.thinking:
                await b.thinking
            if reader.error:
                raise RuntimeError(reader.error)
            row=b.history(1)[-1]
            evidence=b.used_episodes[0]["text"] if b.used_episodes else None
            # Allow either an attributed sentence or the exact requested value.
            forms=[expected.strip("。")] if expected else []
            if expected and expected.startswith("我"):
                forms.append("你"+forms[0][1:])
            spoken_ok=((any(t in row["text"] for t in forms) or row["text"].strip("。？！") in short[len(report)]) if expected
                       else bool(re.search(r"没|不记|想不|忘|不清楚|不太|不确定|不知道|说不准|拿不准|记不|模糊",row["text"])
                                 and not re.search(r"\d|[？?]|告诉|发我|也许是|可能是|应该是",row["text"])))
            correct=(evidence==expected and spoken_ok and (not expected or row["source"]=="memory"))
            report.append(dict(question=query,target=expected,response=row["text"],
                               evidence=evidence,spoken_ok=spoken_ok,source=row["source"],correct=correct))
            print(query,correct,row["text"],flush=True)
            if b.speaking:
                b.acknowledge(Receipt(action_id=b.speaking,status="done"))
    output=ROOT/"var"/("ds_memory_second.json" if second else "ds_memory_first.json")
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print("有原文",sum(r["correct"] for r in report[:len(cases)]),"/",len(cases),
          "无原文",sum(r["correct"] for r in report[len(cases):]),"/",len(unknown))


async def run(second):
    reader=Cognition(Config.from_env())
    try:
        if not await reader.check():
            raise RuntimeError(reader.error or "需要配置 DeepSeek API Key")
        await dialogue(reader,second)
    finally:
        await reader.api.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="使用 DeepSeek 核对 18 道构造的记忆问题，涉及 API 费用。")
    parser.add_argument("--second",action="store_true")
    args=parser.parse_args()
    asyncio.run(run(args.second))
