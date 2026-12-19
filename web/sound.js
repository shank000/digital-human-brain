import {phoneAudio,phoneSpeaker} from './mobile-audio.js'
// Schedule mono speech PCM on the WebAudio clock. Drop queued audio on barge-in.
// Small, reproducible differences in coloration. Keep the selected speaker’s timbre.
export function voiceTone(ctx,style,out){
  const nodes=[]
  const add=node=>{if(nodes.length)nodes.at(-1).connect(node);nodes.push(node);return node}
  const filter=(type,hz,gain=0,q=.8)=>{
    const eq=add(ctx.createBiquadFilter())
    eq.type=type;eq.frequency.value=hz;eq.gain.value=gain;eq.Q.value=q
  }
  if(style==='close'||style==='air'){
    filter('highpass',70)
    filter('lowshelf',270,style==='close'?1.7:-.85)
    filter('peaking',2600,style==='close'?-.85:1.6,.93)
    filter('peaking',6350,style==='close'?-2.8:-1.2,1.15)
    filter('highshelf',8400,style==='close'?-1.1:1.3)
    const control=add(ctx.createDynamicsCompressor())
    control.threshold.value=-11
    control.knee.value=14
    control.ratio.value=1.38
    control.attack.value=.008
    control.release.value=.17
    const gain=add(ctx.createGain())
    gain.gain.value=.87
  }
  if(nodes.length)nodes.at(-1).connect(out)
  return {input:nodes[0]||out,disconnect:()=>nodes.forEach(n=>n.disconnect())}
}
// Only expose verified continuations. Keep quoted phrases intact and honor
// the speaker's chosen rests. Character offsets have to match Python strings.
export function captionPhrases(text,rests=[]){
  const result=[],breaks=new Set(rests),chars=Array.from(text)
  let start=0,quoted=false
  for(let i=0;i<chars.length;i++){
    if('《“「'.includes(chars[i]))quoted=true
    if('》”」'.includes(chars[i]))quoted=false
    if(quoted||i-start<4||chars.length-i<5)continue
    if(!breaks.has(i+1)&&!/[。？！，；!?…]/u.test(chars[i]))continue
    if(/[。？！?！…，”》」]/u.test(chars[i+1]))continue
    result.push(chars.slice(start,i+1).join(''))
    start=i+1
  }
  result.push(chars.slice(start).join(''))
  return result
}

export function playbackPosition(current,ctx,at=ctx?.currentTime){
  if(current?.actionId&&Number.isInteger(current.displayed))
    return {playing:current.actionId,displayed:current.displayed}
  if(!current?.actionId||!ctx)return undefined
  const instant=Math.min(at??ctx.currentTime,ctx.currentTime)-Math.max(0,ctx.outputLatency||0)
  const pause=current.pauseAt!=null&&instant>=current.pauseAt
  const silence=current.pauseAt!=null?Math.max(0,instant-current.pauseAt):current.gap||0
  const ms=current.started==null?0:Math.min(240000,Math.max(0,Math.round((instant-current.started-silence)*1000)))
  // A frame can be buffered far ahead. Only the audio device's clock counts.
  const heard=ms>0?(current.ends||[]).reduce((i,e)=>e.at<=instant?Math.max(i,e.end):i,0):0
  return {playing:current.actionId,played_ms:ms,in_pause:pause,heard}
}

// Only the final PCM packet gives a measured end. A gap in a still growing
// stream doesn't mean there is nothing left to say.
export function speechRemaining(current,ctx){
  if(!current?.actionId||!Number.isFinite(current.endAt)||!ctx)return null
  return Math.max(0,Math.round(1000*(current.endAt-ctx.currentTime+(ctx.outputLatency||0))))
}

export function speechBoundary(current,ctx){
  const remaining=speechRemaining(current,ctx)
  if(!current?.actionId||!ctx)return null
  if(current.started==null)return 0
  const pos=playbackPosition(current,ctx)
  if(pos?.played_ms&&remaining!==null&&remaining<=1350&&!pos.in_pause&&current.characters?.length){
    const suffix=current.characters.slice(pos.heard||0).join('').replace(/[^\p{L}\p{N}]/gu,'')
    const count=Array.from(suffix).length
    if(pos.heard?count<=5:remaining<=930&&count*remaining<=5*(pos.played_ms+remaining))return null
  }
  if(current.pauseAt!=null&&ctx.currentTime>=current.pauseAt)return 0
  const near=(current.ends||[]).filter(p=>p.at>ctx.currentTime+.075&&p.at<=ctx.currentTime+.37)
  // A punctuation boundary is better than a guessed fraction of a word.
  const phrase=near.find(p=>/[，、。？！…,.!?]/.test((current.characters?.[p.end-1]||'')+(current.characters?.[p.end]||'')))
  const next=phrase||near.find(p=>p.at>ctx.currentTime+.14)||near[0]
  return next?Math.round(1000*(next.at-ctx.currentTime)):210
}

