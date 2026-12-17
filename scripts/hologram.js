/*
 * Procedural rig demonstrator. Face topology is the canonical MediaPipe model,
 * Apache 2.0. The articulated bust, hair, shading and blendshapes are local.
 */
import * as T from 'three'
import {arms} from './body.js'
import {human} from './human.js'

function surface(color,emission,amount=.5){
  const mat=new T.MeshStandardMaterial({color,emissive:emission,emissiveIntensity:.16,metalness:.44,roughness:.48,side:T.DoubleSide})
  mat.onBeforeCompile=shader=>{
    shader.fragmentShader=shader.fragmentShader.replace('#include <opaque_fragment>',`
       float edge = pow(1.-abs(dot(normalize(vViewPosition),normal)),2.7);
       float line = cos(gl_FragCoord.y*2.68);
       outgoingLight *= .94+line*.055;
       outgoingLight += vec3(.23,.79,1.)*edge*${amount.toFixed(3)};
       #include <opaque_fragment>`)
  }
  mat.customProgramCacheKey=()=>String(amount)
  return mat
}
function soften(g){
  g.computeVertexNormals()
  g.computeBoundingSphere()
  return g
}
function triangleMesh(vertices,indices){
  const g=new T.BufferGeometry()
  g.setAttribute('position',new T.Float32BufferAttribute(vertices,3))
  g.setIndex(indices)
  return soften(g)
}
export function profile(rings,n=96){
  const v=[],f=[]
  const curves=rings.map(r=>new T.Vector3(r[0],r[1],r[2]))
  const path=new T.CatmullRomCurve3(curves)
  const steps=rings.length*5
  for(let i=0;i<=steps;i++){
    const {x:rx,y,z:rz}=path.getPoint(i/steps)
    for(let j=0;j<n;j++){
      const a=j*2*Math.PI/n
      v.push(Math.cos(a)*rx,y,Math.sin(a)*rz-2.7)
      if(i){
        const k=(i-1)*n+j,next=(i-1)*n+(j+1)%n
        f.push(k,k+n,next,next,k+n,next+n)
      }
    }
  }
  return triangleMesh(v,f)
}
export function solid(parent,g,material,x=0,y=0,z=0){
  const mesh=new T.Mesh(g,material)
  mesh.position.set(x,y,z)
  parent.add(mesh)
  return mesh
}
export function stroke(parent,coords,radius,material){
  const path=new T.CatmullRomCurve3(coords.map(x=>new T.Vector3(...x)))
  return solid(parent,new T.TubeGeometry(path,Math.max(18,4*coords.length),radius,5,false),material)
}
const gauss=(x,a,w)=>Math.exp(-(((x-a)/w)**2))

