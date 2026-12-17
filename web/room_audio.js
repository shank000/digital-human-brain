// Quiet diegetic cues. A single listener follows committed room results and
// measured page displacements. There is no interval, action queue or chat entry.
const length={tea:1.24,taste:.45,water:1.08,fan:.76,read:.56,draw:.72,write:.96,open:1.38,shut:.49,
  sand:.79,chime:1.46,pendulum:.42,longswing:.42,meal:.57,scroll:.22}
const clamp=(x,a,b)=>Math.max(a,Math.min(x,b))

export function soundFor(op,tone={},rng=Math.random,rate=24000){
  if(!Object.hasOwn(length,op))return null
  const data=new Float32Array(Math.ceil(rate*length[op]))
  const n=(seconds)=>Math.round(seconds*rate)
  const touch=clamp(tone.intensity||.4,0,1)
  const firm=['生气','不耐烦','慌张'].includes(tone.name)
  const tired=tone.name==='疲倦'
  const weight=clamp(.78+(firm?.48:tired?-.38:.13)*touch,.45,1.18)
  const loose=1+(rng()-.5)*.065
  // Resonances are inharmonic and decay independently after the actual strike.
  function tap(at,hz,span,gain,partials){
    const origin=n(at)
    for(const [ratio,vol,damp] of partials){
      const phase=Math.PI*2*ratio*hz*loose/rate
      if(phase>2.8)continue
      const count=Math.min(data.length-origin,n(span))
      for(let i=0;i<count;i++){
        const u=i/count
        data[origin+i]+=Math.sin(i*phase)*Math.exp(-damp*u)*vol*gain*Math.min(1,i/54,60*(1-u))
      }
    }
  }
  function rush(at,span,gain,band,flutter){
    let low=0,high=0
    const origin=n(at),count=Math.min(data.length-origin,n(span))
    for(let i=0;i<count;i++){
      const input=rng()*2-1
      low+=.08*(input-low)
      high+=band*(input-high)
      const t=i/rate,window=Math.sin(Math.PI*i/count)
      data[origin+i]+=(high-low)*gain*window*(.77+.22*Math.sin(Math.PI*2*t*flutter))
    }
  }
  const ceramic=[[1,1,7],[2.13,.56,10],[3.82,.33,12],[5.24,.25,16]]
  const wood=[[1,1,10],[1.31,.63,14],[2.86,.55,17],[5.15,.19,11]]
  const glass=[[1,.84,5],[1.57,.41,6],[2.72,.29,12],[4.19,.18,15]]
  if(op==='tea'||op==='water'){
    const tea=op==='tea'
    rush(0,.93,.083,.55,7)
    for(let j=0;j<52;j++){
      const at=.02+j*.016+rng()*.012
      const hz=(tea?435:240)*(1+.74*at)*(.69+rng()*.72)
      tap(at,hz,.046+rng()*.048,.004+rng()*.014,[[1,1,3.4],[2.04,.37,6]])
    }
    if(tea)tap(.91,863,.31,.045,ceramic)
  }else if(op==='chime'||op==='open'){
    if(op==='open'){rush(.01,.35,.084,.36,20);tap(.05,170,.17,.051,wood)}
    const when=op==='open'?.29:0
    tap(when,1092,1.02,.045,glass);tap(when+.23,1390,.76,.024,glass)
  }else if(op==='read'||op==='scroll'||op==='fan'){
    const paper=op==='read'
    rush(.01,paper?.36:.19,paper?.12:.078,paper?.66:.32,11)
    if(paper){rush(.25,.22,.077,.83,44);tap(.4,195,.16,.04,wood)}
    if(op==='fan'){rush(.24,.18,.065,.27,4);rush(.48,.22,.071,.31,5)}
  }else if(op==='write'||op==='draw'){
    for(let i=0;i<(op==='write'?7:4);i++)rush(.02+i*.119,.06+rng()*.12,.052+rng()*.041,.47,41)
  }else if(op==='sand'){
    tap(.03,388,.11,.044,wood);rush(.02,.66,.057,.69,17);tap(.46,672,.29,.037,glass)
  }else if(op==='shut'||op==='meal'){
    rush(.02,.26,.072,.52,11);tap(.19,op==='meal'?301:182,.29,.085,wood)
    tap(.28,382,.14,.036,wood)
  }else{
    tap(.02,op==='taste'?913:558,.34,.05,ceramic)
    rush(.04,.21,.034,.41,35)
  }
  for(let i=0;i<data.length;i++)data[i]=clamp(data[i]*weight,-.19,.19)
  return data
}

export function roomAudio({permitted,soundscape,output}){
  let current=null,prior=null,previous=-100
  function stop(){
    if(!current)return
    const {ctx,node,level}=current
    current=null
    const t=ctx.currentTime
    level.gain.cancelScheduledValues(t)
    level.gain.setValueAtTime(level.gain.value,t)
    level.gain.linearRampToValueAtTime(0,t+.016)
    node.stop(t+.021)
    output(false)
  }
  function play(op,emotion){
    if(!permitted()||current)return false
    const {ctx,speaker}=soundscape()
    if(ctx?.state!=='running'||!speaker||ctx.currentTime-previous<1.25)return false
    const wave=soundFor(op,emotion)
    if(!wave)return false
    const buf=ctx.createBuffer(1,wave.length,24000)
    buf.copyToChannel(wave,0)
    const node=ctx.createBufferSource(),level=ctx.createGain()
    node.buffer=buf
    node.playbackRate.value=emotion?.name==='疲倦'?.91:['生气','慌张'].includes(emotion?.name)?1.08:1
    node.connect(level).connect(speaker)
    node.onended=()=>{
      node.disconnect();level.disconnect()
      if(current?.node===node){current=null;output(false)}
    }
    current={node,level,ctx}
    previous=ctx.currentTime
    output(true)
    node.start()
    return true
  }
  function observe(snapshot){
    const {state,emotion,now}=snapshot
    const event=state.home?.episodes?.[0]
    const meal=state.life?.mode==='meal'?state.life.since:null
    const prev=prior
    prior={time:event?.at,meal}
    if(!prev||!permitted()){stop();return false}
    if(meal&&meal!==prev.meal&&now-meal>=0&&now-meal<1.6)return play('meal',emotion)
    if(!event||prev.time===event.at||!event.ok||now<event.at||now-event.at>1.55)return false
    if(event.op==='chime'&&!event.after?.ajar)return false
    return play(event.op,emotion)
  }
  return {observe,stop,swipe:emotion=>play('scroll',emotion),get active(){return !!current}}
}
