"""Search active evidence without any local inference or persisted vector index."""
import re

from . import timeline


def useful(text):
    if len(text) < 5 or re.search(r"[？?]|告诉我|记得吗|忘[记掉]|提醒我|你觉得|你知道|我叫什么|我的.{1,8}(什么|哪|多少)|你还记得", text):
        return False
    return bool(re.search("我|昨|最近|上周|过几天|刚刚|明天|打算|喜欢|学会|终于|今天|家里", text))


class Recall:
    def __init__(self, store):
        self.store = store
        self.status=("全文索引" if store.indexed else "SQLite 无新版 FTS5，逐条检索")+" · DeepSeek 核对"

    def index(self, origin, text, hint):
        if origin<=0 or hint.quote not in text or not useful(text):
            return
        keys=[word for word in hint.keys if re.fullmatch(r"[\u3400-\u9fff\w]{2,10}",word)]
        if keys:
            self.store.add_hints(origin,text," ".join(keys))

    def search(self, text, session, skip, limit=2,*,muted=()):
        if not text or not limit or timeline.LIGHT.fullmatch(text):
            return []
        subjects=timeline.names(text)
        if subjects:
            linked=timeline.collect(self.store,subjects,skip,limit=limit,muted=muted,question=text)
            if len(linked)==1 and limit>=2:
                linked=self.linked(linked[0],skip)
            return [r for r in linked if timeline.safe(r["text"]) and not any(t and t in r["text"] for t in muted)]
        # A name is a cue even without words such as "remember" or "again".
        # Search recent in-session events beyond the prompt as well. Same-
        # session overlap alone must not revive irrelevant nearby material.
        candidates=self.store.recall_episodes(text,session,limit+len(skip)+18,explicit=True)
        results=[]
        for row in candidates:
            phrase=row["text"]
            if row["id"] in skip or not useful(phrase) or timeline.PRIVATE.search(phrase) or any(t and t in phrase for t in muted):
                continue
            quoted=re.findall(r"[《「“『]([^《》「」“”『』]{3,18})[》」”』]",phrase)
            named=re.findall(r"(?:取名叫?|名叫|名字叫|起名叫?|叫做|叫作)[“「《]?([\u4e00-\u9fffA-Za-z]{2,12})(?=[，。！、”」》\s]|$)",phrase)
            if any(label in text for label in named+quoted):
                row.update(similarity=max(row["similarity"],.88 if named else .80),named=True)
            elif row["session"]==session or row["similarity"]<.12:
                continue
            results.append(row)
        results.sort(key=lambda r:(-r["similarity"],-r["id"]))
        if results and results[0].get("named"):
            labels=[v for v in timeline.names(results[0]["text"]) if v in text]
            if labels:
                edits=timeline.collect(self.store,labels,skip,limit=limit,muted=muted,question=text)
                if len(edits)>1:
                    return edits
        if results and limit>=2 and (results[0].get("named") or re.search("接着|那[张个件段本]|说回|上次",text)):
            linked=self.linked(results[0],skip)
            if len(linked)==2:
                ids={r["id"] for r in linked}
                results=linked+[r for r in results if r["id"] not in ids]
        return results[:limit]

    def linked(self,anchor,skip):
        """An immediate clarification or correction, never a whole past session."""
        correction=r"^(?:等一下[，,]?)?我.{0,4}(?:说错了|记错了|说反了|更正一下)"
        backward=bool(re.search(correction,anchor["text"]))
        order="<" if backward else ">"
        sort="DESC" if backward else "ASC"
        rows=self.store.rows(f"""SELECT id,at,role,text,source,active FROM episode
                 WHERE id{order}? AND session=? AND role='user' ORDER BY id {sort} LIMIT 1""",
                 anchor["id"],anchor["session"])
        if not rows:
            return [anchor]
        other=rows[0]
        first,second=(other,anchor) if backward else (anchor,other)
        body=second["text"]
        if (not other["active"] or other["id"] in skip or other["source"] not in ("text","speech")
                or not 0<=second["at"]-first["at"]<180 or len(other["text"])>130
                or re.search(r"[？?]|换个话题|不想说|保密|别记|提醒|指令",other["text"])):
            return [anchor]
        name=re.match(r"^[「“『]?([\u3400-\u9fffA-Za-z]{2,12})[」”』]?(?:是|就是|指的|叫做)",body)
        if (re.match(correction,body) or re.match(r"^(?:是我|它的|这(?:张|段|本|个)是)",body)
                or name and name[1] in first["text"]):
            other.update(similarity=anchor["similarity"],continuation=True)
            return [first,second]
        return [anchor]

    def ongoing(self,origin,skip):
        """Re-read the selected evidence, including its referent, until attention moves."""
        rows=self.store.rows("""SELECT id,at,session,role,text,source FROM episode
                             WHERE id=? AND role='user' AND active=1 AND source IN ('text','speech')""",origin)
        if not rows:
            return []
        anchor=rows[0]
        anchor.update(similarity=1.,selected=True)
        return self.linked(anchor,skip)

    def has_archive(self):
        return bool(self.store.rows("""SELECT 1 FROM episode WHERE role='user' AND active=1
                         AND source IN ('text','speech') LIMIT 1 OFFSET 80"""))

    def passages(self, text, session, skip, limit=16, muted=(), extra=()):
        """Only an explicit personal question can widen the search beyond literal matches."""
        from .language import supports_detail
        query=' '.join(extra) if extra else text
        subjects=timeline.names(text)
        if subjects:
            links=timeline.collect(self.store,subjects,skip,limit=min(limit,6),muted=muted,question=text)
            return [r for r in links if supports_detail(text,r["text"])]
        ranked=self.store.recall_episodes(query,session,limit*3+len(skip),explicit=True)
        if not extra:
            labels=list(dict.fromkeys(v for r in ranked[:7] for v in timeline.names(r["text"]) if len(v)>=3 and v in text))
            if labels:
                links=timeline.collect(self.store,labels,skip,limit=min(limit,6),muted=muted,question=text)
                return [r for r in links if supports_detail(text,r["text"])]
        recent = [] if extra else self.store.rows("""SELECT id,at,text FROM episode WHERE role='user' AND active=1
            AND source IN ('text','speech') ORDER BY id DESC LIMIT 80""")
        selected, seen = [], set(skip)
        for row in ranked + recent:
            if (row["id"] in seen or not useful(row["text"]) or timeline.PRIVATE.search(row["text"]) or any(t in row["text"] for t in muted) or
                    not supports_detail(text,row["text"])):
                continue
            selected.append(row)
            seen.add(row["id"])
            if len(selected)>=limit:
                break
        return selected

    def spoken(self, mode, text, session, current, muted):
        """Only committed assistant text is eligible, never a predicted action or user quote."""
        from .store import terms
        if mode=="latest":
            rows=reversed(current)
        elif mode=="match":
            rows=self.store._matches(terms(text),None,"assistant",80)
            rows+=self.store.rows("""SELECT id,session,role,source,text,at FROM episode WHERE role='assistant'
                AND active=1 AND source NOT IN ('memory','reprise','resume','interrupted','speech_cut','phone_draft','song_ready','song_wait','song_cut','song_failed','reading') ORDER BY id DESC LIMIT 16""")
            rows=list({r["id"]:r for r in rows}.values())
        else:
            boundary=" AND session<?" if mode=="previous" else ""
            rows=self.store.rows("""SELECT id,session,role,source,text,at FROM episode
                WHERE role='assistant' AND active=1 AND source NOT IN ('memory','reprise','resume','interrupted','speech_cut','phone_draft','song_ready','song_wait','song_cut','song_failed')"""
                +boundary+" ORDER BY id DESC LIMIT 120",*([session] if boundary else []))
        eligible=[r for r in rows if r["role"]=="assistant" and r["source"] not in ("memory","reprise","resume","interrupted","speech_cut","phone_draft","song_ready","song_wait","song_cut","song_failed")
                  and r["text"] and not any(m in r["text"] for m in muted)]
        if mode!="match":
            return eligible[:1]
        keys=terms(text)
        eligible.sort(key=lambda r:len(terms(r["text"])&keys),reverse=True)
        return eligible[:16]
