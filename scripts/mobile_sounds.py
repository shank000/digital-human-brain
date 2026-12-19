"""Build the optional room and response sounds from verified local recordings."""
import base64
import io
import json
from pathlib import Path
import re
import sys
import wave

import av
import numpy as np


ROOT = Path(__file__).resolve().parents[1]


def encode(path):
    with wave.open(str(path)) as audio:
        assert (audio.getframerate(),audio.getsampwidth(),audio.getnchannels())==(24000,2,1)
        samples=np.frombuffer(audio.readframes(audio.getnframes()),dtype="<i2")
    return encode_pcm(samples)


def encode_pcm(samples):
    output=io.BytesIO()
    with av.open(output,mode="w",format="ogg") as mux:
        stream=mux.add_stream("libopus",rate=24000)
        stream.cctx.layout="mono"
        stream.cctx.bit_rate=40000
        frame=av.AudioFrame.from_ndarray(samples.reshape(1,-1),format="s16",layout="mono")
        frame.sample_rate=24000
        frame.pts=0
        mux.mux(stream.encode(frame))
        mux.mux(stream.encode())
    return base64.b64encode(output.getvalue()).decode("ascii")


def thought_sounds():
    """No microphone audio or phrases. Use the matching TTS voice for each take."""
    sys.path.insert(0,str(ROOT))
    from digitalhuman.vocal_bank import recordings
    lines={"嗯……":"hum","唔……":"muse","嗯？":"wonder","啊？":"startled","哦！":"bright"}
    cues={}
    for (voice,text),takes in recordings("lingxin").items():
        if text not in lines:continue
        for i,take in enumerate(takes):
            cues[f"{voice}-{lines[text]}-{i}"]=encode_pcm(np.frombuffer(take,dtype="<i2"))
    if len(cues)!=8:raise ValueError("核对龙安灵心短音清单")
    return cues


if __name__=="__main__":
    assets=ROOT/"web"/"assets"
    (assets/"thought-voice.json").write_text(json.dumps(thought_sounds(),separators=(",",":")),encoding="ascii")
    if "--thought-only" in sys.argv:sys.exit(0)
    credits=(ROOT/"licenses"/"FSD50K.txt").read_text("utf8")
    names=set(re.findall(r"^([a-z-]+)\.wav\s+/",credits,re.M))
    if len(names)!=10:
        raise ValueError("核对动作音频清单和来源")
    cues={name:encode(assets/"breath"/(name+".wav")) for name in sorted(names)}
    (assets/"phone-breath.json").write_text(json.dumps(cues,separators=(",",":")),encoding="ascii")
