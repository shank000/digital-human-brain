// Global changes (camera exposure or a pan) have no reliable local bearing.
export function bearing(before,after,width){
  if(!before)return ''
  let weighted=0,changed=0,total=0
  for(let i=0;i<after.length;i+=4){
    const d=Math.abs((after[i]-before[i])*.25+(after[i+1]-before[i+1])*.6+(after[i+2]-before[i+2])*.15)
    if(d<24)continue
    changed++
    weighted+=d*((i/4)%width+.5)
    total+=d
  }
  const fraction=4*changed/after.length
  if(fraction<.014||fraction>.56)return ''
  const x=weighted/total/width
  return x<.37?'left':x>.63?'right':'center'
}

export function watchMovement(video,report){
  const buffer=document.createElement('canvas')
  buffer.width=40;buffer.height=24
  const ctx=buffer.getContext('2d',{willReadFrequently:true})
  let previous,last=-Infinity
  const timer=setInterval(()=>{
    if(video.paused||video.readyState<2||document.hidden)return
    ctx.drawImage(video,0,0,40,24)
    const frame=ctx.getImageData(0,0,40,24).data
    const dir=bearing(previous,frame,40)
    previous=frame
    if(dir&&performance.now()-last>3100){
      last=performance.now()
      report(dir)
    }
  },240)
  return ()=>{clearInterval(timer);previous=null}
}
