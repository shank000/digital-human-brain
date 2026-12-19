"""Verify the POP909 public research corpus. Default checks only the local copy."""
from pathlib import Path
import argparse,sys,hashlib,os,tempfile,time,statistics,json
from zipfile import ZipFile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman import scores

def verify(path,check_all):
    if hashlib.sha256(path.read_bytes()).hexdigest()!=scores.BUNDLE_SHA:
        raise RuntimeError("整包校验失败，保留原曲谱。")
    if not check_all:
        return
    timings=[]
    failures=[]
    durations=[]
    with ZipFile(path) as z:
        for key,(i,title,artist,sha) in scores.CATALOG.items():
            start=time.perf_counter()
            try:
                data=z.read(f"POP909/{i}/{i}.mid")
                item=scores.extract(key,data)
                timings.append(1000*(time.perf_counter()-start))
                durations.append(item["seconds"])
            except Exception as e:
                failures.append([i,title,type(e).__name__,str(e)[:64]])
    print(json.dumps(dict(success=len(timings),failed=len(failures),median_ms=round(statistics.median(timings),2),
         min_s=min(durations),max_s=max(durations),short=sum(v<5 for v in durations),problems=failures[:14]),ensure_ascii=False),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--download",action="store_true")
    p.add_argument("--all",action="store_true")
    args=p.parse_args()
    out=scores.BUNDLE
    if out.is_file():
        return verify(out,args.all)
    if not args.download:
        p.error("当前尚未缓存。加 --download 从作者仓库获取公开曲谱。")
    import httpx
    out.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        dest=Path(tmp)/"scores.zip"
        with httpx.stream("GET",scores.FILES+"POP909.zip",timeout=55) as r,dest.open("wb") as f:
            r.raise_for_status()
            for data in r.iter_bytes():
                if f.tell()+len(data)>25*1024**2:
                    raise RuntimeError("曲谱大小超出预期。")
                f.write(data)
        verify(dest,args.all)
        dest.rename(out)

if __name__=="__main__":
    main()
