// Original adult character. Actual moving eyelid margins, irises, jaw and upper body.
import * as T from 'three'
import {solid,stroke,profile} from './hologram.js'
import {arms} from './body.js'

const v=(x,y,z)=>new T.Vector3(x,y,z)
function ball(parent,mat,at,scale){
  const mesh=solid(parent,new T.SphereGeometry(1,30,24),mat,...at)
  mesh.scale.set(...scale)
  return mesh
}
function soft(color,roughness=.70,metalness=0){
  return new T.MeshStandardMaterial({color,roughness,metalness,side:T.DoubleSide})
}
// Smooth the coarse canonical topology. Interpolate the same neighbour stencil for
// the neutral surface and every shape delta to preserve motion along open boundaries.
function refine(input){
  const indices=[],edges=new Map(),links=[],rims=[]
  const n=input.attributes.position.count
  let count=n
  function edge(i,j,k){
    const a=Math.min(i,j),b=Math.max(i,j),key=a*n+b
    if(!edges.has(key))edges.set(key,{a,b,idx:count++,opp:[]})
    const e=edges.get(key)
    e.opp.push(k)
    return e.idx
  }
  const src=input.index.array
  for(let i=0;i<src.length;i+=3){
    const a=src[i],b=src[i+1],c=src[i+2]
    const d=edge(a,b,c),e=edge(b,c,a),f=edge(c,a,b)
    indices.push(a,d,f,d,b,e,f,e,c,d,e,f)
  }
  for(const {a,b,opp} of edges.values()){
    ;(links[a]??=[]).push(b)
    ;(links[b]??=[]).push(a)
    if(opp.length===1){
      ;(rims[a]??=[]).push(b)
      ;(rims[b]??=[]).push(a)
    }
  }
  function smooth(attr){
    const old=attr.array,buf=new Float32Array(count*3)
    for(let i=0;i<n;i++){
      const adj=rims[i]||links[i]||[]
      const strength=rims[i]?.105:.25
      for(let k=0;k<3;k++){
        buf[3*i+k]=old[3*i+k]*(1-strength)+strength*adj.reduce((s,j)=>s+old[3*j+k],0)/Math.max(1,adj.length)
      }
    }
    for(const {a,b,idx,opp} of edges.values())for(let k=0;k<3;k++){
      const main=old[3*a+k]+old[3*b+k]
      buf[3*idx+k]=opp.length===2?.389*main+.111*(old[3*opp[0]+k]+old[3*opp[1]+k]):main*.5
    }
    const out=new T.BufferAttribute(buf,3)
    out.name=attr.name
    return out
  }
  const geo=new T.BufferGeometry()
  geo.setIndex(indices)
  for(const key of ['position','color'])geo.setAttribute(key,smooth(input.attributes[key]))
  geo.morphTargetsRelative=true
  geo.morphAttributes.position=input.morphAttributes.position.map(smooth)
  geo.computeVertexNormals()
  input.dispose()
  return geo
}