// Text follows samples that have reached the output device. A provider without
// word offsets gets a conservative estimate, bounded by the queued audio. That
// estimate is for the display only and never becomes a playback receipt.
export function speechLine(current,ctx,through){
  const {characters,ends,started}=current
  const time=Math.min(through,ctx.currentTime-Math.max(0,ctx.outputLatency||0))
  if(started==null||time<=started)return ''
  let end=0,after=started
  for(const point of ends){
    if(point.at>time)break
    end=Math.max(end,point.end)
    after=point.at
  }
  if(!ends.length||time>ends.at(-1).at+.55){
    const until=Math.min(time,current.pauseAt??time)
    const delay=current.pauseAt==null&&after<(current.resumed??0)?current.gap:0
    const estimate=Math.floor(Math.max(0,until-after-delay)*3.7)
    end=Math.max(end,Math.min(characters.length-1,end+estimate))
  }
  if(end<=current.visible)return current.line
  current.visible=end
  return characters.slice(0,end).join('')
}

// Short normalized autocorrelation over the playing signal, not the mic.
// Decimate to about 8 kHz and accept only a distinct, periodic voiced peak.
export function voicePitch(wave,rate){
  const stride=Math.max(1,Math.round(rate/8000)),freq=rate/stride
  const last=Math.min(Math.ceil(freq/100),Math.floor(wave.length/stride/2))
  let prev=0,delayed=0
  for(let lag=Math.floor(freq/475)-1;lag<=last;lag++){
    let square=0,product=0
    for(let a=0,b=stride*lag;b<wave.length;a+=stride,b+=stride){
      const x=wave[a],y=wave[b]
      square+=x*x+y*y;product+=x*y
    }
    const corr=2*product/(square+1e-9)
    if(prev>.73&&prev>corr&&prev>delayed&&lag>Math.floor(freq/475)){
      const delta=(corr-delayed)/(2*(2*prev-delayed-corr))
      return freq/(lag-1+delta)
    }
    delayed=prev;prev=corr
  }
  return 0
}

