// Articulated miniature. The path is issued by the brain, including the time of arrival.
// No random actions, hit points, clocks or observations are invented by the renderer.
const clamp=x=>Math.min(1,Math.max(0,x))
const floor=(ctx,x,y,w,h,color)=>{
  ctx.beginPath();ctx.ellipse(x,y,w,h,0,0,Math.PI*2);ctx.fillStyle=color;ctx.fill()
}
const shadow='#48233156',ink='#492c2f',hair='#492d2a',skin='#ffdab9',jade='#235462'
function painter(c){
  const oval=(...p)=>floor(c,...p)
  const shape=(path,fill,line=ink,w=1.3)=>{
    const p=new Path2D(path)
    if(fill){c.fillStyle=fill;c.fill(p)}
    if(line){c.strokeStyle=line;c.lineWidth=w;c.stroke(p)}
  }
  const line=(d,col=ink,w=1.4)=>shape(d,'',col,w)
  return {oval,shape,line}
}

function provisions(c,inventory){
  if(!inventory)return
  const {oval,line,shape}=painter(c)
  c.save();c.translate(1348,303)
  oval(5,3,48,6,'#41200968')
  shape('M-39 -14H39L37 -1Q32 4 0 4T-37 -1Z','#447471','#503728',1.7)
  line('M-37 -3Q-6 3 37 -3','#dfb378',1.8)
  const count=Object.keys(inventory.food).length
  oval(0,-14,40,6,'#724632');oval(0,-14,37,5,'#4f382a')
  if(inventory.in_hand){
    for(let i=0;i<count;i++){
      c.save();c.translate(-26+17*i,-15)
      shape('M-7 3L-6 -5Q0 -10 6 -5L8 3Z',['#f8cf86','#fff1c8','#dbab66','#fab178'][i],'#805236')
      c.restore()
    }
  }else{
    shape('M-40 -15Q0 -24 40 -15V-12Q0 -5 -40 -12Z','#a44f32','#583824')
    oval(0,-16,40,5,'#d68b4a');oval(0,-20,6,3,'#885034')
    line('M-34 -16 Q-15 -20 0 -19','#ffdc92')
  }
  for(let i=0;i<count;i++)oval(-12+8*i,-5,2.1,1.5,'#ffdc92')
  c.restore()
}

// All motion uses simulation timestamps, including a resumed tab. No local timers.
export function propState(h,now){
  const gear=h.instruments
  if(!gear)return null
  const p=gear.swing
  const elapsed=p?now-p.start:-1
  const count=p&&elapsed>0?Math.min(p.cycles,Math.floor(elapsed/p.period+1e-6)):0
  const active=p&&elapsed>=0&&count<p.cycles
  const f=gear.sand_at==null?0:clamp(1-(now-gear.sand_at)/gear.sand_seconds)
  // pendulum released from 11 degrees, with a small loss at each oscillation
  const angle=active?.192*Math.exp(-elapsed*.028)*Math.cos(elapsed*2*Math.PI/p.period):
    (elapsed<0&&elapsed>=-.55&&p&&h.job?.swing?.start===p.start ? .192*clamp((elapsed+.55)/.55) : 0)
  return {count,active,angle,length:Math.round(345*(p?.length||.16)),f,chime:gear.chime}
}

