"""The phone transport cannot stretch the room clock or drop word boundaries."""
import base64
import json
import av
import numpy as np
import pytest
from digitalhuman.mobile_audio import Speaker, Microphone, negotiated
from digitalhuman.voice import RATE


def tone(n, rate=RATE):
    return (10000*np.sin(2*np.pi*209*np.arange(n)/rate)).astype("<i2")


def test_opus_preserves_word_positions_and_short_tail():
    original=tone(RATE*3+37)
    speaker=Speaker()
    wire=[]
    marks=[]
    pos=0
    for n in (1,98,330,51,653,1501,10000,8536,319,410,137,5500,23000,42000):
        data=original[pos:pos+n]
        if not data.size:break
        pos+=data.size
        marks.append((pos,len(marks)+1))
        wire.extend(speaker.push(data.tobytes(),[(data.size,len(marks))]))
    assert pos==original.size
    assert wire, "the first phrase must stream before end-of-speech"
    wire.extend(speaker.finish())
    assert len(json.dumps(wire))<len(base64.b64encode(original.tobytes()))//3
    assert not list(speaker.finish())
    actual=[]
    heard=[]
    dec=av.CodecContext.create("libopus","r")
    dec.layout="mono"
    dec.format="s16"
    dec.open()
    pos=0
    for msg in wire:
        assert 1<=len(msg["opus"])<=4
        out=np.concatenate([f.to_ndarray().flatten() for b64 in msg["opus"]
                            for f in dec.decode(av.Packet(base64.b64decode(b64)))])
        first=msg.get("skip",0)
        heard.append(out[first*2:(first+msg["samples"])*2:2])
        actual.extend((pos+sample,index) for sample,index in msg.get("ends",[]))
        pos+=msg["samples"]
    assert pos==len(original)
    assert actual==marks
    assert np.corrcoef(np.concatenate(heard),original)[0,1]>.99


@pytest.mark.parametrize("n",[1,324,325,479,480,481,2471])
def test_cut_does_not_add_padding(n):
    encoder=Speaker()
    for _ in range(2):
        packets=[*encoder.push(tone(n).tobytes(),[(n,7)]),*encoder.finish()]
        assert sum(p["samples"] for p in packets)==n
        assert packets[-1]["ends"]==[[packets[-1]["samples"],7]]


def test_each_phone_mic_packet_returns_one_full_cloud_frame():
    mic=Microphone()
    for _ in range(150):
        frame=mic.frame(b"\xf8\xff\xfe")
        assert len(frame)==640
    for bad in (b"",bytes(1300),b"\xf0\xff\xfe"):
        with pytest.raises(ValueError):
            mic.frame(bad)


def test_missing_encoder_keeps_pcm():
    def unavailable():
        raise ValueError("no libopus")
    assert negotiated(unavailable) is None
