// Best-effort retargeting for normalized VRM, Mixamo and named GLB rigs.
// Rotate genuine joint axes, preserving bind-pose twist and segment length.
import * as T from 'three'
const dir=(x,y,z)=>new T.Vector3(x,y,z)
function orient(bone,child){
  if(!bone||!child||!child.position.lengthSq())return
  const rest=bone.quaternion.clone(),base=child.position.clone().normalize().applyQuaternion(rest)
  const q=new T.Quaternion(),inverse=new T.Quaternion(),next=new T.Quaternion()
  return (desired,amount,dt)=>{
    next.copy(rest)
    if(amount>0){
      bone.parent.getWorldQuaternion(inverse).invert()
      desired.applyQuaternion(inverse).normalize()
      q.setFromUnitVectors(base,desired).multiply(rest)
      next.slerp(q,amount)
    }
    bone.quaternion.slerp(next,1-Math.exp(-18*dt))
  }
}
export function externalArms(vrm,bone){
  const arms=[]
  for(const s of ['right','left']){
    const a=bone(s+'UpperArm')||bone(s+'Arm')
    const b=bone(s+'LowerArm')||bone(s+'ForeArm')
    const c=bone(s+'Hand')
    const upper=orient(a,b),lower=orient(b,c),hand=orient(c,bone(s+'MiddleProximal')||bone(s+'HandMiddle1'))
    if(!upper||!lower)continue
    const sign=s==='left'?1:-1
    arms.push((p,dt)=>{
      const index=s==='right'?5:14
      const reach=T.MathUtils.smoothstep(p.t,0,.63)*(1-T.MathUtils.smoothstep(p.t,1.43,2.07))
      const u=dir(.11*sign,-1,.06),v=dir(-.055*sign,-1,.21),h=dir(0,-1,.21)
      let weight=vrm?1:0
      if(p.clip){
        const k=p.w*(p.name==='waiting'?.26:.94)
        u.lerp(dir().fromArray(p.clip,index),k)
        v.lerp(dir().fromArray(p.clip,index+3),k)
        h.lerp(v.clone().lerp(dir().fromArray(p.clip,index+6),.52),k)
        weight=Math.max(weight,p.w)
      }else if(sign===-1&&['offer','heart'].includes(p.name)){
        const heart=p.name==='heart'
        u.lerp(heart?dir(.05,-.85,.48):dir(-.21,-.88,.46),reach)
        v.lerp(heart?dir(.54,.81,-.12):dir(.09,.56,.83),reach)
        h.lerp(v,reach)
        weight=Math.max(weight,reach)
      }
      upper(u,weight,dt);lower(v,weight,dt);hand?.(h,weight,dt)
    })
  }
  if(arms.length)return (...args)=>arms.forEach(a=>a(...args))
}