function instruments(c,h,now,lowMotion){
  const g=propState(h,now)
  if(!g)return
  const {shape,line,oval}=painter(c)
  const metal=c.createLinearGradient(-10,0,10,0)
  metal.addColorStop(0,'#613526');metal.addColorStop(.24,'#ffdfa5')
  metal.addColorStop(.46,'#e6a05a');metal.addColorStop(.88,'#8c472e');metal.addColorStop(1,'#f9bf70')
  const wood='#582f28',gold='#ffdc9b'
  c.save()
  // Brass pendulum suspended above the desk between the window mullions.
  c.translate(790,13)
  line('M0 0V74','#392d2a',4.7);line('M-1 0V74','#c08658',1.45)
  shape('M-9 5Q-9 -3 0 -3T9 5L6 10H-6Z',metal,wood,1.4)
  c.translate(0,74)
  oval(0,0,8,8,wood);oval(0,-1,6.5,6.5,metal);oval(0,-1,2.3,2.3,'#805241')
  c.rotate(lowMotion?0:g.angle)
  line('M0 0V'+g.length,'#3e302b',2.3);line('M-.6 0V'+g.length,gold,.9)
  c.translate(0,g.length)
  oval(0,-11,3.5,4,metal)
  oval(0,0,13,13,'#5c3e2b');oval(-.4,-.7,11.8,11.8,metal);oval(-.6,-1,7.8,7.8,'#285e61')
  line('M-6 0 Q-4 -7 1 -7','#97d5bf',2)
  oval(-3,-4,2,1.4,'#fffbe3');oval(0,0,2.3,2.4,'#ffc067')
  c.restore()

  // The pinched bulbs retain the same total volume throughout the run.
  c.save()
  c.translate(295,274)
  oval(2,4,27,5,'#361d1d77')
  const rev=h.job?.op==='sand'&&!g.f?clamp((now-h.job.until+.81)/.81):0
  c.translate(0,-38)
  if(!lowMotion)c.rotate(Math.PI*rev*rev*(3-2*rev))
  for(const k of [-1,1]){
    c.save();c.scale(1,k)
    line('M-20 0V35 M20 0V35',wood,4.5);line('M-21 0V35 M19 0V35','#edaa66',2.4)
    shape('M-1 -1Q-1 3 -10 11Q-19 19 -14 30H14Q19 19 10 11Q1 3 1 -1Z','#acd8c85c','#ffe2a3',1.8)
    shape('M-23 31H23V37Q3 40 -23 37Z',metal,wood,1.8)
    line('M-21 33H21',gold,1.25)
    c.restore()
  }
  if(g.f>0){
    const level=Math.sqrt(g.f)*26
    shape('M-1 0L'+(-.51*level)+' '+(-level)+'H'+(.51*level)+'L1 0Z','#ffbf5a','')
    if(g.f<1)line('M0 0V28','#ffdc88',1.6)
  }
  if(g.f<1){
    const top=29-19*Math.sqrt(1-g.f)
    shape('M-13 30L0 '+top+' L13 30Z','#e29642','')
    line('M-12 29L0 '+top+' L10 28','#ffcf74',1.6)
  }
  line('M-11 -26Q-14 -19 -10 -15M-11 18L-12 23','#fff9ce',1.7)
  c.restore()

  // A light draught moves the glass bell only while the casement is open.
  c.save();c.translate(1184,17)
  const drift=g.chime&&!lowMotion?Math.sin(now*2.6)*.12+Math.sin(now*3.85)*.048:0
  c.rotate(drift*.38)
  line('M0 0V58','#56392f',2.8);line('M-1 0V58','#f9d797',1)
  c.translate(0,58)
  line('M0 0V39',gold,1.3)
  c.save();c.rotate(drift*1.8)
  line('M0 32V78','#ffd38d',1.3)
  shape('M-9 65L8 62L9 120L-6 123Z','#e5b35ad9',wood,1.4)
  line('M-6 70L5 68M-4 114L4 113','#fff0af',2)
  oval(0,81,3,4,'#7b4730');oval(0,95,3,3,'#8a4733');oval(0,40,4,6,metal)
  c.restore()
  shape('M-25 35Q-23 30 -21 17Q-17 -5 0 -6Q17 -5 21 17Q23 30 25 35Z','#77b8b8bd','#ecdcaa',2)
  oval(0,35,25,4.7,'#195662c9');oval(0,35,21,2,'#143f48')
  line('M-23 34Q1 40 23 34M-15 17Q-15 6 -5 1','#fff7cd',2.8)
  shape('M-8 17Q0 8 8 17L1 23L0 30L-2 23Z','#ffba72',wood,1.1)
  oval(0,-7,4,4,metal)
  c.restore()
}

