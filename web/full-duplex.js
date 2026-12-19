const $=id=>document.getElementById(id)
const start=$('start'), stop=$('stop'), status=$('status'), audio=$('audio'), captions=$('captions')
const endpoint='/api/full-duplex'
const instructions='你是数字人的千问语音前台，说自然、简短的中文。用户犹豫或改口未完时先听；能顺势简短应和，不要催话。实质意见、建议和问题必须先用 ask_deepseek，请勿自答或编造。复述后台回答时保留意思；这个入口没有执行外部操作或读旧记忆的权限。'
let active=null, configured=false

async function request(path, body, signal){
  const res=await fetch(endpoint+path,body===undefined?{signal}:{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal,
  })
  const data=await res.json()
  if(!res.ok)throw Error(data.detail||'连接失败')
  return data
}

function send(s,type,fields={}){
  if(active!==s||s.channel?.readyState!=='open')return
  s.channel.send(JSON.stringify({type,event_id:crypto.randomUUID(),...fields}))
}

function dispose(s,message){
  if(active!==s)return
  active=null
  clearTimeout(s.timer)
  s.cancel.abort()
  s.task?.abort()
  s.stream?.getTracks().forEach(t=>t.stop())
  s.channel?.close()
  s.peer?.close()
  audio.srcObject=null
  if(s.ticket)void request('/end',{ticket:s.ticket}).catch(()=>{})
  status.textContent=message
  start.disabled=!configured
  stop.disabled=true
}

function end(){
  const s=active
  if(!s||s.ending)return
  s.ending=true
  s.task?.abort()
  s.stream?.getTracks().forEach(t=>t.stop())
  stop.disabled=true
  dispose(s,'通话已结束。')
}

function ice(peer, signal){
  if(peer.iceGatheringState==='complete')return Promise.resolve()
  return new Promise((resolve,reject)=>{
    const finish=(error)=>{
      clearTimeout(timer)
      signal.removeEventListener('abort',abort)
      peer.removeEventListener('icegatheringstatechange',change)
      error?reject(error):resolve()
    }
    const change=()=>{if(peer.iceGatheringState==='complete')finish()}
    const abort=()=>finish(new DOMException('已结束','AbortError'))
    const timer=setTimeout(()=>finish(Error('WebRTC 连接准备超时。')),10000)
    peer.addEventListener('icegatheringstatechange',change)
    signal.addEventListener('abort',abort,{once:true})
    if(signal.aborted)abort();else change()
  })
}

function caption(s,role,delta){
  if(typeof delta!=='string'||!delta)return
  const tail=s.captions.at(-1)
  if(tail?.role===role&&Date.now()-tail.at<900){tail.text=(tail.text+delta).slice(-1000);tail.at=Date.now()}
  else s.captions.push({role,text:delta.slice(-1000),at:Date.now()})
  s.captions=s.captions.slice(-10)
  captions.textContent=s.captions.map(x=>x.role+'：'+x.text).join('\n')
}

function initialize(s){
  if(s.ending||s.initializing||!s.created||s.peer.connectionState!=='connected'||s.channel?.readyState!=='open')return
  s.initializing=true
  send(s,'session.update',{session:{
    modalities:['audio','text'],voice:'longanlingxin',instructions,
    turn_detection:{type:'smart_turn_v2'},
    tools:[{type:'function',function:{name:'ask_deepseek',description:'实质问题、意见、建议都由数字人原有的 DeepSeek 判断。',parameters:{
      type:'object',properties:{question:{type:'string',description:'用户最后的完整问题与必要当轮上下文'}},required:['question'],
    }}}],
  }})
}

