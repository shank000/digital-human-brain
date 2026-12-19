"""Index verified CrawlSinger-OS annotation files. No vocals, lyrics or notes in the index.

Pass the folder containing the unmodified annotations at the pinned revision
(see digitalhuman.songstudy). Do not unpack or execute any content of a TAR.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import tarfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from digitalhuman.songstudy import REVISION, INDEX, characters, fingerprint, WIDTH, annotation_path


FILES={
    "muchin":"857896bb90e9b62a83da4036ec14906feb11b0adb651bf1bb0aae0895f8f2d20",
    "songformdb":"b333d4a39c507c7e3c16cbc61d210422f9e944b446ec4a8dfd8c15bf10ff22ff",
    "m4singer":"dce9a97282ebab8c517e94dc044c264acd16247bbf35bc56812eac67ea0caeec",
    "opensinger":"e26a9cc3d7484efb2fadb56893bf9cf496930d1b6b3b4f12e352782e82bd6677",
    "gtsinger":"2890e0901aac25b190b29296b0d580f841a68853ce237734645584d1d668e656",
    "opencpop":"ee477f073078008adec6aa07045c0210b58ea94d16b6909628628f5b882d981e",
}


def records(source,file):
    if file.suffix==".tar":
        with tarfile.open(file,"r:") as archive:
            for member in archive:
                if member.isfile() and member.name.endswith("/metadata.json") and member.size<=220000:
                    raw=archive.extractfile(member).read()
                    row=json.loads(raw)
                    yield member.offset_data,raw,row["lyric"]
        return
    data=file.read_bytes()
    # Consecutive segments for the same singer and song share one range.
    first=last=0
    previous=None
    rows=[]
    for match in re.finditer(rb"\n  (\{\n.*?\n  \})",data,re.S):
        row=json.loads(match[1])
        name=row["item_name"]
        key=name.rsplit("#",1)[0] if source!="opencpop" else name[:4]
        if key!=previous or match.end(1)-first>175000:
            if rows:yield first,data[first:last],rows
            rows=[]
            first=match.start(1)
            previous=key
        rows.append(row)
        last=match.end(1)
    if rows:yield first,data[first:last],rows


def build(path):
    entries=[]
    titles=set()
    for source,digest in FILES.items():
        f=path(source)
        with f.open("rb") as fp:
            if hashlib.file_digest(fp,"sha256").hexdigest()!=digest:
                raise ValueError(f"Wrong {source} annotation revision")
        for at,raw,rows in records(source,f):
            words=characters("".join("".join(v["word"]) for v in rows))
            if len(words)<25:continue
            keys=[fingerprint(words[i:i+WIDTH]) for i in range(0,len(words)-WIDTH+1,max(WIDTH,(len(words)-WIDTH)//12))]
            if len(set(keys))>=2:
                title=""
                if source in ("muchin","songformdb"):
                    title=json.loads(raw).get("name") or ""
                elif source in ("m4singer","opensinger","gtsinger"):
                    parts=rows[0]["item_name"].split("#")
                    column=3 if source=="gtsinger" else 1
                    if len(parts)>column:title=re.sub(r"^\d+_","",parts[column])
                if title:=characters(re.split("[（(]",title)[0]):
                    titles.add(fingerprint(title))
                entries.append([source,at,len(raw),hashlib.sha256(raw).hexdigest(),list(dict.fromkeys(keys))])
    return {"revision":REVISION,"width":WIDTH,"titles":sorted(titles),"entries":entries}


def save(path,output):
    data=build(path)
    output.write_text(json.dumps(data,separators=(",",":"))+"\n",encoding="ascii",newline="\n")
    print(len(data["entries"]),"score references")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--out",type=Path,default=INDEX)
    args=parser.parse_args()
    save(lambda source:args.directory/annotation_path(source),args.out)