function mini(c,activity,t,e,walk,direction,food){
  const {oval,line,shape}=painter(c)
  const seated=activity==='phone'||activity==='listen', asleep=activity==='sleep'
  const brow=e==='firm'||e==='impatient',smile=e==='joy'||e==='warm',sad=e==='sad'||e==='concern'||e==='startle'
  const beat=Math.sin(t*1.93),step=Math.sin(t*10.4)*walk
  c.save();c.scale(direction,1)
  if(asleep){c.translate(39,-11);c.rotate(-1.40)}
  c.lineJoin=c.lineCap='round'
  for(const sign of [-1,1]){
    c.save();c.translate(sign*6,seated?-19:-27)
    c.rotate(seated?-.77:sign*step*.53)
    const leg='M0 0 L0 21'
    line(leg,ink,10);line(leg,'#42353b',7.5)
    oval(2,22,7.5,4.9,ink);oval(2,21,6.4,3,'#bb6d40')
    line('M-4 20 L4 18','#efbf83',1.4)
    c.restore()
  }
  const bob=Math.abs(step)*2.7
  c.translate(0,(seated?5:0)-bob-beat*.52)
  c.save();c.translate(0,-31);c.rotate(-.041*step)
  shape('M-12 -9Q-15 -3 -21 13 Q-2 21 20 13L13 -9Z','#27616b')
  for(let k=-2;k<=2;k++)line('M'+5*k+' -4 L'+(k*7)+' 13','#184049',1.3)
  line('M-18 11Q0 17 18 11','#e3c292',1.2)
  c.restore()
  shape('M-10 -57 Q-18 -54 -17 -43 L-16 -25 Q0 -19 16 -25 L15 -49 Q14 -56 9 -57Z','#f7dfb6')
  shape('M-7 -57 L0 -32 8 -57Z',jade)
  line('M-7 -57L0 -33L7 -57','#fff9dd',2.3)
  for(let i=0;i<2;i++)oval(0,-31+i*5,1.25,1.25,'#aa6b3d')
  const arm=(x,y,l)=>{
    const path='M'+l*14+' -47 Q'+l*22+' -38 '+x+' '+y
    line(path,ink,11.8);line(path,'#e7c398',9.7);line(path,'#ffeac3',6.9)
    oval(x,y,5.15,5.15,ink);oval(x,y,4.1,4.1,skin)
  }
  const beat2=Math.sin(t*4)
  if(walk){arm(17-step*9,-29,1); arm(-15+step*9,-30,-1)}
  else if(asleep){arm(-7,-36,1);arm(8,-37,-1)}
  else if(activity==='phone'||activity==='read'){
    arm(14,-37,1)
    c.save();c.translate(12,-40);c.rotate(.19+.05*beat)
    if(activity==='phone'){
      shape('M-5 -9 H5 Q7 -9 7 -6V9 H-7V-7Q-7 -9 -5 -9Z','#193947')
      shape('M-5 -7H5V7H-5Z','#b2e9da','')
      line('M-3 -4H3 M-3 -1H1 M-3 3 H3','#51938a',1.5)
    }else{
      shape('M-15 -5L-1 -9L13 -6V7L0 4L-14 8Z','#ffedc8')
      line('M0 -8V4','#91524a')
    }
    c.restore()
    arm(5+1.2*beat2,-37-2.4*Math.cos(t*3.2),-1)
  }else if(activity==='meal'){
    const y=-40-8*Math.pow(Math.max(0,Math.sin(t*1.16)),2)
    arm(12,y,1)
    c.save();c.translate(4,y)
    if(food?.includes('饭团')){
      shape('M-8 2Q-6 -7 0 -9Q5 -9 8 2Q9 7 -8 6Z','#fff0c7')
      shape('M-4 1H4V6H-4Z','#24473d')
    }else if(/三明治|卷饼/.test(food)){
      shape('M-9 0L5 -8L9 4H-7Z','#f8c880')
      line('M-7 1L7 0','#829641',2)
    }else{
      oval(0,-2,9,6,'#76401f');oval(0,-2,8,5,'#f5b858')
      line('M-6 -3L-4 -5M-2 -2L0 -5M3 -2L5 -4','#ffdd88',1)
    }
    c.restore()
    arm(-5,y+4,-1)
  }else if(['tea','fan','taste'].includes(activity)){
    const y=activity==='taste'?-41+beat*3:-35
    arm(8,y,1)
    shape('M-3 '+(y-4)+'h16q0 12 -8 12q-8 0 -8 -12Z','#fff7db')
    oval(5,y-4,8,2,'#aa693c')
    arm(activity==='fan'?2:-2,activity==='fan'?-42+5*Math.sin(t*12):y+2,-1)
    for(let j=0;j<2;j++)line('M'+(2+j*6)+' '+(y-6)+'q4 -4 0 -8t0 -6','#fff9dfb0',1.4)
  }else if(['chime','pendulum','long_swing','sand'].includes(activity)){
    const looking=activity==='chime'
    arm(looking?14:23,-48+2*beat,1)
    arm(-9,looking?-49:-32,-1)
  }else if(activity==='open'||activity==='shut'){
    const reach=(activity==='open'?1:-1)*beat
    arm(34+reach*6,-52+reach*4,1)
    arm(-14,-34,-1)
  }else if(['plant','water'].includes(activity)){
    arm(5,-38,-1);arm(21,-32,1)
    shape('M5 -35H18L28 -39L30 -36L19 -26H5Z','#609f92')
    line('M5 -34C-8 -38 -7 -24 5 -26','#54877e',3.5)
    if(activity==='water')for(let k=0;k<4;k++)oval(31+k,-33+((t*16+k*3)%10),1.25,2,'#b9edeb')
  }else if(['write','mix','draw','creating'].includes(activity)){
    arm(-7,-35,-1)
    shape('M-11 -40L18 -37L14 -22L-13 -26Z','#ffeecd')
    line('M-6 -33l12 3M-7 -29l7 2','#b37c62')
    arm(11+beat2*4,-35,1)
    line('M'+(10+beat2*4)+' -32l9 -14','#693726',2)
  }else if(activity==='music'){
    arm(-1,-34,-1);arm(12,-39+beat2*4,1)
    c.fillStyle='#ffed95';c.font='bold 16px serif';c.fillText('♪',26,-55+beat*6);c.fillText('♫',-37,-69+beat2*3)
  }else {arm(18,-30+beat,1); arm(-17,-28,-1)}
  // Hair, face, blink, eye light and the same ginkgo clip as her portrait.
  c.save();c.translate(2,-73+beat*.7)
  const down=['phone','taste','mix','read','write','plant','water','draw','creating'].includes(activity)
  c.rotate(down?.129+.035*beat:activity==='listen'?-.185:step*.06+beat*.035)
  shape('M-26 0 Q-27 -22 -11 -25 Q3 -33 17 -21 Q30 -15 27 2 Q27 14 31 16 Q28 18 23 16 Q23 26 12 24 L-18 21 Q-26 22 -25 13 L-31 16 Q-25 7 -26 0Z',hair)
  c.translate(asleep?0:3,down?4:0)
  shape('M-22 3Q-23 -17 -2 -20 Q20 -20 21 2Q21 20 1 22Q-21 21 -22 3Z',skin)
  oval(-18,10,4,4,skin)
  for(const i of [-1,1]){
    c.save();c.translate(i*10+1,5)
    oval(i*3,7,5.1,2.2,'#feac92')
    if(asleep||smile||t%3.21<.125){
      line(smile?'M-4 2Q0 -3 4 2':'M-4 1Q0 4 4 1',ink,1.8)
    }else{
      oval(0,1,4.6,5.8,'#fff7e5');oval(1,down?3:1,3.65,5,ink)
      oval(1.2,down?5:3,2.5,2.2,'#c57936');oval(2,down?1:-1,1.45,1.45,'white')
      line('M-4 -2Q1 -6 5 -2',ink,1.4)
    }
    c.rotate(i*(sad?.29:brow?-.34:0));line('M-4 -7Q-1 -9 4 -8','#633529',1.5);c.restore()
  }
  if(!asleep)line(sad||brow?'M0 16Q3 13 5 16':'M0 14Q3 17 6 14',ink,1.55)
  shape('M-26 15 Q-33 -4 -23 -18 Q-17 -26 -6 -25 Q12 -31 21 -13 Q27 -4 22 10 Q20 -4 11 -7 Q5 -10 1 -16 Q-1 -4 6 -1 Q-5 -2 -5 -13 Q-9 -2 -15 -1 Q-13 -4 -13 -8 Q-19 -2 -17 12 Q-21 9 -22 4Z',hair)
  line('M-25 -5 Q-22 -19 -9 -21 M-18 -8 Q-12 -19 -9 -17 M7 -21 Q16 -19 19 -12','#996044',1.6)
  line('M-24 15 Q-29 6 -25 0M-3 -17Q-2 -8 2 -6','#aa6849',1)
  c.translate(-19,-7)
  line('M0 4L7 9','#f8d278',1.8)
  shape('M0 4 Q-6 -2 -1 -5 Q3 -6 6 -3 Q5 2 0 4','#ffd46b','#a56732',.8)
  oval(3,4,2.8,2.8,'#a2dfc8');oval(-1,25,2,3,'#8de5d2')
  c.restore()
  if(asleep){
    shape('M-17 -49Q0 -54 18 -50L24 0Q4 7 -22 0Z','#32636a','#303f46',2)
    line('M-15 -43Q0 -48 16 -45','#ffedc6',4)
  }
  c.restore()
}

