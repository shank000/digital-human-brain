import * as T from 'three'
const smooth=(a,b,t)=>T.MathUtils.smoothstep(t,a,b)
const pulse=(t,a,b,c,d)=>smooth(a,b,t)*(1-smooth(c,d,t))
const duration={wave:2.45,shrug:2.24,heart:2.35,bow:1.62,offer:2.1,smile:1.85}
const damp=T.MathUtils.damp

function sample(track,t){
  const frames=track.frames,at=Math.min(frames.length-1,Math.max(0,track.hz*t))
  const index=Math.floor(at),a=frames[index],b=frames[Math.min(index+1,frames.length-1)]
  return a.map((v,i)=>T.MathUtils.lerp(v,b[i],at-index))
}

export function movement(clips,reduced){
  let name='',age=5,clock=0,yaw=0,pitch=0,eyeY=0,eyeX=0,goalY=0,goalX=0,gazeAge=8
  let shake=0,nod=0,roll=0,lean=0,beat=0,lastLevel=0,side=0,blink=2.8,wide=0,round=0,mouth=0
  let cadence=0, nextBeat=.4
  const act=(kind,args)=>{
    if(kind==='gaze'){
      goalY=T.MathUtils.clamp(args.yaw*Math.PI/180,-.73,.73)
      goalX=T.MathUtils.clamp(-args.pitch*Math.PI/180,-.36,.36)
      gazeAge=0
    }
    if(kind==='gesture'){name=args.name;age=0;if(name==='blink')blink=.04}
    if(kind==='stop'){
      name='';age=4;goalX=goalY=beat=0
      mouth=round=wide=0
    }
  }
  function step(dt,level,o=0,i=0){
    clock+=dt;age+=dt;gazeAge+=dt
    if(gazeAge>4.8)goalX=goalY=0
    if(age>(duration[name]||1.12))name=''
    const resting=!reduced&&!name&&level<.04&&gazeAge>6
    const waiting=resting&&(clock%19.4)>12.95
    const current=waiting?'waiting':name
    const t=waiting?(clock%19.4)-12.95:age
    const track=clips[current],clip=track?sample(track,t):null
    const w=track?pulse(t,0,.23,track.frames.length/track.hz-.46,track.frames.length/track.hz):0
    const h=clip?clip[0]*w:0, c=clip?clip[3]*w:0
    const breath=reduced?0:Math.sin(clock*1.35+.18*Math.sin(clock*.9))
    // Saccade precedes a damped head turn. The eyes re-centre as the neck catches up.
    const glance=resting?.055*Math.sin(clock*2.2)*Math.max(0,Math.cos(clock*1.36)):0
    eyeY=damp(eyeY,goalY+glance,26,dt)
    eyeX=damp(eyeX,goalX,24,dt)
    yaw=damp(yaw,gazeAge<.05?yaw:goalY*.85,6.1,dt)
    pitch=damp(pitch,gazeAge<.05?pitch:goalX*.85,7,dt)
    const beats=level>.19&&lastLevel<.13&&clock>nextBeat
    if(beats){
      beat=Math.min(.85,.5+level*.34)
      nextBeat=clock+.34
      cadence=0
    }
    cadence+=dt
    beat=damp(beat,0,6.8,dt)
    lastLevel=level
    const accent=reduced?0:Math.sin(cadence*16)*beat
    const e=pulse(t,.01,.29,.55,1.1)
    const bow=name==='bow'?pulse(t,.03,.64,.89,1.62):0
    const attention=name==='listen'?e:0
    nod=damp(nod,(name==='nod'?.161*e*Math.sin(t*9.3-.65):0)+.16*bow+.05*accent,16,dt)
    shake=damp(shake,name==='shake'?.17*e*Math.sin(t*14.6):0,19,dt)
    roll=damp(roll,(name==='tilt'?.142*e:0)-h*.55+.034*attention,9,dt)
    lean=damp(lean,.244*bow+.035*attention+(name==='heart'?.04*pulse(t,.05,.75,1.65,2.3):0),8,dt)
    side=damp(side,c*.48,10,dt)
    mouth=damp(mouth,Math.min(.96,level*1.27),level>mouth?32:21,dt)
    round=damp(round,mouth*o,21,dt)
    wide=damp(wide,mouth*i,21,dt)
    blink-=dt
    if(blink<-.185)blink=2.2+Math.random()*4.1
    const closing=blink<0?Math.sin(Math.PI*blink/-.185)**2:0
    return {name:current,t,clip,w,breath,lean,side,yaw,pitch,roll,nod,shake,closing,mouth,round,wide,
      eyeY:eyeY-yaw,eyeX:eyeX-pitch,smile:name==='smile'||name==='wave',accent}
  }
  return {act,step}
}
