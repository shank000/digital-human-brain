import {bust} from './bust.js'
import {articulation} from './articulation.js'

// Extra UV strip for the inside of the lips. It has zero visible area with the jaw shut.
function atlas(image){
  const sheet=document.createElement('canvas')
  sheet.width=1024;sheet.height=1620
  const ctx=sheet.getContext('2d')
  ctx.drawImage(image,0,0)
  ctx.fillStyle='#301118'
  ctx.fillRect(0,1536,1024,84)
  // The tongue sits further back. Only a larger jaw opening exposes it.
  ctx.save()
  ctx.translate(514,1612)
  ctx.scale(5.7,1)
  const tip=ctx.createRadialGradient(-6,0,1,-6,0,32)
  tip.addColorStop(0,'#995552');tip.addColorStop(.55,'#6c3437');tip.addColorStop(1,'#301118')
  ctx.fillStyle=tip;ctx.fillRect(-48,-33,96,40)
  ctx.restore()
  // A continuous upper arch, separate incisors. A shadow below the lip
  // prevents a bright white flash as teeth just start to become visible.
  const cuts=[283,319,362,417,505,591,650,698,739]
  for(let j=0;j<cuts.length-1;j++){
    const left=cuts[j],right=cuts[j+1],mid=(left+right)/2
    const edge=1567-11*((mid-508)/231)**2+[0,2,-.5,1.1,.45,-.45,1.4,-.1][j]
    const ivory=ctx.createLinearGradient(left,0,right,0)
    for(const [x,c] of [[0,'#a38777'],[.08,'#c0a495'],[.31,'#dac0ae'],[.71,'#d4bda9'],[.96,'#c6a994'],[1,'#a08679']])
      ivory.addColorStop(x,c)
    ctx.fillStyle=ivory
    ctx.beginPath()
    ctx.moveTo(left-2,1539);ctx.lineTo(right+2,1539)
    ctx.lineTo(right+.4,edge-5);ctx.quadraticCurveTo(right,edge-1,right-7,edge-.6)
    ctx.quadraticCurveTo(mid,edge+.42,left+7,edge-.7)
    ctx.quadraticCurveTo(left,edge-1,left-.4,edge-5);ctx.fill()
  }
  const upper=ctx.createLinearGradient(0,1541,0,1574)
  for(const [y,c] of [[0,'#411b19ef'],[.35,'#47222299'],[.61,'#632d242d'],[.85,'#632d2410'],[1,'#32111844']])
    upper.addColorStop(y,c)
  ctx.fillStyle=upper;ctx.fillRect(0,1538,1024,37)
  const shade=ctx.createLinearGradient(283,0,735,0)
  for(const [x,c] of [[0,'#2a1116'],[.12,'#321116ec'],[.24,'#3e161b99'],[.42,'#511b1524'],
                      [.57,'#511b151a'],[.77,'#40161384'],[.92,'#371016ee'],[1,'#321116']])
    shade.addColorStop(x,c)
  ctx.fillStyle=shade;ctx.fillRect(0,1536,1024,84)
  return sheet
}

function hardware(gl,texture,mesh){
  const program=gl.createProgram()
  function compile(type,src){
    const shader=gl.createShader(type)
    gl.shaderSource(shader,src)
    gl.compileShader(shader)
    if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader))
    gl.attachShader(program,shader)
    gl.deleteShader(shader)
  }
  compile(gl.VERTEX_SHADER,`attribute vec4 point;
    varying vec2 uv;
    void main(){
      uv=point.zw/vec2(1024.,1620.);
      gl_Position=vec4((point.x-512.)/544.,(768.-point.y)/816.,0.,1.);
    }`)
  compile(gl.FRAGMENT_SHADER,`precision highp float;
    varying vec2 uv;
    uniform sampler2D skin;
    void main(){gl_FragColor=texture2D(skin,uv);}`)
  gl.linkProgram(program)
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program))
  gl.useProgram(program)
  const point=gl.getAttribLocation(program,'point')
  gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer())
  gl.bufferData(gl.ARRAY_BUFFER,mesh.points.byteLength,gl.STREAM_DRAW)
  gl.enableVertexAttribArray(point)
  gl.vertexAttribPointer(point,4,gl.FLOAT,false,0,0)
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,gl.createBuffer())
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,mesh.faces,gl.STATIC_DRAW)
  gl.bindTexture(gl.TEXTURE_2D,gl.createTexture())
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true)
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,texture)
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR)
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE)
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE)
  return points=>{
    gl.viewport(0,0,gl.drawingBufferWidth,gl.drawingBufferHeight)
    gl.clear(gl.COLOR_BUFFER_BIT)
    gl.bufferSubData(gl.ARRAY_BUFFER,0,points)
    gl.drawElements(gl.TRIANGLES,mesh.faces.length,gl.UNSIGNED_SHORT,0)
  }
}

