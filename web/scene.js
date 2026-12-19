import {performanceTrack} from './portrait.js'
import {anime} from './anime.js'
let drawPhoto,drawAnime

const $ = id => document.getElementById(id)
const handheld=typeof document!=='undefined'&&document.documentElement?.dataset?.client==='mobile'
const slow = matchMedia('(prefers-reduced-motion: reduce)')
const TAU = Math.PI * 2
const track=performanceTrack()
let model,current,voiceEnergy=0,drawBust,voiceFrame=null
let weather = true,rainfall=.76,roundness=0,widthCue=0

function sized(canvas) {
  const ratio = Math.min(window.devicePixelRatio || 1,2)
  const w = canvas.clientWidth, h = canvas.clientHeight
  if (!w || !h) return null
  if (canvas.width !== Math.round(w*ratio) || canvas.height !== Math.round(h*ratio)) {
    canvas.width = Math.round(w*ratio)
    canvas.height = Math.round(h*ratio)
  }
  const ctx=canvas.getContext('2d')
  ctx.setTransform(ratio,0,0,ratio,0,0)
  ctx.clearRect(0,0,w,h)
  return {ctx,w,h}
}

// An animated ribbon. Height follows arousal and the local audio envelope.
function ribbon(t){
  const size=sized($('wave'))
  if(!size)return
  const {ctx,w,h}=size
  const palette=current?.state.mood.pleasure < -.1 ? ['139,196,210','182,181,237'] : ['246,144,112','255,215,157']
  const gradient=ctx.createLinearGradient(0,0,w,0)
  for(const [x,c] of [[0,palette[0]],[.43,palette[1]],[1,palette[0]]])gradient.addColorStop(x,'rgb('+c+')')
  ctx.strokeStyle=gradient
  const intensity=.85+(current?.state.mood.energy??.28)*.6+voiceEnergy*.68
  const lift=(x,a)=> Math.sin(x*TAU*1.23 + 3.8 + a*.75 + .37*Math.sin(.6*t))*
    Math.cos(a*2.3-1.4+x*3+.4*t)*.24 + .075*Math.sin(x*TAU*2.3+a*1.6-t*.6)
  for(let i=0;i<30;i++){
    const a=i/29
    ctx.beginPath()
    for(let j=0;j<=60;j++){
      const x=j/60
      const y= .515 + (lift(x,a)+.095*Math.sin(x*TAU*1.6-t*.36+1.3+a*2.1))*intensity
      ctx.lineTo(x*w,h*y)
    }
    ctx.globalAlpha=.23+.36*Math.pow(Math.abs(a-.5)*2,4)
    ctx.lineWidth=.65+(i%16===0?.28:0)
    ctx.stroke()
  }
  ctx.globalAlpha=1
}

const drops=Array.from({length:94},()=>({x:.18+Math.random()*.5,y:Math.random()*.79,
  speed:.035+Math.random()**2*.33,length:.003+Math.random()*.021}))
function rain(dt){
  if(!weather)return
  // Only the window has rain. Keep the room's cover transform, without a
  // full-screen HiDPI surface behind the character and every glass control.
  const canvas=$('rain'),back=$('apartment')
  const w=back.clientWidth,h=back.clientHeight
  if(!w||!h)return
  const k=Math.max(w/1672,h/941)
  const xx=(w-1672*k)*(w<=620?.35:.5),sy=(h-941*k)/2
  const left=Math.max(0,Math.floor(xx+1672*k*.17))
  const rw=Math.min(w,Math.ceil(xx+1672*k*.69))-left
  const rh=Math.min(h,Math.ceil(sy+941*k*.80))
  if(rw<=0||rh<=0)return
  if(canvas.width!==rw||canvas.height!==rh||canvas.style.left!==left+'px'){
    canvas.width=rw;canvas.height=rh
    canvas.style.left=left+'px'
  }
  const sx=xx-left,ctx=canvas.getContext('2d')
  ctx.clearRect(0,0,rw,rh)
  ctx.lineWidth=.9
  const count=Math.min(drops.length,Math.round(drops.length*(.42+.62*rainfall)*(handheld?.62:1)))
  for(let i=0;i<count;i++){
    const d=drops[i]
    d.y+=d.speed*dt*(.75+.54*rainfall)
    if(d.y>.79) d.y=-d.length
    const x=sx+1672*k*d.x, y=sy+941*k*d.y, len=941*k*d.length
    ctx.strokeStyle='rgba(204,237,245,'+(.04+d.speed*.43)+')'
    ctx.beginPath()
    ctx.moveTo(x,y)
    ctx.lineTo(x+len*.11,y-len)
    ctx.stroke()
  }
}
export function attend(seconds){track.attend(seconds)}