export async function streamVoice(ctx, params, signal, onStart, onEnergy, style='close', speaker=ctx.destination,onCue=()=>{},beforeVoice=null) {
  const headers={'Content-Type':'application/json'}
  if(await phoneAudio())headers.Accept='application/x-ndjson; codec=opus'
  const res=await fetch('/api/voice/stream',{method:'POST',signal,headers,body:JSON.stringify(params)})
  if(!res.ok)throw Error((await res.json()).detail||'无法朗读')
  if(params.performance&&res.headers.get('X-DigitalHuman-Audio')!=='song'){
    await res.body?.cancel()
    throw Error('没有收到演唱音轨，请重新点歌')
  }
  const decoder=res.headers.get('X-Voice-Codec')==='opus'?phoneSpeaker(ctx):null
  const reader=res.body.pipeThrough(new TextDecoderStream()).getReader()
  const sampleRate=Number(res.headers.get('X-PCM-Rate'))||24000
  const pace=Number(res.headers.get('X-Voice-Rate'))||1
  const analyser=ctx.createAnalyser()
  analyser.fftSize=1024
  analyser.smoothingTimeConstant=.35
  analyser.connect(speaker)
  const tone=voiceTone(ctx,style,analyser)
  const wave=new Float32Array(analyser.fftSize), spectrum=new Float32Array(analyser.frequencyBinCount)
  let lastEnd=0, complete=false, text='', frame, started=false
  const queue=new Set(), cues=[]
  let pending=null,accentSent=false
  let drained
  const empty=new Promise(resolve=>{drained=resolve})
  function stop(){
    for(const src of queue){src.stop();src.disconnect()}
    queue.clear()
    cues.length=0;pending=null
    drained()
  }
  signal.addEventListener('abort',stop,{once:true})
  let lastProbe=-1,hz=0
  const audible=[]
  function follow(){
    if(signal.aborted)return
    while(cues.length&&ctx.currentTime>=cues[0].at)onCue(cues.shift())
    analyser.getFloatTimeDomainData(wave)
    let sum=0
    for(const x of wave)sum+=x*x
    const level=Math.min(1,Math.max(0,Math.sqrt(sum/wave.length)-.004)*8.8)
    let round=0,wide=0
    if(level>.03){
      // Relative energy in broad bands, not word or phoneme predictions.
      analyser.getFloatFrequencyData(spectrum)
      let bass=0,middle=0,high=0
      for(let i=2;i<spectrum.length&&i*ctx.sampleRate/analyser.fftSize<4000;i++){
        const hz=i*ctx.sampleRate/analyser.fftSize,amp=10**(spectrum[i]/20)
        if(hz<740)bass+=amp
        else if(hz<1650)middle+=amp
        else high+=amp
      }
      const total=bass+middle+high+.00001
      round=Math.min(1,Math.max(0,(bass-middle*.3-high)/total))
      wide=Math.min(1,1.7*high/total)
    }
    const stamp=ctx.currentTime
    if(level<.05)hz=0
    else if(stamp-lastProbe>=.029){hz=voicePitch(wave,ctx.sampleRate);lastProbe=stamp}
    const at=stamp-Math.min(.4,Math.max(0,ctx.outputLatency||0))
    audible.push({stamp,level,round,wide,hz})
    while(audible.length>1&&(audible[1].stamp<=at||audible.length>80))audible.shift()
    const out=audible[0]
    onEnergy(out.level,out.round,out.wide,lastEnd,out.hz,at)
    frame=requestAnimationFrame(follow)
  }
  function unpack(b64){
    const bytes=atob(b64)
    if(!bytes.length||bytes.length%2)throw Error('语音帧不完整')
    const buffer=ctx.createBuffer(1,bytes.length/2,sampleRate)
    const track=buffer.getChannelData(0)
    for(let j=0;j<track.length;j++){
      const v=bytes.charCodeAt(j*2)|(bytes.charCodeAt(j*2+1)<<8)
      track[j]=(v>32767?v-65536:v)/32768
    }
    return buffer
  }
  function enqueue(buffer,ends){
    const src=ctx.createBufferSource()
    src.buffer=buffer
    src.playbackRate.value=pace
    src.connect(tone.input)
    queue.add(src)
    src.onended=()=>{
      src.disconnect()
      queue.delete(src)
      if(complete&&!queue.size)drained()
    }
    const time=Math.max(lastEnd,ctx.currentTime+(started?.012:.095))
    if(pending){
      cues.push({...pending,at:time})
      pending=null
    }
    src.start(time)
    lastEnd=time+buffer.duration/pace
    const emphasis=at=>{
      if(accentSent||!params.intensity||params.performance||!params.strength)return
      accentSent=true
      cues.push({kind:'accent',at:Math.max(time,at-.055)})
    }
    if(!started&&params.accent===0)emphasis(time+.08)
    if(Array.isArray(ends))for(const [sample,end] of ends){
      if(Number.isInteger(end)&&end>0&&end<=420&&Number.isInteger(sample)&&sample>0&&sample<=Math.round(buffer.duration*sampleRate)){
        const at=time+sample/sampleRate/pace
        onCue({kind:'boundary',end,at})
        if(end===params.accent)emphasis(at)
      }
    }
    if(!started){
      started=true
      onStart(time)
      follow()
    }
  }
  try{
    while(true){
      const {done,value}=await reader.read()
      signal.throwIfAborted()
      if(done)break
      text+=value
      let i
      while((i=text.indexOf('\n'))>=0){
        const msg=JSON.parse(text.slice(0,i))
        text=text.slice(i+1)
        if(msg.error)throw Error(msg.error)
        if(msg.done){
          complete=true
          if(started)onCue({kind:'tail',at:lastEnd})
        }
        else if(msg.cue&&!complete){
          if(msg.cue.kind==='pause'&&msg.cue.scheduled){
            const gap=msg.cue.seconds
            if(!started||!Number.isFinite(gap)||gap<.12||gap>30)throw Error('停顿时间无效')
            const at=Math.max(ctx.currentTime,lastEnd)
            cues.push({...msg.cue,at})
            lastEnd=at+gap
          }else pending=msg.cue
        }
        else if(!complete&&(decoder?msg.opus:msg.pcm)){
          const audio=decoder?await decoder.decode(msg):unpack(msg.pcm)
          signal.throwIfAborted()
          if(!started&&beforeVoice){await beforeVoice();signal.throwIfAborted()}
          enqueue(audio,msg.ends)
        }
        else throw Error('语音帧格式无效')
      }
    }
    if(!started||!complete||text.trim())throw Error('合成中途断开，已保留字幕')
    if(queue.size)await empty
    signal.throwIfAborted()
  }finally{
    signal.removeEventListener('abort',stop)
    stop()
    cancelAnimationFrame(frame)
    tone.disconnect()
    analyser.disconnect()
    decoder?.close()
    reader.cancel().catch(()=>{})
  }
}

