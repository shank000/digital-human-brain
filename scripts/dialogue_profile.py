"""Extract aggregate patterns from the published LCCC splits, no quotes or user data."""
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import sys
import re

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.colloquial import context,features

DIGESTS={"valid":"d09cda22d341034a811e4eb323f69708276f150349ed58f18b9e9d9865d55f41",
         "test":"1419aa9b3b6075d9bfed78b42ad5e25f0e4d740836bfe0bc6d1ddca7ec6d311d"}


def count(folder,part):
    raw=gzip.decompress((folder/("lccc_base_"+part+".jsonl.gz")).read_bytes())
    if hashlib.sha256(raw).hexdigest()!=DIGESTS[part]:
        raise ValueError("语料指纹不符，请核对 silver/lccc 的 base 分片。")
    groups=defaultdict(Counter)
    summary=Counter()
    for row in raw.splitlines():
        dialog=[re.sub(r"\s+","",x) for x in json.loads(row)]
        summary.update(dialogues=1,utterances=len(dialog),verdict=sum(bool(
            re.search(r"我(?:更|不太|就不|不)认(?![识为定错真同可领证输亲得账帐命栽路字知生人养])",x)) for x in dialog))
        for a,b in zip(dialog,dialog[1:]):
            if not a or not b or re.search(r"https?://|[0-9]{7}|@|<[^>]*>",a+b):continue
            groups[context(a)].update((*features(b),"total"))
    return dict(summary),dict(groups)


def build(folder):
    valid,fit=count(folder,"valid")
    test,holdout=count(folder,"test")
    gap={ctx:round(max(abs(g[k]/g["total"]-holdout[ctx][k]/holdout[ctx]["total"])
                      for k in g if k!="total"),4) for ctx,g in fit.items()}
    return dict(source="https://huggingface.co/datasets/silver/lccc",digests=DIGESTS,
                sample=valid,holdout=test,max_abs_gap=gap,following=fit)

if __name__=="__main__":
    print(json.dumps(build(Path(sys.argv[1])),indent=2,ensure_ascii=False))
