"""Search public repositories by technique. No visitor terms or account access.

Only the exact small, reviewed files below can be used. The same mathematical
idea is checked independently in the local, numeric-only interpreter. The
network never supplies code to Python or actions to the model.
"""
import asyncio
import base64
import hashlib
import json

import httpx

from .workbench import Formula

PY="TheAlgorithms/Python"
D3="d3/d3-ease"
PINS={
    PY:("9059f70e80e3be3c987b9e7c20d63f5053b0d440","MIT","4395a1dc4bda1d6054c45b4d1230c709c7398e6d66f1d0aff4b22d95973bea56"),
    D3:("4a37057588130cd791ebaaaf079f1a8f9be2b88e","BSD-3-Clause","82f2a38e51f9013690c0cea086e901b33e51b5f0c3ba837941d7a58073c72917"),
}
REFERENCES={
    "loop":(D3,"src/sin.js","b9a569cf9585e113e837a2a309d90d48774b678d00e9d8c1a1535824d806b147",
            "d3-ease in:name language:javascript stars:>100"),
    "plot":(PY,"graphics/bezier_curve.py","b2c0a6ef7a823626ff8f2af8fc9ffc87a804bb3ca15e1bedb3a08224dbe3b574",
            "python in:name user:TheAlgorithms stars:>100"),
    "timer":(PY,"physics/period_of_pendulum.py","43378a823f96de4a6db3366603176d60732a906f39d0724619bea355161da0d8",
             "python in:name user:TheAlgorithms stars:>100"),
}


def verified_content(item,digest):
    if item.get("encoding")!="base64" or item.get("type")!="file":raise ValueError
    source=base64.b64decode("".join(item["content"].split()),validate=True)
    if hashlib.sha256(source).hexdigest()!=digest:raise ValueError
    return source.decode()


def lesson(op,text):
    # Translate a reviewed operation into a limited expression; words outside
    # the expression (including repository instructions) are never forwarded.
    if op=="loop":
        method=text.split("function sinInOut(t)",1)[1].split("return ",1)[1].split(";",1)[0]
        smooth=method.replace("Math.cos","cos").replace("t","(2*t)")
        f=Formula(smooth)
        checks=[round(f(0,t),4) for t in (0,.25,.5,.75,1)]
        if checks==[0,.5,1,.5,0]:
            return "参考 D3 正弦缓动，改为完整往返："+smooth+"。用这个系数在两种形态间过渡。"
    if op=="timer" and "(length / g) ** 0.5" in text:
        return "参考小角度单摆的周期算法。先把厘米换成米，周期为 2*pi*sqrt(长度米/9.81)，再乘往返次数。"
    if op=="plot" and "basis_function" in text and "self.list_of_points" in text:
        return "参考贝塞尔曲线，用 (1-u)*(1-u)、2*u*(1-u)、u*u 给三个控制点加权，k 只改变控制点的位置。"
    raise ValueError("参考的数学方法未通过核对")


async def inspect(op,transport=None):
    if op not in REFERENCES:raise ValueError("未知的研读方向")
    repo,path,digest,q=REFERENCES[op]
    rev,license_id,expected=PINS[repo]
    root="/repos/"+repo
    try:
        async with asyncio.timeout(14),httpx.AsyncClient(base_url="https://api.github.com",
                headers={"Accept":"application/vnd.github+json","User-Agent":"DigitalHuman-Study"},
                follow_redirects=False,timeout=6.,transport=transport) as client:
            async def load(route,**query):
                async with client.stream("GET",route,params=query) as r:
                    r.raise_for_status()
                    payload=bytearray()
                    async for block in r.aiter_bytes(8192):
                        payload.extend(block)
                        if len(payload)>75000:raise ValueError("返回数据超出上限")
                    return json.loads(payload)
            index=await load("/search/repositories",q=q,per_page=5)
            candidate=next((x for x in index["items"] if x["full_name"]==repo),None)
            if not candidate or candidate.get("archived") or candidate.get("disabled") or candidate.get("private"):
                return {"issue":"候选仓库未匹配或已停用"}
            policy=await load(root+"/license",ref=rev)
            if policy["license"]["spdx_id"]!=license_id:raise ValueError
            if policy.get("path") not in ("LICENSE","LICENSE.md"):raise ValueError
            verified_content(policy,expected)
            data=await load(root+"/contents/"+path,ref=rev)
            note=lesson(op,verified_content(data,digest))
            return dict(repo=repo,rev=rev,path=path,url=f"https://github.com/{repo}/blob/{rev}/{path}",
                        license=license_id,terms=f"https://github.com/{repo}/blob/{rev}/{policy['path']}",
                        digest=digest,lesson=note)
    except httpx.HTTPStatusError as exc:
        return {"issue":"GitHub 返回 HTTP "+str(exc.response.status_code)}
    except (TimeoutError,httpx.HTTPError):
        return {"issue":"暂时无法连接 GitHub，未取得外部代码"}
    except (TypeError,KeyError,ValueError,AttributeError,IndexError,RecursionError):
        return {"issue":"仓库许可、版本、文件指纹或方法核对未通过"}