export function locationAt(h,clock){
  if(!h.path)return [...h.xy,0]
  const p=h.path, k=clamp((clock-p.start)/p.duration)
  const [x,y]=p.start_xy.map((a,i)=>a+(p.end_xy[i]-a)*k)
  return [x,y,k<1?Math.sign(p.end_xy[0]-p.start_xy[0])||1:0]
}

const less=matchMedia('(prefers-reduced-motion: reduce)')
const onPhone=typeof document!=='undefined'&&document.documentElement?.dataset?.client==='mobile'
let scene,arrived=0,slots=[],timer=0
export function updateRoom(snapshot){
  scene=snapshot
  arrived=performance.now()/1000
  resizeRoom()
}
export function resizeRoom(){
  slots=[...document.querySelectorAll('canvas[data-studio]')]
  if(!timer)timer=requestAnimationFrame(draw)
}
let previous=-1
function draw(frame){
  timer=0
  if(!scene?.state.home)return
  timer=requestAnimationFrame(draw)
  if(frame-previous<(less.matches?300:scene.state.home.path?40:80))return
  previous=frame
  const t=frame/1000
  const now=scene.now+Math.max(0,t-arrived)
  const h=scene.state.home
  const [x,y,walking]=locationAt(h,now)
  const mode=scene.state.life?.mode||'awake'
  const op=walking?'walk':mode!=='awake'?mode:scene.phase==='reading'||scene.state.phone?.held?'phone':
       h.job?.op||(scene.phase==='creating'||scene.phase==='writing'?'creating':h.place==='sofa'?'listen':'idle')
  for(const canvas of slots){
    if(!canvas.isConnected||canvas.clientWidth===0)continue
    const thumbnail=onPhone&&canvas.closest('.peek')
    if(thumbnail){
      if(document.querySelector('#drawer[open]'))continue
      if(!walking&&frame-(canvas.lastPaint??-Infinity)<250)continue
      canvas.lastPaint=frame
    }
    const px=Math.round(canvas.clientWidth*Math.max(1.25,Math.min(2,devicePixelRatio||1)))
    if(canvas.width!==px){canvas.width=px;canvas.height=Math.round(px*941/1672)}
    const c=canvas.getContext('2d',thumbnail?{willReadFrequently:true}:undefined)
    c.setTransform(canvas.width/1672,0,0,canvas.height/941,0,0)
    c.clearRect(0,0,1672,941)
    const paintT=less.matches?.48:t
    // The virtual window and the desk lamp follow their actual committed state.
    const dim=scene.state.world.light.value
    if(dim!=='bright'){
      c.fillStyle=dim==='off'?'#07173285':'#18162d45';c.fillRect(0,0,1672,941)
      const shade=c.createRadialGradient(1007,242,10,1007,242,172)
      shade.addColorStop(0,dim==='off'?'#1f2035ca':'#201b204a');shade.addColorStop(1,'#20193000')
      c.fillStyle=shade;c.fillRect(827,60,363,378)
    }
    if(scene.state.world.rain.value==='on'){
      c.beginPath()
      for(let i=0;i<96;i++){
        const xx=576+(i*239)%646, yy=(paintT*(173+(i*13)%138)+i*137)%236
        c.moveTo(xx,yy);c.lineTo(xx-2,yy+12+i%14)
      }
      c.strokeStyle='#c0e7ffd4';c.lineWidth=1.8;c.stroke()
    }else{
      c.fillStyle='#fff5ab20';c.fillRect(576,12,649,229)
    }
    if(h.ajar){
      c.save()
      c.translate(695,11)
      const {shape,line}=painter(c)
      shape('M0 0 L42 10 V248 L0 239 Z','#143348c4','#4d3331',5)
      line('M36 14 V241 M4 4 V233','#f8d597a1',3)
      for(let i=0;i<3;i++){
        const phase=(paintT*.5+i*.31)%1
        c.globalAlpha=Math.sin(phase*Math.PI)*.84
        c.save()
        c.translate(phase*86,75+36*i)
        line('M0 0 Q37 9 69 -2 Q92 -10 88 -24 Q85 -34 75 -29','#d6f4fc',3.7)
        c.restore()
      }
      c.restore()
    }
    if(h.degrees&&h.degrees>45){
      for(let i=0;i<3;i++){
        const phase=(paintT*.61+i*.36)%1
        c.strokeStyle='rgba(255,243,214,'+(1-phase)*.8+')';c.lineWidth=5
        c.beginPath();c.moveTo(1511+i*5,273-phase*58)
        c.quadraticCurveTo(1495,258-phase*58,1518+i,243-phase*59);c.stroke()
      }
    }
    provisions(c,h.inventory)
    instruments(c,h,now,less.matches)
    if(h.swatch)floor(c,917,301,24,9,h.swatch)
    c.save()
    c.translate(1672*x,941*y)
    c.scale(3.65+1.5*(y-.54),3.65+1.5*(y-.54))
    if(op!=='sleep'){
      floor(c,0,-2,24,5,shadow)
      floor(c,0,-2,16,3,shadow)
    }
    const direction=walking||(['plant','shelf','sofa'].includes(h.place)||['pendulum','long_swing'].includes(op)?-1:1)
    mini(c,op,paintT,scene.emotion.expression,less.matches?0:Math.abs(walking),op==='sleep'?1:direction,h.inventory?.in_hand)
    c.restore()
    if(canvas.dataset.activity!==op)canvas.dataset.activity=op
    const readout=canvas.parentElement.querySelector('[data-experiment]')
    if(readout){
      const g=propState(h,now)
      const read=g?.active?'往返 '+g.count+' / '+h.instruments.swing.cycles:
        g?.f>0?'沙漏 '+Math.ceil(g.f*h.instruments.sand_seconds)+' 秒':''
      if(readout.textContent!==read)readout.textContent=read
    }
    const pane=h.ajar?'ajar':'closed'
    if(canvas.dataset.window!==pane)canvas.dataset.window=pane
    const caption=canvas.parentElement.querySelector('[data-where]')
    const label=walking?h.location:h.stations[h.place][0]
    if(caption&&caption.textContent!==label)caption.textContent=label
  }
}