// Only an uncertain first clip can earn extra joining time. A clear word,
// manual release or interruption keeps its previous timing.
export function hearingWindow(id,kind,join,at,now,reason,occupied){
  if(reason==='manual')return {wait:0}
  const left=Math.max(0,at+join-now)
  if(!id||occupied||!['unclear','faint'].includes(kind)||now>=at+join+220)return {wait:left}
  const until=at+join+220
  return {wait:until-now,trial:{id,after:Math.max(at+join,now),until}}
}


// A clause that needs an object can be a complete ASR result and still leave
// the conversational floor open. Never add time to stop or cancel requests.
export function listeningGap(heard,overlap,clips){
  const raw=(heard.text||'').replace(/[\s，。？！,.!?…]/g,'')
  const words=raw.replace(/[嗯呃额唔]+$/u,'')||raw
  if(/^(?:别唱了|安静|停|停止|停一下|不用了|取消|算了|闭嘴|打住)$/.test(words))return 0
  // Recognition may punctuate a hesitation as a finished sentence. Keep the
  // floor open for explicit restarts and unfinished Mandarin lead-ins only.
  const restarting=/^(?:不是){2,}(?:我是说|我想说|我想问|我现在(?:呢)?(?:想)?)?$/.test(words)
  const openLead=/(?:我现在(?:呢)?(?:想|要|就想|只是想)?|我刚刚(?:呢)?(?:想|想说)?|我就是想|我还想|我在想|你知道吗我|怎么说呢|怎么讲呢)$/.test(words)
  if(restarting||openLead)return 1480
  const brief=heard.kind!=='speech'||heard.prosody?.发声跨度秒<.72
  const lead=overlap&&clips===1&&(brief||words.length<=4)||
    /(?:等一下|等一等|等会儿|我想问|我是说|我想说|其实我|听我说)$/.test(words)
  const unfinished=/(?:我是|意思是|想和你|我想|我说的|本来|其实|所以|然后|因为|想问|我要问|我不是想问|我想说|能不能|愿不愿意|不是说|想听|但是|可是|如果|比如|那个|还有|我不是|是想)$/.test(words)
  const missingTitle=/(?:[唱哼](?:一?首|一?段|一下)|想听你(?:唱|哼)|(?:[唱哼]|想听).{1,8}的)$/.test(words)
    && !/(?:随机|随便|随意|自己选|你选|挑一|你会的|爱听的|都行)/.test(words)
  return unfinished?1480:missingTitle?1280:lead?1010:clips>1?850:brief?540:0
}

// Only a completed, ordered batch may be committed. A draft can survive a
// failed combined recognition, but must never authorize a partial instruction.
export function heardBatch(pieces){
  const parts=pieces.map(slot=>slot.result)
  if(parts.some(p=>!p))return null
  const lost=pieces.some(({result,previous})=>result.kind!=='speech'&&previous)
  const text=pieces.map(({result,previous})=>result.kind==='speech'?result.text:previous||'').filter(Boolean).join(' ')
  if(lost||parts.some(p=>p.kind==='error')||text.length>1200||
     /(?:全部忘掉|清空|删除|忘记|忘掉|提醒|记得叫我|叫我记得|取消|改到|改期|延后|推迟|提前到)/.test(text))
    return {kind:'review',text,lost}
  return text?{kind:'speech',text}:parts.findLast(p=>p.kind!=='silent')||parts.at(-1)
}
