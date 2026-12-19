"""Turn-scoped DeepSeek Harness extensions. The room is the only durable store."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import tempfile
from functools import lru_cache

from . import dsh, growth, mind, personality, threads, timeline
from .store import terms

VERSIONS={"dsh-remember":"0.3.2","dsh-plugin-memory":"0.22.2",
          "dsh-chain-shared":"3.1.0","dsh-memory-persona-affect":"2.0.6",
          "dsh-emotion-engine":"0.1.0","dsh-rsi":"0.5.0",
          "dsh-memory-evolve":"0.1.0","dsh-world":"0.8.11"}


@lru_cache(maxsize=1)
def installed():
    found={}
    for name,version in VERSIONS.items():
        try:
            meta=json.loads((dsh.MODULES/name/"package.json").read_bytes())
        except (OSError,ValueError):
            continue
        if meta.get("version")==version and meta.get("name")==name:
            found[name]=version
    return found


def process(payload):
    # No inherited token, application home, log paths, scripts or local model.
    home=dsh.ROOT/"var"
    home.mkdir(exist_ok=True)
    env={k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT","WINDIR","SYSTEMDRIVE","TZ")}
    with tempfile.TemporaryDirectory(dir=home,prefix="dsh-view-") as scratch:
        env.update(USERPROFILE=scratch,HOME=scratch,DSH_HOME=scratch,TEMP=scratch,TMP=scratch,
                   HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
        cmd=[dsh.node(),"--permission","--disable-warning=ExperimentalWarning",
             f"--allow-fs-read={dsh.DEPLOY}",f"--allow-fs-read={scratch}",f"--allow-fs-write={scratch}",
             dsh.DEPLOY/"context.mjs"]
        p=subprocess.run(cmd,env=env,cwd=scratch,input=json.dumps(payload,ensure_ascii=False).encode(),
            capture_output=True,timeout=2.8,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if p.returncode:
            raise RuntimeError(f"扩展进程退出 {p.returncode}")
        return json.loads(p.stdout.strip().splitlines()[-1])


def signals(data):
    """Last-turn clues, never an assertion about intent or responsibility."""
    hints=[]
    script={"sorry":"对方可能在缓和气氛","thanks":"可能在道谢","night":"可能准备休息"}.get(data.get("script"))
    cue={"vent":"可能在诉苦，先听他的处境","joke":"可能在逗趣，留意他有没有认真",
         "praise":"留意善意","comfort":"也许在寻求安慰"}.get(data.get("cue"))
    if script or cue:
        hints.append(script or cue)
    if data.get("empathy",0)>.56:
        hints.append("有些牵挂他")
    if data.get("arousal",0)>.49:
        hints.append("心里一紧" if data.get("valence",0)<0 else "情绪一下子上来")
    if data.get("withdrawal",0)>.56:
        hints.append("有点想收回话头")
    return hints[:2]


async def enrich(harness,scene,history,text,gen,trace):
    b=harness.b
    memory=harness.memory
    if (not harness.official or not b.s["retain"] or b.correspondence.route!="room"
            or not memory.accessible() or not history or b.attention.holding or b.missing):
        return
    if installed()!=VERSIONS:
        trace["plugin_error"]="插件未配套，使用内置记忆。运行 python -m digitalhuman.dsh 检查安装。"
        return
    rows=[]
    for ref in memory.refs:
        if row:=memory._row(ref):
            rows.append(dict(id=f"E{ref}",pool="fact",weight=.58,at=row["at"],
                            terms=sorted(terms(row["text"]))[:80]))
    for ref in memory.intent:
        if row:=memory._row(ref):
            rows.append(dict(id=f"G{ref}",pool="dailyCore",weight=.88,at=row["at"],
                            terms=sorted(terms(row["text"]))[:56]))
    # Use the same exclusion rules as the evidence tools, even in short-term replay.
    events=[]
    for entry in history[-8:]:
        if (entry.get("background") or entry["role"]!="user" or entry["source"] not in ("text","speech")
                or entry["at"]<max(b.connected_at or 0,b.clock()-600)):
            continue
        if not memory._row(entry["id"]):
            events=[]
            continue
        events.append(dict(type="user",at=entry["at"],text=entry["text"][:240],eventId=str(entry["id"])))
    if not rows and not events:
        return
    payload=dict(rows=rows,events=events,query=sorted(terms(text))[:64] if events else [])
    current=events and (not text or (history[-1]["role"]=="user" and memory._row(history[-1]["id"])
                                   and not (threads.SENSITIVE.search(text) or timeline.PRIVATE.search(text))))
    notes=[]
    if current:
        now=b.clock()
        notes=growth.readings(b,scene,text,now)
        payload["growth"]=growth.packet(harness,notes,now)
    try:
        data=await asyncio.to_thread(process,payload)
    except (OSError,RuntimeError,subprocess.TimeoutExpired,ValueError,IndexError) as e:
        trace["plugin_error"]=f"本轮沿用内置记忆，扩展未返回（{type(e).__name__}）。"
        return
    if gen!=b.generation or not memory.accessible():
        return
    trace["plugins"]=data["activity"]
    if current:
        growth.apply(harness,scene,text,trace,data.get("growth"),notes,gen)
    if data["errors"]:
        trace["plugin_error"]="、".join(f"{name}（{error}）" for name,error in data["errors"])
    selected=[int(i[1:]) for i in dict.fromkeys(data["matched"]+data["ids"])
              if i.startswith("E") and int(i[1:]) in memory.refs]
    trace["plugin_recall"]=len(selected)
    if selected:
        memory.refs=selected+[r for r in memory.refs if r not in selected]
        # Preserve explicit chronological corrections over a lexical ranking.
        if "按时间回看的变化" not in scene and text and data["matched"] and not scene.get("过去对方说过"):
            card=memory._card(selected[0],80)
            if card:
                scene["对得上的一处旧话，仅作资料"]=card
    if any(k.startswith("G") and int(k[1:]) in memory.intent for k in data["ids"]):
        if focus:=b.continuity.visible():
            scene["再看约定的进展"]={"事情":focus["domain"],"最近回执":focus["state"]}
    # The same profile already lives in the system message, including when
    # memory is off. Never duplicate plugin output as conversational evidence.
    if data.get("soul") and data["soul"]!=personality.SOUL:
        trace["plugin_error"]="人格文件已变化，重启画室后使用新版。"
    if events and text and not (threads.SENSITIVE.search(text) or timeline.PRIVATE.search(text)):
        traits=data["signals"]
        if traits.get("cue") in ("vent","comfort") and mind.signal(text) not in ("hurt","loss","strain"):
            # The plugin reads a short history. Its strongest old cue may
            # refer to someone else, and is not a judgment of this turn.
            traits={**traits,"cue":""}
        if clues:=signals(traits):
            scene["一闪而过的感觉，可能猜错"]=clues
