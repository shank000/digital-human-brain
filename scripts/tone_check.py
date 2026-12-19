"""Audition a single public test phrase over the real speech path; no mic, no chat."""
import asyncio
import argparse
import json
from pathlib import Path
import sys
import numpy as np
import parselmouth
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from digitalhuman.cloud import DeepSeek
from digitalhuman.config import Config
from digitalhuman.server import Speech
from digitalhuman import voice

TEXT="等一下，你刚才说的是真的？"
CASES=[
    ("平静","平静","",.42,.80),
    ("反讽","平静","反讽",.92,.92),
    ("郑重","平静","严肃",.96,.89),
    ("微恐","害怕","试探",.13,.65),
    ("害怕","害怕","颤声",.53,.50),
    ("惊恐","慌张","惊惧",.97,.67),
    ("僵住","害怕","僵住",.94,.09),
    ("绝望","难过","无力",.95,.08)
]


class Take:
    def __init__(self,pcm):
        self.pcm=pcm
    async def speech(self,text,which):
        for i in range(0,len(self.pcm),9600):
            yield self.pcm[i:i+9600]


def measure(pcm):
    samples=np.frombuffer(pcm,dtype='<i2')/32768
    hz=parselmouth.Sound(samples,sampling_frequency=voice.RATE).to_pitch(
        pitch_floor=95,pitch_ceiling=520).selected_array["frequency"]
    hz=hz[hz>0]
    if not len(hz) or not np.isfinite(samples).all() or max(abs(samples))>=1:
        raise ValueError("音频没有稳定发声或越界")
    return {"seconds":round(len(samples)/voice.RATE,3),"median_hz":round(float(np.median(hz)),2),
            "span_hz":round(float(np.ptp(np.percentile(hz,[10,90]))),2),
            "rms_db":round(float(20*np.log10(np.sqrt(np.mean(samples**2)))),2),
            "peak":round(float(abs(samples).max()),4)}


async def run(out,listen=False):
    out.mkdir(parents=True,exist_ok=True)
    api=DeepSeek(Config.from_env().token)
    try:
        take=Take(b"".join([p async for p in voice.speaking(api,TEXT,"stella")]))
    finally:
        await api.close()
    stats={}
    all_pcm=[]
    for i,(name,mood,color,amount,control) in enumerate(CASES,1):
        nuances=dict(force=amount,control=control,depth=amount,
                     alarm=amount if mood in ("害怕","慌张") else 0.,hollow=amount if color=="无力" else 0.)
        item=Speech(text=TEXT,voice_id="stella",mood=mood,color=color,intensity=amount,
                    accent=TEXT.index("真的"),nuance=nuances)
        pcm=b"".join([c async for c in item.render(take)])
        stats[name]=measure(pcm)
        (out/f"{i:02d}-{name}.wav").write_bytes(voice.wav(pcm))
        all_pcm.append(pcm)
        print(name,stats[name],flush=True)
    (out/"compare.wav").write_bytes(voice.wav(bytes(voice.RATE).join(all_pcm)))
    (out/"metrics.json").write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding="utf8")
    make_page(out)
    if listen:
        from intonation_check import compact
        api=DeepSeek(Config.from_env().token)
        check={}
        try:
            for i,(name,*_) in enumerate(CASES,1):
                heard=await api.transcribe((out/f"{i:02d}-{name}.wav").read_bytes())
                check[name]=dict(heard=heard,match=compact(heard)==compact(TEXT))
                print(name,heard,check[name]["match"],flush=True)
                (out/"asr.json").write_text(json.dumps(check,ensure_ascii=False,indent=2),encoding="utf8")
        finally:
            await api.close()