// The melody is data from this specific work. It only plays on request.
let sounding=[]
export function silenceTune(){
  for(const item of sounding)item.stop()
  sounding=[]
}
export function playTune(ctx,tune){
  silenceTune()
  const begin=ctx.currentTime+.06
  tune.forEach((n,i)=>{
    const time=begin+i*.315
    const gain=ctx.createGain()
    gain.gain.setValueAtTime(.00001,time)
    gain.gain.exponentialRampToValueAtTime(.125,time+.022)
    gain.gain.exponentialRampToValueAtTime(.00001,time+.89)
    gain.connect(ctx.destination)
    for(const [factor,wave] of [[1,'sine'],[2,'sine']]){
      const src=ctx.createOscillator(),mix=ctx.createGain()
      mix.gain.value=factor===1?1:.17
      src.frequency.value=261.625565*factor*2**(n/12)
      src.type=wave;src.connect(mix);mix.connect(gain)
      src.start(time);src.stop(time+1);sounding.push(src)
      src.onended=()=>{src.disconnect();mix.disconnect();sounding=sounding.filter(v=>v!==src)}
    }
  })
}

// The same synthetic shower for both window positions. Only the filter changes.
// An explicit tap plays this short preview. No microphone or remote samples.
export function playRain(ctx,ajar){
  silenceTune()
  const source=ctx.createBufferSource()
  const rate=ctx.sampleRate
  const noise=ctx.createBuffer(1,Math.ceil(rate*3.6),rate)
  const samples=noise.getChannelData(0)
  let seed=1957
  const random=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296)
  for(let i=0;i<samples.length;i++)samples[i]=(random()-.5)*(.32+.05*Math.sin(6*i/rate))
  for(let n=0;n<185;n++){
    const start=Math.floor(random()*samples.length)
    const pitch=(630+random()*2450)*2*Math.PI/rate
    const gain=.14*random()**2
    for(let i=0;i<rate*.043&&i+start<samples.length;i++){
      samples[start+i]+=Math.sin(i*pitch)*gain*Math.exp(-i*134/rate)
    }
  }
  const filter=ctx.createBiquadFilter(),level=ctx.createGain()
  filter.type='lowpass'
  filter.frequency.value=ajar?5100:920
  filter.Q.value=0
  const t=ctx.currentTime
  level.gain.setValueAtTime(0,t)
  level.gain.linearRampToValueAtTime(.72,t+.18)
  level.gain.setValueAtTime(.72,t+3.12)
  level.gain.linearRampToValueAtTime(0,t+3.6)
  source.buffer=noise
  source.connect(filter).connect(level).connect(ctx.destination)
  source.onended=()=>{
    source.disconnect()
    filter.disconnect()
    level.disconnect()
    sounding=sounding.filter(v=>v!==source)
  }
  sounding.push(source)
  source.start(t)
}
