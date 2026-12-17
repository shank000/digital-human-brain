// Retarget CMU's MotionBuilder BVH conversion to body-relative unit directions.
// No participant positions or identifying data are exported.
import fs from 'node:fs'
import crypto from 'node:crypto'
import * as T from 'three'
import {BVHLoader} from 'three/addons/loaders/BVHLoader.js'

const sources={
  wave:['141_16','d428d2c4fa8873d077537567ad32c95b9687a479a10522d314b203fddea37daf'],
  shrug:['141_21','b1ce1db002a79b24c37fdc96cbaf9ef00c76429ab3153092f47dc5ffbc8d75ff'],
  waiting:['141_20','2389be1626ccf21e840574b43412328a5ebd9f14948167a8de97cb9f5b21b170']
}
async function convert(name,hash){
  const path=`var/mocap/${name}.bvh`
  const src=fs.existsSync(path)?fs.readFileSync(path):
    Buffer.from(await (await fetch(`https://raw.githubusercontent.com/una-dinosauria/cmu-mocap/master/data/141/${name}.bvh`)).arrayBuffer())
  if(crypto.createHash('sha256').update(src).digest('hex')!==hash)throw Error('Unexpected BVH file '+name)
  const {clip,skeleton}=new BVHLoader().parse(src.toString())
  const mixer=new T.AnimationMixer(skeleton.bones[0])
  const action=mixer.clipAction(clip).setLoop(T.LoopOnce,1)
  action.clampWhenFinished=true
  action.play()
  const bones=Object.fromEntries(skeleton.bones.map(b=>[b.name,b]))
  const pos=n=>bones[n].getWorldPosition(new T.Vector3())
  const frames=[]
  // First frame is the converter's T-pose. Average neighbouring capture frames before decimation.
  for(let i=1;i<=Math.round(clip.duration*120);i++){
    mixer.setTime(i*clip.duration/Math.round(clip.duration*120))
    const right=pos('RightArm'),left=pos('LeftArm')
    const x=left.clone().sub(right).normalize()
    const up=pos('Neck1').sub(pos('Spine')).normalize()
    const z=new T.Vector3().crossVectors(x,up).normalize()
    const y=new T.Vector3().crossVectors(z,x)
    const inv=new T.Quaternion().setFromRotationMatrix(new T.Matrix4().makeBasis(x,y,z)).invert()
    const axis=(a,b)=>pos(b).sub(pos(a)).applyQuaternion(inv).normalize().toArray()
    const pose=[...axis('Neck1','Head'),x.y,up.z]
    for(const s of ['Right','Left']){
      for(const [a,b] of [['Arm','ForeArm'],['ForeArm','Hand'],['Hand','HandIndex1']]){
        pose.push(...axis(s+a,s+b))
      }
    }
    frames.push(pose)
  }
  const result=[]
  for(let i=0;i<frames.length;i+=4){
    const window=frames.slice(Math.max(0,i-3),i+4)
    result.push(frames[i].map((_,c)=>+(window.reduce((sum,r)=>sum+r[c],0)/window.length).toFixed(4)))
  }
  return {trial:name,hz:30,frames:result}
}
const data={}
for(const [key,src] of Object.entries(sources)){
  data[key]=await convert(...src)
  console.log(key, data[key].frames.length,'samples')
}
fs.writeFileSync('web/assets/motion.json',JSON.stringify(data)+'\n')