export function faceGeometry(source,warm=false){
  const pos=[],indices=[],tints=[]
  const apertures=[
    [33,246,161,160,159,158,157,173,133,155,154,153,145,144,163,7],
    [263,466,388,387,386,385,384,398,362,382,381,380,374,373,390,249],
    [78,191,80,81,82,13,312,311,310,415,308,324,318,402,317,14,87,178,88,95]
  ]
  for(const ln of source.split('\n')){
    if(ln.startsWith('v '))pos.push(...ln.slice(2).trim().split(/\s+/).map(Number))
    if(ln.startsWith('f ')){
      const tri=ln.slice(2).trim().split(/\s+/).map(x=>Number(x.split('/')[0])-1)
      if(!apertures.some(a=>tri.every(id=>a.includes(id))))indices.push(...tri)
    }
  }
  if(pos.length!==468*3)throw Error('面部网格数据不完整')
  const lower=new Set([14,87,178,88,95,317,402,318,324,17,84,181,91,146,314,405,321,375])
  const upperLid=[246,161,160,159,158,157,173,466,388,387,386,385,384,398]
  const lowerLid=[7,163,144,145,153,154,155,249,390,373,374,380,381,382]
  const shapes={jawOpen:[],eyesClosed:[],Happy:[],Sad:[],Angry:[],Surprised:[],mouthFunnel:[],mouthStretchLeft:[]}
  for(let i=0;i<468;i++){
    let [x,y,z]=pos.slice(i*3,i*3+3)
    const ax=Math.abs(x), side=Math.sign(x)
    if(warm){
      const eyeline=gauss(y,2.64,1.95)*gauss(ax,3.1,2.8)
      x+=.22*(ax-3.1)*side*eyeline
      y+=.50*(y-2.64)*eyeline
      x*=1-.104*gauss(y,-5.5,3.6)
      z-=.49*gauss(ax,0,.96)*gauss(y,-.18,1.88)
      y+=.29*gauss(ax,2.54,1.12)*gauss(y,-4,1.2)
      x+=.14*side*gauss(ax,2.31,1.2)*gauss(y,-4,1.4)
      pos[i*3]=x
      pos[i*3+2]=z
    }
    if(lower.has(i))y+=(warm?.556:.48)*gauss(x,0,1.85)
    if(upperLid.includes(i))y+=.028
    if(lowerLid.includes(i))y-=.035
    pos[i*3+1]=y
    const lip=Math.min(1,gauss(y,-4.15,1.26)*gauss(ax,0,2.74)*1.39)
    const lining=upperLid.includes(i)?.88:lowerLid.includes(i)?.35:0
    const lash=Math.max(lining,.38*gauss(y,3.2,.77)*gauss(ax,3.5,1.75))
    if(warm){
      const tint=gauss(ax,4,2.6)*gauss(y,.21,1.6)
      const blush=gauss(ax,0,1.23)*gauss(y,-.1,1.2)
      const mouth=gauss(y,-4.0,.87)*gauss(ax,0,2.69)
      const dark=1-.91*lash
      tints.push((.95-.35*mouth-.026*tint)*dark,(.89-.775*mouth-.30*tint-.18*blush)*dark,(.85-.55*mouth-.083*tint-.08*blush)*dark)
    }else tints.push(.88-.3*lip-.66*lash,.95-.71*lip-.84*lash,1-.46*lip-.7*lash)
    const jaw=lower.has(i)?1:Math.min(1,Math.max(0,(-y-3.8)*.73))*gauss(x,0,6.2)
    const opener=.155*jaw
    shapes.jawOpen.push(0,-Math.sin(opener)*(z+3.2),Math.sin(opener)*(y+1.7))
    const blink=upperLid.includes(i)?.96:lowerLid.includes(i)?.91:0
    shapes.eyesClosed.push(0,(2.54-y)*blink,blink*.105)
    const smile=gauss(ax,2.53,1.25)*gauss(y,-4.15,1.55)
    const brow=gauss(ax,3.0,2.3)*gauss(y,4.3,.98)
    shapes.Happy.push(smile*.64*side,smile*1.02,smile*.15)
    shapes.Sad.push(-smile*.1*side,-smile*.81+brow*(4-ax)*.3,0)
    shapes.Angry.push(-brow*.26*side,brow*(ax-3)*.48,0)
    shapes.Surprised.push(0,brow*.82+(upperLid.includes(i)?.4:0),0)
    shapes.mouthFunnel.push(-side*smile*.72,0,.4*gauss(x,0,2.5)*gauss(y,-4,1.3))
    shapes.mouthStretchLeft.push(.5*side*smile,.18*smile,0)
  }
  const g=triangleMesh(pos,indices)
  g.setAttribute('color',new T.Float32BufferAttribute(tints,3))
  g.morphTargetsRelative=true
  g.morphAttributes.position=Object.entries(shapes).map(([name,data])=>{
    const a=new T.Float32BufferAttribute(data,3)
    a.name=name
    return a
  })
  return g
}

function hair(head,base,thread,metal){
  const strands=164, slices=32
  const points=[],faces=[]
  function position(a,t) {
    const front=Math.cos(a)
    const curve=Math.acos(Math.max(-1,Math.min(1,front)))
    const ratio=T.MathUtils.smoothstep(curve,.48,1.37)
    const length=.926 + .148*Math.sin(4*a) + ratio*2.24
    const q=t*length
    const theta=a-.205*Math.cos(t*2.6)+.19*Math.sin(a*2+.5)*t
    const phi=Math.min(q,1.68)
    const w=(1+.024*Math.sin(a*13+t*6)+.01*Math.cos(a*23-t*2))
    const x=Math.sin(phi)*Math.sin(theta)*9.07*w+.97*(1-t)**2
    const y=1.3+10.1*Math.cos(phi)-Math.max(0,q-1.68)*(9.2+.72*Math.sin(a*7))
    const z=-2.2+Math.sin(phi)*Math.cos(theta)*10.15*w
    return [x,y,z]
  }
  for(let i=0;i<=strands;i++){
    const a=2*Math.PI*i/strands, line=[]
    for(let j=0;j<=slices;j++){
      const xyz=position(a,j/slices)
      points.push(...xyz)
      line.push(xyz)
      if(i&&j){
        const k=i*(slices+1)+j
        faces.push(k,k-1,k-1-slices,k-1,k-2-slices,k-1-slices)
      }
    }
    if(i%2===0)stroke(head,line,.027,i%8===0?metal:thread)
  }
  solid(head,triangleMesh(points,faces),base)
}

