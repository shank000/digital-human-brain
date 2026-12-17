// Dimensions in cm. Each upper/lower arm is oriented from the shoulder, then elbow,
// toward a direction in chest space. The wrist basis is independent of forearm roll.
import * as T from 'three'
const V=(x=0,y=0,z=0)=>new T.Vector3(x,y,z)
const Y=V(0,1,0), Z=V(0,0,1)
const smooth=(a,b,t)=>T.MathUtils.smoothstep(t,a,b)
const pulse=(t,a,b,c,d)=>smooth(a,b,t)*(1-smooth(c,d,t))
const damp=T.MathUtils.damp
const up=(node,dir)=>node.quaternion.setFromUnitVectors(Y,dir)

function joint(parent,name,x=0,y=0,z=0){
  const b=new T.Group()
  b.name=name
  b.position.set(x,y,z)
  parent.add(b)
  return b
}
function ellipsoid(parent,mat,x,y,z,a,b,c){
  const o=new T.Mesh(new T.SphereGeometry(1,24,16),mat)
  o.position.set(x,y,z)
  o.scale.set(a,b,c)
  parent.add(o)
  return o
}
function segment(parent,path,mat,depth=1,n=32){
  const points=new T.SplineCurve(path.map(xy=>new T.Vector2(...xy))).getPoints(Math.max(10,path.length*4))
  const part=new T.Mesh(new T.LatheGeometry(points,n),mat)
  part.scale.z=depth
  parent.add(part)
  return part
}
function handRig(wrist,side,skin,trim){
  const nail=new T.MeshStandardMaterial({color:0xd79889,roughness:.39})
  const palm=joint(wrist,'palm',0,0,0)
  // Local +Y toward fingertips, +Z away from the palm. Thumb toward the sternum in a wave.
  segment(palm,[[1.8,-1],[2.36,.25],[3.06,2.9],[3.81,5.15],[3.6,7.05],[2.86,7.9],[.2,8.12]],skin,.425)
  ellipsoid(palm,skin,side*1.86,3.49,-.36,1.52,2.93,1.09).rotation.z=-side*.4
  const digits=[]
  const lengths=[[3.05,2.08,1.69],[3.43,2.19,1.83],[3.14,2,1.71],[2.51,1.53,1.45],[2.98,2.21,1.72]]
  for(let i=0;i<5;i++){
    const thumb=i===4
    const knuckle=joint(palm,'metacarpal'+i,side*(thumb?2.45:2.61-1.78*i),
      thumb?2.34:[7.25,7.5,7.15,6.47][i],thumb?-.53:0)
    const joints=[]
    let parent=knuckle
    for(let j=0;j<3;j++){
      const len=lengths[i][j],r=(thumb?1.04:i===3?.77:.90)*(1-.105*j)
      const b=joint(parent,'digit'+i+'-'+j,0,j?lengths[i][j-1]:0,0)
      joints.push(b)
      segment(b,[[.001,-r*.76],[r*.82,-r*.4],[r,.14],[r*.91,len*.58],[r*.90,len],[r*.64,len+r*.5],[.001,len+r*.73]],skin,.95,12)
      if(j===2)ellipsoid(b,nail,0,len-.29,r*.77,r*.65,r*.99,r*.135)
      parent=b
    }
    digits.push({knuckle,joints})
  }
  segment(palm,[[2.38,-.66],[2.48,-.51],[2.49,-.21],[2.36,-.09]],trim,.77)
  return (spread,grip,time)=>{
    for(let i=0;i<5;i++){
      const {knuckle,joints}=digits[i]
      const thumb=i===4
      const curl=(thumb?.54:1+i*.145)*grip+.018*Math.sin(time*2.1+i*.31)
      knuckle.rotation.z=-side*(thumb?.48+.39*spread:(1.32-i)*(.045+.129*spread))
      knuckle.rotation.y=thumb?side*1.11:-side*(i-1.5)*.075
      joints[0].rotation.x=-.72*curl
      joints[1].rotation.x=-1.12*curl
      joints[2].rotation.x=-.57*curl
    }
  }
}
export function arms(chest,skin,cloth,trim,projector){
  const limbs=[]
  for(const side of [-1,1]){
    const prefix=side<0?'right':'left'
    const shoulder=joint(chest,prefix+'Shoulder',side*15.8,-21.4,-2.75)
    const upper=joint(shoulder,prefix+'UpperArm')
    const elbow=joint(shoulder,prefix+'LowerArm')
    const wrist=joint(shoulder,prefix+'Hand')
    const a=26.4,b=22.8
    ellipsoid(shoulder,cloth,0,0,0,5.48,4.65,5.44)
    // Rounded sleeve cap and draped cuff keep the moving joints covered at high flexion.
    segment(upper,[[.01,-4.7],[3.75,-3.55],[5.54,-.1],[5.64,3.2],[5.21,10],[4.75,18],[4.8,22.9],[5.01,24.25],[4.79,a],[.01,a+2.2]],cloth)
    ellipsoid(elbow,cloth,0,.32,0,4.9,4.52,4.78)
    segment(elbow,[[4.29,-.62],[4.95,1.76],[4.86,3.2],[4.97,5.35],[4.3,12],[4.03,15.65],[4.23,17.57],[3.42,18.66],[3.19,19],[3.17,21.42],[2.87,21.79],[2.16,21.65]],cloth)
    segment(elbow,[[2.72,b-2.2],[2.6,b-1.02],[2.11,b+.4],[.01,b+1.6]],skin,.8)
    for(const s of [19.07,21.22]){
      segment(elbow,[[3.16,s-.09],[3.25,s],[3.16,s+.09]],trim)
    }
    const fingers=handRig(wrist,side,skin,trim)
    const dir=V(.09*side,-.99,.03).normalize(), fore=V(-.04*side,-.97,.23).normalize()
    const hand=fore.clone()
    let grip=.28,spread=.03,lift=0
    limbs.push((p,dt,clock)=>{
      const t=p.t,clip=p.clip,w=p.w
      const offset=side<0?5:14
      const u=V(side*.083,-.998,.01),v=V(-side*.065,-.98,.197),h=V(-side*.1,-.93,.22)
      const wave=p.name==='wave'&&side===-1
      const shrug=p.name==='shrug'
      const heart=p.name==='heart'&&side===-1
      const offer=p.name==='offer'&&side===-1
      const reach=wave?pulse(t,.06,.25,1.55,1.99):shrug?pulse(t,.37,.75,.94,1.42):
        heart?pulse(t,.04,.74,1.56,2.35):offer?pulse(t,.08,.73,1.22,2.07):0
      if(clip&&(wave||shrug||p.name==='waiting')){
        const dest=V().fromArray(clip,offset),lower=V().fromArray(clip,offset+3)
        // Accommodate the narrower shoulders of this character and the close camera.
        if(wave){
          dest.x*=.59
          dest.y-=.19*reach
          dest.z=Math.max(.02,dest.z)
          lower.x+=.16*reach
          lower.y+=.085*reach
          lower.z*=.68
        }
        const k=w*(shrug?.72:p.name==='waiting'?.31:1)
        u.lerp(dest.normalize(),k)
        v.lerp(lower.normalize(),k)
        // CMU reports noisy hand joints. Limit wrist bend while keeping real side changes.
        const joint=V().fromArray(clip,offset+6)
        h.lerp(lower.clone().lerp(joint,wave?.56:.22).normalize(),k)
      }
      if(heart||offer){
        const a=pulse(t,0,.64,1.5,2.32)
        const b=reach
        u.lerp(heart?V(-.082,-.837,.542):V(-.23,-.818,.52),a)
        v.lerp(heart?V(.544,.836,.006):V(-.036,.687,.72),b)
        h.lerp(heart?V(.828,.476,-.275):V(.34,.24,.902),b)
      }
      const move=(d,tar,speed)=>d.lerp(tar.normalize(),1-Math.exp(-speed*dt)).normalize()
      move(dir,u,16);move(fore,v,19);move(hand,h,17)
      lift=damp(lift,reach*(shrug?2.7:wave?1.16:.8),13,dt)
      shoulder.position.y=-21.4+lift+p.breath*.12
      up(upper,dir)
      elbow.position.copy(dir).multiplyScalar(a)
      up(elbow,fore)
      wrist.position.copy(elbow.position).addScaledVector(fore,b)
      // Transport a stable orthonormal wrist frame through the arc.
      const z=V(0,0,1)
      if(wave)z.set(.16,-.16,-1)
      if(offer)z.set(0,-.9,.41)
      const x=V().crossVectors(hand,z)
      if(x.lengthSq()<1e-6)x.set(1,0,0)
      x.normalize()
      const q=new T.Quaternion().setFromRotationMatrix(new T.Matrix4().makeBasis(x,hand,V().crossVectors(x,hand)))
      wrist.quaternion.slerp(q,1-Math.exp(-22*dt))
      grip=damp(grip,.33-reach*(wave?.306:.207),12,dt)
      spread=damp(spread,.02+reach*(wave?.59:.082),12,dt)
      fingers(spread,grip,clock)
    })
  }
  return (...args)=>{for(const limb of limbs)limb(...args)}
}
