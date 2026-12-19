// A short, interruptible body sound goes through the same output reference as
// dialogue. It never creates an utterance, transcript, microphone turn or replay.
const clips=new Set(['yawn-stella','yawn-tide','yawn-stella-soft','yawn-tide-soft','cycle','nose','exhale','light','gasp','release'])
const phone=typeof document!=='undefined'&&document.documentElement?.dataset?.client==='mobile'
let bank,thoughts
function thoughtSounds(){
  return thoughts??=fetch('./assets/thought-voice.json',{priority:'low'}).then(response=>{
    if(!response.ok)throw Error('思考短音未就绪 · '+response.status)
    return response.json()
  }).catch(err=>{thoughts=null;throw err})
}
function mobileSounds(){
  return bank??=fetch('./assets/phone-breath.json',{priority:'low'}).then(response=>{
    if(!response.ok)throw Error('呼吸音频未就绪 · '+response.status)
    return response.json()
  }).catch(err=>{bank=null;throw err})
}
export function bodyAudio({permitted,soundscape,output,motion,load=async(ctx,name)=>{
  if(name.startsWith('lingxin-')){
    const clip=(await thoughtSounds())[name]
    return ctx.decodeAudioData(Uint8Array.from(atob(clip),c=>c.charCodeAt(0)).buffer)
  }
  if(phone){
    const clip=(await mobileSounds())[name]
    try{return await ctx.decodeAudioData(Uint8Array.from(atob(clip),c=>c.charCodeAt(0)).buffer)}
    catch(error){if(error.name!=='EncodingError')throw error}
  }
  const response=await fetch('./assets/breath/'+name+'.wav')
  if(!response.ok)throw Error('呼吸音频未就绪 · '+response.status)
  return ctx.decodeAudioData(await response.arrayBuffer())
}}){
  let serial=0,current=null,previous=-100,pendingLead=false,pendingThought=false
  const cache=new Map()
  function buffer(ctx,key){
    if(!cache.has(key))cache.set(key,load(ctx,key).catch(e=>{cache.delete(key);throw e}))
    return cache.get(key)
  }
  function prepare(ctx,voice,withThought=false){
    if(withThought&&ctx&&permitted()&&!globalThis.navigator?.connection?.saveData)thoughtSounds().catch(()=>{})
    if(phone){
      if(ctx&&permitted()&&!navigator.connection?.saveData)mobileSounds().catch(()=>{})
      return
    }
    if(ctx&&permitted())for(const key of ['yawn-'+voice,'yawn-'+voice+'-soft','nose','light','gasp','release']){
      if(clips.has(key))buffer(ctx,key).catch(()=>{})
    }
  }
  function stop(){
    serial++
    pendingLead=pendingThought=false
    if(!current)return
    const {node,level,ctx,kind}=current
    const now=ctx.currentTime
    current=null
    node.onended=null
    level.gain.cancelScheduledValues(now)
    level.gain.setValueAtTime(level.gain.value,now)
    level.gain.linearRampToValueAtTime(0,now+.018)
    node.onended=()=>{node.disconnect();level.disconnect()}
    node.stop(now+.022)
    if(kind!=='yawn')motion('breath',{name:'stop'})
    output(false)
  }
  async function play(kind,{voice='stella',gain=1,force=false,rate=1,soft=false,lead=false,thought=false}={}){
    const key=kind==='yawn'?'yawn-'+voice+(soft?'-soft':''):kind
    const voiced=thought&&/^lingxin-(hum-[012]|muse-[01]|(?:wonder|startled|bright)-0)$/.test(key)
    if((!voiced&&!clips.has(key))||!permitted(kind,lead,thought))return false
    const {ctx,speaker}=soundscape()
    if(!speaker||ctx?.state!=='running')return false
    const start=ctx.currentTime
    if(!force&&(current||start-previous<9))return false
    stop()
    const ticket=serial
    pendingLead=lead;pendingThought=thought
    let clip
    try{clip=await buffer(ctx,key)}catch(e){console.warn('数字人动作音未加载',e.message);return false}
    finally{if(ticket===serial)pendingLead=pendingThought=false}
    if(ticket!==serial||ctx.state!=='running'||!permitted(kind,lead,thought))return false
    const latency=ctx.currentTime-start
    if(latency>(kind==='yawn'?.53:.24))return false
    const node=ctx.createBufferSource(),level=ctx.createGain()
    const speed=Math.max(.92,Math.min(1.08,rate))
    level.gain.value=Math.max(.1,Math.min(gain,1.1))
    node.buffer=clip
    node.playbackRate.value=speed
    node.connect(level)
    level.connect(speaker)
    previous=ctx.currentTime
    current={node,level,kind,ctx,lead,thought,started:previous}
    node.onended=()=>{
      node.disconnect();level.disconnect()
      if(ticket===serial){current=null;output(false)}
    }
    if(kind!=='yawn')motion('breath',{name:voiced?(kind.includes('startled')||kind.includes('bright')?'gasp':'hum'):kind,seconds:clip.duration/speed})
    output(true)
    // The existing yawn gesture started with its own clock. Skip any already
    // elapsed lead-in rather than finishing a late sound over the next word.
    node.start(0,kind==='yawn'?latency:0)
    return true
  }
  // Fetch voice and the reflex in parallel. Wait only on already-buffered
  // speech, long enough to hear the accented part of an early intake.
  async function beforeVoice(){
    if(!current?.lead)return
    const {ctx,started,kind}=current
    const remaining=(kind==='gasp'?.43:.37)-(ctx.currentTime-started)
    if(remaining>.01)await new Promise(done=>setTimeout(done,remaining*1000))
  }
  function stopThought(){if(pendingThought||current?.thought)stop()}
  return {prepare,play,stop,stopThought,beforeVoice,get leading(){return pendingLead||!!current?.lead},get active(){return current?.kind||''}}
}
