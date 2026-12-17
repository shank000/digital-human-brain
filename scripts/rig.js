import * as T from 'three'
import {movement} from './movement.js'
import {externalArms} from './retarget.js'
import {hologram} from './hologram.js'
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js'
import {VRMLoaderPlugin, VRMUtils} from '@pixiv/three-vrm'

// No images, buffers or telemetry leave the page. Only a self-contained binary is accepted.
async function loadFile(file){
  if(file.size>150*1024**2)throw Error('角色文件过大，请使用 150 MB 以内的 GLB 或 VRM')
  const bytes=await file.arrayBuffer()
  if(bytes.byteLength<20||new DataView(bytes).getUint32(0,true)!==0x46546c67)throw Error('请选择有效的二进制 GLB 或 VRM')
  const manager=new T.LoadingManager()
  manager.setURLModifier(url=>{
    if(!url.startsWith('data:')&&!url.startsWith('blob:'))throw Error('角色包含外部资源，请导出自包含 GLB')
    return url
  })
  const loader=new GLTFLoader(manager)
  loader.register(parser=>new VRMLoaderPlugin(parser))
  return loader.parseAsync(bytes,'')
}
export async function openRig(canvas,file){
  const articulated=['human','hologram'].includes(file)
  const gltf=articulated?await hologram(file):await loadFile(file)
  const vrm=gltf.userData.vrm, character=vrm?.scene||gltf.scene
  if(vrm)VRMUtils.rotateVRM0(vrm)
  const scene=new T.Scene()
  scene.add(character)
  const lookup = {}, morphs=[]
  character.traverse(o=>{
    if(o.name)lookup[o.name.toLowerCase().replace(/[^a-z0-9]/g,'')]=o
    if(o.morphTargetDictionary)morphs.push(o)
    if(o.isLight)o.visible=false
    if(o.isMesh)o.frustumCulled=false
  })
  function bone(name){
    const n=name.toLowerCase()
    return vrm?.humanoid?.getNormalizedBoneNode(name)||lookup[n]||lookup['mixamorig'+n]||lookup['jbipc'+n]
  }
  const head=bone('head'),neck=bone('neck'),chest=bone('chest')||bone('spine'), jaw=bone('jaw')
  const initial=new Map([head,neck,chest,jaw].filter(Boolean).map(b=>[b,b.quaternion.clone()]))
  if(vrm){
    for(const side of ['left','right']){
      const arm=bone(side+'UpperArm')
      if(arm)arm.rotation.z=side==='left'?-1.22:1.22
    }
    vrm.update(0)
  }
  character.updateMatrixWorld()
  const bounds=new T.Box3().setFromObject(character,true)
  const height=bounds.max.y-bounds.min.y
  if(!(height>0&&Number.isFinite(height)))throw Error('无法确定模型尺寸')
  const center=bounds.getCenter(new T.Vector3())
  const pivot=head?head.getWorldPosition(new T.Vector3()):new T.Vector3(center.x,bounds.max.y-height*.3,center.z)
  const span=gltf.userData.projector?47:head?Math.min(height,Math.max(height*.36,(bounds.max.y-pivot.y)*3.25)):height*1.28
  const camera=new T.PerspectiveCamera(30,1,height*.004,height*30)
  const cy=bounds.max.y-span*.412
  camera.position.set(pivot.x,cy,pivot.z+span/(2*Math.tan(Math.PI/12)))
  camera.lookAt(pivot.x,cy,pivot.z)
  const hemi=new T.HemisphereLight(0xfff8e8,0xb5cdff,1.98)
  const key=new T.DirectionalLight(0xffe0cd,2.25);key.position.set(-2,3,3.5)
  const rim=new T.DirectionalLight(0xa8e3ff,2.35);rim.position.set(1,1,-1)
  scene.add(hemi,key,rim)
  if(file==='human'){
    hemi.intensity=1.33
    key.intensity=2.21
    rim.intensity=3.12
    const soft=new T.DirectionalLight(0xffb877,2.16)
    soft.position.set(-2,1.1,-1.7)
    scene.add(soft)
  }
  const renderer=new T.WebGLRenderer({canvas,antialias:true,alpha:true,powerPreference:'low-power'})
  renderer.setPixelRatio(Math.min(devicePixelRatio,1.65))
  renderer.outputColorSpace=T.SRGBColorSpace
  const euler=new T.Euler(),quaternion=new T.Quaternion()
  function pose(part,x,y,z){
    if(!part)return
    quaternion.setFromEuler(euler.set(x,y,z,'YXZ'))
    part.quaternion.copy(initial.get(part)).multiply(quaternion)
  }
  function morph(vrmName,names,weight){
    const value=T.MathUtils.clamp(weight,0,1)
    if(vrm?.expressionManager?.getExpression(vrmName)){
      vrm.expressionManager.setValue(vrmName,value)
      return
    }
    for(const o of morphs)for(const key of names){
      const idx=o.morphTargetDictionary[key]
      if(idx!==undefined)o.morphTargetInfluences[idx]=value
    }
  }
  const clips=await fetch('./assets/motion.json').then(r=>r.json())
  const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches
  const motion=movement(clips,reduced)
  let feel={},warm=0,size='',zoom=0
  const arms=externalArms(vrm,bone)
  return {
    act:motion.act,
    emotion(value){feel=value},
    render(t,dt,level,round,wide,draw=true){
      const {clientWidth:w,clientHeight:h}=canvas
      if(!w||!h)return
      if(size!==w+'x'+h){
        size=w+'x'+h
        camera.aspect=w/h
        camera.updateProjectionMatrix()
        const centerX=parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--actor'))/100
        camera.setViewOffset(w,h,(.5-centerX)*w,0,w,h)
        renderer.setSize(w,h,false)
      }
      const p=motion.step(dt,level,round,wide)
      const {yaw,pitch,nod,shake,breath,roll,mouth,closing}=p
      const wave=p.name==='wave'||p.name==='offer'
      const scale=w/h
      if(articulated){
        zoom=T.MathUtils.damp(zoom,wave?1:0,5,dt)
        const normal=scale>.78?56:Math.max(64,35/scale)
        const framing=normal+(Math.max(73,61/scale)-normal)*zoom
        camera.position.z=framing/(2*Math.tan(Math.PI/12))
        camera.position.y=12.25-framing*(scale<.78?.345:.411)
        const screen=parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--actor'))/100
        const off=screen+(scale>.9?.025:.104)*zoom
        camera.setViewOffset(w,h,(.5-off)*w,0,w,h)
      }
      pose(chest,.009*breath+p.lean,.14*yaw,p.side+.005*breath)
      pose(neck,.26*pitch,.27*yaw,roll*.35)
      pose(head,.74*pitch+nod-.009*breath,.59*yaw+shake+.009*breath,.65*roll+.011*breath)
      if(!vrm&&!morphs.length)pose(jaw,.19*mouth,0,0)
      morph('aa',['jawOpen','mouthOpen','viseme_aa','A'],Math.max(0,.82*mouth-.32*p.round-.18*p.wide))
      morph('oh',['mouthFunnel','viseme_O','O'],p.round*.66)
      morph('ih',['mouthStretchLeft','mouthStretchRight','viseme_I','I'],p.wide*.53)
      morph('blink',['eyeBlinkLeft','eyeBlinkRight','eyesClosed','Blink'],closing)
      gltf.userData.arms?.(p,dt,t)
      arms?.(p,dt)
      gltf.userData.track?.forEach(f=>f(p.eyeY,p.eyeX,closing))
      const annoyed=feel.expression==='impatient'?.31:feel.expression==='firm'?.51:0
      const raised=feel.expression==='fear'?.55:feel.expression==='puzzled'?.23:feel.expression==='startle'?.62:feel.expression==='surprise'?.46:0
      const smile=annoyed||['startle','fear','puzzled','sad','concern'].includes(feel.expression)?0:p.smile?.6:feel.expression==='joy'?.58:feel.expression==='warm'?.38:.175
      warm=T.MathUtils.damp(warm,smile,5,dt)
      morph('happy',['mouthSmileLeft','mouthSmileRight','mouthSmile','Happy'],warm)
      morph('sad',['mouthFrownLeft','mouthFrownRight','Sad'],['sad','fear','concern'].includes(feel.expression)?.42:annoyed*.66)
      morph('angry',['browDownLeft','browDownRight','Angry'],annoyed)
      morph('surprised',['browInnerUp','Surprised'],raised)
      if(gltf.userData.brows)for(const b of gltf.userData.brows){
        b.position.y=raised-annoyed*.32+p.accent*.2
      }
      if(gltf.userData.eyes)for(const ring of gltf.userData.eyes){
        ring.visible=closing<.62
        ring.scale.y=Math.max(0,1-closing*1.13)
        ring.position.x=3.16*Math.sign(ring.position.x)+.61*p.eyeY
        ring.position.y=2.63-.65*p.eyeX
      }
      vrm?.update(dt)
      if(draw)renderer.render(scene,camera)
    },
    dispose(){
      character.traverse(obj=>{
        obj.geometry?.dispose()
        for(const mat of [obj.material].flat().filter(Boolean)){
          for(const value of Object.values(mat))if(value?.isTexture)value.dispose()
          mat.dispose()
        }
      })
      renderer.dispose()
    }
  }
}