function eyes(head,g,side){
  const pick=i=>{
    const r=v().fromBufferAttribute(g.attributes.position,i)
    r.x=side*Math.abs(r.x)
    return r
  }
  const top=new T.CatmullRomCurve3([33,246,161,160,159,158,157,173,133].map(pick))
  const bottom=new T.CatmullRomCurve3([33,7,163,144,145,153,154,155,133].map(pick))
  const steps=36,rows=10,colors=[],indices=[],data=[]
  const shifts=[]
  for(let j=0;j<=rows;j++){
    const q=j/rows
    for(let i=0;i<=steps;i++){
      const t=i/steps
      const p=top.getPoint(t).lerp(bottom.getPoint(t),q)
      p.z-=.033
      p.z+=.23*Math.sin(Math.PI*t)*Math.sin(q*Math.PI)
      data.push(...p.toArray())
      shifts.push(0,(2.54-p.y)*.965,.094)
      colors.push(.93,.88,.79)
      if(i>0&&j>0){
        const k=data.length/3-1
        indices.push(k,k-steps-1,k-1,k-steps-1,k-steps-2,k-1)
      }
    }
  }
  const tissue=new T.BufferGeometry()
  tissue.setIndex(indices)
  tissue.setAttribute('position',new T.Float32BufferAttribute(data,3))
  tissue.morphTargetsRelative=true
  const shift=new T.Float32BufferAttribute(shifts,3)
  shift.name='eyesClosed'
  tissue.morphAttributes.position=[shift]
  const eyeCenter={value:new T.Vector2(side*3.14,2.70)}
  const mat=new T.ShaderMaterial({
    side:T.DoubleSide,uniforms:{eyeCenter},
    vertexShader:`
      #include <common>
      #include <morphtarget_pars_vertex>
      varying vec3 pos;
      void main(){
        #include <begin_vertex>
        #include <morphtarget_vertex>
        pos=transformed;
        gl_Position=projectionMatrix*modelViewMatrix*vec4(transformed,1.);
      }`,
    fragmentShader:`
      uniform vec2 eyeCenter;
      varying vec3 pos;
      void main(){
        vec2 delta=(pos.xy-eyeCenter)*vec2(.93,1.);
        float r=length(delta);
        float shade=.95-smoothstep(.04,.68,pos.y-2.6)*.63;
        vec3 white=vec3(.87,.815,.76)*shade;
        float angle=atan(delta.y,delta.x);
        vec3 iris=mix(vec3(.029,.009,.005),vec3(.24,.084,.032),smoothstep(.24,.55,r));
        iris*=1.+.16*sin(angle*49.)+.1*sin(angle*69.);
        iris*=1.-.88*smoothstep(.51,.66,r);
        iris*=1.-.52*smoothstep(.0,.42,delta.y);
        iris=mix(vec3(.005,.003,.003),iris,smoothstep(.27,.33,r));
        vec3 outColor=mix(iris,white,smoothstep(.63,.675,r));
        outColor+=vec3(.97,.95,.87)*(1.-smoothstep(.047,.123,length(delta-vec2(-.155,.175))));
        outColor+=vec3(.2,.35,.45)*(1.-smoothstep(.013,.05,length(delta-vec2(.29,-.265))));
        gl_FragColor=vec4(outColor,1.);
        #include <colorspace_fragment>
      }`
  })
  const eye=solid(head,tissue,mat)
  const lid=soft(0x341921)
  const upper=stroke(head,top.getPoints(24).map(p=>[p.x,p.y+.027,p.z+.021]),.069,lid)
  // A moving lash line shares the blink with the skin and the eye surface.
  const p=upper.geometry.attributes.position
  const delta=new Float32Array(p.count*3)
  for(let i=0;i<p.count;i++){
    delta[i*3+1]=(2.57-p.getY(i))*.94
    delta[i*3+2]=.088
  }
  const attr=new T.BufferAttribute(delta,3)
  attr.name='eyesClosed'
  upper.geometry.morphTargetsRelative=true
  upper.geometry.morphAttributes.position=[attr]
  upper.updateMorphTargets()
  return (yaw,pitch,closing)=>{
    eyeCenter.value.set(side*3.108+yaw*.74,2.68-.81*pitch)
    eye.visible=closing<.90
  }
}

function brow(parent,s){
  const path=new T.CatmullRomCurve3([[1.41,4.19,5.23],[2.54,4.42,5.17],[3.48,4.51,4.92],
    [4.46,4.48,4.34],[5.48,4.08,3.33]].map(([x,y,z])=>v(x*s,y,z)))
  const vertices=[],indices=[]
  for(let i=0;i<=30;i++){
    const q=i/30,a=path.getPoint(q)
    const h=.17*(.45+.65*Math.sin(Math.pow(q,.69)*Math.PI))*(1-q**3)
    vertices.push(a.x,a.y+h,a.z,a.x,a.y-h,a.z+.004)
    const k=i*2
    if(k)indices.push(k-2,k,k+1,k-2,k+1,k-1)
  }
  const g=new T.BufferGeometry()
  g.setAttribute('position',new T.Float32BufferAttribute(vertices,3))
  g.setIndex(indices);g.computeVertexNormals()
  return solid(parent,g,soft(0x3d2223))
}

