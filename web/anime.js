// Layered portrait in illustration space. The renderer keeps the original
// brushwork under the moving lids, gaze, speech and expression channels.
const handheld=typeof document!=='undefined'&&document.documentElement?.dataset?.client==='mobile'
const pi=Math.PI
const clamp=(n,a,b)=>Math.min(b,Math.max(a,n))
function stops(gradient,colors){
  colors.forEach((v,i)=>Array.isArray(v)?gradient.addColorStop(...v):gradient.addColorStop(i/(colors.length-1),v))
  return gradient
}
// A discarded offscreen bitmap stays empty after the browser restores its
// context. Cache only the paths. Paint every part from the decoded original.
function layer(image,bounds,outline){
  const mask=new Path2D(outline)
  return ctx=>{
    ctx.save()
    ctx.clip(mask,'evenodd')
    ctx.drawImage(image,...bounds,...bounds)
    ctx.restore()
  }
}

export function anime(canvas,image,report){
  // Small Android devices can spend several refreshes compositing the
  // moving face masks on the GPU. A readback-friendly 2D canvas also keeps
  // our startup/context-restore alpha check on the same rendering path.
  const small=handheld&&(navigator.hardwareConcurrency<=4||navigator.deviceMemory<=4)
  const c=canvas.getContext('2d',small?{willReadFrequently:true}:undefined)
  let scale=1
  function fit(){
    // Draw in illustration coordinates, allocating only the visible device pixels.
    const css=canvas.parentElement.clientWidth*1.0625
    const w=clamp(Math.ceil(css*(devicePixelRatio||1)/24)*24,480,small?720:handheld?816:1152)
    if(canvas.width!==w){canvas.width=w;canvas.height=w*4/3}
    scale=w/1152
  }
  canvas.dataset.engine='ink'
  let lost=false,verify=true,retryAt=0
  const check=()=>{verify=true;retryAt=0}
  const preview=()=>{
    canvas.hidden=true
    image.hidden=false
    verify=true
  }
  canvas.addEventListener('contextlost',()=>{lost=true;preview()})
  canvas.addEventListener('contextrestored',()=>{lost=false;check()})
  document.addEventListener('visibilitychange',check)
  document.addEventListener('fullscreenchange',check)
  window.addEventListener('pageshow',check)
  window.addEventListener('resize',check)
  // Read a single column only on startup and after a surface change. Opaque
  // hair above the skull and knit below the neck must both be present.
  function complete(){
    const alpha=c.getImageData(Math.round(579*scale),Math.round(150*scale),1,Math.round(760*scale)).data
    return alpha[3]>128 && alpha[alpha.length-1]>128
  }
  const fill=(d,color)=>{c.fillStyle=color;c.fill(typeof d==='string'?new Path2D(d):d)}
  const stroke=(d,color,w=1)=>{c.lineWidth=w;c.strokeStyle=color;c.stroke(typeof d==='string'?new Path2D(d):d)}
  const oval=(x,y,w,h,color,r=0)=>{
    c.beginPath()
    c.ellipse(x,y,w,h,r,0,2*pi)
    c.fillStyle=color;c.fill()
  }
  function patch(x,y,w,h,color){
    c.save();c.translate(x,y);c.scale(w,h)
    const gradient=c.createRadialGradient(0,0,0,0,0,1)
    gradient.addColorStop(0,color);gradient.addColorStop(1,color.slice(0,7)+'00')
    c.fillStyle=gradient;c.fillRect(-1,-1,2,2);c.restore()
  }
  const vertical=(y0,y1,...colors)=>stops(c.createLinearGradient(0,y0,0,y1),colors)
  // The knitted collar hides the lower neck. The face, pin, ears, hair and jewellery
  // share the skull pivot. Keep the painted jaw line and a separate throat behind it.
  const sweater=layer(image,[0,651,1086,797],
    'M0 715 H407 L425 653 H455 V672 Q553 715 648 671 L650 651 H687 L700 719 H1086 V1448 H0Z')
  const skull=layer(image,[0,0,1086,687],
    'M0 0 H1086 V650 H649 Q654 632 649 582 Q616 612 573 637 Q550 648 526 635 Q477 606 454 585 Q451 624 454 651 H425 L411 687 H0Z')

  // Both eyes use an outward-facing coordinate system. The cornea moves
  // independently underneath the lids. Only the iris is sampled from the eye.
  function eye(side,p){
    const left=side<0, ex=left?463:630, ey=left?401:400
    const shut=clamp(p.blink*(left?1.035:1),0,1)
    const grin=Math.max(0,p.smile),sad=Math.max(0,p.inner)
    const lift=clamp(1+p.aperture,.62,1.37)*(1-shut)
    const doubt=side*p.skeptic
    const upper=-(p.brow*8+p.inner*11+doubt*4)
    const outer=-(p.brow*4.5-p.inner*3+doubt*6)
    c.save()
    c.translate(ex,ey)
    c.scale(side,1)
    // Rotate about the orbital rim, keeping the outer hairs below the bangs.
    if(Math.abs(upper)+Math.abs(outer)>.1){
      c.save()
      c.globalAlpha=clamp((Math.abs(upper)+Math.abs(outer))*.32,0,1)
      // Re-use the orbital skin underneath the brow, including the crossing fringe.
      c.save()
      c.clip(new Path2D('M-51 -39 Q-34 -61 22 -58 L33 -55 L33 -45 Q-8 -45 -37 -36 L-50 -34Z'))
      c.scale(side,1)
      c.drawImage(image,ex-51,ey-36,102,8,-51,-59,102,26)
      c.restore()
      patch(-29,-46,27,16,'#e5a482c0')
      patch(14,-46,16,18,'#d493701f')
      stroke('M15 -60 q2 14 -2 25','#6334205a',1.7)
      c.translate(33,outer)
      c.rotate(Math.atan2(outer-upper,78))
      c.translate(-33,0)
      c.clip(new Path2D('M-53 -37 Q-39 -59 12 -58 L35 -57 L35 -45 Q-12 -43 -37 -37 L-52 -34Z'))
      c.scale(side,1)
      c.drawImage(image,ex-56,ey-60,112,29,-56,-60,112,29)
      c.restore()
    }
    const inner=14.2+1.8*shut
    const end=1+shut*9-3.4*grin+sad*1.8
    const rest=22-24*grin-4*sad
    const u=rest*(1-lift)+(-18.4-.6*p.brow+3.8*p.fixation)*lift
    const v=rest*shut+(22.5-5.4*grin+3.5*p.aperture)*(1-shut)
    const top=`M-40 ${inner} C-23 ${u+lift*2.4} 17 ${u-5*lift} 44 ${end}`
    const bottom=` C17 ${v+lift*4} -23 ${v-2*lift} -40 ${inner}`
    const aperture=new Path2D(top+bottom+'Z')
    // Roll the lid over the cornea. Feather the eye socket into the cheek.
    const cover=`M-42 13 C-20 -23 2 -29 34 -22 L45 -10 L47 3 C27 33 -26 20 -42 16`
    fill(cover,stops(c.createLinearGradient(-40,0,47,0),['#e7aa87','#df9979','#d38a6a','#ab6348']))
    patch(4,4,54,34,'#f0b294ac')
    patch(-21,-15,28,19,'#e6a786a1')
    if(shut>.01)patch(4,-16,45,21,'#e9a888'+Math.round(169*shut).toString(16).padStart(2,'0'))
    patch(3,13,48,12,'#be614457')
    if(lift>.004){
      c.save()
      c.clip(aperture)
      fill(aperture,vertical(u-1,v,'#915545','#b27a65','#ebc0a5','#fff1df'))
      // Project the same handheld screen into each eye. Preserve convergence
      // and counter the head turn, especially during the first half of a lift.
      const grip=p.fixation||0
      const eyeX=ex+p.x+130*p.yaw+145*p.roll
      const toX=p.gripX+54*p.scanX-eyeX,toY=p.gripY-219-ey-p.y-70*p.swipe+148*(p.scanY||0)
      const focusX=side*(22*toX/Math.hypot(toX,540)-p.yaw*29)
      const focusY=22.2*toY/Math.hypot(toY,510)-p.pitch*16
      const x=clamp(side*(p.lookX*1.2-p.yaw*8)*(1-grip)+focusX*grip,-12,12)
      const y=clamp((p.lookY*1.11-p.pitch*8-.5*grin)*(1-grip)+focusY*grip,-9,13.9)
      c.save()
      c.translate(x,y)
      c.scale(side,1)
      const iris=new Path2D()
      iris.ellipse(0,0,21.5,21.9,0,0,pi*2)
      c.clip(iris)
      fill(iris,vertical(-21,22,'#29171a','#472219','#8d4126','#ec9b47'))
      // The rest pose hides the poles of the iris. Reconstruct the region
      // uncovered by a downward saccade instead of copying the old lashes.
      c.clip(new Path2D('M-23 -3 Q-14 -21 12 -12 L22 -5 L21 8 Q5 25 -20 13Z'))
      c.drawImage(image,ex-22,ey-19,44,39,-22,-19,44,39)
      c.restore()
      strokeCircle(x,y,21.6,'#42241ed9',1.8)
      fill(aperture,vertical(u*.82,v,'#33141b74',[.51,'#4e201619'],'#42170d03'))
      oval(x-side*2,y-6.9,2.4,1.96,'#fff7e1e3')
      c.restore()
    }
    stroke(`M44 ${end}`+bottom,'#8a4738d9',1.35)
    fill(top+` Q53 ${end+1} 62 ${end-7} Q50 ${end-5} 42 ${end-9+3*shut}
      C16 ${u-7*lift-3} -24 ${u-2.4*lift} -40 ${inner}Z`,vertical(u-10,end+9,'#3c211b','#281512','#623224'))
    stroke(top,'#351912',1.4)
    c.save()
    c.translate(42,end)
    c.rotate(-.35*shut-.06*p.aperture)
    c.scale(.91,.98-.56*shut)
    fill('M-15 -17 Q-1 -11 8 -24 Q8 -17 0 -12 Q14 -12 17 -16 Q15 -9 5 -6 L15 -5 L7 -2 L-3 -6Z','#381b17')
    stroke('M-18 -14 q5 -3 6 -11 M-13 -14 q6 -2 8 -10 M-8 -11 Q1 -16 2 -25','#4b251dcd',1.1)
    c.restore()
    stroke(`M-34 ${inner-12} C-12 ${u-17*lift-6} 15 ${u-17} 37 ${end-18}`,'#a1594399',1.24)
    if(shut<.84){
      for(let i=1;i<=5;i++){
        const a=i*.085, b=1-a
        const x=44*b**3+51*a*b*b-69*a*a*b-40*a**3
        const y=end*b**3+3*a*b*b*(v+4*lift)+3*a*a*b*(v-2*lift)+inner*a**3
        stroke(`M${x} ${y} q2 3 5 ${5-i*.3}`,'#83392caf',.88)
      }
    }
    c.restore()
  }

  function strokeCircle(x,y,r,color,w){
    c.beginPath();c.arc(x,y,r,0,pi*2)
    c.strokeStyle=color;c.lineWidth=w;c.stroke()
  }
  // Lip contact, jaw opening and lip rounding are independent. Preserve the
  // detailed highlights on both lips, even when the lower jaw drops.
  function mouth(p){
    const grin=clamp(p.smile,-1,1)
    const a=clamp(p.jaw-.12*p.wide+.06*p.round,0,1)
    if(!a&&Math.abs(grin)<.01)return
    const w=(53+5.4*grin-29*p.round+7*p.wide-5*a)/53
    const top=-3.4*a
    const space=(35+10*(p.yawning||0)-5*Math.max(0,grin))*a
    const low=top+space
    const pull=(grin>0?-7:-13)*grin+a*(8+6*p.round)
    const t=-8+pull
    c.save()
    c.translate(550,548)
    c.globalAlpha=clamp(12*(Math.abs(grin)+a),0,1)
    const bed=stops(c.createRadialGradient(0,0,.12,0,0,1),['#e9b597',[.78,'#e9b599'],'#e9b59900'])
    c.save();c.scale(80,36);c.fillStyle=bed;c.fillRect(-1,-1,2,2);c.restore()
    c.translate(p.yaw*21,p.pitch*8)
    c.scale(w,1)
    const line=(y,offset)=>`M-53 ${t} C-39 ${y-3+offset} -13 ${y-4+offset*.38} 0 ${y} C12 ${y-4+offset*.38} 37 ${y-3+offset} 53 ${t-1}`
    const seam=line(top,.59*pull)
    const base=` C${37+10*a} ${low-3+.47*(pull-low)+space*.3} 13 ${low-4+space*.23} 0 ${low} C-13 ${low-4+space*.23} ${-39-10*a} ${low-3+.47*(pull-low)+space*.3} -53 ${t}`
    patch(0,low+17,45,14,'#a3573844')
    patch(0,low*.45,67,24+space*.65,'#ee8b6870')
    const opening=new Path2D(seam+base+'Z')
    if(a>.003){
      c.save();c.clip(opening)
      fill(opening,vertical(top-1,low+2,'#45171d','#6b2224','#a34640'))
      const bright=clamp((a*12+grin*2-1)*(1-p.round),0,9)
      if(bright>.2)fill(`M-49 ${t-4} Q0 ${top-27} 49 ${t-4} Q0 ${2*(top+bright)-t+4} -49 ${t-4}Z`,vertical(top-2,top+8,'#ad765f','#fff2da'))
      oval(0,low+5,36,a*15,vertical(low-10,low+1,'#cc655b','#e08873'))
      c.restore()
    }
    for(const side of [-1,1]){
      c.save()
      c.scale(side,1)
      c.transform(1,(pull-top)/53,0,1,0,top)
      c.scale(side,1)
      c.clip(new Path2D(side<0?'M-55 -7 Q-30 -15 .4 -14 L.4 1 Q-13 -2 -30 -2 Q-49 -2 -55 -7Z':'M-.4 -14 Q30 -15 55 -8 Q44 -2 30 -2 Q10 -2 -.4 1Z'))
      c.drawImage(image,492,525,118,29,-58,-23,118,29)
      c.restore()
    }
    const lower=new Path2D(`M53 ${t-1}`+base+` C-32 ${low+19+.08*t} -8 ${low+24} 8 ${low+21} Q31 ${low+20} 53 ${t-1}Z`)
    fill(lower,vertical(low-6,low+20,'#dc69526c','#dc674e80','#e886665a','#ed856600'))
    c.save();c.clip(lower)
    c.globalAlpha*=.86
    c.drawImage(image,504,549,92,23,-46,low+1,92,23)
    c.restore()
    stroke(seam,'#782e24d9',1.3)
    oval(-51,t,2,1.15,'#6c2a20',.3)
    oval(51,t-1,2,1.15,'#6c2a20',-.35)
    c.restore()
  }

  const phone=new Image()
  phone.decoding='async'
  phone.fetchPriority='low'
  if(!handheld)phone.src='./assets/digitalhuman-hands.png'
  let wrist=0,velocity=0
  function hands(p,dt){
    if(p.phone<.002)return
    if(!phone.getAttribute('src'))phone.src='./assets/digitalhuman-hands.webp'
    if(!phone.complete||!phone.naturalWidth)return
    const rest=1-clamp(p.phone,0,1)
    const step=Math.min(.04,dt)
    const torque=.025*p.swipe+.24*rest+.005*(p.tapping||0)
    velocity+=((torque-wrist)*115-16*velocity)*step
    wrist+=velocity*step
    c.save()
    // Wrists, phone and gaze share an anchor in illustration space.
    c.translate(p.gripX,p.gripY)
    c.rotate(.028+wrist)
    c.scale(.589,.586-.032*rest)
    c.translate(-532,-875)
    patch(535,682,434,693,'#1a1313a3')
    patch(356,1054,289,417,'#160f0e75')
    patch(870,1022,271,458,'#160f0e7d')
    c.drawImage(phone,0,0)
    c.restore()
  }

  function paint(p,dt){
    c.lineJoin=c.lineCap='round'
    c.setTransform(scale,0,0,scale,33*scale,44*scale)
    c.clearRect(-33,-44,1152,1536)
    const x=p.x+p.yaw*92,y=p.y+p.pitch*87+p.chest*.11
    c.save()
    c.translate(546+p.x*.76,1180+p.chest)
    c.rotate(.12*p.roll)
    c.scale(1+p.lean*.57,1+p.lean*.58);c.translate(-546,-1180)
    // Rear locks sit behind the throat, leaving room for a turn in either direction.
    c.save();c.translate(x*.51,y*.52-p.chest)
    c.drawImage(image,367,529,82,108,391,529,82,108)
    c.drawImage(image,657,526,74,109,626,526,74,109)
    c.restore()
    const shift=x*.4
    const neck=`M${447+shift} 520 H${656+shift} L646 684 Q549 730 454 681Z`
    c.save();c.clip(new Path2D(neck))
    const lightFall=stops(c.createLinearGradient(478,685,582,582),
      ['#ecb394',[.46,'#e9b192'],[.51,'#d79d7e'],'#d29779'])
    fill(neck,lightFall)
    stroke(`M${447+shift} 527 L455 677`,'#ffe3acbc',5)
    c.translate(x*.6,(y-p.chest)*.8)
    fill('M427 562 C472 618 524 665 552 667 C590 651 617 621 670 555 V492 H435Z',
      vertical(550,672,'#79321c6c','#8e442e47','#9e503223'))
    patch(553,612,116,49,'#7c3c278a')
    c.restore()
    sweater(c)
    c.restore()
    c.save()
    c.translate(546+x,565+y)
    c.rotate(p.roll*.89)
    c.transform((1+p.lean)*Math.cos(p.yaw),-.06*p.yaw*p.pitch,-p.yaw*.25,(1+p.lean)*Math.cos(p.pitch*1.56),0,0)
    c.translate(-546,-565)
    skull(c)
    const light=clamp(Math.round(30*p.phone),0,30)
    if(light)patch(538,553,152,128,'#b5efff'+light.toString(16).padStart(2,'0'))
    const blush=Math.round(37*Math.max(0,p.smile))
    if(blush)for(const s of [-1,1])patch(548+106*s,456,58,28,'#fb6745'+blush.toString(16).padStart(2,'0'))
    eye(-1,p)
    eye(1,p)
    mouth(p)
    c.restore()
    hands(p,dt)
  }
  return (p,dt)=>{
    if(lost||c.isContextLost?.())return preview()
    if(retryAt>performance.now())return
    try{
      if(verify)fit()
      paint(p,dt)
      if(verify&&!complete())throw new Error('人物图层尚未恢复')
      verify=false
      retryAt=0
      if(canvas.hidden){image.hidden=true;canvas.hidden=false}
    }catch(error){
      // A failed paint may have left transforms and clips on the stack.
      preview()
      canvas.width=canvas.width
      if(!retryAt)report?.('已切换为完整肖像，正在恢复动画。'+error.message)
      retryAt=performance.now()+850
    }
  }
}