// With WebGL disabled, rasterize the same projected triangles into a smaller surface.
// A shared edge is sampled at pixel centres to avoid hairline gaps on the eyelids.
function software(canvas,texture,mesh){
  const ctx=canvas.getContext('2d')
  const pixels=texture.getContext('2d').getImageData(0,0,1024,1620)
  const src=new Uint32Array(pixels.data.buffer)
  const {faces}=mesh
  const w=canvas.width,h=canvas.height,k=w/1088
  const frame=ctx.createImageData(w,h),dst=new Uint32Array(frame.data.buffer)
  const edge=(a,b,y,points,hit)=>{
    const f=(y-points[a+1])/(points[b+1]-points[a+1])
    for(let j=0;j<4;j++)hit[j]=points[a+j]+(points[b+j]-points[a+j])*f
  }
  const left=new Float32Array(4),right=new Float32Array(4)
  return points=>{
    dst.fill(0)
    for(let j=0;j<faces.length;j+=3){
      let a=faces[j]*4,b=faces[j+1]*4,c=faces[j+2]*4
      if(points[a+1]>points[b+1])[a,b]=[b,a]
      if(points[b+1]>points[c+1])[b,c]=[c,b]
      if(points[a+1]>points[b+1])[a,b]=[b,a]
      const top=Math.ceil(k*(points[a+1]+48)-.5),bottom=Math.ceil(k*(points[c+1]+48)-.5)
      for(let r=Math.max(0,top);r<Math.min(h,bottom);r++){
        const y=(r+.5)/k-48
        edge(a,c,y,points,left)
        if(y<points[b+1])edge(a,b,y,points,right)
        else edge(b,c,y,points,right)
        const l=Math.max(0,Math.ceil(k*(Math.min(left[0],right[0])+32)-.5))
        const end=Math.min(w,Math.ceil(k*(Math.max(left[0],right[0])+32)-.5))
        const inv=1/(right[0]-left[0])
        for(let col=l;col<end;col++){
          const f=((col+.5)/k-32-left[0])*inv
          const x=left[2]+f*(right[2]-left[2]),v=left[3]+f*(right[3]-left[3])
          dst[r*w+col]=src[(v|0)*1024+(x|0)]
        }
      }
    }
    ctx.putImageData(frame,0,0)
  }
}

export function skin(canvas,image){
  const mesh=bust(),texture=atlas(image),speak=articulation()
  let render
  function setup(){
    const gl=canvas.getContext('webgl',{antialias:false,powerPreference:'low-power',depth:false})
    canvas.width=gl?1088:680
    canvas.height=canvas.width*1.5
    render=gl?hardware(gl,texture,mesh):software(canvas,texture,mesh)
    canvas.dataset.engine=gl?'webgl':'canvas'
  }
  setup()
  canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();render=null;canvas.hidden=true;image.hidden=false})
  canvas.addEventListener('webglcontextrestored',setup)
  return (p,dt,frame,reduced)=>{
    if(!render)return
    render(mesh.pose(speak(p,dt,frame,reduced)))
    if(canvas.hidden){canvas.hidden=false;image.hidden=true}
  }
}
