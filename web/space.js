// Video see-through mode. No frame leaves the page. The two cards have different roles:
// 14 positions the bust, 27 is a bearing-only joint attention target.
const $=id=>document.getElementById(id)
const limit=(x,lo,hi)=>Math.max(lo,Math.min(hi,x))

export function spatialView(report){
  const room=$('room'),video=$('space-video'),badge=$('space-label')
  let source,worker,timer,token=0,prev='',last=0,anchor,lastSeen=0,lastCard=0,trying=false
  let candidate='',frames=0,epoch=0
  function publish(value,final=false){
    const now=Date.now()
    if(!final&&value===prev&&(value==='lost'||now-last<2000))return
    const turn=token
    prev=value;last=now
    const at=Math.max(now,epoch+1)
    epoch=at
    fetch('/api/observe',{method:'POST',keepalive:final,headers:{'Content-Type':'application/json'},
      body:JSON.stringify({kind:'marker',source:'mr',value,observed_at:at/1000})})
      .then(r=>{if(!r.ok)throw Error('未能报告定位卡方向');return r.json()})
      .catch(e=>{if(turn===token&&!final){report(e.message);stop()}})
  }
  function stop(){
    ++token;trying=false
    clearTimeout(timer)
    worker?.terminate()
    source?.getTracks().forEach(t=>t.stop())
    if(prev&&prev!=='lost')publish('lost',true)
    prev=candidate='';frames=lastSeen=lastCard=last=0
    source=anchor=worker=null
    video.srcObject=null
    video.hidden=$('space-bar').hidden=true
    delete room.dataset.space
    delete room.dataset.lock
    for(const name of ['--seat-x','--seat-y','--seat-h'])room.style.removeProperty(name)
  }
  function place(cards,w,h){
    const now=performance.now(),width=innerWidth,height=innerHeight
    const k=Math.max(width/w,height/h)
    function project(id){
      const card=cards[id]
      if(!card)return
      const x=(card.x-w/2)*k+width/2,y=(card.y-h/2)*k+height/2
      if(x<0||y<0||x>width||y>height)return
      return {x,y,size:card.size*k}
    }
    const seat=project(14)
    if(seat){
      const weight=anchor&&now-lastSeen<850?.52:1
      if(!anchor)anchor={...seat}
      for(const key of ['x','y','size'])anchor[key]+=weight*(seat[key]-anchor[key])
      const tall=limit(anchor.size*4.5,height*.48,Math.min(height*1.02,width*1.54))
      room.style.setProperty('--seat-x',limit(anchor.x,width*.12,width*.88)+'px')
      room.style.setProperty('--seat-y',limit(anchor.y-.77*tall,height*.045,height-.54*tall)+'px')
      room.style.setProperty('--seat-h',tall+'px')
      lastSeen=now
      room.dataset.lock='tracked'
    }else if(anchor&&now-lastSeen>840){
      room.dataset.lock='held'
    }
    const look=project(27)
    if(look){
      const bounds=document.querySelector('#portraits .bust:not([hidden])').getBoundingClientRect()
      const dx=(look.x-bounds.x-bounds.width/2)/width
      const v=dx<-.07?'left':dx>.07?'right':'center'
      if(v!==candidate){candidate=v;frames=0}
      if(++frames>=2)publish(candidate)
      lastCard=now
    }else if(now-lastCard>690){
      candidate='';frames=0
      if(prev&&prev!=='lost')publish('lost')
    }
    badge.textContent=(anchor?room.dataset.lock==='tracked'?'跟随座位卡':'座位卡暂失 · 位置已固定':'实景同框')+
      ({left:' · 关注卡在左',center:' · 关注卡居中',right:' · 关注卡在右'}[prev]||'')
  }
  async function start(){
    if(trying||source)return
    const run=++token
    trying=true
    try{
      const stream=await navigator.mediaDevices.getUserMedia({audio:false,video:{
        facingMode:{ideal:'environment'},width:{ideal:1280},height:{ideal:720}}})
      if(token!==run||document.hidden){stream.getTracks().forEach(t=>t.stop());return}
      source=stream
      source.getVideoTracks()[0].onended=()=>{if(token===run)stop()}
      video.srcObject=stream
      video.hidden=$('space-bar').hidden=false
      room.dataset.space='on'
      badge.textContent='实景同框'
      await video.play()
      if(token!==run)return
      const c=document.createElement('canvas'),ctx=c.getContext('2d',{willReadFrequently:true})
      const ratio=Math.min(1,800/Math.max(video.videoWidth,video.videoHeight))
      c.width=Math.round(video.videoWidth*ratio);c.height=Math.round(video.videoHeight*ratio)
      worker=new Worker('./cards-worker.js')
      function acquire(){
        if(token!==run)return
        if(document.hidden)return stop()
        ctx.drawImage(video,0,0,c.width,c.height)
        const frame=ctx.getImageData(0,0,c.width,c.height)
        worker.postMessage(frame,[frame.data.buffer])
      }
      worker.onmessage=e=>{
        if(run!==token)return
        place(e.data,c.width,c.height)
        timer=setTimeout(acquire,105)
      }
      worker.onerror=()=>{if(run===token){stop();report('定位卡识别未能启动，已关闭取景。')}}
      acquire()
    }catch(e){
      if(run===token){
        stop()
        report('无法进入实景，请检查摄像头和浏览器权限。'+e.message)
      }
    }finally{if(run===token)trying=false}
  }
  $('space-stop').onclick=stop
  return {start,stop,get active(){return !!source||trying}}
}
