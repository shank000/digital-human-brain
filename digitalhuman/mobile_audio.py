"""Opus only on the paired phone link. The room and both providers keep PCM."""
from base64 import b64encode
from fractions import Fraction
import logging

import av
import numpy as np

from .voice import RATE

log = logging.getLogger("digitalhuman")


def negotiated(codec):
    """An installation without libopus keeps the existing PCM wire format."""
    try:
        return codec()
    except (av.error.FFmpegError, ValueError) as exc:
        log.info("Phone Opus unavailable, using PCM: %s", type(exc).__name__)
        return None


class Speaker:
    """Keep the original 24 kHz word offsets across variable-size TTS chunks.

    Opus packet PTS starts negative because of encoder lookahead. Keep only
    the samples inside the original interval, including the final short packet.
    A scheduled pause or expression cue is a boundary, not a reason to pad speech.
    """
    def __init__(self):
        self.codec = None
        self._open()

    def _open(self):
        codec = av.CodecContext.create("libopus", "w")
        codec.sample_rate, codec.layout, codec.format = RATE, "mono", "s16"
        codec.bit_rate = 56000
        codec.options = {"application": "audio", "frame_duration": "20"}
        codec.open()
        self.codec = codec
        self.samples = 0
        self.marks = []

    def _batches(self, packets):
        # Bound each WebCodecs batch to 80 ms even on a whole-file cache hit.
        batch = []
        for index, packet in enumerate(packets):
            start, end = packet.pts, packet.pts + packet.duration
            if not batch:
                first = start
            batch.append(b64encode(bytes(packet)).decode("ascii"))
            if len(batch) == 4 or index + 1 == len(packets):
                left = max(first, 0)
                data = {"opus": batch, "samples": end - left}
                if first < 0:
                    data["skip"] = -first
                if self.marks:
                    marks = [[i - left, word] for i, word in self.marks if left < i <= end]
                    if marks:
                        data["ends"] = marks
                        self.marks = [(i, word) for i, word in self.marks if i > end]
                yield data
                batch = []

    def push(self, pcm, marks=()):
        if not pcm:
            return
        if self.codec is None:
            self._open()
        self.marks.extend((self.samples + i, word) for i, word in marks)
        # Limit synchronous encoding time for large singing / preview buffers.
        for offset in range(0, len(pcm), RATE // 5):
            samples = np.frombuffer(pcm[offset:offset+RATE//5], dtype="<i2")
            frame = av.AudioFrame.from_ndarray(samples.reshape(1, -1), format="s16", layout="mono")
            frame.sample_rate = RATE
            frame.time_base = Fraction(1, RATE)
            frame.pts = self.samples
            self.samples += frame.samples
            yield from self._batches(self.codec.encode(frame))

    def finish(self):
        if self.codec is not None and self.samples:
            yield from self._batches(self.codec.encode(None))
            self.codec = None


class Microphone:
    """Turn one 20 ms browser Opus packet into one 16 kHz cloud frame."""
    def __init__(self):
        self.codec = av.CodecContext.create("libopus", "r")
        self.codec.sample_rate, self.codec.layout, self.codec.format = 48000, "mono", "s16"
        self.codec.open()
        self.resample = av.AudioResampler(format="s16", layout="mono", rate=16000)
        self.first = True

    def frame(self, data):
        if not 0 < len(data) <= 1275:
            raise ValueError("unexpected Opus packet size")
        frames = self.codec.decode(av.Packet(data))
        if len(frames) != 1 or frames[0].samples != 960 or frames[0].sample_rate != 48000:
            raise ValueError("expected one 20 ms microphone packet")
        pcm = b"".join(frame.to_ndarray().tobytes() for frame in self.resample.resample(frames[0]))
        # The resampler withholds a few samples once for its filter. Delay the
        # entire stream by that many samples instead of waiting one extra packet.
        if self.first and 576 <= len(pcm) < 640:
            pcm = bytes(640 - len(pcm)) + pcm
        self.first = False
        if len(pcm) != 640:
            raise ValueError("unexpected microphone frame duration")
        return pcm
