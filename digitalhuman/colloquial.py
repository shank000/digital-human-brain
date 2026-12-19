"""Anonymous response statistics used only to break ties between compatible rewrites."""
from functools import cache
import json
from pathlib import Path
import re

PATH=Path(__file__).with_name("colloquial.json")
END=re.compile(r"[吗么嘛呀啊呢啦呗哇呐噢哦哟吧哈诶欸哎嗯唉嘿嘞欸哒耶]+[。！!，…？?～~]*$")
QUESTION=re.compile(r"谁|为什么|怎么|干嘛|啥|几[点个]|什么|哪[里儿个]|怎样|会不会|有没有|要不要|能不能|是不是|[吗嘛呢？?]")
LEAD=re.compile(r"^(?:欸|诶|嗯|唉|哎|哇|哈|噢|哦|哟|啊|嘿|咦|哼|呃|嘶|啧|唔)")
WORDS=re.compile(r"[\u3400-\u9fffA-Za-z0-9]")
TOPIC=re.compile(r"解释|告诉我|仔细|分析|说详细|讲个|为什么|多说|展开|怎么做|请教|列举|说清楚|介绍|先生|总结|专业")


def context(line):
    if QUESTION.search(line):return "question"
    if re.search("哈哈|嘿嘿|好耶|笑死|厉害|[!！]",line):return "lively"
    if len(WORDS.findall(line))<=5:return "short"
    return "talk"


def features(line):
    size=len(WORDS.findall(line))
    return ("size"+str(sum(size>n for n in (4,9,18,36))),
            "end"+str(int(bool(END.search(line)))),
            "q"+str(int(bool(QUESTION.search(line)))),
            "start"+str(int(bool(LEAD.search(line)))),
            "pause"+str(min(3,len(re.findall(r"[，,.。…！!?？~～]+(?=.)",line)))))


@cache
def table():
    return json.loads(PATH.read_text("utf8"))["following"]


def rank(previous,answer):
    counts=table()[context(previous)]
    values=features(answer)
    # Do not reward or demand a particle. Use co-occurring, common patterns and
    # saturate the length term so shortness is never the goal of a dialogue.
    return sum(min(.25,counts.get(key,0)/counts["total"]) for key in values)


def prefer(text,options):
    if len(options)<2 or not text or TOPIC.search(text) or len(text)>80:
        return options
    # A stylistic decision may not turn a question into an answer or change a
    # refusal, a qualification, or the polarity of the original point.
    def meaning(s):
        return (bool(QUESTION.search(s)),bool(re.search("没|不|别|禁止|未|拒绝",s)),
                bool(re.search("可能|大概|好像|也许|估计|猜|说不准",s)))
    base=options[0]
    same=[o for o in options if meaning(o)==meaning(base) and .7<=len(o)/max(1,len(base))<=1.3]
    if len(same)<2:return options
    best=max(same,key=lambda v:rank(text,v))
    if rank(text,best)<=rank(text,base)+.12:return options
    return [best,*(o for o in options if o!=best)]