def make_page(out,dialogues=None):
    """One local page, no server and no playback until a clip is chosen."""
    import base64
    from html import escape
    import wave
    parts=[]
    rows=dialogues or [dict(group=name,file=f"{i:02d}-{name}.wav") for i,(name,*_) in enumerate(CASES,1)]
    for i,row in enumerate(rows,1):
        path=out/row["file"]
        name=escape(row["group"])
        scene=('<span class="scene"><span>'+escape(row["input"])+'</span><span class="reply">'+
               escape(row["utterance"])+'</span></span>') if dialogues else ""
        with wave.open(str(path)) as source:
            raw=np.frombuffer(source.readframes(source.getnframes()),dtype="<i2").astype(float)
        visual="".join(f'<i style="height:{max(6,int(np.percentile(abs(t),92)/280))}%"></i>'
                       for t in np.array_split(raw,60))
        wav=base64.b64encode(path.read_bytes()).decode("ascii")
        parts.append(f'<button class="clip" data-i="{i-1}" aria-pressed="false"><span class="idx">{i:02d}</span>'
                     f'<span class="name">{name}</span><span class="duration">{len(raw)/voice.RATE:.2f} s</span>'
                     f'<span class="wave" aria-hidden="true">{visual}</span><span class="play">▶</span>{scene}'
                     f'<audio preload="none" src="data:audio/wav;base64,{wav}"></audio></button>')
    template="""<!doctype html>
<html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>数字人 · 八种语气</title>
<style>
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 10% 4%,#244544,transparent 54%),#0d191d;color:#f4eee3;font:16px/1.6 "Microsoft YaHei",system-ui,sans-serif;min-height:100vh}
main{width:min(920px,90vw);margin:auto;padding:clamp(30px,7vh,75px) 0}
header,.line,.clip,.wave{display:flex;align-items:center}
header{justify-content:space-between;gap:24px}
.lead{letter-spacing:.16em;color:#a9cbc6;font-size:13px}
button{background:none;border:0;color:inherit;font:inherit;text-align:left;cursor:pointer}
button:focus-visible{outline:3px solid #f8c89b;outline-offset:4px}
#all{border:1px solid #d0b39777;border-radius:26px;padding:9px 18px;color:#fed1ac;font-size:14px}
h1{font:500 clamp(26px,4.6vw,46px)/1.55 "Noto Serif SC",STSong,SimSun,serif;margin:.7em 0 .25em;letter-spacing:.04em}
p{color:#b0c2bf;font-size:14px;margin:0}
section{display:grid;grid-template-columns:1fr 1fr;gap:14px 18px;margin:32px 0 18px}
.clip{position:relative;border:1px solid #a7c9c227;border-radius:15px;display:grid;grid-template-columns:27px 1fr 58px 40px;gap:2px 9px;padding:14px 19px;background:#ffffff06;min-width:0}
.idx,.duration{font:12px/1.4 monospace;color:#accac3}
.name{font-size:19px;letter-spacing:.11em}
.wave{height:34px;gap:2px;grid-column:2/4;color:#8bb5ae}
.wave i{flex:1;border-radius:2px;background:currentColor}
.play{grid-column:4;grid-row:1/3;align-self:center;justify-self:end;display:grid;place-items:center;width:36px;height:36px;border:1px solid #bad7cb55;color:#ecdbc1;border-radius:100%;font:12px Arial}
.clip:hover,#all:hover{background:#ffffff0e}.clip[aria-pressed=true]{background:#ffbb7e12;border-color:#fac79b90}
.clip[aria-pressed=true] .play{color:#1d2c29;background:#f7c69f}
.wave .heard{color:#ffbb83}
.scene{grid-column:1/-1;align-self:start;display:grid;gap:9px;color:#a4cecb;font-size:14px;overflow-wrap:anywhere}
.scene .reply{color:#f7ecdb;border-top:1px solid #a7c9c227;padding-top:9px;font-size:16px}
.clip:has(.scene){grid-template-rows:auto auto 1fr}
#now{min-height:26px;color:#f7c69f;font-size:14px}footer{border-top:1px solid #a7c9c230;color:#89aaa8;margin-top:17px;padding-top:15px;font-size:12px}
@media(max-width:680px){section{grid-template-columns:1fr;gap:10px}header{gap:6px}#all{padding:7px 14px}.clip{padding:11px 15px}.lead{font-size:12px}.wave{height:29px}}
</style>
<main><header><span class="lead">数字人　/　语气试听</span><button id="all">顺序播放</button></header>
<h1>「__PHRASE__」</h1>
<p>同一句话，同一段海星女声。点两种心情，听听她怎么说。</p>
<section>__CLIPS__</section><div id="now" role="status">选择一段开始试听</div>
<footer>DeepSeek 语音合成 · 24 kHz　｜　固定情境下的声音对照。实际交谈时，心情、意图和克制程度会一起影响语气。</footer></main>
<script>
const buttons=[...document.querySelectorAll('.clip')],all=document.querySelector('#all'),now=document.querySelector('#now')
let active=-1, series=false
function stop(){
 if(active>=0){
  const btn=buttons[active],a=btn.querySelector('audio')
  a.pause()
  a.currentTime=0
  btn.setAttribute('aria-pressed','false')
  btn.querySelector('.play').textContent='▶'
  btn.querySelectorAll('i').forEach(t=>t.classList.remove('heard'))
 }
 active=-1
 series=false
 all.textContent='顺序播放'
 now.textContent='选择一段开始试听'
}
function start(i,seq=false){
 stop()
 active=i
 series=seq
 const b=buttons[i]
 all.textContent='停止播放'
 b.setAttribute('aria-pressed','true')
 b.querySelector('.play').textContent='Ⅱ'
 now.textContent='正在播放　'+b.querySelector('.name').textContent
 b.querySelector('audio').play().catch(()=>{if(active===i){stop();now.textContent='播放失败，请检查浏览器声音权限。'}})
}
buttons.forEach((b,i)=>{
 const a=b.querySelector('audio'),bars=b.querySelectorAll('i')
 b.onclick=()=>active===i?stop():start(i)
 a.ontimeupdate=()=>{if(i===active)bars.forEach((bar,n)=>bar.classList.toggle('heard',n<bars.length*a.currentTime/a.duration))}
 a.onended=()=>{if(active===i){if(series&&i+1<buttons.length)start(i+1,true);else stop()}}
})
all.onclick=()=>active===-1?start(0,true):stop()
</script></html>"""
    if dialogues:
        template=(template.replace("八种语气","情境试听")
                  .replace("「__PHRASE__」","听听她怎么回")
                  .replace("同一句话，同一段海星女声。点两种心情，听听她怎么说。","每段对话独立开始。浅绿是给她的话，米白是数字人自己说的。点一段听她的声音。")
                  .replace("固定情境下的声音对照。实际交谈时，心情、意图和克制程度会一起影响语气。",
                           "虚构情境 · 语音输入使用文字模拟，回复和语气由数字人生成。仅收录有发声的轮次。"))
    (out/("情境试听.html" if dialogues else "试听.html")).write_text(
        template.replace("__PHRASE__",TEXT).replace("__CLIPS__","".join(parts)),encoding="utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--listen",action="store_true",help="让云端 ASR 转写八段合成语音，比较去掉标点后的文字")
    opts=parser.parse_args()
    asyncio.run(run(opts.out,opts.listen))
