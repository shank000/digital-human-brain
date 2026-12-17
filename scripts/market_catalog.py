"""Isolate F-Droid's large multi-language index from the audio event loop."""
import hashlib
import json
from pathlib import Path
import re
import sys


def labels(values):
    return list(dict.fromkeys(values[lang] for lang in ("zh-CN","zh-Hans","zh","en-US","en") if values.get(lang)))


def select(data):
    if data.get("repo",{}).get("address")!="https://f-droid.org/repo":
        raise ValueError("Unexpected repository")
    categories=data["repo"].get("categories",{})
    allowed={}
    for package,entry in data["packages"].items():
        meta=entry["metadata"]
        preferred=meta.get("preferredSigner","")
        names=labels(meta.get("name",{}))
        summaries=labels(meta.get("summary",{}))
        if not names or not re.fullmatch("[a-f0-9]{64}",preferred):continue
        versions=[]
        for sha,v in entry["versions"].items():
            f=v["file"]
            app=v["manifest"]
            sdk=app.get("usesSdk",{})
            if (v.get("releaseChannels") or not f["name"].endswith(".apk") or f.get("sha256")!=sha
                    or app.get("signer",{}).get("sha256")!=[preferred]
                    or app.get("nativecode") and not {"x86_64","arm64-v8a"}.intersection(app["nativecode"])
                    or sdk.get("minSdkVersion",1)>34 or sdk.get("targetSdkVersion",0)<23
                    or sdk.get("maxSdkVersion",34)<34):
                continue
            versions.append(v)
        if not versions:continue
        version=max(versions,key=lambda v:v["manifest"]["versionCode"])
        if {"KnownVuln","DisabledAlgorithm","NoSourceSince"}.intersection(version.get("antiFeatures",{})):continue
        app=version["manifest"]
        f=version["file"]
        groups=[name for k in meta.get("categories",[]) for name in [k,*labels(categories.get(k,{}).get("name",{}))]]
        allowed[package]=dict(package=package,names=names,author=meta.get("authorName",""),summaries=summaries,
            keywords=[package,*summaries,*groups],description=[s[:480] for s in labels(meta.get("description",{}))],
            added=meta["added"],file=f["name"],size=f["size"],
            hash=f["sha256"],code=app["versionCode"],version=app.get("versionName",str(app["versionCode"])),signer=preferred)
    return allowed


if __name__=="__main__":
    blob=Path(sys.argv[1]).read_bytes()
    if hashlib.sha256(blob).hexdigest()!=sys.argv[2]:
        raise SystemExit("Index integrity check failed")
    json.dump(select(json.loads(blob)),sys.stdout,ensure_ascii=False,separators=(",",":"))
