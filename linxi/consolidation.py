"""Free, local cross-reading practice. References disappear along with their source.

A question and a second query with surrounding words compete to find the same
concept on another platform. A successful lookup is evidence for a retrieval
technique only. It does not certify a fact or count as a closed-book pass.
"""
from collections import Counter,defaultdict,deque
import math
import re

from rapidfuzz import fuzz

from . import phone,trends


def normalized(s):
    return re.sub(r"[\W_]+","",s.casefold())


def reprint(left,right):
    a,b=normalized(left["quote"]),normalized(right["quote"])
    return (not a or not b or left["app"]==right["app"] or left["url"]==right["url"]
            or normalized(left["title"])==normalized(right["title"])
            or a in b or b in a or fuzz.ratio(a,b,score_cutoff=84)>=84)


class CrossReading:
    """Disposable pointers, counters and scores only. No separate memory database."""
    def __init__(self):
        self.queue=deque()
        self.outcomes={}
        self.scores=defaultdict(Counter)
        self.counts=Counter()

    def reset(self,index):
        self.__init__()
        self.queue.extend(sorted((ref for ref,n in index.notes.items() if n.labels),
                                 key=lambda r:(index.notes[r].at,r)))

    def prefer_context(self,topic):
        tally=self.scores.get(topic,{})
        return tally.get("context",0)>=tally.get("question",0)+2

    def choose(self,topic):
        # A well-supported local preference wins. For a sparse new topic,
        # pool earlier results only after gains in multiple different topics.
        if self.prefer_context(topic):return True
        tally=self.scores.get(topic,{})
        if tally.get("question",0)>=tally.get("context",0)+2:return False
        gains=[x["context"]-x["question"] for x in self.scores.values()]
        return sum(x>0 for x in gains)>=2 and sum(gains)>0

    def practice(self,index,find,now):
        if not self.queue:return
        ref=self.queue[0]
        if index.notes[ref].at>now:return
        self.queue.popleft()
        note=find(ref)
        from .discovery import keywords,study_source,PRIVATE
        if not note or not study_source(note):return
        target=note.get("focus","")
        question=note.get("question","")
        if (not re.fullmatch(r"[\u4e00-\u9fff]{2,6}",target) or target not in question
                or target not in note["quote"] or PRIVATE.search(question)
                or phone.UNSAFE.search(question) or trends.RISK.search(question)):return
        # Both candidate searches run before the target is used for grading.
        # No title, URL, authored insight or comments in the query.
        mask=lambda s:keywords(s.replace(target," ___ "))
        query=mask(question)
        context=query|mask(note["quote"])
        if len(context)<2:return
        candidates={}

        def try_query(terms):
            score=Counter()
            for t in sorted(terms):
                refs=index.terms.get(t)
                if not refs:continue
                weight=1+math.log((1+len(index.notes))/(1+len(refs)))
                for peer in refs:
                    if peer!=ref:score[peer]+=weight
            ranked=[]
            for peer,value in score.items():
                row=index.notes[peer]
                if row.at>now or len(row.words&terms)<2 or not row.evidence&terms:continue
                ranked.append((value+2*(row.topic==note["topic"]),row.at,peer))
            for _,_,peer in sorted(ranked,reverse=True)[:12]:
                if peer not in candidates:
                    other=find(peer)
                    candidates[peer]=other if other and not reprint(note,other) and study_source(other) else None
                if candidates[peer]:return peer
            return ""

        topic=note["topic"]
        comparable=len(query)>=2
        context_first=not comparable or self.choose(topic)
        direct=try_query(query) if comparable else ""
        richer=try_query(context)
        def check(peer):
            return bool(peer and target in candidates[peer]["quote"])
        a,b=check(direct),check(richer)
        first,second=(richer,direct) if context_first else (direct,richer)
        hit=check(first)
        linked=first if hit else second if check(second) else ""
        self.outcomes[ref]=linked
        self.counts.update(checked=1,first=int(hit),linked=int(bool(linked)),
                           retry=int(bool(linked) and not hit),adapted=int(comparable and context_first))
        if comparable:self.scores[topic].update(question=int(a),context=int(b))

    def public(self):
        topics=sorted(t for t in self.scores if self.prefer_context(t))
        return dict(pending=len(self.queue),topics=topics,**{k:self.counts[k] for k in
                    ("checked","first","linked","retry","adapted")})
