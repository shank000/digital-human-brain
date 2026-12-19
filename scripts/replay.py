"""Independent DeepSeek behavior probes, with simulated event time and real generation time.

A script for inspection, not a population-level benchmark. Never opens the personal DB.
"""
import asyncio
from contextlib import closing
from dataclasses import replace
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from digitalhuman.agent import Brain
from digitalhuman.cognition import Cognition
from digitalhuman.config import Config
from digitalhuman.protocol import Observation, Receipt, Reminder, Setting, Utterance


class Timeline:
    def __init__(self):
        self.now = datetime(2026, 12, 13, 10, 30).timestamp()

    def __call__(self):
        return self.now

    def step(self, seconds):
        self.now += seconds


RESTRAIN = ("专注", "安静", "离开", "用户发言中", "刚和用户说完", "关闭主动", "两次未接话", "离线")
SCENES = ("普通敲门", *RESTRAIN, "到时提醒", "跨日关心", "负面消息")


async def play(cfg, scene, repeat,model):
    clock = Timeline()
    with closing(Brain(cfg,clock,model)) as brain:
        if scene != "离线":
            brain.subscribe()

        def ack():
            if brain.speaking:
                brain.acknowledge(Receipt(action_id=brain.speaking,status="done"))

        async def settle():
            if brain.thinking:
                await brain.thinking
                if model.error:
                    raise RuntimeError(model.error)
                return True
            return False

        def say(text):
            brain.user(Utterance(text=text))

        def observe(kind, value):
            brain.observe(Observation(kind=kind,value=value))

        if scene in ("专注","安静","离开"):
            key, value = {"专注":("busy","on"),"安静":("quiet","on"),
                          "离开":("presence","away")}[scene]
            observe(key,value)
        if scene == "用户发言中":
            brain.floor(True)
        if scene == "刚和用户说完":
            say("我叫齐安")
            ack()
        if scene == "关闭主动":
            brain.settings(Setting(initiative=False))
        if scene == "两次未接话":
            brain.s["topics"] = 2
        if scene == "跨日关心":
            say("我明天下午要去面试，有点紧张。")
            await settle()
            ack()
            assert brain.concerns.pending()
            clock.step(36*3600)
        if scene == "到时提醒":
            brain.add_task(Reminder(text="把窗边的书收好",after=7))
            clock.step(8)
        start = time.monotonic()
        if scene == "负面消息":
            say("我这次没考过，唉，白忙了一个月。")
        elif scene not in ("到时提醒","跨日关心"):
            observe("knock","door")
            clock.step(1)
        brain.tick()
        initial_focus = brain.s["focus"]
        inferred = await settle()
        elapsed = round(time.monotonic()-start,2)
        message = brain.history()[-1] if brain.speaking else None
        if scene in RESTRAIN:
            assert not message and not inferred, scene
        if scene == "到时提醒":
            assert message and message["source"] == "task"
        return dict(scene=scene, repeat=repeat, focus=initial_focus, inferred=inferred,
                    emotion=brain.snapshot()["emotion"]["name"], elapsed=elapsed,
                    source=message["source"] if message else "silent",
                    speech=message["text"] if message else "")


async def evaluate():
    out=ROOT/"var"/"deepseek-replay.json"
    out.parent.mkdir(exist_ok=True)
    cfg=Config.from_env()
    model=Cognition(cfg)
    try:
        if not await model.check():
            raise RuntimeError(model.error or "需要配置 DeepSeek API Key")
        trials=[]
        with tempfile.TemporaryDirectory() as work:
            for repeat in range(1,4):
                for scene in SCENES:
                    entry=await play(replace(cfg,db=Path(work)/f"sample-{len(trials)}.db"),scene,repeat,model)
                    trials.append(entry)
                    if entry["speech"] or entry["inferred"]:
                        print(entry,flush=True)
        result=dict(model=cfg.model, clock="fixed during generation", repeats=3, trials=trials)
        out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        print(f"{len(trials)} 次回放写入 {out}，其中 {len(RESTRAIN)*3} 次须克制")
    finally:
        await model.api.close()


if __name__=="__main__":
    asyncio.run(evaluate())
