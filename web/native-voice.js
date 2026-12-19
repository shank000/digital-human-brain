import {phoneMic} from './mobile-audio.js'
const $=id=>document.getElementById(id)
const write=(el,s)=>{if(el.textContent!==s)el.textContent=s}
const clock=s=>[Math.floor(s/60),s%60].map(n=>String(n).padStart(2,'0')).join(':')
const read=k=>{try{return localStorage.getItem(k)}catch{return null}}
const save=(k,v)=>{try{localStorage.setItem(k,v)}catch{}}
const channel='digitalhuman-call-v4',yieldMode='digitalhuman-yield-mode',toneMode='digitalhuman-asr-tone'

export function setupNativeVoice({beforeStart,onNeedKey,onActive,onInterrupt,position,remaining,easeAt,cut,wasPlaying,handover,onLevel=()=>{},micOptions=()=>({audio:true})}){
  const mode=$('voice-mode'),panel=$('voice-panel'),mic=$('mic')
  const status=$('native-voice-status'),strip=$('live-strip'),stage=$('live-stage')
  const caption=$('native-voice-caption'),visitor=$('live-visitor')
  const bars=[...strip.querySelectorAll('.live-wave i')]
  let sense=read(toneMode)!=='off'
  let secret='',provided=false,selected=read(channel),fast=read(yieldMode)==='cut'
  let session=null,noteTimer,room,model
  const native=()=>mode.value==='native'
  const note=(message,ttl=0)=>{
    clearTimeout(noteTimer);noteTimer=null
    write(status,message);status.hidden=!message
    if(ttl)noteTimer=setTimeout(()=>note(''),ttl)
  }
  function paint(){
    mode.value=selected||(provided?'native':'original')
    write(mode.querySelector('span'),native()?'全双工':'录音')
    $('voice-controls').classList.toggle('live',native())
    for(const option of panel.querySelectorAll('[data-voice]'))
      option.setAttribute('aria-pressed',String(option.dataset.voice===mode.value))
    $('live-soft').setAttribute('aria-pressed',String(!fast))
    $('live-fast').setAttribute('aria-pressed',String(fast))
    write($('live-policy'),fast?'听到你开口就收声，通话继续。':'听出你要插话就停下来。只剩几个字时说完，轻声附和不会打断她。')
    $('live-emotion').setAttribute('aria-checked',String(sense))
    $('live-emotion').disabled=!!session
    write($('live-sense-info'),sense?'通话音频也发给千问 ASR 识别语气，另计约 1.19 元/小时。'+(session?'挂断后可更改。':''):'仅用千问 4.0 听写，保留语速、音高和停顿线索。')
    if(!session){
      mic.title=native()?'开始全双工通话 · 按连接时长计费':'录音后发送至 DeepSeek 转写'
      mic.setAttribute('aria-label',native()?'开始全双工通话':'录制语音')
    }
  }
  function menu(open){
    panel.hidden=!open
    mode.setAttribute('aria-expanded',String(open))
    if(open)note('')
  }
  mode.onclick=()=>menu(panel.hidden)
  document.addEventListener('pointerdown',e=>{if(!panel.hidden&&!panel.contains(e.target)&&!mode.contains(e.target))menu(false)})
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&!panel.hidden){menu(false);mode.focus();e.stopPropagation()}
  },true)
  $('live-config').onclick=()=>{menu(false);onNeedKey()}
  function select(value){
    if(value!==mode.value&&session)clean()
    selected=value;save(channel,value);paint();menu(false)
    if(native()&&!secret&&!provided)onNeedKey()
    else mic.focus()
  }
  panel.querySelectorAll('[data-voice]').forEach(option=>option.onclick=()=>select(option.dataset.voice))
  function policy(immediate){
    fast=immediate;save(yieldMode,fast?'cut':'soft')
    session?.node?.port.postMessage({immediate:fast})
    if(session?.ws?.readyState===WebSocket.OPEN)session.ws.send(JSON.stringify({type:'policy',fast}))
    paint()
  }
  $('live-emotion').onclick=()=>{if(!session){sense=!sense;save(toneMode,sense?'on':'off');paint()}}
  $('live-fast').onclick=()=>policy(true)
  $('live-soft').onclick=()=>policy(false)
  document.addEventListener('click',e=>{
    if(!e.target.closest('#native-voice-save'))return
    e.preventDefault()
    const field=$('native-voice-key'),msg=$('native-voice-key-status')
    const v=field.value.trim();field.value=''
    if(!/^sk-[A-Za-z0-9._-]{12,440}$/.test(v)||v.startsWith('sk-sp-')){
      msg.textContent='全双工需要千问按量付费密钥。';return
    }
    secret=v;select('native');msg.textContent='本页已设置。通话从主页麦克风开始。'
  })
  function clean(message=''){
    const s=session
    if(s){
      clearInterval(s.watch);clearTimeout(s.timeout)
      const {ws,stream,ctx,node,speaker}=s
      if(s.ready&&wasPlaying()){
        const playback=cut()
        if(playback&&ws?.readyState===WebSocket.OPEN)ws.send(JSON.stringify({type:'position',playback}))
      }
      session=null
      s.encoder?.close()
      if(ws){
        ws.onopen=ws.onmessage=ws.onerror=ws.onclose=null
        ws.close()
      }
      if(node){
        node.port.onmessage=null
        node.disconnect()
        if(s.routed){
          speaker.disconnect(node)
          speaker.connect(ctx.destination)
        }
      }
      s.src?.disconnect()
      if(stream)for(const t of stream.getTracks()){t.onended=null;t.stop()}
      // The room owns its context. Closing it would silence the next normal turn.
      $('room').classList.remove('calling')
      strip.hidden=$('call-subtitles').hidden=true
      caption.textContent=visitor.textContent=''
      onActive(false)
    }
    menu(false);paint();note(message,message?7400:0)
  }
  function interrupt(){
    if(!session)return
    session.node?.port.postMessage({yield:true})
    caption.hidden=true
    onInterrupt()
  }
  $('live-now').onclick=interrupt
  function subtitle(el,text,limit){
    const tail=text.slice(-limit),split=tail.search(/[，。？！…]/)
    write(el,text.length>limit?(split>=0&&split<18?tail.slice(split+1):'…'+tail):text)
    el.hidden=!text
  }
  // Only show text that the normal room presented. Provider-initiated text,
  // speech and task suggestions have no route to the caption or speaker.
  function spoken(text,id){
    const s=session
    if(!s?.ready||s.prior===id||!text||s.line===text&&s.lineId===id)return
    s.line=text;s.lineId=id;s.spokeAt=performance.now()
    subtitle(caption,text,66)
  }
  function refresh(s){
    if(session!==s||!s.ready)return
    const now=performance.now(),age=now-s.ready
    const speaking=now-s.output<220
    const busy=['thinking','initiating','planning','studying'].includes(s.phase)
    write($('live-time'),clock(Math.floor(age/1000)))
    const label=s.muted?'扬声器静音':s.talking&&speaking?'边听边说':speaking?'数字人在说':
          s.talking?'在听你说':busy?'MAX 推敲中':s.phase==='speaking'?'准备开口':'通话中'
    write(stage,label)
    $('live-now').disabled=!speaking&&!busy&&!wasPlaying()
    if(now-s.heardAt>6000)visitor.hidden=true
    if(now-s.spokeAt>6400&&!speaking)caption.hidden=true
    const track=s.stream.getAudioTracks()[0]
    if(s.ctx.state!=='running')return note('浏览器暂停了声音，点一下通话栏恢复。')
    if(!track?.enabled||track.muted)return note('麦克风暂时没有输入，请检查系统静音。')
    if(age>4500&&!s.sent)return note('没有收到麦克风音频，请检查输入设备。')
    if(age>7500&&!s.signal)return note('没有检测到输入音量，请检查麦克风。')
    if(s.phase==='idle'&&s.error)return note(s.error)
    if(!status.hidden&&!noteTimer)note('')
  }
  strip.addEventListener('click',()=>{if(session?.ctx?.state==='suspended')session.ctx.resume().catch(()=>{})})
  async function start(){
    if(session)return
    if(!secret&&!provided){onNeedKey();return}
    if(room?.active)return note('数字人已在另一个页面通话，请先结束那边的通话。',6000)
    if(room?.output!=='room')return note('语音服务正在切换，请稍后刷新画室。',6000)
    menu(false);note('')
    const s={sent:0,ready:0,output:-Infinity,signal:false,muted:false,talking:false}
    session=s
    paint()
    const active=()=>session===s
    try{
      Object.assign(s,await beforeStart())
      if(!active())return
      $('room').classList.add('calling')
      caption.hidden=visitor.hidden=true
      $('call-subtitles').hidden=strip.hidden=false
      $('live-now').disabled=true
      delete strip.dataset.tone
      strip.title=sense?'语气识别连接中':'仅听写'
      write(stage,'正在连接');write($('live-time'),'00:00')
      onActive(true)
      const options=micOptions()
      const stream=await navigator.mediaDevices.getUserMedia({audio:{...options.audio,channelCount:1,echoCancellation:true,noiseSuppression:true}})
      if(!active()){stream.getTracks().forEach(t=>t.stop());return}
      s.stream=stream
      stream.getAudioTracks()[0].onended=()=>active()&&clean('麦克风已断开。')
      const node=s.node=new AudioWorkletNode(s.ctx,'digitalhuman-listener',{numberOfInputs:2,numberOfOutputs:1,
          outputChannelCount:[1],channelCount:1,channelCountMode:'explicit',processorOptions:{reference:true,live:true,immediate:fast}})
      node.onprocessorerror=()=>active()&&clean('音频处理停止，请重新连接。')
      s.src=s.ctx.createMediaStreamSource(stream)
      s.src.connect(node,0,0)
      s.speaker.connect(node,0,1)
      node.connect(s.ctx.destination)
      s.speaker.disconnect(s.ctx.destination)
      s.routed=true
      const encoder=await phoneMic(packet=>{
        if(active()&&s.ws?.readyState===WebSocket.OPEN)s.ws.send(packet)
      },()=>active()&&clean('手机音频编码中断，请重新连接，将使用原始音频。'))
      if(!active()){encoder?.close();return}
      s.encoder=encoder
      const ws=s.ws=new WebSocket(location.origin.replace(/^http/,'ws')+'/api/native-voice')
      const send=(type,fields={})=>ws.send(JSON.stringify({type,...fields}))
      s.timeout=setTimeout(()=>active()&&clean('连接语音超时，请检查网络和按量权限。'),18500)
      ws.onopen=()=>send('start',{key:secret,output:'room',emotion:sense,fast,mic_codec:encoder?'opus':undefined})
      ws.onclose=()=>active()&&clean('全双工连接已关闭。')
      ws.onerror=()=>active()&&clean('无法连接全双工服务。')
      ws.onmessage=({data})=>{
        if(!active()||typeof data!=='string')return
        try{
          const e=JSON.parse(data)
          if(e.type==='ready'&&!s.ready){
            if(e.output!=='room'||e.reasoning_effort!=='max')return clean('未确认数字人的 DeepSeek MAX 通道。')
            if(e.mic_codec!=='opus'){s.encoder?.close();s.encoder=null}
            clearTimeout(s.timeout)
            s.ready=performance.now();s.watch=setInterval(()=>refresh(s),150);refresh(s)
          }else if(e.type==='quiet'){cut();caption.hidden=true;visitor.hidden=true}
          else if(e.type==='ease'&&position()?.playing===e.playing){
            const releaseMs=easeAt()
            if(releaseMs!==null)node.port.postMessage({releaseMs})
          }
          else if(e.type==='perception'){
            strip.dataset.tone=e.active?'on':'off'
            strip.title=e.active?'千问正在识别语气':'语气识别未连接'
            if(!e.active)note(e.message,7600)
          }
          else if(e.type==='handover'&&s.talking&&!s.muted&&!fast&&!wasPlaying()){
            handover?.(e.value,e.delivery)
          }
          else if(e.type==='end')clean(e.message)
          else if(e.type==='note')note(e.message,6000)
          else if(e.type==='partial'||(e.type==='text'&&e.who==='你')){
            s.heardAt=performance.now()
            s.error=''
            subtitle(visitor,e.value,48)
          }
        }catch(err){clean(err instanceof SyntaxError?'通话数据格式异常。':err.message)}
      }
      node.port.onmessage=({data:d})=>{
        if(!active()||d.kind!=='frame'||!s.ready||ws.readyState!==WebSocket.OPEN)return
        if(ws.bufferedAmount>(s.encoder?12000:64000)){clean('上传音频持续积压，请检查连接。');return}
        if(s.encoder)s.encoder.send(d.pcm)
        else ws.send(d.pcm.buffer)
        s.sent++
        s.signal||=d.rms>.0006
        if(d.talking!==s.talking){
          s.talking=d.talking
          send('speech',{active:s.talking})
          if(s.talking)visitor.hidden=true
        }
        if(d.yielded){
          const playback=cut()
          if(playback)send('cut',{playback})
        }else if(s.sent%5===0&&wasPlaying()){
          const playback=position()
          if(playback)send('position',{playback,remaining:remaining()})
        }
        if(d.speaker>.002)s.output=performance.now()
        if(s.sent%4===0){
          onLevel(d.talking)
          const n=Math.min(1,Math.max(d.rms,d.speaker)*14)
          s.meter??=Array(bars.length).fill(0)
          s.meter.push(n);s.meter.shift()
          bars.forEach((bar,k)=>bar.style.height=(5+22*s.meter[k])+'px')
        }
      }
    }catch(err){
      if(!active())return
      clean(err.name==='NotAllowedError'?'麦克风或声音播放未获允许，请检查浏览器权限。':
        err.name==='NotFoundError'?'找不到麦克风。':err.name==='NotReadableError'?'麦克风正被占用。':err.message||'通话未能开始。')
    }
  }
  addEventListener('pagehide',()=>{clean();secret=''})
  document.addEventListener('visibilitychange',()=>{if(document.hidden&&session)clean('画室已转到后台，通话结束。')})
  paint()
  return {selected:native,active:()=>!!session,start,toggle:()=>session?clean():start(),stop:()=>clean(),caption:spoken,
    configure:(live,phase,state)=>{
      room=live;model=state
      if(session){
        session.phase=phase
        if(model?.error!==session.lastError){session.lastError=model?.error;session.error=model?.error}
      }
      if(provided!==!!live?.configured){provided=!!live?.configured;if(!session)paint()}
    },
    phrase:active=>session?.node?.port.postMessage({phrase:active}),
    talking:()=>!!session?.talking,
    muted:()=>!!session?.muted,
    mute:()=>{if(session){session.muted=!session.muted;session.node?.port.postMessage({muted:session.muted})}}}
}