function coiffure(head){
  const hair=soft(0x2d191a,.54),chestnut=soft(0x482323,.58),dark=soft(0x201318,.57)
  const shell=ball(head,dark,[0,1.62,-3.14],[8.41,10.16,7.11])
  const sides=180,slices=48,vertices=[],indices=[]
  const cap=(a,r)=>{
    const front=Math.cos(a),d=Math.acos(Math.min(1,Math.max(-1,front)))
    const long=T.MathUtils.smoothstep(d,.76,1.2)
    const fringe=.896+.087*Math.sin(3*a-.17)+.038*Math.sin(6*a+1.82)
    const bend=r*(fringe+long*(2.42+.15*Math.sin(a*7.45)))
    const b=Math.min(1.5,bend)
    const sweep=.213*Math.cos(3.82*r+.6)-.247*(1-r)+.094*Math.sin(2*a+r*2.5)
    const theta=a+sweep
    const fall=Math.max(0,bend-1.5)
    const wave=1+.018*Math.sin(16*a+4*r)+.019*Math.sin(8*a-3*r)+.049*Math.sin(fall*3)+.021*Math.cos(21*a)*r
    const x=Math.sin(b)*Math.sin(theta)*9.67*wave+1.84*(1-r)**3
    const y=1.03+11.21*Math.cos(b)-fall*8.92
    const z=-2.86+10.4*Math.sin(b)*Math.cos(theta)*wave+.46*Math.sin(a*13+r*2.6)*long*r
    return [x,y,z]
  }
  for(let i=0;i<=sides;i++){
    const a=Math.PI*2*i/sides
    for(let j=0;j<=slices;j++){
      vertices.push(...cap(a,j/slices))
      if(i&&j){
        const k=i*(slices+1)+j
        indices.push(k,k-1,k-slices-1,k-1,k-slices-2,k-slices-1)
      }
    }
  }
  const g=new T.BufferGeometry()
  g.setAttribute('position',new T.Float32BufferAttribute(vertices,3));g.setIndex(indices)
  g.computeVertexNormals()
  solid(head,g,hair)
  for(let i=0;i<124;i++){
    const a=2*Math.PI*(i+.17*Math.cos(i*2.24))/124
    const line=[]
    for(let j=1;j<=26;j++){
      const p=cap(a,j/26*(.996+.021*Math.sin(6*a)+.017*Math.sin(3*i)))
      line.push([p[0]*1.005,p[1]+.052,p[2]*1.005])
    }
    stroke(head,line,i%7===0?.057:.025,i%5===0?dark:chestnut)
  }
  // Swept side locks and a few loose strands framing the face.
  for(const s of [-1,1]){
    for(let i=0;i<15;i++){
      const k=i/14
      const line=[[s*.8,11.72,-.95],[s*4.9,10.49,2.1],[s*(7.46+.7*k),6.21,2.7],
        [s*(7.63+.57*k),1.41,1.9],[s*(7.25+1.2*k),-4.07,1.79],
        [s*(8.54+.93*k),-8.83,1.41],[s*(7.6+1.41*k),-12.38+2.36*Math.sin(i),2.9]]
      stroke(head,line,i===0?.031:.112,i%4===0?chestnut:hair)
    }
  }
}

export function human(root,chest,neck,head,base){
  const skin=soft(0xe3a384,.79), cloth=soft(0x365a64,.9), trim=soft(0xd9af74,.41,.52)
  const mat=skin.clone()
  mat.vertexColors=true
  const face=refine(refine(base))
  solid(head,face,mat)
  const cavity=soft(0x4d1a20)
  ball(head,cavity,[0,-4.2,2.95],[2.4,1.7,1.85])
  ball(head,soft(0xe7dace),[0,-4.035,3.79],[1.65,.16,1.05])
  const track=[],brows=[]
  for(const s of [-1,1]){
    brows.push(brow(head,s))
    track.push(eyes(head,base,s))
    ball(head,skin,[s*7.34,-.58,-1.2],[.935,1.86,1.11])
    ball(head,trim,[s*7.38,-2.08,-.02],[.23,.23,.23])
    ball(head,soft(0xfbe7c7,.24,.11),[s*7.38,-2.53,.01],[.25,.37,.25])
    ball(head,cavity,[s*.741,-1.345,6.156],[.22,.076,.155])
  }
  coiffure(head)
  solid(neck,profile([[4.57,-17.95,4.81],[4.34,-15.4,4.23],[3.8,-11.4,4.1],[4.27,-6.1,4.01],[5.28,-3.5,4.81]]),skin)
  solid(chest,profile([[13,-74,8.5],[14.7,-52,9.4],[17,-39,10.4],[17.5,-29.9,9.79],
    [17.8,-22,7.36],[16.25,-17.19,6.12],[11.4,-15.68,5.37],[6.06,-14.13,4.87],
    [4.95,-13.3,4.98],[4.84,-12.96,4.82]]),cloth)
  for(let i=0;i<8;i++){
    const t=i/7
    const ring=solid(chest,new T.TorusGeometry(5.14+.25*t,.126,8,75),i===0?trim:cloth,0,-12.6-1.39*t,-2.66)
    ring.rotation.x=Math.PI/2
    ring.scale.y=.961
  }
  const chain=[[0,-23.34,5.69],[3.27,-20.34,4.45],[6.58,-17.09,2.92],[7.16,-14.82,-1.89]]
  for(const s of [-1,1])stroke(chest,chain.map(([x,y,z])=>[s*x,y,z]),.048,trim)
  const pendant=solid(chest,new T.TorusGeometry(.61,.098,8,40),trim,0,-23.88,5.99)
  pendant.rotation.x=-.28
  ball(chest,soft(0x8ddcc7,.25,.32),[0,-23.88,6.06],[.38,.4,.32])
  return {scene:root,userData:{articulated:true,arms:arms(chest,skin,cloth,trim),track,brows}}
}
