"""Local renderer example. Run with the browser closed to make this the sole actuator."""
import argparse
import asyncio
import json
import time
from uuid import uuid4

import httpx
from websockets.asyncio.client import connect


async def demo(port):
    host=f"127.0.0.1:{port}"
    async with httpx.AsyncClient(base_url="http://"+host+"/api/",trust_env=False) as api:
        async with connect("ws://"+host+"/ws/motion",origin="http://"+host,proxy=None) as socket:
            start=time.time()
            output=[]

            async def render():
                async for raw in socket:
                    acks=[]
                    for a in json.loads(raw)["actions"]:
                        if a["at"] < start-.3:
                            continue
                        args=a["args"]
                        print(a["id"],a["kind"],args,flush=True)
                        # Replace this block with a rig / spatial audio / virtual lamp driver.
                        # This demonstration reports what the console actually did.
                        if a["kind"]=="speak":
                            output.append(args["text"])
                        if a["kind"]=="lamp":
                            acks.append(dict(action_id=a["id"],status="failed",detail="console has no lamp"))
                        else:
                            acks.append(dict(action_id=a["id"],status="done",detail="console projection"))
                    if acks:
                        (await api.post("ack",json=acks)).raise_for_status()

            async def push(path,**body):
                result=await api.post(path,json=dict(id=uuid4().hex,**body))
                result.raise_for_status()
                await asyncio.sleep(.35)

            loop=asyncio.create_task(render())
            try:
                await push("observe",kind="object",value="茶杯",entity="cup-01",source="mr",
                           position=[-.4,1.2,1.1],confidence=.94)
                await push("say",text="茶杯在哪边？")
                await push("observe",kind="object",value="茶杯",entity="cup-01",source="mr",
                           position=[.4,1.2,1.1],confidence=.94)
                await push("say",text="茶杯移动了多远？")
                await push("observe",kind="object",value="茶杯",entity="cup-01",source="mr",visible=False)
                await push("say",text="茶杯现在在哪边？")
                assert len(output)==3, output
                assert "左前方" in output[0] and "0.80" in output[1] and "不能确定" in output[2], output
                print("PASS 左前方 / 0.80 米 / 遮挡后未知")
            finally:
                loop.cancel()
                await asyncio.gather(loop,return_exceptions=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--port",type=int,default=8765)
    asyncio.run(demo(p.parse_args().port))