async function delegate(s,e){
  const id=e.call_id
  if(s.ending||e.name!=='ask_deepseek'||typeof id!=='string'||s.delegations.has(id)||s.delegations.size>=256)return
  s.delegations.add(id)
  s.task?.abort()
  const task=new AbortController()
  s.task=task
  const current=()=>active===s&&!s.ending&&s.task===task&&!task.signal.aborted
  status.textContent='DeepSeek 正在思考…'
  let answer
  try{
    const q=JSON.parse(e.arguments).question
    if(typeof q!=='string'||!q.trim())throw Error('没有明确问题')
    answer=(await request('/think',{ticket:s.ticket,fragments:[q.slice(0,2200)]},task.signal)).answer
  }catch{
    answer='DeepSeek 本轮没有给出可用回答，不要猜测。'
  }
  if(!current())return
  send(s,'conversation.item.create',{item:{type:'function_call_output',call_id:id,output:JSON.stringify({answer})}})
  send(s,'response.create')
  status.textContent='千问语音通话中（智能轮次）'
}

async function connect(){
  if(!configured||active)return
  const s={cancel:new AbortController(),captions:[],delegations:new Set(),ending:false}
  active=s
  start.disabled=true
  stop.disabled=false
  captions.textContent=''
  status.textContent='请求麦克风权限…'
  try{
    const stream=await navigator.mediaDevices.getUserMedia({
      audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true},
    })
    if(active!==s||s.ending){stream.getTracks().forEach(t=>t.stop());return}
    s.stream=stream
    const peer=s.peer=new RTCPeerConnection()
    peer.addEventListener('track',e=>{
      if(active!==s||s.ending)return
      audio.srcObject=new MediaStream([e.track])
      audio.play().catch(()=>{if(active===s)status.textContent='已连接，请点播放器的播放键。'})
    })
    peer.addEventListener('connectionstatechange',()=>{
      if(peer.connectionState==='failed')dispose(s,'WebRTC 网络连接失败。')
      else initialize(s)
    })
    for(const track of stream.getAudioTracks()){track.enabled=false;peer.addTrack(track,stream)}
    function bind(channel){
      channel.addEventListener('open',()=>initialize(s))
      channel.addEventListener('close',()=>{if(s.channel===channel)dispose(s,'语音连接已断开。')})
      channel.addEventListener('message',({data})=>{
        if(active!==s)return
        let e
        try{e=JSON.parse(data)}catch{return}
        if(e.type==='session.created'){
          s.channel=channel
          s.created=true
          initialize(s)
        }else if(e.type==='session.updated'&&s.initializing&&!s.ending){
          clearTimeout(s.timer)
          stream.getAudioTracks().forEach(track=>{track.enabled=true})
          status.textContent='千问语音通话中（智能轮次）'
        }else if(e.type==='conversation.item.input_audio_transcription.completed')caption(s,'你',e.transcript)
        else if(e.type==='response.audio_transcript.delta')caption(s,'数字人',e.delta)
        else if(e.type==='response.function_call_arguments.done')void delegate(s,e)
        else if(e.type==='error'&&!s.ending){
          const code=String(e.error?.code??'').replace(/[^a-zA-Z0-9_-]/g,'').slice(0,60)
          dispose(s,'百炼拒绝了会话配置或语音事件。'+(code?'（'+code+'）':''))
        }
      })
    }
    peer.addEventListener('datachannel',e=>bind(e.channel))
    bind(peer.createDataChannel('oai-events'))
    await peer.setLocalDescription(await peer.createOffer())
    await ice(peer,s.cancel.signal)
    if(active!==s||s.ending)return
    status.textContent='正在建立 千问 通话…'
    const result=await request('/session',{sdp:peer.localDescription.sdp},s.cancel.signal)
    if(active!==s||s.ending){void request('/end',{ticket:result.ticket}).catch(()=>{});return}
    s.ticket=result.ticket
    s.timer=setTimeout(()=>dispose(s,'语音服务未确认连接。'),12500)
    await peer.setRemoteDescription({type:'answer',sdp:result.sdp})
  }catch(error){dispose(s,error.message||'语音连接失败。')}
}
start.addEventListener('click',()=>void connect())
stop.addEventListener('click',end)
window.addEventListener('pagehide',()=>{
  if(active){const s=active;dispose(s,'会话已离开。')}
})
request('/status').then(data=>{
  configured=data.configured
  start.disabled=!configured
  status.textContent=configured?'准备就绪。点击开始后才启用麦克风。':'未检测到项目已有的千问 Token Plan 凭据。'
}).catch(e=>{status.textContent=e.message})
