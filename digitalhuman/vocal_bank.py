"""Verified cloud takes of fixed test lines and non-personal vocal cues only."""
from functools import lru_cache
from pathlib import Path
import hashlib
import logging
import json

FOLDER=Path(__file__).resolve().parent/"recordings"
AUDITION=("你今天就要走？","你今天就要走。","我说的是明天再去。","原来你还记得啊。我以为你早就忘了。")


# Performance-only, paired with the room's fixed voice. Never transcript entries.
INTERJECTIONS={
    "想词":("怎么说呢……","那个……","说起来啊……"),
    "回忆":("唔，哪次来着……","我捋捋啊……","嗯，之前……"),
    "斟酌":("嗯，让我想想。","唔，有点难选。","哎，这个嘛……"),
    "推敲":("等会儿啊……","我理一下。","嗯，从哪儿说起呢……"),
    "疑惑":("欸，等一下……","嗯？我想想……","咦，这个……"),
    "犯困":("唔……等会儿。","嗯……慢点儿。"),
}
STUDIO_CUES=tuple(v for group in INTERJECTIONS.values() for v in group)


@lru_cache(maxsize=3)
def recordings(pack="intonation"):
    """Decode once, outside the event loop. Never play a partially verified pack."""
    import av
    from .cloud import VOCALS
    if pack=="inbetween":
        speakers,lines=("lingxin",),STUDIO_CUES
    elif pack=="intonation":
        speakers,lines=("stella","tide"),(*VOCALS,*AUDITION)
    elif pack=="lingxin":
        speakers,lines=("lingxin",),VOCALS
    else:
        raise ValueError("unknown voice pack")
    try:
        index=json.loads((FOLDER/(pack+".json")).read_text("utf8"))
        with av.open(str(FOLDER/(pack+".flac"))) as stream:
            parts=[]
            for frame in stream.decode(audio=0):
                if frame.sample_rate!=24000 or frame.format.name!="s16" or len(frame.layout.channels)!=1:
                    raise ValueError("unexpected audio format")
                parts.append(frame.to_ndarray().tobytes())
        raw=b"".join(parts)
        table={}
        offset=0
        for item in index:
            key=item["voice"],item["text"]
            if key[0] not in speakers or key[1] not in lines:
                raise ValueError("unknown cue")
            size=item["samples"]
            if type(size)!=int or not 2400<=size<=120000:
                raise ValueError("invalid length")
            samples=raw[offset:offset+size*2]
            if hashlib.sha256(samples).hexdigest()!=item["sha256"]:
                raise ValueError("checksum mismatch")
            offset+=size*2
            table.setdefault(key,[]).append(samples)
        if offset!=len(raw):
            raise ValueError("index length mismatch")
        return {k:tuple(v) for k,v in table.items()}
    except (OSError,ValueError,TypeError,KeyError,av.error.FFmpegError) as exc:
        logging.getLogger("digitalhuman").warning("短音库不可用，转用同音色云端合成。请检查 recordings/%s 文件（%s）",pack,exc)
        return {}
