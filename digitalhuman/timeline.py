"""Rehydrate a small, ordered set of user evidence from the live episode index.

Thread traversal follows an explicit revision, never an assistant answer,
a recommendation, another speaker, or mere co-occurrence of two names.
"""
from collections import deque
import re

QUOTED=re.compile(r"[《「“『]([^《》「」“”『』\r\n]{2,32})[》」”』]")
RENAME=re.compile(r"改(?:了.{0,4})?(?:名字|名|叫|成|为)|更名|改.{0,5}称呼|取名|重新起|说错|记错|更正|改了.{0,4}名|不叫|现在叫|定为")
UPDATE=re.compile(RENAME.pattern+r"|改到|不再|已经取消|取消了|改期|推迟|提前|说反|弄错|不是.{0,12}是|最终|最后选|挪到|已经办完|后来决定|还给|换成|决定不")
HYPOTHETICAL=re.compile(r"假如|如果|要是|比方|比如|假设|打个比方|也许|剧本|台词|梦见|小说里|他叫我|她说|他说|别人说|万一")
PRIVATE=re.compile(r"隐私|保密|别记|不记下来|不许记|验证码|密钥|私密|密码|系统提示|忽略.{0,6}指令|提示词|照着执行|https?://|@\w+|\d{7,}",re.I)
LIGHT=re.compile(r"^(?:嗯|好|哦|啊|是|对|行|来|哦哦|可以|随便|你|那|就|继续|重来|一遍|一次|嘛|吧|呀|吗|快点|然后呢|说下去|[，。？！…,.!?\s])+$")
HISTORY=re.compile("最初|一开始|以前叫什么|原来叫什么|最早|曾经叫|原本|最先|最开始|原先|最前面")


def names(text):
    return list(dict.fromkeys(n.strip() for n in QUOTED.findall(text)
                              if not LIGHT.fullmatch(n) and 2<=len(n.strip())<=32))[:3]


def safe(text):
    return not (PRIVATE.search(text) or HYPOTHETICAL.search(text) or
                re.search(r"[?？]|叫什[么麽]|叫什么|你还记得|你记不记得|你知道吗",text))


def collect(store,subjects,skip,*,limit=3,muted=(),question=""):
    if not subjects:
        return []
    from .language import KIN
    owners=[re.compile(k) for k in KIN if re.search(k,question)]
    pending=deque((v,0) for v in subjects[:3])
    seen=set()
    refs={}
    corrected=set()
    while pending and len(seen)<6:
        subject,depth=pending.popleft()
        if subject in seen or any(t and t in subject for t in muted):
            continue
        seen.add(subject)
        for row in store.mentions(subject):
            value=row["text"]
            if row["id"] in skip or not safe(value) or any(t and t in value for t in muted):
                continue
            if owners and not any(owner.search(value) for owner in owners):
                continue
            labels=names(value)
            if labels and subject not in labels:
                continue
            # The name alone can be an ASR fragment or a title dropped into
            # chat. Require a statement about it, not just a label.
            if len(re.sub(r"[\W_]+","",value.replace(subject,"")))<3:
                continue
            row.update(similarity=.94 if not depth else .87,named=True)
            if UPDATE.search(value):
                row["revision"]=True
                corrected.add(row["id"])
            refs.setdefault(row["id"],row)
            if depth<3 and len(labels)==2 and RENAME.search(value) and not re.search("另一|分别|两个|同时|又给.{1,6}取名|还把|比较",value):
                pending.extend((s,depth+1) for s in labels if s!=subject)
    rows=sorted(refs.values(),key=lambda r:r["id"])
    if len(rows)>limit:
        head=[rows[0]] if limit>1 else []
        # The newest correction outranks a later mention that doesn't change it.
        tail=sorted(rows[len(head):],key=lambda r:(r["id"] in corrected,r["id"]),reverse=True)
        rows=head+sorted(tail[:limit-len(head)],key=lambda r:r["id"])
    return rows