export async function hologram(mode){
  const resp=await fetch('./assets/face.obj')
  if(!resp.ok)throw Error('本机未找到 3D 调试模型')
  const root=new T.Group(),chest=new T.Group(),neck=new T.Group(),head=new T.Group()
  chest.name='chest';neck.name='neck';head.name='head'
  root.add(chest);chest.add(neck);neck.add(head)
  if(mode==='human')return human(root,chest,neck,head,faceGeometry(await resp.text(),true))
  const skin=surface(0x4799aa,0x246471,.78)
  const dark=surface(0x112b3e,0x204759,.28)
  const thread=new T.MeshBasicMaterial({color:0x4d899a})
  const metal=new T.MeshBasicMaterial({color:0x9cdeef})
  const pearl=new T.MeshBasicMaterial({color:0xffddad})
  const black=new T.MeshBasicMaterial({color:0x061b29})
  const face=faceGeometry(await resp.text())
  const faceMat=surface(0x539ca9,0x204757,.78)
  faceMat.vertexColors=true
  solid(head,face,faceMat)
  const skull=solid(head,new T.SphereGeometry(1,40,32),dark,0,.8,-3.3)
  skull.scale.set(7.4,8.6,6.3)
  hair(head,dark,thread,metal)
  const lattice=solid(head,face,new T.MeshBasicMaterial({color:0x93efff,wireframe:true,transparent:true,opacity:.081,depthWrite:false}))
  lattice.position.z=.018
  const eyes=[]
  for(const side of [-1,1]){
    const eye=solid(head,new T.SphereGeometry(1,42,30),new T.MeshBasicMaterial({color:0x518d9b}),side*3.16,2.56,2.56)
    eye.scale.set(1.6,1.3,1.34)
    const ring=new T.Group()
    head.add(ring)
    ring.position.set(side*3.16,2.62,3.94)
    solid(ring,new T.CircleGeometry(.58,40),black)
    solid(ring,new T.RingGeometry(.312,.445,40),metal,0,0,.012)
    solid(ring,new T.CircleGeometry(.086,12),metal,.105,.20,.021)
    eyes.push(ring)
    stroke(head,[[side*1.58,4.48,5.38],[side*2.77,4.74,5.18],[side*3.9,4.87,4.7],[side*4.94,4.55,4.06],[side*5.44,4.22,3.38]],.102,dark)
    const ear=solid(head,new T.SphereGeometry(1,24,22),skin,side*7.3,-.44,-1.6)
    ear.scale.set(.65,1.67,.84)
    solid(head,new T.SphereGeometry(.25,18,14),pearl,side*7.44,-2.12,-1)
  }
  const oral=solid(head,new T.SphereGeometry(1,32,18),black,0,-4.35,3.48)
  oral.scale.set(2.26,1.22,1.38)
  solid(neck,profile([[4.2,-16.9,3.47],[4.2,-13.2,3.96],[3.82,-10.3,3.83],[4.4,-6.1,3.91],[5.9,-3.6,4.9]]),skin)
  solid(chest,profile([[19.1,-32,9.1],[20,-23,8.32],[18,-20.4,7.65],[14,-18.8,6.24],[8.5,-16.87,5.36],
                       [5.6,-15,4.91],[4.86,-13.87,4.74],[4.79,-12.18,4.37]]),dark)
  for(const [r,y,z] of [[4.79,-12.14,4.4],[4.86,-13.7,4.8],[8.5,-16.84,5.4],[18.14,-20.55,7.7]]){
    const ring=solid(chest,new T.TorusGeometry(r,.047,6,96),r<5?pearl:metal,0,y,-2.7)
    ring.rotation.x=Math.PI/2
    ring.scale.y=z/r
  }
  for(const side of [-1,1]){
    for(let i=0;i<11;i++){
      stroke(chest,[[side*(1.2+i*.26),-13.82,2.02-i*.137],[side*(1.4+i*.87),-18.2,3.32-i*.232],
        [side*(2+i*1.29),-20.83,5.15-i*.29],[side*(3+i*1.41),-27.9,6.83-i*.39]],.023,i%5?thread:metal)
    }
  }
  return {scene:root,userData:{eyes,projector:true,articulated:true,arms:arms(chest,skin,dark,metal)}}
}