export function updateScene(s){
  current=s
  weather=s.state.world.rain.value==='on'
  if(!s.light_pending&&$('room').dataset.light!==s.state.world.light.value)$('room').dataset.light=s.state.world.light.value
  rainfall=weather?s.state.climate?.strength??.72:0
  $('rain').style.opacity=weather?.48+.46*rainfall:0
  const sky=s.state.climate?.label
  $('room').dataset.sky=sky||''
  const label=sky?'窗外'+sky:weather?'窗外有雨':'雨已停歇'
  if($('weather-label').textContent!==label)$('weather-label').textContent=label
  if(model)model.emotion(s.emotion)
  track.update(s)
}
export function perform(action){
  const {kind,args}=action
  if(kind==='lamp'){
    $('room').dataset.light=args.value
    return
  }
  if(kind==='stop')amplitude(0)
  track.act(kind,args)
  if(model)model.act(kind,args)
}
export function amplitude(value,round=0,wide=0,frame=null){
  voiceEnergy=value;roundness=round;widthCue=wide;voiceFrame=frame
}
export async function useAvatar(file){
  if(!file||file==='anime'||file==='portrait'){
    const photo=file==='portrait'
    if(photo&&!drawPhoto){
      const image=$('portrait')
      image.src=handheld?'./assets/digitalhuman.webp':'./assets/digitalhuman.png'
      const {skin}=await import('./skin.js')
      await image.decode()
      drawPhoto=skin($('photo-face'),image)
    }
    if(model)model.dispose()
    model=null
    drawBust=photo?drawPhoto:drawAnime
    $('avatar').hidden=true
    $('portraits').hidden=false
    $('portrait').parentElement.hidden=!photo
    $('character').parentElement.hidden=photo
    track.act('stop',{})
    return
  }
  const {openRig}=await import('./rig.js')
  if(model)await useAvatar(null)
  const rig=await openRig($('avatar'),file)
  model=rig
  $('avatar').hidden=false
  $('portraits').hidden=true
  if(current)model.emotion(current.emotion)
}
export function startScene(report){
  const image=$('character')
  image.decode().then(()=>{
    drawAnime=anime($('live-face'),image,report)
    if(!$('character').parentElement.hidden)drawBust=drawAnime
  }).catch(err=>report('动漫形象加载失败，正在显示静态预览。'+err.message))
  let last=0,next=0,lastRain=0,lastRibbon=0
  function loop(now){
    requestAnimationFrame(loop)
    if(document.hidden||now<next-1)return
    // Carry the remainder across refreshes. A slightly late frame should not
    // cost the next one, nor should a background tab build up a backlog.
    const covered=handheld&&$('drawer').open&&$('drawer').offsetHeight>innerHeight*.57
    const typing=handheld&&document.body.classList.contains('typing-mobile')&&voiceEnergy<.009
    const interval=covered?150:model?25:typing||drawBust===drawPhoto&&$('photo-face').dataset.engine==='canvas'?50:1000/30
    next=(now-next>=interval?now:next)+interval
    const dt=Math.min((now-last)/1000,.115)
    last=now
    if(now-lastRibbon>=(slow.matches?400:handheld?100:64)||!lastRibbon){
      ribbon(slow.matches?0:now*.001)
      lastRibbon=now
    }
    if(!slow.matches&&!covered&&weather&&now-lastRain>=(handheld?145:48)){
      rain(Math.min(.2,(now-lastRain)/1000))
      lastRain=now
    }
    if(model)model.render(now/1000,dt,voiceEnergy,roundness,widthCue)
    else if(drawBust)drawBust(track.step(dt,voiceEnergy,roundness,widthCue,slow.matches),dt,voiceFrame,slow.matches)
  }
  requestAnimationFrame(loop)
}
