"""One simulated hour per case, including a reconnect. No network or real account."""
import asyncio
from datetime import datetime
import json
import random

import pytest

from digitalhuman.agent import Brain
from digitalhuman.config import Config
from digitalhuman.cognition import Decision
from digitalhuman.protocol import Receipt,Utterance,Reminder


BASE=datetime(2026,12,15,12,28,19).timestamp()
cases={
    'no_version':("给我唱周杰伦的《花海》，唱有词的，不要哼。","我只会哼这段，记不全词。"),
    'unfinished':("今天下了公交我往回看，没想到……","我听着。"),
    'ordinary':("我晚上想去散散步。","走走也挺好。"),
    'reminder':("给我唱周杰伦的《花海》，唱有词的，不要哼。","这首我没学会唱词。"),
    'quiet':("不用回我了，我想安静一会儿。",""),
    'question':("我想跟你聊聊今天遇到的一件特别有意思的事。","发生什么了？")
}


async def run(path,key):
    now=[BASE]
    b=Brain(Config(db=path/'room.db',token='fixture'),lambda:now[0])
    p=b.subscribe(screen=True)
    b.s.update(phone_on=False,routine_on=False)
    b.s["home"].update(next_move=BASE+10,next_plan=BASE+4600,study_at=BASE+4600)
    b.living.desk.ready=lambda *a:False
    b.pocket.start=lambda *a:False
    b.last_journal_attempt=BASE+6000
    calls=[]
    scene=cases[key]
    async def answer(history,ctx,proactive=False,**kw):
        intent=json.loads(ctx)
        calls.append((round(now[0]-BASE),proactive,intent.get("聊天意愿","")))
        line=scene[1]
        moment=None
        if proactive:
            line={"unfinished":"回头那一下，看见谁了？","ordinary":"想问问你，散步常去哪儿？","question":"你是在回家路上碰到的吗？"}.get(key,"节拍和咬字要一起练。")
        elif key=="unfinished":moment=dict(continuation="有下文",felt={"期待":.68},aims={"了解":.75})
        return Decision(say=line,look="user",gesture="listen",next="listen",appraisal="neutral",moment=moment)
    b.model.decide=answer
    async def block(*a,**kw):raise AssertionError("no cloud")
    b.model.api.complete=block
    actions=set()
    async def settle():
        if b.thinking:await b.thinking
        if b.speaking:b.acknowledge(Receipt(action_id=b.speaking,status="done"))
        actions.add(b.s["activity"])
    try:
        b.user(Utterance(text=scene[0]))
        await settle()
        initial=len(b.history())
        if key=='reminder':b.add_task(Reminder(text="给杯子续水",after=752))
        for t in sorted(set([*range(1,24,2),*range(25,420,10),*range(420,3601,62),111,376,377,752,753,960,1320,1756,3600])):
            now[0]=BASE+t
            if t==960:
                b.unsubscribe(p)
                p=b.subscribe(screen=True)
            b.tick()
            await settle()
        utterances=[(round(r["at"]-BASE),r["source"])for r in b.history()[initial:] if r["role"]=="assistant"]
        return utterances,len(actions),calls
    finally:
        b.close()
        await b.model.api.close()


@pytest.mark.parametrize("seed",[1215,3164,6687,9123,78643])
@pytest.mark.parametrize("case",cases)
def test_pause_does_not_duplicate_speech_or_erase_intent(tmp_path,seed,case):
    previous=random.getstate()
    try:
        random.seed(seed)
        spoken,activities,calls=asyncio.run(run(tmp_path,case))
    finally:
        random.setstate(previous)
    if case in ("no_version","quiet"):
        assert not spoken and not any(active for _,active,_ in calls)
    elif case=="reminder":
        assert spoken==[(752,"task")]
    else:
        assert [source for _,source in spoken]==[{"unfinished":"gap","ordinary":"contact","question":"pursuit"}[case]]
        assert len(calls)==2
    if case!="quiet":
        assert activities>=3
