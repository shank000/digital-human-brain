"""Only the main event loop owns this connection. No await inside a transaction."""
import json
import math
import re
import sqlite3
from pathlib import Path

from . import experience

SCHEMA = """
CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK (id=1), value TEXT NOT NULL);
-- These are references into active room episodes, never duplicated dialogue.
CREATE TABLE IF NOT EXISTS intention (
    root INTEGER PRIMARY KEY, latest INTEGER UNIQUE NOT NULL, subject INTEGER NOT NULL,
    session INTEGER NOT NULL, at REAL NOT NULL, domain TEXT NOT NULL, form TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL, reply INTEGER, action INTEGER, track TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS intent_recent ON intention(session,latest DESC);
CREATE INDEX IF NOT EXISTS intent_type ON intention(domain,latest DESC);
CREATE UNIQUE INDEX IF NOT EXISTS intent_action ON intention(action);
CREATE TABLE IF NOT EXISTS approach (
    origin INTEGER PRIMARY KEY, area TEXT NOT NULL, at REAL NOT NULL, attempts INTEGER NOT NULL,
    result TEXT NOT NULL, version TEXT NOT NULL DEFAULT '', due REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS turn_learning (
    origin INTEGER PRIMARY KEY, session INTEGER NOT NULL, at REAL NOT NULL, medium TEXT NOT NULL,
    signal TEXT NOT NULL DEFAULT '', target INTEGER NOT NULL DEFAULT 0, family TEXT NOT NULL DEFAULT '',
    skills TEXT NOT NULL DEFAULT '[]', tools TEXT NOT NULL DEFAULT '{}', span INTEGER NOT NULL DEFAULT 0,
    reply INTEGER, action INTEGER, response TEXT NOT NULL DEFAULT '', delivery TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS learning_by_day ON turn_learning(at);
CREATE UNIQUE INDEX IF NOT EXISTS learning_by_action ON turn_learning(action);
-- Bounded projections of results. No utterances, private files or tool payloads.
CREATE TABLE IF NOT EXISTS practice_result (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, area TEXT NOT NULL,
    subject TEXT NOT NULL, passed INTEGER NOT NULL, basis INTEGER NOT NULL DEFAULT 0,
    origin INTEGER, ref TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS practice_day ON practice_result(at);
CREATE TABLE IF NOT EXISTS song_memory (
    id TEXT PRIMARY KEY, at REAL NOT NULL, title TEXT NOT NULL, score TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seen (id TEXT PRIMARY KEY, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS episode (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, session INTEGER NOT NULL,
    role TEXT NOT NULL, text TEXT NOT NULL, source TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS episode_by_session ON episode(session,id DESC) WHERE active=1;
CREATE INDEX IF NOT EXISTS episode_by_time ON episode(at,id) WHERE active=1;
CREATE TRIGGER IF NOT EXISTS practice_hide AFTER UPDATE OF active ON episode WHEN NEW.active=0 BEGIN
    DELETE FROM practice_result WHERE origin=OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS practice_delete AFTER DELETE ON episode BEGIN
    DELETE FROM practice_result WHERE origin=OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS intent_hide AFTER UPDATE OF active ON episode WHEN NEW.active=0 BEGIN
    DELETE FROM intention WHERE OLD.id IN (root,latest,subject,reply);
    DELETE FROM turn_learning WHERE OLD.id IN (origin,reply,target);
END;
CREATE TRIGGER IF NOT EXISTS intent_forget AFTER DELETE ON episode BEGIN
    DELETE FROM intention WHERE OLD.id IN (root,latest,subject,reply);
    DELETE FROM turn_learning WHERE OLD.id IN (origin,reply,target);
END;
CREATE TRIGGER IF NOT EXISTS approach_hide AFTER UPDATE OF active ON episode WHEN NEW.active=0 BEGIN
    DELETE FROM approach WHERE origin=OLD.id OR area='带词版本' AND origin NOT IN (SELECT latest FROM intention);
END;
CREATE TRIGGER IF NOT EXISTS approach_delete AFTER DELETE ON episode BEGIN
    DELETE FROM approach WHERE origin=OLD.id OR area='带词版本' AND origin NOT IN (SELECT latest FROM intention);
END;
CREATE TABLE IF NOT EXISTS memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, kind TEXT NOT NULL,
    slot TEXT NOT NULL UNIQUE, value TEXT NOT NULL, evidence TEXT NOT NULL,
    origin INTEGER NOT NULL, importance REAL NOT NULL, hits INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS task (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL, text TEXT NOT NULL,
    due REAL, trigger TEXT, status TEXT NOT NULL, finished REAL
);
CREATE TABLE IF NOT EXISTS action (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, kind TEXT NOT NULL,
    args TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS trace (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, mood TEXT NOT NULL,
    scene TEXT NOT NULL, text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS task_status ON task (status,due);
CREATE TABLE IF NOT EXISTS creator_receipt (
    account TEXT NOT NULL, digest TEXT NOT NULL, at REAL NOT NULL, state TEXT NOT NULL,
    reference TEXT NOT NULL DEFAULT '', PRIMARY KEY(account,digest)
);
CREATE TABLE IF NOT EXISTS craft_version (
    id INTEGER PRIMARY KEY AUTOINCREMENT, op TEXT NOT NULL, revision INTEGER NOT NULL,
    at REAL NOT NULL, title TEXT NOT NULL, script TEXT NOT NULL, proof TEXT NOT NULL,
    source TEXT NOT NULL, digest TEXT NOT NULL, content BLOB NOT NULL,
    verified INTEGER NOT NULL, uses INTEGER NOT NULL, UNIQUE(op,revision)
);
CREATE TABLE IF NOT EXISTS study_entry (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, field TEXT NOT NULL, topic TEXT NOT NULL UNIQUE,
    at REAL NOT NULL, due REAL NOT NULL, tries INTEGER NOT NULL, streak INTEGER NOT NULL, info TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS study_due ON study_entry (due,id);
CREATE INDEX IF NOT EXISTS study_recency ON study_entry (at DESC,id DESC);
CREATE TABLE IF NOT EXISTS reading_archive (
    ref TEXT PRIMARY KEY, topic TEXT NOT NULL, at REAL NOT NULL, active INTEGER NOT NULL,
    material TEXT NOT NULL, offered REAL NOT NULL DEFAULT 0, used REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS reading_time ON reading_archive (active,at DESC);
-- An attributed lesson never outlives a correction or replacement of the source it quoted.
CREATE INDEX IF NOT EXISTS study_reading ON study_entry(json_extract(info,'$.reading'));
CREATE VIEW IF NOT EXISTS current_study AS
    SELECT s.* FROM study_entry s WHERE json_extract(s.info,'$.reading') IS NULL OR EXISTS (
        SELECT 1 FROM reading_archive r WHERE r.ref=json_extract(s.info,'$.reading') AND r.active=1
            AND json_extract(r.material,'$.quote')=json_extract(s.info,'$.excerpt')
            AND json_extract(r.material,'$.url')=json_extract(s.info,'$.url'));
CREATE INDEX IF NOT EXISTS reading_topic ON reading_archive (topic,active,at DESC);
CREATE TABLE IF NOT EXISTS cue_index (
    episode_id INTEGER PRIMARY KEY, keywords TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS cue_remove AFTER DELETE ON episode
  BEGIN DELETE FROM cue_index WHERE episode_id=OLD.id; END;
CREATE TRIGGER IF NOT EXISTS cue_hide AFTER UPDATE OF active ON episode
  WHEN NEW.active=0 BEGIN DELETE FROM cue_index WHERE episode_id=NEW.id; END;
"""


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def terms(text):
    chunks = re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", text.lower())
    out = set()
    for chunk in chunks:
        if chunk.isascii() or len(chunk) == 1:
            out.add(chunk)
        else:
            out.update(chunk[i:i + 2] for i in range(len(chunk) - 1))
    return out - {"我的", "我叫", "喜欢", "记得", "知道", "记住", "我们", "什么", "你还", "不记", "记不", "我说", "说过"}


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(exist_ok=True, parents=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.executescript(SCHEMA+experience.SCHEMA)
        self.indexed=self._prepare_index()
        with self.db:
            self.db.execute("UPDATE action SET status='expired' WHERE status='pending'")
            self.db.execute("UPDATE turn_learning SET delivery='expired' WHERE delivery='pending'")
            self.db.execute("UPDATE intention SET state='未确认' WHERE state IN ('进行中','播放中','待继续','在想','即将开始','稍后再做','待回应')")

    def _prepare_index(self):
        """Contentless FTS holds search keys only. The active episode remains authoritative."""
        if sqlite3.sqlite_version_info<(3,43) or not self.db.execute(
                "SELECT sqlite_compileoption_used('ENABLE_FTS5')").fetchone()[0]:
            return False
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='episode_fts'").fetchone():
            return True
        # One transaction also on upgrade. The original conversation is never overwritten.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("CREATE VIRTUAL TABLE episode_fts USING fts5(words,hints,content='',contentless_delete=1)")
            self.db.execute("INSERT INTO episode_fts(episode_fts,rank) VALUES('secure-delete',1)")
            for name,when in (("drop","DELETE ON episode"),("hide","UPDATE OF active ON episode WHEN NEW.active=0")):
                self.db.execute(f"""CREATE TRIGGER fts_{name} AFTER {when} BEGIN
                    DELETE FROM episode_fts WHERE rowid=OLD.id; END""")
            for row in self.db.execute("""SELECT e.id,e.text,c.keywords FROM episode e
                LEFT JOIN cue_index c ON c.episode_id=e.id WHERE e.active=1"""):
                self._index(row[0],row[1],row[2] or "")
        return True

    def _index(self,origin,text,hints=""):
        self.db.execute("INSERT OR REPLACE INTO episode_fts(rowid,words,hints) VALUES(?,?,?)",
                        (origin," ".join(sorted(terms(text)))," ".join(sorted(terms(hints)))))

    def add_hints(self,origin,text,hints):
        result=self.db.execute("""INSERT OR REPLACE INTO cue_index(episode_id,keywords)
            SELECT id,? FROM episode WHERE active=1 AND role='user' AND id=? AND text=?""",
            (hints,origin,text))
        if result.rowcount and self.indexed:
            self._index(origin,text,hints)

    def mentions(self,phrase,limit=16):
        """Find the actual name, not merely a shared syllable. FTS is a candidate set."""
        keys=terms(phrase)
        if not keys or not 2<=len(phrase)<=42:
            return []
        args=[]
        anchor="episode e"
        condition=""
        order="e.id"
        if self.indexed:
            anchor="episode_fts JOIN episode e ON e.id=episode_fts.rowid"
            condition="episode_fts MATCH ? AND "
            args.append(" AND ".join('"'+k+'"' for k in sorted(keys)[:24]))
            order="episode_fts.rowid"
        query=f"""SELECT e.id,e.at,e.role,e.text,e.session,e.source FROM {anchor}
            WHERE {condition} e.active=1 AND e.role='user' AND e.source IN ('text','speech')
              AND instr(e.text,'？')=0 AND instr(e.text,'?')=0 AND instr(e.text,?)>0 ORDER BY {order}"""
        recent=self.rows(query+" DESC LIMIT ?",*args,phrase,limit)
        if recent and len(recent)==limit:
            # Frequent references to a work should not evict its creation or first rename.
            recent.extend(self.rows(query+" ASC LIMIT ?",*args,phrase,min(limit,8)))
        return recent

    def _candidates(self,keys,limit,filters,params):
        # A user can say a rare proper noun after six very common words. Do
        # not score the full union of postings for a million-turn archive.
        # Budget per term so the common words cannot displace the rare ones.
        selected=set()
        size=min(40,max(14,limit//4))
        # A run of questions or the other speaker's guesses can fill all
        # recent hits. Filter before spending the per-word evidence budget.
        # Bound even a miss in a very common or speaker-specific word.
        lookup=f"""SELECT e.id FROM (
            SELECT rowid FROM episode_fts WHERE episode_fts MATCH ?
            ORDER BY rowid DESC LIMIT 512
        ) AS hits CROSS JOIN episode e ON e.id=hits.rowid
        WHERE {' AND '.join(filters)} ORDER BY hits.rowid DESC LIMIT ?"""
        for key in keys[:24]:
            token='"'+key+'"'
            selected.update(x[0] for x in self.db.execute(lookup,(token,*params,size)))
        return selected

    def _matches(self,keys,session,author,limit):
        if not keys:
            return []
        args=[]
        clauses=["e.active=1"]
        if author=="assistant":
            clauses.append("e.role='assistant' AND e.source NOT IN ('memory','reprise','resume','reading','interrupted','speech_cut','phone_draft','song_ready','song_wait','song_cut','song_failed')")
        else:
            clauses.append("e.role='user' AND e.source IN ('text','speech')")
            clauses.append("instr(e.text,'？')=0 AND instr(e.text,'?')=0")
        join=""
        order="e.id DESC"
        if session is not None:
            clauses.append("e.session<>?")
            args.append(session)
        wide=False
        if self.indexed and self.db.execute(
                "SELECT 1 FROM episode WHERE id>16000 LIMIT 1").fetchone():
            # BM25 still ranks the small index globally. Large archives rank
            # the union of bounded postings, using the same lexical/alias scores.
            ids=self._candidates(sorted(keys,key=lambda k:(-len(k),k)),limit,clauses,args)
            if not ids:
                return []
            wide=True
            clauses.append("e.id IN ("+",".join("?" for _ in ids)+")")
            args.extend(ids)
        elif self.indexed:
            join="JOIN episode_fts ON episode_fts.rowid=e.id"
            clauses.append("episode_fts MATCH ?")
            # Each term is a letter/digit token, always quoted, never FTS query syntax.
            args.append(" OR ".join('"'+k+'"' for k in sorted(keys,key=lambda k:(-len(k),k))[:48]))
            order="bm25(episode_fts,1.,.76),e.id DESC"
        query=f"""SELECT e.id,e.at,e.role,e.text,e.session,e.source,c.keywords FROM episode e {join}
                 LEFT JOIN cue_index c ON c.episode_id=e.id
                 WHERE {' AND '.join(clauses)} ORDER BY {order}"""
        if self.indexed and not wide:
            query+=" LIMIT ?"
            args.append(limit)
        return self.rows(query,*args)

    def close(self):
        self.db.close()

    def rows(self, sql, *args):
        return [dict(r) for r in self.db.execute(sql, args)]

    def get(self):
        row = self.db.execute("SELECT value FROM state").fetchone()
        return json.loads(row[0]) if row else None

    def save(self, state):
        self.db.execute("INSERT OR REPLACE INTO state VALUES (1,?)", (compact({k:v for k,v in state.items() if k not in ("_affect","_feelings","_learned")}),))

    def once(self, key, now):
        self.db.execute("DELETE FROM seen WHERE at<?", (now-86400,))
        accepted = self.db.execute("INSERT OR IGNORE INTO seen VALUES (?,?)", (key, now)).rowcount
        return bool(accepted)

    def log(self, now, kind, label):
        self.db.execute("INSERT INTO trace (at,kind,label) VALUES (?,?,?)", (now, kind, label))
        self.db.execute("DELETE FROM trace WHERE id <= (SELECT max(id)-180 FROM trace)")

    def traces(self):
        return self.rows("SELECT * FROM trace ORDER BY id DESC LIMIT 35")

    def journal(self):
        return self.rows("SELECT * FROM journal ORDER BY id DESC LIMIT 30")

    def write(self, now, mood, scene, text):
        return self.db.execute("INSERT INTO journal(at,mood,scene,text) VALUES(?,?,?,?)",
                               (now,mood,scene,text)).lastrowid

    def append(self, now, session, role, text, source):
        origin=self.db.execute(
            "INSERT INTO episode(at,session,role,text,source) VALUES(?,?,?,?,?)",
            (now, session, role, text, source)).lastrowid
        if self.indexed:
            self._index(origin,text)
        return origin

    def messages(self, n=100, session=None, before=None):
        where, args = ["active=1"], []
        if session is not None:
            where.append("session=?")
            args.append(session)
        if before:
            where.append("id<?")
            args.append(before)
        rows=self.rows(f"SELECT * FROM episode WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?",
                       *args, n)[::-1]
        for row in rows:
            if row["source"]=="interrupted":
                # Legacy rows contain a whole draft and no timing evidence.
                row["text"]=""
            elif row["source"]=="speech_cut":
                row["source"]="interrupted"
        return rows

    def cut_speech(self,mid,aid,prefix):
        """Only the currently interrupted action is revised. Older episodes are untouched."""
        self.db.execute("""UPDATE action SET args=json_set(args,'$.text',?) WHERE id=? AND kind='speak'
                            AND json_extract(args,'$.message')=?""",(prefix if mid>0 else "",aid,mid))
        if mid<=0:
            return
        changed=self.db.execute("""UPDATE episode SET source='speech_cut',text=?
                              WHERE id=? AND active=1 AND role='assistant'""",(prefix,mid)).rowcount
        if changed and self.indexed:
            self._index(mid,prefix)

    def memorize(self, now, kind, slot, value, evidence, origin, importance=0.8):
        old = self.rows("SELECT * FROM memory WHERE slot=?", slot)
        if old:
            # Old evidence and its reply cannot surface during future retrieval.
            self.hide_exchange(old[0]["origin"])
        self.db.execute("""INSERT INTO memory(at,kind,slot,value,evidence,origin,importance)
                         VALUES (?,?,?,?,?,?,?) ON CONFLICT(slot) DO UPDATE SET at=excluded.at,
                         value=excluded.value,evidence=excluded.evidence,origin=excluded.origin,
                         importance=excluded.importance,hits=0""",
                        (now, kind, slot, value, evidence, origin, importance))
        return bool(old)

    def memories(self):
        return self.rows("SELECT * FROM memory ORDER BY at DESC,id DESC")

    def fetch(self, query, now, n=5, records=None):
        """Score lexical relevance, recency and significance. No model-authored facts."""
        keys = terms(query)
        ranked = []
        for row in self.memories() if records is None else records:
            if row["slot"].startswith("idiom:") and row["slot"][6:] not in query:
                continue
            words = terms(row["value"] + " " + row["slot"])
            overlap = len(keys & words) / math.sqrt(max(1, len(keys) * len(words)))
            age = max(0, now - row["at"]) / 86400
            row["score"] = round(4 * overlap + row["importance"] + 0.32 / (1 + age / 21)
                                 + 0.12 * min(row["hits"], 4) + (row["slot"] == "name"), 3)
            row["relevant"] = overlap > 0
            ranked.append(row)
        return sorted(ranked, key=lambda m: -m["score"])[:n]

    def recall_episodes(self, query, session, limit=2,*,explicit=False):
        keys = terms(query)
        if not keys:
            return []
        matches = []
        rows=self._matches(keys,None if explicit else session,"user",max(96,limit*5))
        for row in rows:
            synonyms = terms(row.pop("keywords") or "")
            words = terms(row["text"])
            common = len(words & keys)
            hints=len((synonyms-words)&keys)
            if not (common or hints):
                continue
            score = min(1,common / math.sqrt(max(1, len(words) * len(keys)))+.23*min(2,hints))
            if explicit or hints or common >= 2 or (score > .28 and max(map(len, words & keys)) >= 2):
                matches.append((score, {**row,"similarity":round(score,3)}))
        return [r for _, r in sorted(matches, key=lambda item: -item[0])[:limit]]

    def hide_exchange(self, origin):
        if origin:
            self.db.execute("DELETE FROM turn_learning WHERE origin=? OR target=?", (origin,origin))
            self.db.execute("""UPDATE episode SET active=0 WHERE id=? OR
                             (id=? AND role='assistant')""", (origin, origin+1))

    def forget(self, memory_id):
        rows = self.rows("SELECT * FROM memory WHERE id=?", memory_id)
        if not rows:
            return None
        row = rows[0]
        self.db.execute("DELETE FROM memory WHERE id=?", (memory_id,))
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='correspondence'").fetchone():
            self.db.execute("DELETE FROM correspondence WHERE instr(body,?) OR instr(subject,?)",(row["value"],row["value"]))
        self.db.execute("""UPDATE memory SET evidence=replace(evidence,?,'[已忘记]')
                           WHERE instr(evidence,?)>0""", (row["value"], row["value"]))
        self.hide_exchange(row["origin"])
        self.db.execute("DELETE FROM episode WHERE id=? OR instr(text,?)>0",
                        (row["origin"], row["value"]))
        # Speech is replicated in the actuator queue. Remove its local copies too.
        self.db.execute("DELETE FROM action WHERE kind IN ('speak','sing') AND instr(args,?)>0", (row["value"],))
        return row

    def task(self, now, text, due=None, trigger=None):
        return self.db.execute("""INSERT INTO task(created,text,due,trigger,status)
                                VALUES(?,?,?,?,'pending')""", (now, text, due, trigger)).lastrowid

    def tasks(self):
        return self.rows("""SELECT * FROM task WHERE status='pending' OR id IN
                         (SELECT id FROM task WHERE status<>'pending' ORDER BY id DESC LIMIT 12)
                         ORDER BY status='pending' DESC,due IS NULL,due,id""")

    def set_task(self, task_id, now, status):
        return bool(self.db.execute("UPDATE task SET status=?,finished=? WHERE id=? AND status='pending'",
                                    (status, now, task_id)).rowcount)

    def mark_trigger(self, trigger, now):
        self.db.execute("UPDATE task SET due=? WHERE status='pending' AND trigger=? AND due IS NULL",
                        (now, trigger))

    def due(self, now):
        rows = self.rows("SELECT * FROM task WHERE status='pending' AND due<=? ORDER BY due,id LIMIT 1", now)
        return rows[0] if rows else None

    def act(self, now, kind, args):
        action_id = self.db.execute("INSERT INTO action(at,kind,args,status) VALUES(?,?,?,'pending')",
                                    (now, kind, compact(args))).lastrowid
        self.db.execute("DELETE FROM action WHERE id<=?", (action_id-120,))
        return action_id

    def actions(self, after=0, n=25):
        rows = self.rows("SELECT * FROM action WHERE id>? ORDER BY id DESC LIMIT ?", after, n)
        for row in rows:
            row["args"] = json.loads(row["args"])
        return rows[::-1]

    def last_speech(self):
        """The last player receipt, even after the room reconnects. Never infer hearing."""
        return self.db.execute("""SELECT at,status,detail FROM action
            WHERE kind IN ('speak','sing') ORDER BY id DESC LIMIT 1""").fetchone()

    def expire(self, now):
        self.db.execute("""UPDATE action SET status='expired' WHERE status='pending'
                        AND at < ? - CASE WHEN kind IN ('speak','sing') THEN 180 ELSE 60 END""", (now,))

    def ack(self, action_id, status, detail):
        return bool(self.db.execute("""UPDATE action SET status=?,detail=? WHERE id=? AND status='pending'""",
                                    (status, detail, action_id)).rowcount)

    def clear_personal(self):
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='correspondence'").fetchone():
            self.db.execute("DELETE FROM correspondence")
        for table in ("creator_receipt","craft_version","approach","intention","turn_learning","practice_result","song_memory","reading_archive","study_entry","affect_event","episode", "memory", "action", "task", "trace", "journal", "seen"):
            self.db.execute(f"DELETE FROM {table}")
