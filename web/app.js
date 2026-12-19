import {mobileClient,configureSmallScreen,phonePanel,updateSnapshot} from './mobile.js'
import {setupNativeVoice} from './native-voice.js'
let nativeVoice
import {syncAttention,presentFrame,clearReading} from './reading.js'
import {dailyView} from './daily.js'
import {appName,stages} from './pocket.js'
import {updateRoom,resizeRoom,playTune,playRain,silenceTune} from './studio.js'
import {watchMovement} from './glance.js'
import {streamVoice,speechLine,speechRemaining,speechBoundary,captionPhrases,playbackPosition,hearingWindow,listeningGap,heardBatch} from './sound.js'
import icons from './icons.js'
import {bodyAudio} from './breath.js'
import {turnSounds} from './turn-sounds.js'
import {roomAudio} from './room_audio.js'
import {spatialView} from './space.js'
import {startScene, updateScene, perform, amplitude, useAvatar, attend} from './scene.js'

const $=id=>document.getElementById(id)
const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]))
const icon=name=>`<i data-icon="${name}">${icons[name]||''}</i>`
function glyph(el,name){el.innerHTML=icons[name];el.dataset.icon=name}
const fmt=(t,seconds=false)=>new Date(t*1000).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',second:seconds?'2-digit':undefined,hour12:false})
const date=t=>new Date(t*1000).toLocaleDateString('zh-CN',{month:'numeric',day:'numeric'})+' '+fmt(t)
const panelMobile=matchMedia('(max-width:900px)')
const traceNames={feeling:'心情',sense:'感知',memory:'记忆',learn:'学习',action:'行动',restraint:'克制',goal:'动机',
  uncertain:'存疑',interrupt:'暂停',failure:'异常',outcome:'反馈',setting:'设置',task:'约定',plan:'计划',session:'会话'}
const triggers={return:'你回来时',rain:'下次下雨时',free:'你忙完时',knock:'有人敲门时'}
const sources={mr:'空间引擎',room:'虚拟房间',camera:'摄像头',upload:'图片',control:'用户设置',microphone:'麦克风'}
const space=spatialView(toast)
const dict={mobile:'我的手机',qwen:'连接千问实时语音',handset:'专用手机',recovery:'记忆备份',skills:'技能与经验',day:'她的日常',spaceConsent:'实景同框',performance:'声音与动作',credential:'连接 DeepSeek',cameraConsent:'摄像头与云端识别',journal:'数字人的手记',history:'对话记录',mood:'心境与动机',settings:'连接与设置',world:'房间与实景',trace:'行为轨迹',
  task:'添加约定',erase:'清空个人数据',forget:'忘记这件事',new:'开启新对话',cancel:'取消约定'}
let snapshot, socket, connected=false, cursor=null, drawer='', toastTimer, pendingId
let voiceStyle=localStorage.getItem('digitalhuman-voice-style')||'close'
const qwenVoice=name=>name==='lingxin'
let selectedVoice=localStorage.getItem('digitalhuman-speaker')==='tide'?'tide':'stella'
const bodyVoice=()=>selectedVoice==='tide'?'tide':'stella'
let qwenBusy=false
let studioVoice=localStorage.getItem('digitalhuman-song-studio')!=='off'
function currentRoute(data){
  // A stored provider choice belongs to this browser. Adopt the configured
  // voice on first upgrade. Explicit subsequent choices always win.
  const preferred=localStorage.getItem('digitalhuman-voice-route')
  if(preferred==='lingxin'||(!preferred&&data.qwen?.configured))selectedVoice='lingxin'
  else if(preferred==='stella'||preferred==='tide')selectedVoice=preferred
}

function qwenControls(){
  const cfg=snapshot.qwen
  if(!cfg)return ''
  const active=qwenVoice(selectedVoice)&&cfg.configured
  const status=!cfg.configured?'未连接':active?'使用中':'已配置'
  return '<section class="qwen-line"><div><b>通义千问 · 实时语音</b><small>'+status+'</small></div>'+
    group(btn('龙安灵心','qselect-lingxin','headphones',active?'active':''),btn('听听声音','qsample-lingxin','play'))+
    btn(cfg.configured?'连接设置':'连接百炼','q-config','settings','wide')+'</section>'
}

function qwenSetup(){
  const cfg=snapshot.qwen
  const status=cfg.error||(!cfg.configured?'尚未连接':(cfg.plan?'Token Plan':'百炼')+' · '+cfg.storage)
  return title('龙安灵心 · 中文女声')+
    note('千问负责日常说话。唱歌优先使用已合成的专业歌声，没有对应版本时才会把唱词或哼声发给百炼按谱处理。DeepSeek 负责思考和识别。')+
    '<div class="qwen-state"><b>千问实时 TTS</b><span>'+esc(status)+'</span></div>'+
    '<form id="qwen-form" autocomplete="off">'+
    '<label for="q-key">百炼 API Key · 北京地域</label><input id="q-key" type="password" autocomplete="new-password" spellcheck="false" maxlength="256" '+(cfg.configured?'':'required ')+'placeholder="'+(cfg.configured?'留空使用已配置的密钥':'与 DeepSeek 密钥分开')+'">'+
    '<label for="q-workspace">业务空间 ID（可选）</label><input id="q-workspace" maxlength="63" autocomplete="off" placeholder="Token Plan 留空">'+
    (cfg.save&&cfg.storage!=='环境变量'?'<label class="q-save"><input id="q-save" type="checkbox"> 用当前 Windows 账户加密保存</label>':'')+
    '<p class="note">验证会合成一句固定试音。选用后，朗读文字及语气指令发给阿里云百炼，按套餐或服务计费。</p>'+
    '<div id="q-result" class="q-result" role="status"></div>'+
    '<button type="submit" class="chip wide strong">验证并选用</button></form>'+
    '<a class="q-link" href="https://bailian.console.aliyun.com/?tab=model#/api-key" target="_blank" rel="noopener noreferrer">前往阿里云百炼管理密钥</a>'+
    group(btn('返回声音设置','q-back','back'),cfg.configured&&cfg.storage!=='环境变量'?btn('移除语音密钥','q-remove',null,'danger'):'')
}

function chooseVoice(name){
  hush()
  selectedVoice=name
  localStorage.setItem('digitalhuman-speaker',name)
  localStorage.setItem('digitalhuman-voice-route',name)
  warmedVoice=null
  voiceCapability()
  warmVoice()
}
async function bindQwen(){
  if(qwenBusy)return
  const form=$('qwen-form'),output=$('q-result'),submit=form.querySelector('button[type=submit]')
  const voice='lingxin',token=$('q-key').value.trim(),workspace=$('q-workspace').value.trim()
  $('q-key').value=''
  if(!token&&workspace){output.textContent='更换业务空间时请同时填写对应的百炼密钥。';return}
  qwenBusy=submit.disabled=true
  output.textContent='正在验证实时语音和音频返回…'
  const ready=audioReady().then(()=>true,()=>false)
  try{
    const persist=!!$('q-save')?.checked
    const result=await api('voice/qwen',{voice,token,workspace,persist},'POST',undefined,{'X-DigitalHuman-Key':'qwen'})
    snapshot.qwen=result
    if(drawer!=='qwen'||!form.isConnected)return
    if(playing||snapshot.phase!=='idle'){
      output.textContent='连接成功。当前对话的音色不变，等她说完再回声音设置里选用。'
      return
    }
    chooseVoice(voice)
    const sound=await ready
    if(sound)setAudio(true)
    openDrawer('performance')
    toast('千问实时语音已连接 · 龙安灵心'+(sound?'':'，请开启声音'))
  }catch(error){
    output.textContent=error.message
  }finally{
    qwenBusy=submit.disabled=false
  }
}

async function handleVoiceAction(a){
  const cfg=snapshot.qwen
  if(a==='q-config'||a.startsWith('qselect-')){
    if(!cfg)return toast('请刷新页面后再连接')
    if(!cfg.configured||a==='q-config')return openDrawer('qwen')
    if(playing||snapshot.phase!=='idle')return toast('等数字人说完再换声音')
    chooseVoice('lingxin')
    await audioReady()
    setAudio(true)
    refreshDetail()
    return
  }
  if(a==='q-back'){stopPreview();return openDrawer('performance')}
  if(a==='q-remove'){
    if(qwenBusy||playing||snapshot.phase!=='idle')return toast('等当前操作结束再移除')
    if(!confirm('移除此服务中的百炼语音密钥和本机保存的百炼密钥？DeepSeek 密钥不受影响。'))return
    snapshot.qwen=await api('voice/qwen',undefined,'DELETE',undefined,{'X-DigitalHuman-Key':'qwen'})
    if(qwenVoice(selectedVoice))chooseVoice('stella')
    openDrawer('performance')
    toast('已移除百炼语音密钥')
    return
  }
  if(a.startsWith('qsample-')){
    if(playing||snapshot.phase!=='idle'||continuous?.batch||voiceRecording||nativeVoice?.active())return toast('等这一轮说完再试听')
    if(previewAudio?.speakerId){stopPreview();return}
    stopPreview()
    const clip=previewAudio=new Audio('/assets/lingxin-demo.wav')
    clip.speakerId='lingxin'
    if(continuous)for(const track of continuous.stream.getAudioTracks()){
      if(track.enabled){track.enabled=false;clip.suspended=track}
    }
    clip.onended=()=>{if(previewAudio===clip)stopPreview()}
    try{await clip.play()}catch(e){if(previewAudio===clip){stopPreview();toast('样音无法播放，请检查浏览器声音权限。')}}
  }
}
const soundEnabled=()=>nativeVoice?.active()?!nativeVoice.muted():audioOn
let audioOn=localStorage.getItem('digitalhuman-cloud-audio')==='on', audioContext, speaker, playing, playbackNo=0
let inflect=localStorage.getItem('digitalhuman-inflect')!=='off'
let bodySounds=localStorage.getItem('digitalhuman-body-sounds')!=='off'
const strengths={subtle:.62,natural:1,vivid:1.27}
let dynamics=localStorage.getItem('digitalhuman-dynamics')||'natural'
if(!Object.hasOwn(strengths,dynamics))dynamics='natural'
let sharedFile=null,androidUrl,androidTimer,frameRequest,frameId=-1,framePage=''
let chosenTopic='', chosenApp='bili', dayPage='phone', library,previewAudio,songbook
let rigKind='anime', loadingRig, cloudError=''
let micGeneration=0, softMic=localStorage.getItem('digitalhuman-soft-mic')!=='off'
let unwatch,recorder,micStream, cameraStream, cameraTimer, recordedUntil, captureGeneration=0
let voiceRecording=false, rigActive=false, lastSpeech='', lastSong=null, subtitleKey='', voicePending=false
const roomNoise=roomAudio({
  permitted:()=>audioOn&&bodySounds&&connected&&snapshot&&!document.hidden&&!voiceRecording&&!continuous?.batch&&
    !testingMic&&!previewAudio&&!playing&&!respiration.active&&['idle','reading'].includes(snapshot.phase)&&
    snapshot.state.life?.mode!=='sleep'&&!snapshot.state.quiet&&!snapshot.state.busy&&snapshot.state.presence==='here',
  soundscape:()=>({ctx:audioContext,speaker}),
  output:on=>continuous?.node.port.postMessage({output:on||!!respiration.active||!!playing?.started&&playing.pauseAt==null})
})
const canThinkAloud=()=>connected&&snapshot?.phase==='thinking'&&!snapshot.listening_elsewhere&&
  (!snapshot.live?.active||nativeVoice?.active())&&!nativeVoice?.talking()&&
  audioContext?.state==='running'&&bodySounds&&soundEnabled()&&!document.hidden&&!voiceRecording&&
  !continuous?.batch&&!previewAudio&&!testingMic&&!playing&&!roomNoise.active
const respiration=bodyAudio({
  permitted:(kind,lead,thought)=>(!thought||canThinkAloud())&&soundEnabled()&&bodySounds&&connected&&snapshot&&!document.hidden&&!voiceRecording&&!continuous?.batch&&
    !testingMic&&!previewAudio&&
    !snapshot.state.quiet&&!snapshot.state.busy&&snapshot.state.presence==='here'&&
    (!playing||playing.pauseAt!=null&&kind==='light'||lead&&voicePending&&!playing.singing)&&
    (kind!=='yawn'||snapshot.state.life?.yawning&&snapshot.phase==='idle'),
  soundscape:()=>({ctx:audioContext,speaker}),
  output:on=>continuous?.node.port.postMessage({output:on||roomNoise.active||!!playing?.started&&playing.pauseAt==null}),
  motion:(kind,args)=>perform({kind,args})
})
const thinkingSounds=turnSounds({audio:respiration,voice:()=>selectedVoice,allowed:canThinkAloud})
const enterAt = Date.now()/1000
const state=()=>snapshot.state
const btn=(label,action,symbol,extra='')=>`<button type="button" class="chip ${extra}" data-do="${action}">${symbol?icon(symbol):''}${esc(label)}</button>`
const group=(...items)=>`<div class="group">${items.join('')}</div>`
const title=text=>`<h3 class="section-title">${esc(text)}</h3>`
const note=text=>`<p class="note">${esc(text)}</p>`
const toggle=(label,key,value)=>`<div class="row"><label for="s-${key}">${esc(label)}</label><input type="checkbox" id="s-${key}" data-setting="${key}" ${value?'checked':''}></div>`
const meter=(label,n)=>`<div class="row"><span>${esc(label)}</span><b>${Math.round(100*n)}%</b></div><div class="meter"><div style="width:${Math.round(n*100)}%"></div></div>`
const daily=dailyView({btn,icon,esc,fmt,date,note,title,group,meter,toggle,mobileClient})
for(const id of ['room-peek','pocket'])$(id).innerHTML=daily.preview()
function toast(message){
  if($('drawer').open)$('drawer').appendChild($('toast'))
  else $('room').appendChild($('toast'))
  $('toast').textContent=message
  $('toast').hidden=false
  clearTimeout(toastTimer)
  toastTimer=setTimeout(()=>$('toast').hidden=true,4000)
}
async function api(url,data,method='POST',signal,headers={}){
  const form=data instanceof FormData
  const res=await fetch('/api/'+url,{method,signal,headers:form?{}:{'Content-Type':'application/json',...headers},
    body:data===undefined?undefined:form?data:JSON.stringify(data)})
  if(!res.ok){
    const json=await res.json().catch(()=>({}))
    const error=json.detail
    throw new Error(typeof error==='string'?error:(error?.[0]?.msg||`请求失败（${res.status}）`))
  }
  return res.headers.get('Content-Type')?.includes('audio')?res.arrayBuffer():res.json()
}
const observe=(kind,value,source='room')=>api('observe',{kind,value,source})
function showPanel(show){
  $('panel').hidden= !show && !panelMobile.matches
  $('panel').classList.toggle('open',show&&panelMobile.matches)
  $('panel-shade').hidden=!(show&&panelMobile.matches)
  $('restore').hidden=show||panelMobile.matches
}
function tab(id){
  document.querySelectorAll('[data-tab]').forEach(b=>{
    b.classList.toggle('selected',b.dataset.tab===id)
    b.setAttribute('aria-pressed',String(b.dataset.tab===id))
    $(b.dataset.tab).hidden=b.dataset.tab!==id
  })
}
// Compare against the generated markup. Reading innerHTML serializes SVG and
// normalizes attributes, making unchanged controls look different on every push.
const rendered=new WeakMap()
function patch(el,html){
  if(rendered.get(el)===html)return
  el.innerHTML=html
  rendered.set(el,html)
}
function write(el,content){
  if(el.textContent!==content)el.textContent=content
}
function online(){
  if(connected&&snapshot?.clock_fault){
    $('connection').classList.remove('live')
    write($('connection').querySelector('span'),'自主活动恢复中')
    return
  }
  const online=connected && ['已连接','在线'].includes(snapshot?.model.status)
  $('connection').classList.toggle('live',online)
  write($('connection').querySelector('span'),!connected?'重新连接中':online?
    (snapshot.listening_elsewhere?(mobileClient?'另一端在听':'手机在听'):mobileClient?'已连接':'Flash 在线'):snapshot?.model.status==='待连接'?'正在连接':snapshot?.model.status||'待连接')
}
function lists(){
  const {memories,tasks}=snapshot
  const banner = '<button class="reflection journal-btn" data-open="journal">'+icon('memory')+'<span>数字人的手记　'+(snapshot.journal?.length||'')+'</span>'+icon('chevron')+'</button>'
  const feelings=snapshot.affect
  const dayLink=feelings?.events?'<button class="reflection journal-btn" data-open="mood">'+icon('pulse')+'<span>今天的心情　'+esc(feelings.name)+'</span>'+icon('chevron')+'</button>':''
  const markup = banner + dayLink + (memories.length?memories.map(m=>`<article class="entry">
    <h3>${esc(m.kind)}${snapshot.recall.includes(m.id)?' · 刚想起':''}</h3>
    <p>${m.slot.startsWith('cue:')?'「'+esc(m.slot.slice(4))+'」 → ':m.slot.startsWith('event:')?triggers[m.slot.slice(6)]+' → ':m.slot.startsWith('definition:')?'「'+esc(m.slot.slice(11))+'」 · ':m.kind==='档案'?esc(m.slot)+' · ':''}${esc(m.value)}</p>
    <small>${date(m.at)} · ${m.hits?'想起 '+m.hits+' 次':'你告诉她的'}</small>
    <button class="icon delete" title="忘记" aria-label="忘记这条记忆" data-forget="${m.id}">${icon('delete')}</button></article>`).join(''):
    `<div class="empty">${icon('memory')}还没有单独记下的资料<span>相处中记得的事会留在这里</span></div>`)
  patch($('memories'),markup)
  patch($('tasks-list'),tasks.length?tasks.map(t=>`<article class="entry ${t.status==='pending'?'':'done'}">
    <h3>${t.status==='pending'?t.due?snapshot.now>=t.due?'已到时间，等待开口':date(t.due):triggers[t.trigger]:t.status==='delivered'?'已送达':'已取消'}</h3>
    <p>${esc(t.text)}</p>${t.status==='pending'?`<button class="icon delete" title="取消约定" aria-label="取消约定" data-cancel="${t.id}">${icon('close')}</button>`:''}</article>`).join(''):
    `<div class="empty">${icon('task')}暂时没有约定</div>`)
}
const songLabels={song_ready:'准备清唱',song_wait:'点此听她唱',song_done:'清唱 · 再听一次',song_cut:'清唱中断 · 重播',song_failed:'清唱失败 · 重试'}
let speakingText
const conversational=new Set(['opening','model','attitude','grounded','contact','checkin','followup','revisit','gap','care','pursuit','beside'])
function flowCaptions(a){
  return conversational.has(a.args.source)&&a.args.text?.length>12&&!document.hidden&&
    !matchMedia('(prefers-reduced-motion: reduce)').matches
}
function visibleMessage(m){
  if(!m||m.role!=='assistant'||m.source==='interrupted')return m?.text||''
  const a=snapshot.actions.findLast(a=>a.kind==='speak'&&a.status==='pending'&&a.args.message===m.id)
  if(!a)return m.text
  if(speakingText?.actionId===a.id)return speakingText.line
  return soundEnabled()||flowCaptions(a)?'':m.text
}
function caption(){
  const s=state(), msgs=snapshot.messages
  const speaking=snapshot.phase==='speaking', thinking=snapshot.phase==='thinking'
  const latest=speaking?msgs.findLast(m=>m.role==='assistant')||msgs.at(-1):msgs.at(-1)
  let text, label
  lastSong=null
  if(continuous?.batch){
    label='你';text=continuous.batch.partial||''
  }else if(playing?.murmur&&playing.started&&!speaking){
    label='数字人'
    text=playing.murmur
  }else if(snapshot.phase==='reading'&&s.phone?.screen){
    const q=s.phone.screen
    const a=s.phone.android||{}
    label=q.app==='document'?'附件阅读':(q.local?'本机 · ':a.step||q.on_device?'安卓 · ':'网页 · ')+appName(s.phone,q.app)
    text=q.local?(q.title||q.cards?.[q.cursor]?.title||stages[q.stage]):[a.step||stages[q.stage]||'在看',s.phone.reading].filter(Boolean).join(' · ')
  }else if(snapshot.phase==='studying'){
    label='自学 · '+s.home.location
    text=s.activity+' · '+s.goal
  }else if(['planning','creating'].includes(snapshot.phase)||(snapshot.phase==='idle'&&s.home?.job)){
    label='画室 · '+s.home.location
    text=snapshot.phase==='planning'?'正琢磨接下来想做什么…':snapshot.phase==='creating'?
      '在写《'+s.home.plan.title+'》':s.home.job.label
  }else if(snapshot.choice==='没听清 · 请你重说'&&!speaking&&(thinking||snapshot.phase==='idle'&&latest?.source!=='clarify')){
    label='语音输入'
    text='没听清，可以再说一次。'
  }else if(thinking){
    text=visibleMessage(latest)
    label=snapshot.harness?.checking_song?'正在核对《'+snapshot.harness.checking_song+'》的词谱':
      snapshot.choice==='认真推理'?'数字人在认真琢磨':'数字人在想'
  }else if(latest?.role==='user'&&['先不接话','留白'].includes(snapshot.choice)){
    label='你'
    text=latest.text
  }else if(latest?.role==='user'&&snapshot.choice==='按约定，安静陪着你'){
    label='数字人 · 倾听'
    text='安静陪着你'
  }else if(latest?.role==='user'&&snapshot.choice?.startsWith('动作 · ')){
    label='数字人 · 动作'
    text=snapshot.choice.slice(5)
  }else if(latest?.role==='user'&&['等待连接 DeepSeek','DeepSeek 未能回应'].includes(snapshot.choice)){
    label='连接提示'
    text=snapshot.model.error||'请先在连接与设置里连接 DeepSeek。'
  }else if(latest?.role==='assistant'&&['phone_draft','phone_sent'].includes(latest.source)){
    label='手机 · 微信'
    text=latest.source==='phone_draft'?'写下了一条私聊草稿':'手机已确认发送'
  }else if(latest?.role==='assistant'&&Object.hasOwn(songLabels,latest.source)){
    if(snapshot.playable===latest.id)lastSong=latest.id
    label='数字人 · '+(playing?.singing?(voicePending?'准备清唱':'正在清唱'):lastSong!==null?songLabels[latest.source]:'歌词')
    if(playing?.verse)label='数字人 · 《'+playing.verse.title+'》'
    text=playing?.verse?.line||latest.text
  }else if(latest?.role==='assistant'){
    label=latest.source==='task'?'数字人 · 提醒':latest.source==='interrupted'?'数字人 · 说到一半':'数字人'
    text=latest.source==='interrupted'?(latest.text?latest.text+'…':''):visibleMessage(latest)
  }else if(s.quiet||s.busy||s.presence==='away'){
    label=latest?'你':''
    text=latest?.text||''
  }else if(latest){
    label='你'
    text=latest.text
  }else{
    label='数字人'
    text=''
  }
  if(snapshot.interrupted&&latest?.role==='user'&&snapshot.phase==='idle'&&!s.home?.job&&latest.text.match(/^(停|等等|打住|暂停)/)){
    label='你';text=latest.text
  }
  if(lastSong!==null&&speaking)write($('activity'),playing?.singing&&!voicePending?'正在清唱':audioOn?'准备清唱':'等待播放')
  if(nativeVoice?.active()&&label.startsWith('数字人')&&latest?.role==='assistant')nativeVoice.caption(text,latest.id)
  const key=label+text
  if(subtitleKey!==key){
    $('speaker-name').textContent=label
    $('subtitle').textContent=text
    $('subtitle').classList.toggle('lengthy',text.length>48)
    $('subtitle').scrollTop=playing?.characters||playing?.displayed?$('subtitle').scrollHeight:0
    subtitleKey=key
  }
  $('caption').classList.toggle('waiting',thinking)
  $('caption').classList.toggle('phone-state',snapshot.phase==='reading'&&!!s.phone?.screen&&!continuous?.batch&&!playing?.murmur)
  $('interrupt').hidden=!(playing||voicePending||speaking||thinking||snapshot.phase==='reading'||s.test_controls&&(['initiating','reading','planning','creating'].includes(snapshot.phase)||!!s.home?.job))
  lastSpeech=label==='数字人'||label==='数字人 · 提醒'?text:''
  $('speaker-label').disabled=!playing&&!lastSpeech&&lastSong===null
  $('speaker-label').title=playing?'停止播放':lastSong!==null?'播放这段清唱':'朗读这句话'
  $('caption').classList.toggle('song',lastSong!==null)
}

function currentMood(){
  const {emotion,psyche}=snapshot
  const shade=emotion.shade
  const reflex=emotion.pulse?.value||0
  if(psyche?.social&&psyche.anger>.54&&reflex<.42)return '生气'
  if(shade&&psyche?.feelings?.[shade]>=.31&&reflex<.42&&emotion.name!=='惊讶')return shade
  return emotion.name
}

function render(){
  const s=state()
  if(!nativeVoice?.active()&&!snapshot.listening_elsewhere)roomNoise.observe(snapshot)
  if(respiration.active&&(s.quiet||s.busy||s.presence!=='here'||respiration.active==='yawn'&&!s.life?.yawning||
      snapshot.phase==='reading'||snapshot.phase==='speaking'&&!playing&&!respiration.leading))respiration.stop()
  $('lab-task').hidden=!s.test_controls
  online()
  if(snapshot.clock_fault?.count===1)toast(`自主活动暂时中断（${snapshot.clock_fault.kind}），${snapshot.clock_fault.delay} 秒后重试。`)
  else if(snapshot.model.error&&snapshot.model.error!==cloudError)toast(snapshot.model.error)
  cloudError=snapshot.model.error
  const asleep=s.life?.mode==='sleep'&&snapshot.phase==='idle'
  const mood=currentMood()
  write($('mood'),asleep?'小憩':mood)
  const descriptions={'平静':'安静地待在这里','欣喜':'有一件值得开心的事','难过':'想慢慢消化这份心情','担心':'有些牵挂，想听你说','亲近':'觉得和你更亲近了',
    '好奇':'有些事情想弄明白','困惑':'没太明白你的意思','不耐烦':'不想一直猜下去','慌张':'刚被吓了一跳','害怕':'还在缓一缓','生气':'需要一点时间平复','不安':'还不太拿得准','惊讶':'一下子没想到','疲倦':'想休息片刻'}
  const mix=snapshot.emotion.coexisting||[]
  const shades=Object.entries(snapshot.psyche?.feelings||{}).filter(([k,v])=>v>.22&&k!==mood).map(([k])=>k)
  write($('mood-caption'),asleep?'预计 '+fmt(s.life.until)+' 醒来，轻声叫她也行':s.quiet?'已开启免打扰':s.busy?'等你忙完':s.presence==='away'?'在等你回来':
    s.life?.yawning?'困了，打了个哈欠':s.goal==='还想听下文'?'等你接着说':
    mix.length>1?'有些'+mix[0]+'，也有些'+mix[1]:
    shades.length?'还有点'+shades.slice(0,2).join('、'):
    mood!==snapshot.emotion.name?'神情'+snapshot.emotion.name:
    s.activity==='听雨'&&s.world.rain.value==='on'?'在听窗外的雨':descriptions[snapshot.emotion.name])
  $('yield-turn').hidden=!snapshot.attention?.holding
  write($('focus'),asleep?'闭目休息':s.focus)
  write($('goal'),s.goal)
  const alongside=s.phone?.together&&(snapshot.phase==='speaking'?(s.target==='user'?'抬眼跟你说话':'边看边聊'):snapshot.phase==='initiating'?'翻手机':'拿着手机听你说')
  write($('activity'),alongside||({thinking:'思考中',initiating:'斟酌要不要开口',reading:'翻手机',writing:'写手记',speaking:soundEnabled()?'说话中':'回应中'})[snapshot.phase]||(s.life?.yawning?'打哈欠':s.activity))
  $('quiet').classList.toggle('active',s.quiet)
  write($('quiet').querySelector('span'),s.quiet?'关闭免打扰':'免打扰')
  lists()
  caption()
  syncAttention(snapshot)
  updateScene(snapshot)
  $('room-peek').hidden=$('pocket').hidden=!s.home
  if(s.home){
    updateRoom(snapshot)
    const a=s.phone.android||{}
    const current=[a.connected,a.state,a.app].join('/')
    if(current!==framePage){
      framePage=current
      frameRequest?.abort()
      clearTimeout(androidTimer);androidTimer=null
      setAndroidFrame(null)
    }
    $('mirror').hidden=!s.phone.screen
    $('room').classList.toggle('reading',!!s.phone.screen)
    if(s.phone.screen){
      const q=s.phone.screen, marker=q.on_device&&!q.local?'avd-'+current:[q.app,q.at,q.stage,q.cursor,q.draft?.length,current,a.step].join('-')
      if($('mirror').dataset.frame!==marker){
        $('mirror').innerHTML=daily.device(s.phone,s,snapshot.now,true)
        $('mirror').dataset.source=$('mirror').querySelector('[data-android]')?'专用安卓':q.local?'本机记录':q.app==='document'?'附件阅读':'网页资料'
        $('mirror').dataset.frame=marker
      }
    }else if($('mirror').hasChildNodes()){$('mirror').replaceChildren();delete $('mirror').dataset.frame}
  }
  syncAndroid()
  if(s.phone)$('day').classList.toggle('noticing',!!(s.phone.pending||s.phone.reading||s.home?.pending||s.home?.requests.some(r=>r.status==='pending')))
  if(['world','mood','trace','journal','day'].includes(drawer)||drawer==='history'&&$('detail').querySelector('[data-do="older"]'))refreshDetail()
  if(drawer==='history'&&speakingText){
    const row=$('detail').querySelector('[data-speech="'+speakingText.message+'"]')
    const m=snapshot.messages.find(m=>m.id===speakingText.message)
    if(row&&m)write(row,visibleMessage(m))
  }
}
function receipts(items){
  if(items.length&&!snapshot?.listening_elsewhere)api('ack',items).catch(e=>toast(e.message))
}
const fullBody=name=>['wave','offer','bow','heart','shrug'].includes(name)
async function avatar(mode,remember=true){
  if(rigKind===mode&&!loadingRig)return
  if(loadingRig)await loadingRig
  if(!['anime','portrait'].includes(mode))space.stop()
  loadingRig=useAvatar(mode)
  try{
    await loadingRig
    rigActive=!['anime','portrait'].includes(mode)
    rigKind=mode
    if(remember)localStorage.setItem('digitalhuman-look-v3',mode)
    $('room').dataset.avatar=mode
  }finally{loadingRig=null}
}
function showWords(line){
  speakingText.line=line
  caption()
  if(drawer==='history'){
    const row=$('detail').querySelector('[data-speech="'+speakingText.message+'"]')
    if(row)write(row,line)
  }
}
async function showCaption(a,text){
  const parts=captionPhrases(text,a.args.delivery?.rests)
  speakingText={actionId:a.id,message:a.args.message,line:''}
  if(parts.length===1||playing){
    showWords(text)
    return 'done'
  }
  const current=new AbortController()
  current.actionId=a.id
  current.displayed=0
  playing=current
  try{
    for(const [index,part] of parts.entries()){
      if(current.signal.aborted||!snapshot.actions.some(r=>r.id===a.id&&r.status==='pending')){
        if(!current.taken)receipts([{action_id:a.id,status:'interrupted',playback:playbackPosition(current)}])
        return
      }
      current.displayed+=Array.from(part).length
      showWords(speakingText.line+part)
      if(index+1===parts.length)return 'done'
      await new Promise(resolve=>{
        const delay=Math.min(760,Math.max(200,part.length*41),8500/parts.length)
        const timer=setTimeout(()=>{current.signal.removeEventListener('abort',cut);resolve()},delay)
        function cut(){clearTimeout(timer);resolve()}
        current.signal.addEventListener('abort',cut,{once:true})
      })
    }
  }finally{
    if(playing===current)playing=null
  }
}
async function applyAction(a,paired){
  const ack=(status,detail='')=>receipts([{action_id:a.id,status,detail}])
  if(snapshot.live?.active&&!nativeVoice?.active()&&['speak','sing','breath','murmur'].includes(a.kind))return
  if(a.kind==='stop'){
    hush()
    perform(a)
    return 'done'
  }
  if(a.kind==='breath'){
    roomNoise.stop()
    const lead=['gasp','release'].includes(a.args.name)
    if(snapshot.now-a.at>.95||!(['idle','thinking','initiating'].includes(snapshot.phase)||lead&&snapshot.phase==='speaking'&&paired))return 'interrupted'
    const name=a.args.name==='release'&&selectedVoice==='tide'?'nose':a.args.name
    const started=await respiration.play(name,{gain:a.args.gain,rate:a.args.rate,lead})
    return started?'done':'interrupted'
  }
  if(a.kind==='murmur'){
    if(a.args.reflecting&&(!canThinkAloud()||snapshot.now-a.at>.9||respiration.active))return 'interrupted'
    if(!soundEnabled()||document.hidden||playing||continuous?.batch||!['thinking','reading'].includes(snapshot.phase)||snapshot.now-a.at>2)return 'interrupted'
    play(a.args.text,null,null,a.args.delivery,false,false,true).then(status=>ack(status||'interrupted')).catch(()=>ack('failed','短音未能播放'))
    return
  }
  if(a.kind==='speak'||a.kind==='sing'){
    const text=a.args.text || snapshot.messages.find(m=>m.id===a.args.message)?.text
    if(!text)return 'failed'
    if(!soundEnabled()&&!(a.kind==='sing'&&localStorage.getItem('digitalhuman-cloud-audio')===null&&audioContext?.state==='running')){
      if(a.kind==='speak'&&flowCaptions(a))return showCaption(a,text)
      return a.kind==='sing'?'deferred':'done'
    }
    if(loadingRig)await loadingRig.catch(()=>{})
    if(continuous?.batch||!snapshot.actions.some(row=>row.id===a.id&&row.status==='pending'))return 'interrupted'
    play(text,a.id,paired,a.args.delivery,false,a.kind==='sing').then(status=>status&&ack(status,status==='done'&&a.kind==='sing'?'audio-ended':'web')).catch(err=>{toast(err.message);ack('failed',a.kind==='sing'?'清唱播放失败':'语音播放失败')})
    return
  }
  if(a.kind==='gesture'){
    if(!rigActive&&fullBody(a.args.name)){
      try{await avatar('human',false)}catch(err){toast('立体角色无法加载，保留肖像。'+err.message);return 'failed'}
    }
    if(paired&&soundEnabled())return 'done'
  }
  perform(a)
  if(a.kind==='gesture'&&a.args.name==='yawn'&&snapshot.now-a.at<.9){
    void respiration.play('yawn',{voice:bodyVoice(),force:true,soft:a.args.soft})
  }
  if(a.kind==='lamp'){
    await new Promise(resolve=>requestAnimationFrame(resolve))
    if($('room').dataset.light!==a.args.value)return 'interrupted'
  }
  return 'done'
}
let retryConnection,missedConnections=0
function linkNotice(message){
  if(!mobileClient)return
  const bar=$('link-notice')
  bar.hidden=!message
  if(message)write(bar,message)
}
function connect(){
  if(socket&&socket.readyState!==WebSocket.CLOSED)return
  clearTimeout(retryConnection)
  const link=socket=new WebSocket(location.origin.replace(/^http/,'ws')+'/ws')
  link.onopen=voiceCapability
  link.onmessage=event=>{
    if(socket!==link)return
    const data=updateSnapshot(JSON.parse(event.data),snapshot)
    if(!connected){linkNotice('');missedConnections=0}
    connected=true
    const first=cursor==null
    if(!first && snapshot && data.revision<snapshot.revision)cursor=null
    const yielded=data.listening_elsewhere&&!snapshot?.listening_elsewhere
    snapshot=data
    if(yielded){
      if(playing)playing.taken=true
      hush()
      releaseTest()
      endRecord(true)
      endConversation()
    }
    nativeVoice?.configure(data.live,data.phase,data.model)
    if(first){currentRoute(data);voiceCapability()}
    if(qwenVoice(selectedVoice)&&!snapshot.qwen?.configured){
      if(audioOn){audioOn=false;refreshAudio();voiceCapability();toast('千问语音尚未连接，请在声音与动作里连接或更换音色')}
    }
    if(playing?.murmur&&!playing.handover&&!['thinking','reading','speaking'].includes(data.phase))hush()
    if(first)warmVoice()
    const actions=[]
    for(const a of data.actions){
      if(!data.listening_elsewhere&&a.id>(cursor||0)&&a.status==='pending' && (cursor!==null||a.at>=enterAt-1 || a.kind==='lamp'))actions.push(a)
      cursor=Math.max(cursor||0,a.id)
    }
    if(cursor==null)cursor=0
    render()
    thinkingSounds.observe(data,first)
    const responses=[]
    const responsesById=new Map(actions.map(a=>[a.id,a]))
    for(const a of actions){
      const paired=['speak','sing'].includes(a.kind)?responsesById.get(a.args.gesture_id):
        a.kind==='breath'?actions.find(other=>other.kind==='speak'&&other.id>a.id):
        a.kind==='gesture'?actions.find(other=>['speak','sing'].includes(other.kind)&&other.args.gesture_id===a.id):null
      applyAction(a,paired).then(status=>{
        if(!status)return
        responses.push({action_id:a.id,status,detail:a.kind==='speak'?'字幕已显示':'web'})
        if(responses.length===1)setTimeout(()=>receipts(responses.splice(0)),20)
      }).catch(err=>{
        toast(err.message)
        receipts([{action_id:a.id,status:'failed',detail:'执行失败'}])
      })
    }
  }
  link.onclose=async event=>{
    if(socket!==link)return
    const wasOnline=connected
    connected=false
    if(nativeVoice?.active())nativeVoice.stop()
    releaseTest()
    endRecord(true)
    hush()
    endConversation()
    stopCamera()
    space.stop()
    online()
    if(mobileClient){
      if(event.code===4001||event.code===4002){location.replace('/');return}
      syncAndroid()
      linkNotice(navigator.onLine?'网络中断，正在重连…':'网络已断开，恢复后会自动连接')
      // On roaming, reconnect an established socket straight away. Only a
      // failed handshake needs a separate check for expired pairing.
      if(!wasOnline&&navigator.onLine){
        const probe=new AbortController()
        const timeout=setTimeout(()=>probe.abort(),2500)
        try{
          const check=await fetch('/api/recognition',{cache:'no-store',signal:probe.signal})
          if(socket!==link)return
          if(check.status===401||check.status===403){location.replace('/');return}
        }catch{}finally{clearTimeout(timeout)}
        if(socket!==link)return
      }
    }
    retryConnection=setTimeout(connect,mobileClient?Math.min(8000,400*2**Math.min(5,missedConnections++)):1900)
  }
}
if(mobileClient){
  window.addEventListener('offline',()=>{
    linkNotice('网络已断开，恢复后会自动连接')
    if(socket?.readyState===WebSocket.OPEN)socket.close()
  })
  window.addEventListener('online',connect)
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)connect()})
}

function dayHtml(s){
  if(!s.home)return note('请重启数字人服务，加载新版画室。')
  if(s.phone.desk&&songbook)s.phone.desk.content.music=songbook
  return daily.body(s,snapshot.now,dayPage,chosenTopic,chosenApp,previewAudio?.songId)
}
// A fresh ticket can only be requested from the local settings drawer.
// Closing the drawer forgets the image. An unused ticket expires on the server.
const pairedPhone=phonePanel({api,esc,title,note,btn,group,openDrawer,refreshDetail,isOpen:()=>drawer==='mobile',toast})
let handset, vault, deviceTimer, version=0
function endPairView(){
  clearTimeout(deviceTimer)
  version++
  if(handset)delete handset.image
  $('pair-image')?.removeAttribute('src')
}
function checkPair(epoch){
  clearTimeout(deviceTimer)
  deviceTimer=setTimeout(async()=>{
    if(drawer!=='handset'||version!==epoch)return
    try{
      const curr=await api('handset',undefined,'GET')
      if(drawer!=='handset'||version!==epoch)return
      if(!curr.paired&&curr.online&&curr.url===handset.url&&curr.expires===handset.expires&&curr.expires>snapshot.now){
        curr.image=handset.image
      }
      handset=curr
      if(curr.image)checkPair(epoch)
      else refreshDetail()
    }catch(error){
      if(drawer==='handset'&&version===epoch){
        endPairView()
        toast('无法检查配对状态，重新打开专用手机设置核对。'+error.message)
      }
    }
  },2000)
}
function devicePanel(s){
  const d=handset
  if(!d)return note('正在检查手机连接…')
  const info=title('数字人的个人微信')+
    note('在她的专用安卓手机安装「数字人随身」，确认微信登录的是她的专用号。电脑与手机需在同一个可信局域网。')
  const home=group(btn('连接与设置','settings','back'),btn('查看她的手机','day','phone'))
  const resume=btn('刷新状态','handset','refresh')
  const stop=btn(d.paired?'解除配对':'停止配对','unpair-phone','close','danger')
  const address=d.networks?.length?'<select id="private-ip" aria-label="本机局域网地址">'+
    d.networks.map(ip=>'<option>'+esc(ip)+'</option>').join('')+'</select>':''
  let center
  if(d.paired){
    center=note(d.last_seen?'已配对　·　最近连接 '+date(d.last_seen):'手机已配对')+
      note(s.retain?'私聊与动态草稿可在手机查看。发布和收件人由你在微信里确认。':'临时会话期间，手机端暂停同步。')+
      group(resume,stop)
  }else if(d.image){
    center='<figure class="pair-code"><img id="pair-image" alt="仅供数字人随身扫描的临时配对码" src="'+esc(d.image)+'"><figcaption>打开数字人随身扫码　·　'+fmt(d.expires,true)+' 失效</figcaption></figure>'+
      note('二维码仅可用一次。请勿转发或截图，手机能访问数字人的微信记录和动态草稿。')+stop
  }else if(!s.retain){
    center=note('当前为临时对话，暂停新配对。')+(d.online?stop:'')
  }else if(address){
    center=title('选择与手机同网的地址')+address+group(btn('生成配对码','pair-phone','qr','strong'),d.online?stop:resume)
  }else center=note('未找到局域网 IPv4 地址。请连接与手机相同的 Wi-Fi，再刷新状态。')+resume
  return info+center+(d.error?note(d.error):'')+title('连接范围')+
    note('只向配对手机开放单独的 HTTPS 通道，不会读取微信通知或通讯录。微信来信需在手机上主动转交。电脑端服务重启后需要重新配对。')+home
}
function recoveryPanel(s){
  const info=vault
  if(!info)return note('正在读取本机副本状态…')
  const state=info.at?'最近备份　'+date(info.at)+'　·　'+info.copies+' 份':'尚无已验证的恢复副本'
  return title('本机记忆与恢复')+note('数字人使用本机 SQLite 保存对话与经历。主库未加密，自动副本用当前 Windows 账户保护。')+
    '<section class="vault-state"><b>'+esc(state)+'</b>'+
    (info.at?'<p>对话 '+info.messages+' 条　记忆 '+info.facts+' 条　手记 '+info.journals+' 篇</p>':'')+'</section>'+
    (info.error?note(info.error):'')+
    note(!s.retain?'临时对话期间暂停自动备份。':info.automatic?'有变动时每五分钟检查一次，保留最近两份和七个日期的恢复点。':'自动恢复副本仅在 Windows 可用。')+
    (s.retain&&info.automatic?btn('立即备份并校验','make-copy','archive','strong wide'):'')+
    title('恢复或换电脑')+note('使用工程里的 scripts/memory_vault.py 验证、恢复或用口令导出。恢复只写入新文件。换机前请在原 Windows 账户下导出，妥善保存口令。')+
    note('忘记一条记忆或清空记录时，旧自动副本一并失效。手动导出的文件仍由你自行保管。')+
    btn('返回设置','settings','back')
}
const wishNames={倾听:'听下去',陪伴:'陪你待会儿',了解:'再多问一点',安抚:'安慰你',求证:'弄清缘由',表达:'说出感受',
  亲近:'靠近些',分享:'分享',玩闹:'开个玩笑',修复:'解开误会',争辩:'争辩几句',设限:'表明立场',保留:'留在心里',
  独处:'自己待会儿',休息:'歇一歇',探索:'探索',创作:'动手创作',照料:'照料',自护:'保护自己',帮忙:'帮上忙',自夸:'显摆一下',坦白:'说心里话',反讽:'调侃两句',逞强:'不肯服软'}
function innerLife(view){
  const env=view.environment,inner=view.presentation
  const group=(title,values,note='')=>'<section class="mind-details"><h4>'+title+'</h4>'+note+'<ul>'+
    Object.entries(values).map(([key,n])=>{
      const v=Math.round(100*Math.min(1,Math.max(0,n||0)))
      return '<li><span>'+esc(key)+'</span><i role="meter" aria-label="'+esc(key)+'" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+v+'" style="--amount:'+v+'%"></i><small>'+v+'%</small></li>'
    }).join('')+'</ul></section>'
  const span=n=>n<60?'不到一分钟':(n<3600?Math.floor(n/60)+' 分钟':Math.floor(n/3600)+' 小时 '+Math.floor(n%3600/60)+' 分钟')
  const room=env?.place?group('周围的影响',{无聊:env.bored,烦躁:env.irritable,重复感:env.repetition,新收获:env.gain,受阻感:env.friction,想探索:env.explore},
    '<p><strong>'+esc(env.reason)+'</strong> · '+esc(env.place)+'，已停留'+span(env.seconds)+
    (env.activity?'<br>'+esc(env.activity)+' · '+span(env.duration):'')+'</p>'):''
  return room+(inner?group('表达与顾虑',inner,Math.min(inner.想表达,inner.有顾虑)>.4?'<p>有话想说，又有些犹豫。</p>':''):'')
}
function feelingPanel(view){
  if(!view)return ''
  const bands=(items,labels={})=>Object.entries(items).map(([key,n])=>{
    const value=Math.round(100*Math.min(1,Math.max(0,n)))
    const degree=items===view.feelings?view.degrees?.[key]:null
    const level=degree?'<small>'+degree.level+' / 6</small><span class="feeling-word">'+esc(degree.word)+'</span>':''
    const reading=degree?' aria-valuetext="'+esc(degree.word)+'，第'+degree.level+'档，共六档"':''
    return '<li><span>'+esc(labels[key]||key)+'</span><div role="meter" aria-label="'+esc(key)+'" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+value+'"'+reading+'><i style="width:'+value+'%"></i></div>'+level+'</li>'
  }).join('')
  const core=Object.entries(view.core||{}).map(([name,intensity])=>{
    const amount=Math.round(100*intensity)
    return '<li><span>'+esc(name)+'</span><i role="meter" aria-label="'+esc(name)+'的强度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+amount+'" style="--amount:'+amount+'%"></i><small>'+amount+'%</small></li>'
  }).join('')
  const why=view.social?'<p class="mind-cause">'+esc(view.social.缘由)+'。'+(view.anger>.5?'想自己决定，心里还憋着气。':'有点别扭，想留点余地。')+'</p>':''
  const conflict=view.conflict||[]
  const nuance=Object.keys(view.feelings).length>0
  const wishes=Object.keys(view.aims).length>0
  const mood=nuance?'<section><h4>交织的感受</h4><ul>'+bands(view.feelings)+'</ul></section>':''
  const plans=wishes?'<section><h4>同时想做的事</h4><ul>'+bands(view.aims,wishNames)+'</ul></section>':''
  const tension=conflict.length===2?'<p>一边想'+esc(wishNames[conflict[0]])+'，一边又想'+esc(wishNames[conflict[1]])+'。</p>':''
  return (core?'<section class="mind-arc"><h4>此刻的情绪</h4><ul>'+core+'</ul>'+why+'</section>':'')+
    (nuance||wishes?'<div class="feel-pair">'+mood+plans+tension+'</div>':'')+
    (view.positive>.15&&view.negative>.15?'<div class="ambivalence">'+meter('愉快感受',view.positive)+meter('不适感受',view.negative)+'</div>':'')+innerLife(view)
}
function refreshDetail(){
  if(!drawer || !snapshot)return
  const body=$('detail'), s=state(), {model,emotion}=snapshot
  const prior=body.scrollTop
  let html=''
  if(drawer==='day')html=dayHtml(s)
  else if(drawer==='mobile')html=pairedPhone.panel()
  else if(drawer==='handset')html=devicePanel(s)
  else if(drawer==='recovery')html=recoveryPanel(s)
  else if(drawer==='journal'){
    html=note('她有时会记下今天的小事、刚学会的东西，还有没想明白的地方。这些是她的随笔，和你告诉她的事分开保存。')+
      (s.project?note(s.project.stage==='待分享'?'她想找个合适的时机，问你想不想听。':'她在等你的答复。'):'')+
      (snapshot.phase==='writing'?note('正在写手记…'):'')+
      (snapshot.journal||[]).map(j=>'<article class="entry"><h3>'+esc(j.mood)+'<time>'+date(j.at)+'</time></h3><p>'+esc(j.text)+'</p><small>'+esc(j.scene)+'</small></article>').join('')
  }else if(drawer==='world'){
    const rain=s.world.rain.value==='on'
    const scene=s.world.scene
    html=group(btn(space.active?'退出实景':'实景同框','space','focus',space.active?'active':''))+
      note('在摄像头实景中和数字人对话。可以用定位卡安排她的位置和视线。')+
      (s.test_controls?title('虚拟房间')+group(btn(rain?'让雨停下':'窗外下雨','rain',rain?'cloud':'rain'),
      btn('轻敲房门','knock','door'),btn(s.world.noise?.value==='loud'?'恢复安静':'突然的响声','noise','pulse'),btn(s.world.light.value==='bright'?'调暗台灯':'调亮台灯','lamp','light'),
      btn(s.presence==='here'?'暂时离开':'回到房间','presence','enter'),
      btn(s.busy?'结束专注':'开始专注','busy','focus',s.busy?'active':''),
      btn('放下一杯茶','object','coffee'))+
      note('房间里的变化会转为感知事件。她可能只看一眼，也可能主动开口。专注或离开时，到期提醒会延后。'):title('虚拟房间')+note([s.home.location,s.climate?s.climate.label+' · '+s.climate.source:rain?'窗外在下雨':'雨停了',s.home.ajar?'窗开了一条缝':'窗户合着'].join('　·　'))+btn('去看她的房间','peek:room','home'))+
      title('身边的环境')+group(btn(cameraStream?'关闭摄像头':'打开摄像头','camera','camera'),btn('给她看图片','image','image'))+
      note(scene?`${sources[scene.source]} · ${fmt(scene.at)}　${scene.value}`:'开启后约每 8 秒取一帧。你选择的图片、录音和摄像头画面由 DeepSeek 识别。本机服务不保存原文件。')+
      toggle('允许主动谈及摄像头里的变化','report_camera',s.report_camera)
  }else if(drawer==='mood'){
    const m=s.mood,day=snapshot.affect
    const impression=day?.name?(day.tension?day.tension.why+'，还没完全缓过来':day.latest?.resolved&&snapshot.now-day.latest.at<7200?'之前的不快已经缓和':day.intensity>.15?day.cause:'先前的心绪已经淡了'):''
    html=title(currentMood()+' · '+emotion.tone)+note('表情和心情未必一样。这里记录她此刻的感受，以及还有些在意的事。')+
      (emotion.coexisting?.length?note('同时存在的感受 · '+emotion.coexisting.join('、')):'')+
      feelingPanel(snapshot.psyche)+personalityPanel(snapshot.personality)+
      (impression?'<section class="feeling-today"><header><span>当下的底色</span><b>'+esc(emotion.background)+'</b></header><p>'+esc(impression)+'</p>'+
        (day.day.length?'<ol aria-label="今天的经历">'+day.day.filter(r=>r.why!==impression).map(r=>'<li><time>'+fmt(r.at)+'</time><span>'+esc(r.why)+'</span><em>'+esc(r.resolved?'已缓和':r.source)+'</em></li>').join('')+'</ol>':'')+
        '</section>':'')+
      (snapshot.psyche?title('此刻更明显的性格倾向')+'<ul class="feel-traits">'+Object.entries(snapshot.psyche.traits).map(([k,v])=>'<li>'+esc(k)+'<i style="--amount:'+Math.round(v*100)+'%"></i></li>').join('')+'</ul>':'')+
      meter('愉悦度',(m.pleasure+1)/2)+meter('唤醒度',m.energy)+meter('掌控感',m.control)+
      title('正在变化的需要')+meter('交流',m.connection)+meter('探索',m.curiosity)+meter('休息',m.rest)+
      title('此刻更倾向于')+note(snapshot.goals.slice(0,3).map(g=>g.name).join('　›　'))+
      (s.project?note('手记 · '+s.project.stage):'')+
      note('条形表示角色此刻的相对强弱。疲劳、信任和今天的经历会影响她如何表达，意愿也可能改变。')
  }else if(drawer==='skills'){
    const groups=[...new Set(library.skills.map(row=>row.group))]
    html=`<div class="skill-count"><span>${library.skills.length} 项基础技能</span><span>${Object.keys(library.tools).length} 项只读工具</span></div>
      <input id="find-skill" type="search" placeholder="搜索技能、描述或工具" aria-label="搜索技能">
      <div id="skill-list">${groups.map(name=>`<details class="skill-group"><summary>${esc(name)}<small>${library.skills.filter(row=>row.group===name).length}</small></summary>
        ${library.skills.filter(row=>row.group===name).map(row=>`<article class="entry"><h3>${esc(row.title)}</h3>
          <p>${esc(row.description)}</p><small>${esc(row.name)} · ${row.source?'参考开源技能 '+esc(row.source):'内置'}</small>
          ${row.tools.length?'<small>可核对　'+esc(row.tools.map(k=>library.tools[k]||k).join(' · '))+'</small>':''}</article>`).join('')}</details>`).join('')}</div>`+
        title('MCP 观察工具')+Object.entries(library.tools).map(([name,description])=>`<div class="observation-tool"><code>${esc(name)}</code>${esc(description)}</div>`).join('')
  }else if(drawer==='trace'){
    const h=snapshot.harness
    html=note('这里只显示可观察的事件、判断依据和执行结果。')+
      (h?`<button class="reflection journal-btn" data-do="skills">${icon('book')}<span>技能与经验　${h.skills} 项 · ${h.tools} 个工具</span>${icon('chevron')}</button>`+
       (snapshot.file_cleanup?note('仍有 '+snapshot.file_cleanup+' 份附件没有收到云端删除确认。')+btn('重试清理临时附件','clean-files','clear'):'')+
       learningSummary(h)+practiceSummary(h.practice)+reviewSummary(h.review)+
       (h.recent.length?title('最近查证与行动')+h.recent.map(turnReceipt).join(''):''):'')+
      (snapshot.attention?.topic?title('这轮在聊')+note(snapshot.attention.topic):'')+
      (snapshot.attention?.stance?note('对方希望的方式 · '+snapshot.attention.stance):'')+
      (snapshot.concerns.length?title('留意的后续')+snapshot.concerns.map(r=>note(r.slot.slice(5)+' · '+date(r.due)+' 后再考虑问候')).join(''):'')+
      (snapshot.episodes.length?title('想起的经历')+snapshot.episodes.map(e=>note(date(e.at)+'　'+(e.role==='assistant'?'数字人说过':'你说过')+'「'+e.text+'」')).join(''):'')+
      (snapshot.traces.length?snapshot.traces.map(e=>
      `<div class="trace"><time>${fmt(e.at,true)}</time><em>${traceNames[e.kind]||'事件'}</em><span>${esc(e.label)}</span></div>`).join(''):
      `<div class="empty">${icon('pulse')}还没有新事件<span>发生过的事会留在这里</span></div>`)+
      title('最近的动作回执')+snapshot.actions.slice(-10).reverse().map(a=>`<div class="trace"><time>${fmt(a.at,true)}</time><em>${({speak:'发言',sing:'清唱',stop:'中止',gesture:'手势',gaze:'视线',lamp:'灯光',expression:'表情'})[a.kind]}</em><span>${({done:'完成',failed:'失败',interrupted:'中断',expired:'已过期',deferred:'等候播放',pending:'等待执行'})[a.status]}</span></div>`).join('')
  }


  else if(drawer==='history'){
    html=group(btn('开启新对话','new','new'),btn('查看过往','older','history'))+
      (snapshot.messages.length?historyHtml(snapshot.messages):note('这里会留下本轮对话。点击下方输入框和她打个招呼。'))
  }else if(drawer==='qwen'){
    html=qwenSetup()
  }else if(drawer==='performance'){
    const faces=group(btn('动漫数字人','anime','person',rigKind==='anime'?'active':''),btn('写实肖像','portrait','person',rigKind==='portrait'?'active':''))
    html=qwenControls()+title('DeepSeek 语音')+group(btn('海星 · 女声','voice-stella','headphones',selectedVoice==='stella'?'active':''),
      btn('暗潮 · 男声','voice-tide','headphones',selectedVoice==='tide'?'active':''))+
      title('播放与语气')+'<div class="motion-grid">'+[['close','轻柔'],['air','清亮'],['raw','原声']].map(([k,v])=>btn(v,'tone-'+k,null,voiceStyle===k?'active':'')).join('')+'</div>'+
      btn('听她打个招呼','demo','play','wide strong')+
      toggle('语气随心情变化','inflect',inflect)+
      '<div class="motion-grid">'+[['subtle','轻微起伏'],['natural','自然起伏'],['vivid','明显起伏']].map(([k,v])=>btn(v,'dynamics-'+k,null,dynamics===k?'active':'')).join('')+'</div>'+
      '<div class="tone-lab">'+['平静','欣喜','难过','惊讶','困惑','不耐烦','生气','亲近','慌张','害怕','担心','不安','好奇','疲倦'].map(m=>btn(m,'sample-'+m,'play')).join('')+'</div>'+
      title('听听语气')+
      '<div class="motion-grid">'+btn('陈述','inflection-tell','play')+btn('疑惑','inflection-ask','play')+btn('反问','inflection-echo','play')+'</div>'+
      group(btn('重读「明天」','inflection-when','play'),btn('重读「再去」','inflection-what','play'))+
      '<div class="motion-grid">'+btn('拖音','cadence-vowel','play')+btn('改口','cadence-rethink','play')+btn('转念','cadence-turn','play')+'</div>'+
      note(qwenVoice(selectedVoice)?'用同一句话实时合成不同语气，重音和停顿会略有变化。试听不写入对话。':'用同一段录音比较重读位置。试听不写入对话。')+
      toggle('播放数字人的声音','voice',audioOn)+
      toggle('思考短音、呼吸、哈欠与翻书等动作声','body-sounds',bodySounds)+
      note('等待较久时，数字人偶尔会轻声念出在意的词。最多每 45 秒额外请求一次 MAX，按量计费。')+
      toggle(nativeVoice?.selected()?'数字人 · 全双工通话':'连续语音对话','continuous',Boolean(continuous||nativeVoice?.active()))+
      toggle('留意轻声和呼气','softMic',softMic)+
      title('语音识别 · DeepSeek ASR')+
      '<select id="mic-choice" aria-label="语音输入设备"><option value="">系统默认麦克风</option></select>'+
      group(btn('测试麦克风与识别','mic-check','mic'),'<meter id="test-level" min="0" max="1" value="0" aria-label="麦克风输入电平"></meter>')+
      '<p class="note" id="mic-result" role="status">录下 4 秒声音交给 DeepSeek 转写，只显示识别结果，不写入对话。</p>'+
      title('一起唱')+
      toggle('优先使用歌声模型','studio-voice',studioVoice)+
      note('《月亮落进茶杯里》和《长街的灯》轻柔版由 SoulX-Singer 按谱演唱，音色参考龙安灵心。部分老歌使用 DiffSinger。其余曲目沿用原来的按谱处理。')+
      group(btn('试听《月亮落进茶杯里》','listen:moon','play'),btn('连唱版','listen:moon-air','play'))+
      group(btn('哼一段教她','hum-demo','mic'),btn('分享音频','hum-upload','music'))+
      note('报歌名和歌手即可点歌。'+(state().phone_on&&state().retain?'没学过的歌会用歌名和歌手查公开词谱，核对好才会带词唱一小段。':'打开手机和长期记忆后才会查找新词谱。')+'也可以只听哼唱。')+
      note('学习新歌会访问 LRCLIB 和公开曲谱库。保留的唱词、旋律与来源随个人数据保存在本机。')+
      note('清哼一段或用回形针发送单声部录音。也可以直接发送“简谱：1235 6532 1-”。想填词时，在下一行写“歌词：”和对应的字。她会自己决定唱不唱。')+
      note(nativeVoice?.selected()?'全双工沿用数字人的说话声音、情绪和停顿设置。':'连续听写在持续人声出现时打断朗读。原生全双工可从主页麦克风旁切换。')+
      title('实时形象')+faces+
      group(btn('立体数字人','human','cube',rigKind==='human'?'active':''),btn('全息投影','hologram','cube',rigKind==='hologram'?'active':''),btn('导入模型','rig','cube'))+
      (s.test_controls?title('试试这些动作')+`<div class="motion-grid">${[['smile','微笑'],['blink','眨眼'],['nod','点头'],['tilt','侧耳'],['shake','摇头'],['wave','挥手']].map(([k,v])=>btn(v,'pose-'+k)).join('')}</div>`+
      note('默认肖像会眨眼、呼吸，随心情和语音改变表情。点头和微笑可直接预览。挥手临时切换到立体形象。'):note('眨眼、视线和小动作随她的状态变化。'))
  }else if(drawer==='settings'&&mobileClient){
    html=title('我的手机')+note('已连接电脑上的数字人。通话、聊天和她的日常都在同一间画室。')+
      note(model.name+' · '+model.status+(model.reasoning_effort?' · '+model.reasoning_effort.toUpperCase():''))+
      note(snapshot.live?.configured?'千问 Audio 4.0 可用，开启麦克风后按通话时长计费。':'电脑尚未连接千问 Audio 4.0，可先打字或录音。')+
      toggle('朗读新的回应','voice',audioOn)+
      group(btn('声音与动作','performance','motion'),btn('行为轨迹','trace','pulse'))+
      group(btn('我的配对','mobile','phone'),btn('她的日常','day','room'))+
      pluginPanel(snapshot.harness?.plugins,snapshot.harness?.learning_modules)+
      note('密钥、备份和数据管理只在电脑上操作。')
  }else if(drawer==='settings'){
    html=title('DeepSeek V4.1 Flash')+note(`${model.name} · ${model.status}${model.latency?'　最近用时 '+model.latency+' 秒':''}`)+
      (model.reasoning_effort?note('对话与规划 · '+model.reasoning_effort.toUpperCase()+' 推理'):'')+
      (snapshot.harness?.sdk?note('DeepSeek Harness · '+snapshot.harness.sdk)+pluginPanel(snapshot.harness.plugins,snapshot.harness.learning_modules):'')+
      (snapshot.harness?.android_use?note('Android Use · '+(snapshot.harness.android_use.available?'可观察和操作公开页面':'当前无法操作')):'')+
      (model.retried?note('上次生成时'+model.retry_reason+'，已向同一模型再请求一次。'):'')+
      (model.error?note(model.error):'')+
      note('对话、相关记忆和主动提供的图片、录音由 DeepSeek 处理。选用龙安灵心时，待朗读的文字和语气指令会交给阿里云百炼。两家服务分别计费。')+
      group(btn('检查连接','check','refresh'),btn(model.configured?'临时换密钥':'连接密钥','credential','lock'))+
      group(btn('声音与动作','performance','motion'),btn('她的日常','day','phone'))+
      title('千问 4.0 原生全双工')+
      note((snapshot.live?.configured?'本次服务已配置按量连接。':'使用千问按量付费密钥。')+'千问 4.0 持续听写，按连接时长计费。数字人用原来的 DeepSeek MAX、记忆和声音回应。转写遵循「保留对话与长期记忆」开关。通话录音和全双工密钥不会写入本机磁盘。')+
      '<div class="live-login"><label for="native-voice-key">千问按量密钥</label><input id="native-voice-key" type="password" placeholder="'+(snapshot.live?.configured?'当前服务已设置，可在本页临时更换':'仅用于本页')+'" autocomplete="off" spellcheck="false"><button type="button" id="native-voice-save">在本页启用</button><p id="native-voice-key-status" role="status"></p></div>'+
      group(btn('我的手机','mobile','phone'),btn('数字人的专用手机','handset','phone'))+
      btn('记忆备份','recovery','archive','wide')+
      title('连接与权限')+
      (s.test_controls?toggle('允许数字人主动开口','initiative',s.initiative)+toggle('自主探索和创作','living_on',s.living_on):'')+
      toggle('允许联网阅读公开摘要','phone_on',s.phone_on)+
      note('自主阅读和构思会使用 DeepSeek 额度。允许后台运行时，页面关闭后也会继续。')+
      toggle('关掉页面也继续生活','background',s.background)+
      toggle('保留对话与长期记忆','retain',s.retain)+toggle('朗读新的回应','voice',audioOn)+
      toggle(nativeVoice?.selected()?'数字人 · 全双工通话':'连续语音（自动发送）','continuous',Boolean(continuous||nativeVoice?.active()))+
      note(nativeVoice?.selected()?'通话时双方都能开口。回到后台会自动挂断。':'录音模式下，连续听写会在停顿后自动发送。')+
      note('关闭记录会切换到临时对话。之前的记忆仍可供她参考，明确创建的约定会保留。')+
      title('数据管理')+note('记忆存放在本机 SQLite，未经加密。请勿在共享电脑中录入敏感信息。')+
      note('记忆检索　'+snapshot.retrieval)+group(btn('行为轨迹','trace','pulse'),btn('开启新对话','new','new'))+
      btn('清空个人数据','erase','delete','danger wide')
  }else if(drawer==='credential'){
    html=note('密钥只交给这台电脑上的数字人服务，用于连接 api.deepseek.com。本次输入仅在服务退出前有效。')+
      `<form id="auth-form" autocomplete="off"><label for="api-key">DeepSeek API Key</label><input id="api-key" type="password" autocomplete="new-password" required maxlength="256" minlength="12" placeholder="输入密钥"><button type="submit" class="chip strong">验证并连接</button></form>`
  }else if(drawer==='spaceConsent'){
    html=note('使用摄像头作背景。定位卡只在浏览器内识别，数字人的大脑仅收到卡片方位。不会把视频帧交给云端。退出实景或切换标签页即停止取景。')+
      group(btn('进入实景','start-space','camera','strong'),btn('暂不开启','back'))+
      title('可选的定位卡')+note('在另一块屏幕上展示或打印后剪开。座位卡放在画面下半部，移动关注卡可以引导她转头。')+
      '<a class="cards-link" target="_blank" rel="noopener" href="./cards.html"><img src="./card-14.svg" alt=""><img src="./card-27.svg" alt="">查看与打印定位卡 ↗</a>'
  }else if(drawer==='cameraConsent'){
    html=note('开启后浏览器会在本机检测动静方向。每隔约 8 秒将一帧缩小的画面发送给 DeepSeek 识别，会产生 API 费用。关闭摄像头或离开页面会停止采集。请先征得入镜者同意。')+
      group(btn('暂不开启','back'),btn('开启摄像头','start-camera','camera','strong'))
  }else if(drawer==='task'){
    html=`<form id="task-form"><label for="task-text">到时说什么</label>
      <input id="task-text" maxlength="140" required placeholder="例如，提醒我给花浇水" autocomplete="off">
      <label for="task-when">什么时候</label>
      <select id="task-when"><option value="10">10 秒后</option><option value="300">5 分钟后</option><option value="1800">半小时后</option>
      <option value="custom">自定义时间</option><option value="return">我下次回来时</option><option value="free">我结束专注时</option>
      <option value="rain">下次下雨时</option><option value="knock">下次有人敲门时</option></select>
      <input type="datetime-local" id="task-time" hidden aria-label="提醒时间">
      ${note('安静、专注或离开时，数字人会等你方便再提醒。')}
      <button type="submit" class="chip strong">记下约定</button></form>`
  }else if(['erase','forget','cancel','new'].includes(drawer)){
    const row=snapshot.memories.find(m=>m.id===pendingId)
    const warning=({erase:'将清空本机的对话、记忆、情绪、约定、手机草稿、行为记录和自动备份。清空后无法恢复。手动导出的文件不受影响。',
      forget:`要忘记「${row?.value}」吗？会删除对应记忆和直接包含该内容的对话，包含这段内容的手机草稿和旧自动备份也会清理。其他说法的独立记事与约定仍会保留。`,
      cancel:'取消后，这项约定不会再触发。',new:'结束这轮聊天。长期记忆、心境和约定会延续到下一轮。临时对话会被清除。'})[drawer]
    html=note(warning)+group(btn('返回','back'),btn('确认','confirm',null,drawer==='new'?'strong':'danger'))
  }
  const reviewOpen=drawer==='trace'&&body.querySelector('.review-rows[open]')
  const profileOpen=drawer==='mood'&&body.querySelector('.personality[open]')
  const expanded=drawer==='day'?[...body.querySelectorAll('details[open] a')].map(a=>a.href):[]
  if(rendered.get(body)!==html){
    const active=document.activeElement
    if(drawer==='day'&&body.contains(active)&&active.tagName==='SELECT'&&!s.phone.reading)return
    patch(body,html)
    if(reviewOpen)body.querySelector('.review-rows')?.setAttribute('open','')
    if(profileOpen)body.querySelector('.personality')?.setAttribute('open','')
    if(drawer==='day')resizeRoom()
    if(drawer==='performance')inputList().catch(()=>{})
  }
  if(expanded.length)for(const item of body.querySelectorAll('details a')){
    if(expanded.includes(item.href))item.closest('details').open=true
  }
  body.scrollTop=prior
  syncAndroid()
}

const channelLabels={search:'文字搜索',deep_search:'深度搜索',read_link:'链接阅读',fetch:'网页抓取',search_api:'独立检索',
  image_search:'以图搜图',deep_image_search:'深度搜图',ocr:'文字识别',layout_ocr:'版面识别',user_data:'文件阅读',
  text_recognition:'文字解析',rich_layout_recognition:'图文解析',file_removed:'已删除云端附件'}
function evidenceLinks(batch){
  const rows=(batch?.sources||[]).filter(r=>/^https?:\/\//i.test(r.url))
  if(!rows.length)return ''
  return `<details class="proof-links"><summary>查看出处 · ${rows.length}</summary>`+
    rows.map(r=>`<a target="_blank" rel="noopener noreferrer" href="${esc(r.url)}">${esc(r.title||r.url)}${icon('external')}</a>`).join('')+'</details>'
}
function reviewSummary(review){
  if(!review)return ''
  const {checked,flagged,semantic,status,last,active,recent}=review
  const cases=recent.map(row=>{
    const m=snapshot.messages.find(msg=>msg.id===row.reply&&msg.role==='assistant')
    return '<li><time>'+date(row.at)+'</time><b>'+esc(row.area+' · '+row.issue)+'</b>'+
      (m?'<p>'+esc(m.text.slice(0,80))+(m.text.length>80?'…':'')+'</p>':'')+'</li>'
  }).join('')
  const latest=last?note('最近对照 · '+last.area+' · '+last.state+'　'+last.reason):''
  const rules=active.map(r=>'<li><b>'+esc(r.area+' · 第 '+r.id+' 版')+'</b><p>'+esc(r.rule)+'</p></li>').join('')
  const counts=[[checked,'已筛查'],[semantic,'语境复核'],[flagged,'待留意']].map(
    ([value,label])=>'<div><dt>'+label+'</dt><dd>'+esc(value)+'</dd></div>').join('')
  return title('说话复盘')+'<section class="voice-review"><p class="review-state">'+esc(status)+'</p>'+
    '<dl>'+counts+'</dl>'+(review.local_only?note(review.local_only+' 条云端结果不完整，只保留本机筛查。'):'')+latest+(rules?'<ul>'+rules+'</ul>':'')+
    (cases?'<details class="review-rows"><summary>最近注意到的说法</summary><ul>'+cases+'</ul></details>':'')+
    '<small>只在空闲时回看。标记只供复核，不代表你不喜欢。</small></section>'
}
function practiceSummary(p){
  if(!p||!p.results&&!p.status)return ''
  const list=p.rows.map(r=>'<li><b>'+esc(r.title+' · '+r.stage)+'</b><p>'+esc(r.method)+'</p>'+
    '<small>'+esc('复验目标 · '+r.test+(r.verified?'　已复验 '+r.verified+' 次':''))+'</small></li>').join('')
  return title('日常里的尝试')+'<section class="voice-review">'+
    '<p class="review-state">'+esc(p.status||'近 30 天有 '+p.results+' 条可核对的结果')+'</p>'+
    (list?'<ul>'+list+'</ul>':'')+
    '<small>用后来的实际结果检验调整。播放成功只说明有声音，不代表你喜欢。</small></section>'
}
function learningSummary(h){
  const day=h.learning
  if(!day)return ''
  const cfg=day.active,focus=h.focus
  const last=h.recent?.find(t=>t.growth)
  const progress=last?.growth?.map(item=>{
    const count=item.tried?' · 已用 '+item.tried+' 次':''
    const feedback=item.verified?' · 有明确反馈 '+item.verified+' 次':''
    return note(item.title+' · '+item.stage+count+feedback)
  }).join('')
  const details=[cfg.pace?(cfg.pace<0?'说慢些':'说快些'):'',
    cfg.expression?(cfg.expression>0?'语气更鲜明':'语气更轻'):'',
    cfg.company?(cfg.company>0?'有空时边看边聊':'聊天时多看对方'):'',
    cfg.follow?(cfg.follow>0?'早点追问':'多等一会儿'):''].filter(Boolean)
  return (focus?title('最近一件事')+note([focus.domain,focus.form,focus.state,fmt(focus.at)].filter(Boolean).join(' · ')):'')+
    (h.attempt?note([fmt(h.attempt.at),h.attempt.area,h.attempt.result,h.attempt.version,
      h.attempt.due?'空闲时再核对':'',h.attempt.attempts>1?'核对 '+h.attempt.attempts+' 次':''].filter(Boolean).join(' · ')):'')+
    (h.after_rest?note('醒来后想看看自己的手机 · 尚未拿起'):'')+
    title('今天积累的经验')+note('交流 '+day.today+' 轮 · 播放确认 '+day.delivered+' 次 · 工具核对 '+day.observed+' 轮 · 明确反馈 '+day.feedback+' 次')+
    note('近两周参考 '+cfg.turns+' 轮，当前回看最近 '+cfg.window+' 条。'+(details.length?'正在尝试'+details.join('、')+'。':''))+
    (cfg.reasons?.length?note('近期留意 · '+cfg.reasons.join('、')):'')+
    (progress?title('相处中学到的事')+progress+note('回看近 60 天的交流。没回话、只播放或被打断，都不算认可。'):'')+
    (last?.comparison?note('阅读对照 · '+last.comparison):'')
}
function personalityPanel(person){
  if(!person)return ''
  const practiced=person.learning?.已验证??[]
  const changes=Object.keys(person.learning?.本轮??{})
  return `<details class="personality">
    <summary>平日的性格 <b>${esc(person.code)}</b></summary>
    <p>${esc(person.now)}</p>
    ${practiced.length?'<p>相处中留下的变化 · '+esc(practiced.join('、'))+'</p>':''}
    ${changes.length?'<p>这一次侧重 · '+esc(changes.join('、'))+'</p>':''}
    <small>角色偏好 · 数值越靠近中间，两种偏好越接近</small>
    ${person.preferences.map(({left,right,value})=>`<div class="preference">
      <span>${esc(left)}</span><i style="--at:${100*(1-value)}%"></i><span>${esc(right)}</span></div>`).join('')}
    <small>五大人格与诚实谦逊 · 角色设定值</small>
    ${Object.entries(person.facets).map(([group,items])=>`<p class="facet"><b>${esc(group)}</b>
      ${Object.entries(items).map(([k,v])=>`<span>${esc(k)} ${Math.round(v*100)}</span>`).join('')}</p>`).join('')}
  </details>`
}
function pluginPanel(plugins,learning){
  if(!Object.keys(plugins||{}).length&&!learning)return ''
  const uses={
    'dsh-memory-evolve':'合并反复收到的纠正，优先试改',
    'dsh-mnemon-source-skills':'逐项对照新旧说法，有退步就保留旧版',
    'dsh-world':'按问题里的关键词重排相关记忆',
    'dsh-rsi':'用后续反馈验证调整，记录保留或停用',
    'dsh-memory-persona-affect':'留意情绪和关系的变化',
    'dsh-emotion-engine':'估计心境的强弱与余韵',
    'dsh-remember':'读取当轮可用的记忆',
    'dsh-chain-shared':'筛选经历，排除已被更正的旧说法',
    'dsh-plugin-memory':'检索旧事与角色设定',
    gepa:'有多种可用方法时，依据换题结果筛选',
    fsrs:'按独立自测的结果安排下次复习',
    rapidfuzz:'比较原文的相似度，排除近似转载',
    'reme-memory':'整理线索，回到原文比较两处说法',
    'continuous-learning-v2':'从一次明确反馈里提炼可以改进的地方',
    claudeception:'把做对的方法放到新情境里再试'
  }
  function sectionRows(label,items){
    const priority=Object.keys(uses)
    const rows=Object.entries(items||{}).sort(([a],[b])=>priority.indexOf(a)-priority.indexOf(b))
    if(!rows.length)return ''
    return '<small>'+label+' · '+rows.length+'</small>'+rows.map(([name,v])=>
      `<p class="facet"><b>${esc(name)}</b><span>${esc(v)}</span>${uses[name]?'<em>'+uses[name]+'</em>':''}</p>`).join('')
  }
  const {cross,progress}=state().home?.study||{}
  const feedback=cross?.checked?`整理过 ${cross.checked} 篇，${cross.retry} 篇换了查法才找到另一处原文。`:
    progress?`已索引 ${progress.indexed} 条公开摘录，阅读自测过 ${progress.checked} 题。`:''
  return '<details class="personality extensions"><summary>记忆、情绪与自主学习</summary>'+
    (feedback?'<p>'+esc(feedback)+'</p>':'')+
    group(btn('学习进展','day:study','book'),btn('行为轨迹','trace','pulse'))+
    '<small>按需调用。临时对话不进入学习记录。</small>'+
    sectionRows('已安装的 Harness 扩展',plugins)+sectionRows('技能回测组件',learning?.components)+
    sectionRows('本地学习算法',learning?.algorithms)+
    sectionRows('中文适配技能 · 上游版本或修订号',learning?.skills)+'</details>'
}
function turnReceipt(batch){
  const label=[batch.engine||'数字人',batch.status,batch.steps?batch.steps+' 步':''].filter(Boolean).join(' · ')
  return `<div class="used-skills"><time>${fmt(batch.at)}</time><span>${esc(label)}
    ${batch.plugins?.length?'<small>扩展 · '+esc(batch.plugins.join('、'))+'</small>':''}
    ${batch.android_agent?'<small>Android Use · '+esc(batch.android_agent.state)+' · 已核对 '+batch.android_agent.verified.length+' 步</small>':''}
    ${batch.recall_check?`<small>${esc(batch.recall_check)}</small>`:''}
    ${batch.plugin_error?'<small>'+esc(batch.plugin_error)+'</small>':''}
    ${batch.titles.length?'<small>'+esc(batch.titles.join(' · '))+'</small>':''}
    ${batch.context?'<small>'+esc([batch.context.reason,'近期 '+batch.context.recent+' 条',batch.context.evidence?'原文 '+batch.context.evidence+' 条':'',batch.context.goals?'意图 '+batch.context.goals+' 项':''].filter(Boolean).join(' · '))+'</small>':''}
    ${batch.activity?'<small>'+esc([batch.activity.name,batch.activity.app,batch.activity.result,batch.activity.device].filter(Boolean).join(' · '))+'</small>':''}
    ${batch.adapted?.length?'<small>参考反馈 · '+esc(batch.adapted.join('、'))+'</small>':''}
    ${batch.wording_revision?'<small>口语提示 · 第 '+esc(batch.wording_revision)+' 版</small>':''}
    ${batch.practice?'<small>自写练习 · '+esc(batch.practice)+'</small>':''}
    ${batch.recovery?'<small>补充核对 · '+esc(batch.recovery)+'</small>':''}
    ${batch.error?'<small>'+esc(batch.error)+'</small>':''}
    ${batch.tools.map(t=>{
      const names=[...new Set(t.calls||[])].map(k=>channelLabels[k]||k)
      const outcome=t.error||t.result||(t.ok?'已核对':t.batch_ms!=null?'未取到':'核对中')
      return '<small>'+esc([names.join(' · ')||t.title,outcome,t.note].filter(Boolean).join('　'))+'</small>'
    }).join('')}${evidenceLinks(batch)}</span></div>`
}
function historyHtml(messages){
  return messages.map(m=>`<article class="history ${m.role}"><h3>${m.role==='user'?'你':'数字人'}　${date(m.at)}${m.source==='task'?' · 约定':m.source==='phone_draft'?' · 微信草稿':m.source==='phone_sent'?' · 微信已确认':m.source==='interrupted'?(m.text?' · 中断，约说到这里':' · 中断，未确认播出内容'):Object.hasOwn(songLabels,m.source)?' · '+({song_done:'清唱已播放',song_cut:'清唱中断',song_ready:'清唱准备中',song_wait:'歌词未播放',song_failed:'清唱未完成'})[m.source]:''}</h3><span data-speech="${m.id}">${esc(visibleMessage(m))}</span>${m.role==='user'?evidenceLinks(snapshot.harness?.recent?.find(v=>v.origin===m.id)):''}</article>`).join('')
}
function openDrawer(type){
  if(!snapshot)return toast('还在连接数字人服务')
  if(mobileClient&&['qwen','credential','handset','new','forget','cancel','erase','recovery'].includes(type))return toast('请在电脑上的画室操作')
  if(drawer==='mobile'&&type!=='mobile')pairedPhone.clear()
  if(drawer==='handset'&&type!=='handset')endPairView()
  if(drawer!==type){clearTimeout(toastTimer);$('toast').hidden=true}
  rendered.delete($('detail'))
  if(type!=='performance')releaseTest()
  if(drawer==='qwen'&&type!=='qwen')stopPreview()
  drawer=type
  $('drawer').dataset.kind=drawer
  $('drawer-title').textContent=dict[type]
  refreshDetail()
  if(!$('drawer').open)$('drawer').showModal()
  syncAndroid()
  $('detail').scrollTop=0
  if(type==='task')$('task-text').focus()
}
function close(){drawer='';$('drawer').close()}
function stopPreview(){
  if(!previewAudio)return
  previewAudio.pause()
  if(previewAudio.suspended?.readyState==='live')previewAudio.suspended.enabled=true
  previewAudio.removeAttribute('src')
  previewAudio=null
}
async function doAction(a){
  if(a==='mobile'||a.startsWith('mobile-'))return pairedPhone.run(a)
  if(/^q(?:select-|sample-|-)/.test(a))return handleVoiceAction(a)
  const s=state()
  if(a==='reconnect-android'){
    if(!s.phone?.android?.reconnect)return
    const status=await api('android/reconnect',{})
    toast(status.connected?'专用安卓已连接':status.error||status.label)
    return
  }
  if(a==='restart-android'){
    if(mobileClient||!s.phone?.android?.restart)return
    if(!confirm('重启数字人的专用安卓？当前应用会关闭，已安装的应用和已保存的数据会保留。'))return
    const status=await api('android/restart',{},'POST',undefined,{'X-DigitalHuman-Android':'restart'})
    toast(status.connected?'专用安卓已连接，正在核对画面':status.error||status.label)
    return
  }
  if(a==='clean-files'){
    const {remaining}=await api('document',undefined,'DELETE')
    toast(remaining?'还有文件未确认清理':'临时文件已清理')
    return
  }
  if(a==='mic-check')return micCheck()
  if(a==='handset'||a==='pair-phone'||a==='unpair-phone'){
    const ip=$('private-ip')?.value
    const epoch=++version
    clearTimeout(deviceTimer)
    if(a==='pair-phone'&&!ip)return toast('请选择与手机同网的地址')
    let next
    if(a==='pair-phone'){
      const current=await api('handset/pair?ip='+encodeURIComponent(ip),undefined,'POST',undefined,{'X-DigitalHuman-Device':'pair'})
      next={...current,networks:handset.networks}
    }else{
      if(a==='unpair-phone')await api('handset',undefined,'DELETE')
      next=await api('handset',undefined,'GET')
    }
    if(epoch!==version||!drawer)return
    handset=next
    openDrawer('handset')
    if(handset.image)checkPair(epoch)
    return
  }
  if(a==='recovery'||a==='make-copy'){
    const prev=drawer
    const result=await api('memory/vault',undefined,a==='recovery'?'GET':'POST')
    if(drawer!==prev||!drawer)return
    vault=result
    openDrawer('recovery')
    if(a==='make-copy')toast('新的恢复副本已写入并校验')
    return
  }
  if(a==='skills'){
    library??=await api('skills',undefined,'GET')
    openDrawer('skills')
    return
  }
  if(a==='hum-demo'||a==='hum-upload'){
    close()
    if(continuous)endConversation()
    if(a==='hum-demo')return mic(true)
    return $('document-file').click()
  }
  if(a.startsWith('desk:')){
    stopPreview()
    if(a==='desk:music')songbook=await api('music',undefined,'GET')
    chosenApp=a.slice(5)
    refreshDetail();$('detail').scrollTop=0
    return
  }
  if(a.startsWith('listen:')){
    const id=a.slice(7),stop=previewAudio?.songId===id
    if(continuous||voiceRecording||playing)return toast('等对话语音结束，再试听录音。')
    stopPreview()
    if(!stop){
      const sample=previewAudio=new Audio('/api/music/'+encodeURIComponent(id)+'?voice_id='+encodeURIComponent(selectedVoice)+'&singer='+(studioVoice?'studio':'voice'))
      sample.songId=id
      sample.onended=()=>{if(previewAudio===sample){previewAudio=null;refreshDetail()}}
      try{await sample.play()}catch(e){if(previewAudio===sample){stopPreview();toast('无法播放录音。'+e.message)}}
    }
    refreshDetail()
    return
  }
  if(a.startsWith('day:')||a.startsWith('peek:')){
    dayPage=a.split(':')[1]
    if(dayPage==='phone'&&!s.test_controls)chosenApp=''
    if(dayPage==='journal')return openDrawer('journal')
    if(drawer!=='day'){
      if(panelMobile.matches)showPanel(false)
      openDrawer('day')
    }else refreshDetail()
    $('detail').scrollTop=0
    return
  }
  if(a==='room-rain'){
    if(continuous||voiceRecording||playing)return toast('等语音结束再听雨声')
    if(s.world.rain.value!=='on')return toast('雨停了')
    await audioReady()
    playRain(audioContext,s.home.ajar)
    return
  }
  if(a.startsWith('tune:')){
    const work=s.home.works.find(w=>w.id===a.slice(5))
    if(!work?.tune?.length)return toast('这首曲子已不在作品页里')
    if(continuous||voiceRecording)return toast('先暂停语音输入，再试听旋律')
    if(playing)return toast('等她说完再试听旋律')
    await audioReady()
    playTune(audioContext,work.tune)
    return
  }
  if(a.startsWith('home:')){
    const action=a.slice(5)
    await api('home/action',{action})
    if(drawer==='day'&&dayPage!=='room'){
      dayPage='room';refreshDetail();$('detail').scrollTop=0
    }
    if(action==='self')toast('她在想接下来做什么')
    return
  }
  if(a.startsWith('wish:')){
    const [,platform,choice]=a.split(':')
    await api('home/wish',{platform,choice})
    return
  }
  if(a.startsWith('browse:')){
    chosenApp=a.slice(7)
    a='read-now'
  }
  if(a.startsWith('archive:')){
    chosenApp=a.slice(8);refreshDetail();$('detail').scrollTop=0
    return
  }
  if(a==='read-now'){
    if(!snapshot.model.configured)return openDrawer('credential')
    await api('phone/read',{topic:chosenTopic,app:chosenApp})
    $('detail').scrollTop=0
    return
  }
  if(a==='put-down'){await stopTurn();return}
  if(a.startsWith('inflection-')){
    if(!snapshot.model.configured)return openDrawer('credential')
    if(snapshot.phase!=='idle')return toast('等她说完再试听吧')
    const topic='我说的是明天再去。'
    const [text,word,color,expression,inquiry]={
      tell:['你今天就要走。','就要','','soft',''],
      ask:['你今天就要走？','就要','试探','puzzled','check'],
      echo:['你今天就要走？','今天','反问','puzzled','retort'],
      when:[topic,'明天','','soft',''],
      what:[topic,'再去','','soft','']
    }[a.slice(11)]
    await play(text,null,null,{name:'平静',expression,intensity:.72,color,inquiry,
      accent:text.indexOf(word),accent_width:word.length},true)
    return
  }
  if(a.startsWith('cadence-')){
    if(!snapshot.model.configured)return openDrawer('credential')
    if(snapshot.phase!=='idle')return toast('等她说完再试听吧')
    const [text,name,expression,draw,stress,color,rhythm,resume,after,seconds]={
      vowel:['就五分钟嘛，再陪我待一会儿。','亲近','warm','嘛','五分钟','轻声','先快后慢'],
      rethink:['我刚才有点生气……不对，是有点委屈。','生气','firm','气','委屈','不服','咬重','难过','不对',.2],
      turn:['我还以为，今天也见不到你了呢。','亲近','warm','为','今天','释然','先慢后快','欣喜','今天也',.27]
    }[a.slice(8)]
    const beat=after?{cut:text.indexOf(after),seconds,resume}:undefined
    await play(text,null,null,{name,expression,intensity:.85,color,rhythm,
      hold:text.indexOf(draw),accent:text.indexOf(stress),accent_width:stress.length,beat},true)
    return
  }
  if(a.startsWith('sample-')){
    if(!snapshot.model.configured)return openDrawer('credential')
    if(snapshot.phase!=='idle')return toast('等她说完再试听吧')
    const name=a.slice(7),expression=({'平静':'soft','欣喜':'joy','难过':'sad','惊讶':'surprise','困惑':'puzzled','不耐烦':'impatient','生气':'firm','亲近':'warm','慌张':'startle','害怕':'fear','担心':'concern','不安':'concern','好奇':'curious','疲倦':'rest'})[name]
    await play('原来你还记得啊。我以为你早就忘了。',null,null,{name,expression,intensity:.98,drowsiness:name==='疲倦'?1:0},true)
    return
  }
  if(a.startsWith('dynamics-')){
    dynamics=a.slice(9)
    localStorage.setItem('digitalhuman-dynamics',dynamics)
    inflect=true
    localStorage.setItem('digitalhuman-inflect','on')
    hush()
    return refreshDetail()
  }
  if(a.startsWith('tone-')){
    voiceStyle=a.slice(5)
    localStorage.setItem('digitalhuman-voice-style',voiceStyle)
    hush()
    return refreshDetail()
  }
  if(a.startsWith('voice-')){
    if(playing?.actionId)return toast('等数字人说完再换声音')
    chooseVoice(a.slice(6))
    return refreshDetail()
  }
  if(a.startsWith('pose-')){
    close()
    if(!rigActive&&fullBody(a.slice(5)))await avatar('human',false)
    perform({kind:'gaze',args:{yaw:0,pitch:0,target:'user'}})
    perform({kind:'gesture',args:{name:a.slice(5)}})
    return
  }
  if(dict[a])return openDrawer(a)
  switch(a){
    case 'older':{
      let {messages}=await api('history',undefined,'GET')
      patch($('detail'),btn('本轮对话','history','left')+note('最近 100 条已记录的对话')+historyHtml(messages))
      return
    }
    case 'write':await api('journal');return
    case 'space':if(space.active){space.stop();close();return}return openDrawer('spaceConsent')
    case 'start-space':
      close()
      stopCamera()
      if(rigActive)await avatar('anime',false)
      return space.start()
    case 'camera':close();return cameraToggle()
    case 'image':close();$('image-file').click();return
    case 'anime':case 'hologram':case 'human':case 'portrait':await avatar(a);close();return
    case 'start-camera':close();return cameraToggle(true)
    case 'rig':$('rig-file').click();return
    case 'demo':{
      await audioReady()
      if(!snapshot.model.configured)return openDrawer('credential')
      close()
      setAudio(true)
      await play('嗨，我是数字人。嗯……你听我这样说话，声音会不会有点轻？',null,{kind:'gesture',args:{name:rigActive?'wave':'smile'}})
      return
    }
    case 'check':snapshot.model=await api('model/check');refreshDetail();return
    case 'back':close();return
    case 'confirm':
      if(drawer==='erase'){hush(); await api('personal?confirm=DELETE',undefined,'DELETE');cursor=0;dismissMedia()}
      if(drawer==='new'){hush();await api('session');dismissMedia()}
      if(drawer==='forget')await api('memories/'+pendingId,undefined,'DELETE')
      if(drawer==='cancel')await api('tasks/'+pendingId,undefined,'DELETE')
      close();return
    case 'rain':await observe('rain',s.world.rain.value==='on'?'off':'on');break
    case 'lamp':await observe('light',s.world.light.value==='bright'?'dim':'bright');break
    case 'presence':await observe('presence',s.presence==='here'?'away':'here','control');break
    case 'knock':await observe('knock','door');break
    case 'noise':await observe('noise',state().world.noise?.value==='loud'?'calm':'loud');break
    case 'busy':await observe('busy',s.busy?'off':'on','control');break
    case 'object':await api('observe',{kind:'object',entity:'tea',value:'茶杯',position:[-.64,.8,.64]});break
  }
  close()
}
async function taskAdd(){
  let text=$('task-text').value.trim(), val=$('task-when').value
  if(!text)return
  let params=val in triggers?{when:val}:{after:Number(val)}
  if(val==='custom'){
    const seconds=Math.round((Number(new Date($('task-time').value))-Date.now())/1000)
    if(!seconds||seconds<1||seconds>365*86400)return toast('请选择一年内的未来时间')
    params.after=seconds
  }
  await api('tasks',{text,...params})
  close();tab('tasks');showPanel(true)
}


function refreshAudio(){
  const live=nativeVoice?.active(),audible=live?!nativeVoice.muted():audioOn
  glyph($('audio'),audible?'sound':'mute')
  $('audio').title=live?(audible?'静音通话扬声器':'恢复通话声音'):audioOn?'关闭声音':'开启声音'
  $('audio').setAttribute('aria-label',$('audio').title)
  $('audio').classList.toggle('active',audible)
}
let warmedVoice=null
function voiceCapability(){
  if(socket?.readyState===WebSocket.OPEN){
    socket.send(bodySounds&&soundEnabled()&&!document.hidden?'thought-on':'thought-off')
    socket.send(document.hidden?'voice-off':!soundEnabled()?'captions-ready':
      audioContext?.state==='running'?'voice-ready:'+selectedVoice:'voice-off')
  }
}
document.addEventListener('visibilitychange',voiceCapability)
function warmVoice(){
  if(!qwenVoice(selectedVoice)&&!document.hidden&&audioOn&&inflect&&snapshot?.model?.configured&&warmedVoice!==selectedVoice){
    warmedVoice=selectedVoice
    api('voice/prepare?voice_id='+selectedVoice).catch(()=>{warmedVoice=null})
  }
}
function audioReady(){
  warmVoice()
  if(!audioContext){
    const Context=window.AudioContext||window.webkitAudioContext
    if(!Context)return Promise.reject(Error('当前浏览器不支持实时音频，可以继续打字。请用支持 Web Audio 的系统浏览器打开。'))
    audioContext=new Context({latencyHint:'interactive'})
    audioContext.addEventListener('statechange',voiceCapability)
    speaker=audioContext.createGain()
    speaker.connect(audioContext.destination)
  }
  const ready=audioContext.resume()
  if(soundEnabled()&&bodySounds)respiration.prepare(audioContext,bodyVoice(),selectedVoice==='lingxin')
  return ready.then(()=>{voiceCapability()})
}
// The saved setting survives a reload but the AudioContext does not. Resume
// on a genuine interaction, even if the visitor never submits a message.
function restoreSound(event){
  if(!event.isTrusted||event.repeat||!audioOn||document.hidden||audioContext?.state==='running')return
  if(event.target.closest?.('#audio,#s-voice'))return
  audioReady().catch(()=>{})
}
document.addEventListener('pointerup',restoreSound,{capture:true,passive:true})
document.addEventListener('keydown',restoreSound,true)
function setAudio(on){
  if(on&&qwenVoice(selectedVoice)&&!snapshot?.qwen?.configured)return openDrawer('qwen')
  audioOn=on
  voiceCapability()
  localStorage.setItem('digitalhuman-cloud-audio',on?'on':'off')
  refreshAudio()
  if(!on)hush()
  else audioReady().catch(()=>toast('浏览器没有允许声音播放'))
}
// Keep a short, already scheduled vocal lead audible only while the answer
// is buffering. An answer never waits for a second network or playback turn.
let trailingVoice=null
function endTrailingVoice(start){
  const lead=trailingVoice
  if(!lead)return
  trailingVoice=null
  if(!start){lead.abort();return}
  const now=audioContext.currentTime
  const gain=lead.level.gain
  gain.cancelScheduledValues(now)
  gain.setValueAtTime(gain.value,now)
  gain.linearRampToValueAtTime(0,Math.min(start,now+.075))
  setTimeout(()=>lead.abort(),95)
}
function hush(allowLead=false){
  thinkingSounds.stop()
  endTrailingVoice()
  if(allowLead&&playing?.level&&playing.started){trailingVoice=playing;playing=null}
  nativeVoice?.phrase(!!trailingVoice)
  roomNoise.stop()
  if(!allowLead||!respiration.leading)respiration.stop()
  stopPreview()
  silenceTune()
  continuous?.node.port.postMessage({output:!!respiration.active||!!trailingVoice})
  playbackNo++
  if(playing){playing.abort();perform({kind:'stop',args:{}})}
  playing=null;voicePending=false
  amplitude(0)
  $('caption').classList.remove('playing')
  if(snapshot)caption()
}
async function play(text,actionId,gesture,delivery=snapshot.emotion,sample=false,singing=false,murmur=false,handover=false){
  if(nativeVoice?.active()&&sample)return 'interrupted'
  hush(!sample&&!murmur&&!singing&&!continuous?.batch)
  if(continuous?.batch)return 'interrupted'
  const id=playbackNo,controller=new AbortController()
  controller.actionId=actionId
  controller.ends=[]
  controller.singing=singing
  if(murmur)controller.murmur=text
  controller.handover=handover
  voicePending=true
  playing=controller
  if(actionId&&!singing&&!sample&&!murmur){
    controller.characters=Array.from(text)
    controller.visible=0
    controller.line=''
    speakingText={actionId,message:snapshot.actions.find(a=>a.id===actionId)?.args.message,line:''}
    caption()
  }
  $('interrupt').hidden=false
  try{
    await audioReady()
    if(id!==playbackNo)return 'interrupted'
    const request={text:text.slice(0,420),preview:sample,murmur,performance:singing?actionId:undefined,singer:studioVoice?'studio':'voice',mood:inflect||sample?delivery.name:'平静',voice_id:selectedVoice,
      speech_action:!sample&&!singing&&!murmur?actionId:undefined,cues:true,timing:!singing&&!murmur,rests:delivery.rests||[],schedule_pause:true,color:delivery.color||'',rhythm:delivery.rhythm||'',beat:inflect||sample?delivery.beat:undefined,accent:delivery.accent??-1,accent_width:delivery.accent_width||0,hold:delivery.hold??-1,
      blend:delivery.blend||{},nuance:delivery.nuance||{},reserved:delivery.reserved||0,strength:Math.min(1.3,strengths[dynamics]*(delivery.expression_gain||1)),
      pace:inflect?(delivery.pace||1):1,drowsiness:inflect||sample?(delivery.drowsiness||0):0,settle:delivery.settle||'',
      intensity:inflect||sample?delivery.intensity:0,mixed:delivery.coexisting?.[0]==='欣喜'&&delivery.coexisting.length>1}
    if(murmur&&!handover){
      controller.level=audioContext.createGain()
      controller.level.connect(speaker)
    }
    const characters=controller.characters||Array.from(request.text)
    await streamVoice(audioContext,request,controller.signal,time=>{
      endTrailingVoice(time)
      respiration.stop()
      controller.started=time
      nativeVoice?.phrase(true)
      voicePending=false
      $('caption').classList.add('playing')
      if(singing||murmur)caption()
      continuous?.node.port.postMessage({output:true})
      if(sample)perform({kind:'expression',args:delivery})
      perform({kind:'voicing',args:delivery})
      if(gesture)perform(gesture)
    },(level,round,wide,through,hz,at)=>{
      if(id!==playbackNo)return
      amplitude(level,round,wide,{characters,ends:controller.ends,started:controller.started,
        until:through,at,hz,level})
      if(!controller.characters)return
      const line=speechLine(controller,audioContext,through)
      if(line===controller.line)return
      controller.line=line
      showWords(line)
    },voiceStyle,controller.level||speaker,cue=>{
      if(id!==playbackNo||controller.signal.aborted)return
      if(cue.kind==='tail'){
        controller.endAt=cue.at
      }else if(cue.kind==='boundary'){
        controller.ends.push(cue)
      }else if(cue.kind==='accent'){
        perform({kind:'accent',args:{}})
      }else if(cue.kind==='verse'){
        controller.verse=cue
        caption()
      }else if(cue.kind==='pause'){
        controller.pauseAt=cue.at
        controller.gap=cue.seconds
        if(cue.seconds>=.55)continuous?.node.port.postMessage({output:false})
        perform({kind:'hesitate',args:cue})
        if(cue.seconds>1.15&&delivery.drowsiness>.57&&!sample)void respiration.play('light',{gain:.7})
      }else if(cue.kind==='resume'){
        respiration.stop()
        controller.pauseAt=null
        continuous?.node.port.postMessage({output:true})
        controller.resumed=cue.at
        const inflection=cue.mood!==delivery.name?{color:'',nuance:{}}:{}
        perform({kind:'voicing',args:{...delivery,...inflection,name:cue.mood,expression:cue.expression||delivery.expression}})
        caption()
      }
    },respiration.beforeVoice)
    if(id===playbackNo&&controller.characters&&!controller.taken)speakingText.line=text
    return controller.taken?null:id===playbackNo||controller===trailingVoice?'done':'interrupted'
  }catch(error){
    if(controller.taken)return null
    if(id!==playbackNo || error.name==='AbortError')return 'interrupted'
    throw error
  }finally{
    controller.level?.disconnect()
    if(trailingVoice===controller){
      trailingVoice=null
      nativeVoice?.phrase(false)
      continuous?.node.port.postMessage({output:false})
    }
    if(id===playbackNo){
      endTrailingVoice()
      continuous?.node.port.postMessage({output:false})
      playing=null;voicePending=false;amplitude(0)
      nativeVoice?.phrase(false)
      perform({kind:'voicing',args:{}})
      if(sample)updateScene(snapshot)
      $('caption').classList.remove('playing')
      caption()
    }
  }
}
function takeFloor(at){
  const playback=playbackPosition(playing,audioContext,at)
  if(playback)playing.taken=true
  hush()
  return playback?'&'+new URLSearchParams(playback):''
}
async function stopTurn(){
  continuous?.cancel()
  await api('stop?'+takeFloor().slice(1))
}
// Refresh a single frame for both views. Stop the instant neither is visible.
function androidViews(){
  if(document.hidden||!connected||!snapshot?.state?.phone?.android?.connected)return []
  const visible=mobileClient&&$('drawer').open?$('drawer'):document
  return [...visible.querySelectorAll('[data-android]')].filter(img=>img.parentElement.getClientRects().length>0)
}
function setAndroidFrame(url,page=0,measured=null){
  const old=androidUrl
  if(old&&old!==url){
    if(url)setTimeout(()=>URL.revokeObjectURL(old),600)
    else URL.revokeObjectURL(old)
  }
  androidUrl=url
  if(!url){frameId=-1;clearReading()}
  for(const label of document.querySelectorAll('.avd-status'))label.toggleAttribute('data-frame',!!url)
  const images=document.querySelectorAll('[data-android]')
  if(url&&old!==url){
    if(presentFrame(images,url,page,measured)&&snapshot?.state.phone?.screen?.on_device)roomNoise.swipe(snapshot.emotion)
    return
  }
  for(const img of images){
    if(url){if(img.src!==url)img.src=url}
    else{img.removeAttribute('src');delete img.dataset.page}
    img.hidden=!url
  }
}
function syncAndroid(){
  if(!androidViews().length){
    frameRequest?.abort()
    clearTimeout(androidTimer);androidTimer=null
    if(androidUrl)setAndroidFrame(null)
    return
  }
  if(androidUrl)setAndroidFrame(androidUrl)
  if(!frameRequest&&!androidTimer)readAndroidFrame()
}
async function readAndroidFrame(){
  androidTimer=null
  if(!androidViews().length){syncAndroid();return}
  const req=frameRequest=new AbortController()
  const timeout=setTimeout(()=>req.abort(),10000)
  try{
    const res=await fetch('/api/android/frame?live=true&after='+frameId,{cache:'no-store',signal:req.signal,priority:mobileClient?'low':'auto'})
    if(res.status===304)return
    const blob=res.status===200&&['image/png','image/jpeg'].includes(res.headers.get('Content-Type'))?await res.blob():null
    if(req.signal.aborted)return
    if(!blob||!androidViews().length){setAndroidFrame(null);return}
    const url=URL.createObjectURL(blob)
    const probe=new Image()
    probe.src=url
    try{await probe.decode()}catch{URL.revokeObjectURL(url);setAndroidFrame(null);return}
    if(req.signal.aborted||!androidViews().length){URL.revokeObjectURL(url);return}
    setAndroidFrame(url,Number(res.headers.get('X-Reading-Page')||0),{
      previous:Number(res.headers.get('X-Reading-From')||0),delta:Number(res.headers.get('X-Reading-Shift')||0)})
    frameId=Number(res.headers.get('X-Frame-Id')||-1)
  }catch{if(!req.signal.aborted||frameRequest===req)setAndroidFrame(null)}
  finally{
    clearTimeout(timeout)
    frameRequest=null
    const a=snapshot?.state?.phone?.android
    const delay=a?.live_preview?(a.step||['home','changing','ready','public','discussion','preview','no_replies'].includes(a.state)?175:510):androidUrl?500:1000
    // Preserve live frames in the phone drawer. A 90 px preview behind
    // a call shouldn't download full screenshots at several frames per second.
    const preview=mobileClient&&!$('drawer').open
    const gap=preview?Math.max(delay,nativeVoice?.active()||playing?1600:750):delay
    if(androidViews().length)androidTimer=setTimeout(readAndroidFrame,req.signal.aborted?120:gap)
    else if(androidUrl)setAndroidFrame(null)
  }
}
document.addEventListener('visibilitychange',syncAndroid)
$('drawer').addEventListener('close',()=>{pairedPhone.clear();syncAndroid()})
function mediaText(text){$('attachment').hidden=false;$('media-text').textContent=text}
function dismissMedia(){
  sharedFile=null
  $('file-settings').hidden=true
  if($('preview').src.startsWith('blob:'))URL.revokeObjectURL($('preview').src)
  $('preview').hidden=true
  $('preview').removeAttribute('src')
  $('attachment').hidden=true
}
async function vision(file,live=false,gen=captureGeneration){
  if(!file)return
  if(file.size>8*1024*1024)return toast('图片请控制在 8 MB 内')
  if(!live){
    if(!snapshot.model.configured)return openDrawer('credential')
    dismissMedia()
    $('preview').src=URL.createObjectURL(file)
    $('preview').hidden=false
    mediaText('正在看这张图…')
  }
  const form=new FormData()
  form.append('file',file,live?'frame.jpg':'image')
  const data=await api('vision'+(live?'?camera=true':''),form)
  if(live){
    if(cameraStream&&captureGeneration===gen)$('camera-label').textContent=data.summary
    return
  }
  mediaText(data.summary+' · 已给数字人看过')
  $('input').focus()
}
function stopCamera(){
  unwatch?.();unwatch=null
  if(cameraStream)fetch('/api/vision/camera',{method:'DELETE',keepalive:true}).catch(()=>{})
  captureGeneration++
  clearTimeout(cameraTimer)
  cameraStream?.getTracks().forEach(t=>t.stop())
  cameraStream=null
  $('camera').srcObject=null
  $('camera-monitor').hidden=true
  $('camera-toggle').classList.remove('active')
  $('camera-toggle').title='开启摄像头'
}
async function cameraToggle(consent=false){
  if(cameraStream)return stopCamera()
  if(!snapshot.model.configured)return openDrawer('credential')
  if(consent!==true)return openDrawer('cameraConsent')
  space.stop()
  try{
    const gen=++captureGeneration
    const stream=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:640},height:{ideal:480},facingMode:'user'},audio:false})
    if(gen!==captureGeneration||document.hidden){stream.getTracks().forEach(t=>t.stop());return}
    cameraStream=stream
    stream.getVideoTracks()[0].onended=()=>{if(gen===captureGeneration)stopCamera()}
    const video=$('camera')
    video.srcObject=cameraStream
    $('camera-monitor').hidden=false
    $('camera-toggle').classList.add('active')
    $('camera-toggle').title='关闭摄像头'
    await video.play()
    if(gen!==captureGeneration||document.hidden)return
    unwatch=watchMovement(video,dir=>{
      if(connected&&snapshot.phase==='idle'&&gen===captureGeneration)
        observe('motion',dir,'camera').catch(err=>toast(err.message))
    })
    const c=document.createElement('canvas')
    c.width=480;c.height=Math.round(video.videoHeight/video.videoWidth*480)
    async function check(){
      if(!cameraStream||gen!==captureGeneration)return
      if(!document.hidden){
        c.getContext('2d').drawImage(video,0,0,c.width,c.height)
        const blob=await new Promise(resolve=>c.toBlob(resolve,'image/jpeg',.8))
        if(gen!==captureGeneration)return
        try{await vision(blob,true,gen)}
        catch(e){if(gen===captureGeneration){stopCamera();toast(e.message)}return}
      }
      if(gen===captureGeneration)cameraTimer=setTimeout(check,8000)
    }
    check()
  }catch(e){stopCamera();toast('无法打开摄像头，请检查设备和浏览器权限。')}
}

let micId=localStorage.getItem('digitalhuman-mic')||'',testingMic=null
function micOptions(){
  return {audio:{echoCancellation:true,noiseSuppression:!softMic,autoGainControl:true,channelCount:{ideal:1},
                 ...(micId?{deviceId:{exact:micId}}:{})}}
}
async function inputList(){
  const el=$('mic-choice')
  if(!el||!navigator.mediaDevices?.enumerateDevices)return
  const devices=(await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==='audioinput'&&d.deviceId&&d.deviceId!=='default')
  if(!$('mic-choice')||el!==$('mic-choice'))return
  el.replaceChildren(new Option('系统默认麦克风',''))
  devices.forEach((device,i)=>el.add(new Option(device.label||'麦克风 '+(i+1),device.deviceId)))
  if(micId&&!devices.some(d=>d.deviceId===micId))el.add(new Option('之前的麦克风未就绪',micId))
  el.value=micId
}
function releaseTest(){
  if(!testingMic)return
  testingMic.abort()
  testingMic=null
}
async function micCheck(){
  if(testingMic){releaseTest();return}
  if(continuous||nativeVoice?.active()||voiceRecording||playing)return toast('请等语音播完，并先暂停通话或连续听写。')
  if(!snapshot.model.configured)return openDrawer('credential')
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)return toast('请用本机的 Chrome 或 Edge 打开。')
  const controller=testingMic=new AbortController(),signal=controller.signal
  const label=$('mic-result'),meter=$('test-level')
  label.textContent='正在打开麦克风…'
  let stream,src,analyser,raf
  try{
    await audioReady()
    stream=await navigator.mediaDevices.getUserMedia(micOptions())
    signal.throwIfAborted()
    inputList().catch(()=>{})
    src=audioContext.createMediaStreamSource(stream)
    analyser=audioContext.createAnalyser()
    src.connect(analyser)
    const wave=new Float32Array(analyser.fftSize)
    function level(){
      analyser.getFloatTimeDomainData(wave)
      let sum=0
      for(const v of wave)sum+=v*v
      meter.value=Math.min(1,18*Math.sqrt(sum/wave.length))
      raf=requestAnimationFrame(level)
    }
    level()
    const rec=new MediaRecorder(stream)
    label.textContent='请说一句话，正在录音 4 秒…'
    const blob=await new Promise((resolve,reject)=>{
      const chunks=[]
      const stop=()=>{if(rec.state!=='inactive')rec.stop()}
      const timer=setTimeout(stop,4000)
      rec.ondataavailable=e=>chunks.push(e.data)
      rec.onerror=()=>{clearTimeout(timer);reject(Error('录音中断，请检查输入设备。'))}
      rec.onstop=()=>{clearTimeout(timer);resolve(new Blob(chunks,{type:rec.mimeType}))}
      signal.addEventListener('abort',stop,{once:true})
      rec.start()
    })
    signal.throwIfAborted()
    stream.getTracks().forEach(t=>t.stop())
    cancelAnimationFrame(raf)
    label.textContent='等待 DeepSeek 识别…'
    const data=await recognize(blob,'review',undefined,signal)
    signal.throwIfAborted()
    label.textContent=data.text?'听到「'+data.text+'」':data.kind==='silent'?'没收到声音，请检查输入设备或静音开关。':'听见声音但没有清晰的词，请靠近一点再试。'
  }catch(error){
    label.textContent=signal.aborted?'已取消录音测试。':error.name==='NotAllowedError'?'没有麦克风权限。请在浏览器的网站设置中允许麦克风。':
      error.name==='OverconstrainedError'?'之前的设备不在，请改选系统默认麦克风。':error.message
  }finally{
    cancelAnimationFrame(raf);meter.value=0
    src?.disconnect();analyser?.disconnect()
    stream?.getTracks().forEach(t=>t.stop())
    if(testingMic===controller)testingMic=null
  }
}

const releaseTurn=turn=>api('floor?active=false'+(turn==null?'':'&turn='+turn)).catch(()=>{})
async function recognize(file,mode,turn,signal,part=0,group=part){
  let result={kind:'silent'}
  if(file?.size){
    const form=new FormData()
    form.append('file',file,mode==='review'?'speech.webm':'turn.wav')
    result=await api('listen?mode='+mode+(turn==null?'':'&turn='+turn)+'&part='+part+'&group='+group,form,'POST',signal)
  }
  return result
}
async function listen(file,mode,turn,valid){
  const result=await recognize(file,mode,turn)
  if(!valid())return
  if(result.kind==='speech')return result.text
  await api('hearing',{kind:result.kind,mode,turn})
}
function endRecord(cancel=false){
  if(cancel){micGeneration++;if(micStream)releaseTurn()}
  if(recorder?.state==='recording')recorder.stop()
  clearTimeout(recordedUntil)
  micStream?.getTracks().forEach(t=>t.stop())
  if(voiceRecording)attend(0)
  micStream=null;voiceRecording=false
  glyph($('mic'),'mic');$('mic').title='录制语音'
  $('mic').classList.remove('listening')
}
async function mic(melodyMode=false){
  if(continuous){endConversation();return}
  if(voiceRecording){endRecord();return}
  if(!snapshot.model.configured)return openDrawer('credential')
  if(!navigator.mediaDevices||!window.MediaRecorder)return toast('浏览器不支持录音，请使用本机浏览器打开页面。')
  await stopTurn()
  try{
    const learning=melodyMode===true||snapshot?.listening_melody
    const generation=++micGeneration
    const valid=()=>generation===micGeneration&&!document.hidden
    const stream=await navigator.mediaDevices.getUserMedia(micOptions())
    if(!valid()){stream.getTracks().forEach(t=>t.stop());return}
    micStream=stream
    const {turn}=await api('floor?active=true'+takeFloor())
    if(!valid()){releaseTurn(turn);return}
    const chunks=[]
    recorder=new MediaRecorder(micStream)
    recorder.ondataavailable=e=>{if(e.data.size>0)chunks.push(e.data)}
    recorder.onstop=async ()=>{
      if(!valid()){releaseTurn(turn);return}
      mediaText('正在听这段声音…')
      try{
        const file=chunks.length?new Blob(chunks,{type:chunks[0].type}):null
        if(learning&&file){
          offerFile(new File([file],'旋律示范.webm',{type:file.type}))
          return
        }
        const words=await listen(file,'review',turn,valid)
        if(!valid())return
        if(!words){dismissMedia();return}
        $('input').value=($('input').value+words).slice(0,1200)
        $('input').dataset.source='speech'
        mediaText('已转为文字，确认后发送')
        fitInput()
        $('input').focus()
      }catch(e){if(valid()){dismissMedia();toast(e.message)}}finally{releaseTurn(turn)}
    }
    recorder.start()
    voiceRecording=true
    attend(39)
    glyph($('mic'),'stop')
    $('mic').classList.add('listening')
    $('mic').title='停止录音'
    mediaText(learning?'在听你哼，点麦克风结束，再确认发送':'正在听，点麦克风结束录音')
    recordedUntil=setTimeout(()=>endRecord(),38000)
  }catch(e){endRecord(true);toast('无法录音，请检查麦克风和浏览器授权。')}
}


const autoHeight=CSS.supports('field-sizing','content')
function fitInput(){
  if(autoHeight)return
  const box=$('input')
  box.style.height='auto'
  box.style.height=box.scrollHeight+'px'
}
async function send(){
  if(voiceRecording){endRecord();return}
  if($('send').disabled)return
  const field=$('input')
  const file=sharedFile
  const mode=$('file-mode').value
  const original=field.value.trim()
  const text=original||(file?(mode==='melody'?'我哼了一段，想听你跟着试试。':mode.endsWith('image_search')?'能查到这张图的出处吗？':
    ['ocr','layout'].includes(mode)?'这份材料上写了什么？':'这份资料讲了些什么？'):'')
  if(!text){
    field.focus()
    return
  }
  if(!connected)return toast('正在连接数字人服务，文字已保留')
  // The brain emits an explicit stop when a real turn supersedes speech.
  // A flurry of punctuation may arrive while she is finishing her own sentence.
  continuous?.cancel()
  if(!playing||snapshot.phase!=='speaking')hush()
  attend(0)
  const modality=field.dataset.source||'text'
  field.value='';field.dataset.source='text';fitInput()
  try{
    // Unlock on the user gesture. Whether this is an invitation to sing can depend
    // on an earlier turn, so only the agent's sing action decides what plays.
    if(audioOn||localStorage.getItem('digitalhuman-cloud-audio')===null){
      audioReady().catch(()=>{})
    }
    if(file){
      const data=new FormData()
      data.append('file',file)
      data.append('mode',mode)
      data.append('text',text)
      data.append('id',crypto.randomUUID())
      $('send').disabled=true
      if(mode==='melody'){
        const result=await api('music/learn',data)
        if(result.accepted){
          songbook=null
          toast('她听到了 '+result.notes+' 个音 · '+result.seconds+' 秒')
        }
      }else await api('document',data)
    }else await api('say',{text,modality,playback:playbackPosition(playing,audioContext)})
    if(file===sharedFile)dismissMedia()
  }catch(e){
    if(!field.value)field.value=original
    toast(e.message)
  }finally{if(file)$('send').disabled=false}
}
const handle=fn=>async event=>{try{await fn(event)}catch(e){console.error(e);toast(e.message||'执行失败')}}
document.querySelectorAll('[data-icon]').forEach(el=>glyph(el,el.dataset.icon))
document.addEventListener('click',handle(async e=>{
  const b=e.target.closest('button')
  if(!b)return
  if(b.id==='day'){dayPage='phone';chosenApp=state().test_controls?'bili':''}
  if(b.dataset.open)openDrawer(b.dataset.open)
  if(b.dataset.tab)tab(b.dataset.tab)
  if(b.dataset.forget){pendingId=+b.dataset.forget;openDrawer('forget')}
  if(b.dataset.cancel){pendingId=+b.dataset.cancel;openDrawer('cancel')}
  if(b.dataset.do)await doAction(b.dataset.do)
}))
$('detail').addEventListener('change',handle(async e=>{
  if(e.target.id==='phone-app'){chosenApp=e.target.value;return}
  if(e.target.id==='phone-topic'){chosenTopic=e.target.value;return}
  const key=e.target.dataset.setting
  if(e.target.id==='mic-choice'){
    micId=e.target.value;localStorage.setItem('digitalhuman-mic',micId)
    releaseTest()
    if(continuous){endConversation();await startConversation()}
    return
  }
  if(key==='softMic'){
    softMic=e.target.checked
    localStorage.setItem('digitalhuman-soft-mic',softMic?'on':'off')
    if(continuous){endConversation();await startConversation()}
    return
  }
  if(key==='continuous'){
    if(nativeVoice?.selected()){
      if(e.target.checked){close();await nativeVoice.start()}else nativeVoice.stop()
      return
    }
    if(e.target.checked){try{await startConversation()}catch(e){endConversation();e.target.checked=false;toast('连续语音未启动，请检查权限。'+e.message)}}
    else endConversation()
    return
  }
  if(key==='studio-voice'){
    studioVoice=e.target.checked
    localStorage.setItem('digitalhuman-song-studio',studioVoice?'on':'off')
    stopPreview()
    return
  }
  if(key==='body-sounds'){
    bodySounds=e.target.checked
    voiceCapability()
    localStorage.setItem('digitalhuman-body-sounds',bodySounds?'on':'off')
    if(!bodySounds){thinkingSounds.stop();endTrailingVoice();roomNoise.stop();respiration.stop();if(playing?.murmur&&!playing.handover)hush()}
    else if(audioOn)await audioReady()
    return
  }
  if(key==='inflect'){
    inflect=e.target.checked
    localStorage.setItem('digitalhuman-inflect',inflect?'on':'off')
    return
  }
  if(key==='voice')setAudio(e.target.checked)
  else if(key){
    await api('settings',{[key]:e.target.checked},'PATCH')
    if(key==='retain')toast(e.target.checked?'新对话将保留记录':'已进入临时对话')
  }
  if(e.target.id==='task-when')$('task-time').hidden=e.target.value!=='custom'
}))
$('detail').addEventListener('submit',handle(async e=>{
  e.preventDefault()
  if(e.target.id==='qwen-form')return bindQwen()
  if(e.target.id!=='auth-form')return taskAdd()
  const field=$('api-key'),secret=field.value.trim()
  field.value=''
  const r=await fetch('/api/model/connect',{method:'POST',headers:{'X-DigitalHuman-Key':'session'},body:secret})
  const result=await r.json()
  if(!r.ok)throw Error(result.detail)
  snapshot.model=result
  openDrawer('settings')
  toast('DeepSeek V4.1 Flash 已连接')
}))
$('close').onclick=close
$('detail').addEventListener('input',event=>{
  if(event.target.id!=='find-skill')return
  const text=event.target.value.trim().toLowerCase()
  for(const el of document.querySelectorAll('.skill-group')){
    for(const card of el.querySelectorAll('article'))card.hidden=!!text&&!card.textContent.toLowerCase().includes(text)
    el.hidden=!el.querySelector('article:not([hidden])')
    el.open=!!text&&!el.hidden
  }
})
$('drawer').addEventListener('close',()=>{if($('q-key'))$('q-key').value='';endPairView();releaseTest();stopPreview();silenceTune();resizeRoom();drawer='';$('room').appendChild($('toast'))})
$('drawer').onclick=e=>{
  if(e.target!==$('drawer'))return
  const r=e.target.getBoundingClientRect()
  if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)close()
}
$('quiet').onclick=handle(async()=>{if(snapshot)await observe('quiet',state().quiet?'off':'on','control')})
$('composer').onsubmit=e=>{e.preventDefault();send()}
$('yield-turn').onclick=handle(async()=>{
  if($('input').value.trim())return toast('输入框里还有内容，先发完或清空再让数字人接话。')
  await api('say',{text:'我说完了，听你说。',modality:'text'})
})
let lastTyping=-Infinity
$('input').oninput=()=>{
  fitInput()
  attend($('input').value?2.3:0)
  if($('input').value&&performance.now()-lastTyping>2500){
    lastTyping=performance.now()
    api('composing').catch(()=>{})
  }
}
$('input').onkeydown=e=>{
  if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();send()}
}
$('audio').onclick=handle(async()=>{
  if(nativeVoice?.active()){nativeVoice.mute();thinkingSounds.stop();endTrailingVoice();refreshAudio();return}
  if(!audioOn&&!snapshot.model.configured)return openDrawer('credential')
  setAudio(!audioOn)
  if(audioOn)await replayLast()
})
async function replayLast(){
  if(lastSong!==null){
    if(!audioOn)setAudio(true)
    return api('song/'+lastSong+'/play')
  }
  if(lastSpeech)return play(lastSpeech)
}
$('speaker-label').onclick=handle(()=>playing?stopTurn():replayLast())
$('interrupt').onclick=handle(()=>nativeVoice?.active()?nativeVoice.stop():stopTurn())
$('mic').onclick=handle(()=>nativeVoice?.selected()?nativeVoice.toggle():mic())
$('camera-toggle').onclick=handle(cameraToggle)
$('camera-stop').onclick=stopCamera
$('dismiss-media').onclick=dismissMedia
$('attach-doc').onclick=()=>{
  if(!snapshot?.model.configured)return openDrawer('credential')
  $('document-file').click()
}
$('document-file').onchange=e=>{
  const file=e.target.files?.[0]
  e.target.value=''
  if(file)offerFile(file)
}
function offerFile(file){
  if(!file.size||file.size>8*1024*1024)return toast('请选择 8 MB 以内且有内容的文件')
  const ext=file.name.toLowerCase().split('.').pop()
  const image=['jpg','jpeg','png','webp'].includes(ext)
  const data=['txt','md','csv','json','xlsx','xls','epub','mobi'].includes(ext)
  const melody=['wav','webm','mp3','m4a','ogg','flac','aac'].includes(ext)
  if(!image&&!data&&!melody&&!['pdf','doc','docx','ppt','pptx'].includes(ext))return toast('暂不支持这种文件格式')
  dismissMedia()
  sharedFile=file
  const options=melody?{melody:'学习旋律'}:data?{read:'阅读文件'}:{read:'读图文',text:'只读文字',ocr:'逐页识字',layout:'识别排版'}
  if(image){
    options.image_search='以图搜图'
    options.deep_image_search='深度搜图'
    $('preview').src=URL.createObjectURL(file)
    $('preview').hidden=false
  }
  mediaText(file.name)
  $('file-settings').hidden=false
  const select=$('file-mode')
  select.replaceChildren(...Object.entries(options).map(([key,label])=>new Option(label,key)))
  select.onchange()
  $('input').focus()
}
$('file-mode').onchange=()=>{
  const mode=$('file-mode').value
  $('file-hint').textContent=mode==='melody'?'单声部，最长 48 秒。可输入《曲名》和歌词。只提取曲谱，录音不保留。':mode.endsWith('image_search')?'发送后交给 DeepSeek 联网搜图，请只选可公开检索的图片。':
    ['ocr','layout'].includes(mode)?'发送后由 DeepSeek 识别，不会自动联网搜索。':'发送后交给 DeepSeek 阅读，用完即请求删除云端附件。'
}
$('upload').onclick=()=>$('image-file').click()
$('image-file').onchange=handle(async e=>{
  const f=e.target.files[0];e.target.value=''
  try{await vision(f)}catch(error){dismissMedia();throw error}
})
$('rig-file').onchange=handle(async e=>{
  const f=e.target.files[0];e.target.value=''
  if(!f)return
  toast('正在本机加载角色…')
  space.stop()
  await useAvatar(f)
  rigActive=true
  rigKind='file'
  $('room').dataset.avatar='file'
  close()
  toast('已切换到 3D 角色')
})
$('fullscreen').onclick=handle(async()=>{
  if(document.fullscreenElement)await document.exitFullscreen()
  else await document.documentElement.requestFullscreen()
})
document.onfullscreenchange=()=>glyph($('fullscreen'),document.fullscreenElement?'minimize':'expand')
$('panel-shade').onclick=$('collapse').onclick=()=>showPanel(false)
$('showPanel').onclick=$('restore').onclick=()=>showPanel(true)
panelMobile.onchange=()=>showPanel(!panelMobile.matches)
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&!$('drawer').open){
    if(panelMobile.matches&&$('panel').classList.contains('open'))showPanel(false)
    else if(!$('interrupt').hidden)stopTurn()
  }
})
window.addEventListener('pagehide',()=>{endConversation();stopCamera();space.stop();endRecord(true);hush()})
function timeNow(){$('clock').textContent=fmt(Date.now()/1000)}
configureSmallScreen()
if(mobileClient){
  $('boot-state')?.remove()
  const portrait=$('character')
  if(portrait.dataset.src){
    const preview=portrait.src
    portrait.addEventListener('error',()=>{portrait.src=preview},{once:true})
    portrait.src=portrait.dataset.src
  }
}
timeNow();setInterval(timeNow,15000)
refreshAudio()
startScene(toast)
connect()
const savedRig=localStorage.getItem('digitalhuman-look-v3')
if(['human','hologram','portrait'].includes(savedRig))avatar(savedRig).catch(e=>toast(e.message))


let continuous, workletLoaded=false
function wavePCM(samples,rate){
  const bytes=new ArrayBuffer(44+samples.byteLength)
  const data=new DataView(bytes)
  const tag=(n,str)=>Array.from(str).forEach((c,i)=>data.setUint8(n+i,c.charCodeAt(0)))
  tag(0,'RIFF');data.setUint32(4,36+samples.byteLength,true);tag(8,'WAVEfmt ')
  data.setUint32(16,16,true);data.setUint16(20,1,true);data.setUint16(22,1,true)
  data.setUint32(24,rate,true);data.setUint32(28,rate*2,true)
  data.setUint16(32,2,true);data.setUint16(34,16,true);tag(36,'data')
  data.setUint32(40,samples.byteLength,true)
  new Int16Array(bytes,44).set(samples)
  return new Blob([bytes],{type:'audio/wav'})
}
function endConversation(){
  if(!continuous)return
  const {node,src,stream,watch}=continuous
  clearInterval(watch)
  continuous.cancel()
  continuous=null
  node.port.onmessage=null
  stream.getTracks().forEach(t=>t.stop())
  speaker.disconnect()
  node.disconnect();src.disconnect()
  speaker.connect(audioContext.destination)
  $('ear').hidden=$('continuous').hidden=true
  $('finish-phrase').onclick=null
  $('mic').classList.remove('hot')
}
async function loadListener(){
  if(!workletLoaded)workletLoaded=audioContext.audioWorklet.addModule('./listen.js').catch(e=>{workletLoaded=false;throw e})
  return workletLoaded
}
async function startConversation(){
  releaseTest()
  if(continuous||nativeVoice?.active())return
  if(!snapshot.model.configured)return openDrawer('credential')
  if(voiceRecording){endRecord();return}
  await audioReady()
  if(!audioContext.audioWorklet)throw Error('需要在 localhost 打开支持 AudioWorklet 的浏览器')
  await loadListener()
  const generation=++micGeneration
  const stream=await navigator.mediaDevices.getUserMedia(micOptions())
  if(document.hidden||generation!==micGeneration){stream.getTracks().forEach(t=>t.stop());return}
  let node,src
  try{
    node=new AudioWorkletNode(audioContext,'digitalhuman-listener',{numberOfInputs:2,numberOfOutputs:1,
      outputChannelCount:[1],channelCount:1,channelCountMode:'explicit',
      processorOptions:{soft:softMic,reference:true,health:true}})
    src=audioContext.createMediaStreamSource(stream)
    src.connect(node,0,0)
    speaker.connect(node,0,1)
    node.connect(audioContext.destination)
    speaker.disconnect(audioContext.destination)
  }catch(error){
    stream.getTracks().forEach(t=>t.stop())
    node?.disconnect()
    if(node)speaker.disconnect(node)
    throw error
  }
  const session=continuous={node,src,stream,batch:null,cancel,lastFrame:performance.now(),quietSince:performance.now()}
  const valid=()=>continuous===session&&generation===micGeneration&&!document.hidden
  const status=text=>write($('continuous').querySelector('span'),text)
  const idle=()=>{attend(0);$('finish-phrase').hidden=true;status('连续语音 · 正在听');caption()}
  setAudio(true)
  close()
  $('ear').hidden=$('continuous').hidden=false
  $('mic').classList.add('hot')
  if(respiration.active||playing?.started&&playing.pauseAt==null)node.port.postMessage({output:true})
  idle()

  function cancel(){
    const batch=session.batch
    session.batch=null
    if(batch){
      for(const slot of batch.pieces)slot.abort.abort()
      batch.ticket.then(t=>{if(t)releaseTurn(t.turn)})
      node.port.postMessage({reset:true})
    }
    idle()
  }
  function begin(at){
    const current=playing
    const action=current?.actionId
    const inPause=current?.pauseAt!=null&&at>=current.pauseAt
    // The floor transition owns the interruption receipt. An independent ACK
    // racing it would mark the sentence finished before the brain saw the cut.
    const batch=session.batch={pieces:[],capturing:true,count:0,overlap:!!action&&!inPause&&current.displayed==null,melody:!!snapshot?.listening_melody}
    const overlap=takeFloor(at)
    batch.ticket=api('floor?active=true'+overlap).catch(e=>{
      if(action)receipts([{action_id:action,status:'interrupted',detail:'语音交接失败'}])
      if(valid()&&session.batch===batch)toast(e.message)
      return null
    })
    if(action&&current.started!=null&&at>current.started&&!inPause)perform({kind:'gesture',args:{name:'tilt',duration:.42}})
    return batch
  }
  async function finish(batch,data){
    batch.capturing=false
    $('finish-phrase').hidden=true
    attend(1)
    status(batch.melody?'正在听旋律…':'正在识别…')
    // A short pause often bisects one thought. While the floor is still ours,
    // let ASR hear the clauses together instead of splicing homophones later.
    const prev=batch.pieces.at(-1)
    let samples=data.samples
    const slot={result:null,part:batch.count++,at:performance.now(),abort:new AbortController()}
    if(prev&&prev.audio&&prev.audio.length+samples.length<=data.rate*(batch.melody?45:12)&&prev.clips<(batch.melody?10:4)){
      const combined=new Int16Array(prev.audio.length+samples.length)
      combined.set(prev.audio);combined.set(samples,prev.audio.length)
      samples=combined
      slot.clips=prev.clips+1
      slot.previous=prev.transcript||prev.previous
      if(batch.trial&&batch.since>=batch.trial.after&&batch.since<=batch.trial.until)
        batch.hearingBasis=batch.trial.id
      batch.pieces.pop()
      prev.abort.abort()
      prev.audio=null
    }else{
      if(prev)prev.audio=null
      slot.clips=1
    }
    slot.group=batch.pieces.length
    slot.audio=samples
    batch.pieces.push(slot)
    const current=()=>valid()&&session.batch===batch&&!slot.abort.signal.aborted
    const ticket=await batch.ticket
    if(!current())return
    if(!ticket){cancel();return}
    const turn=ticket.turn
    if(batch.melody){
      if(data.reason!=='manual')await new Promise(done=>setTimeout(done,850))
      if(!current()||batch.capturing)return
      if(batch.pieces.length>1){
        toast('曲调太长，请分成几小段哼')
        cancel()
        return
      }
      const form=new FormData()
      form.append('file',wavePCM(samples,data.rate),'humming.wav')
      form.append('text','我哼了一段，想听你跟着试试。')
      form.append('id',crypto.randomUUID())
      try{
        const result=await api('music/learn?audio_turn='+turn,form,'POST',slot.abort.signal)
        if(current()&&result.accepted){
          songbook=null
          toast('记下了 '+result.notes+' 个音 · '+result.seconds+' 秒')
        }
        return
      }catch(error){
        if(!current())return
        if(!error.message.match(/声音太轻|旋律|音高|几个音|发声|录音太短|声部/)){
          toast(error.message);return
        }
        // A spoken correction or a "stop" must still reach the conversation.
        batch.melody=false
      }finally{
        if(batch.melody&&current()&&!batch.capturing){session.batch=null;idle();releaseTurn(turn)}
      }
    }
    try{
      const heard=await recognize(wavePCM(samples,data.rate),'continuous',turn,slot.abort.signal,slot.part,slot.group)
      // A short interjection interrupting playback often precedes the point
      // of the interruption. Stop audio immediately but give that point time
      // to arrive. Subtract recognition time, and never delay manual release.
      if(heard.kind==='speech')slot.transcript=heard.text
      const join=listeningGap(heard,batch.overlap,slot.clips)
      const interval=hearingWindow(snapshot?.harness?.practice?.hearing,heard.kind,join,
        slot.at,performance.now(),data.reason,batch.overlap||batch.capturing||slot.clips>1)
      if(interval.trial)batch.trial=interval.trial
      if(interval.wait>0)await new Promise(done=>setTimeout(done,interval.wait))
      slot.result=heard
      if(current()&&batch.capturing&&heard.kind==='speech'){
        batch.partial=heard.text.slice(-90)
        caption()
      }
    }catch(e){
      if(!current())return
      toast(e.message)
      slot.result={kind:'error'}
    }
    // A second phrase may begin and finish while the first is still in ASR.
    // Commit once in microphone order, regardless of HTTP completion order.
    if(!current()||batch.capturing)return
    const utterance=heardBatch(batch.pieces)
    if(!utterance)return
    const text=utterance.text
    session.batch=null
    idle()
    try{
      if(utterance.kind==='review'){
        if(text){
          endConversation()
          $('input').value=[$('input').value,text].filter(Boolean).join(' ')
          $('input').dataset.source='speech'
          fitInput()
          toast(utterance.lost?'后半段没听清，已保留前面这句，未发送':'请先核对这段转写，再决定是否发送')
        }
      }else if(text){
        const reply=await api('say?audio_turn='+turn,{text,modality:'speech',hearing_trial:batch.hearingBasis})
        if(!reply.accepted&&valid()&&!session.batch)toast('刚才的语音已过期，没有发送')
      }else{
        await api('hearing',{kind:utterance.kind,mode:'continuous',turn,hearing_trial:batch.hearingBasis})
      }
    }catch(e){if(valid())toast(e.message)}
    finally{releaseTurn(turn)}
  }
  node.port.onmessage=({data})=>{
    if(!valid())return
    if(data.kind==='level'){
      session.lastFrame=performance.now()
      if(data.rms>.00012){
        session.quietSince=session.lastFrame
        if(session.noInput&&!session.batch)idle()
        session.noInput=false
      }
      $('continuous').style.setProperty('--mic-level',Math.min(1,data.rms*36).toFixed(2))
      return
    }
    if(data.kind==='start'){
      roomNoise.stop()
      const batch=session.batch||begin(data.at)
      batch.since=performance.now()
      $('finish-phrase').hidden=false
      batch.capturing=true
      if(batch.pieces.length)batch.ticket.then(t=>{
        if(t&&valid()&&batch===session.batch)api('floor?active=true&turn='+t.turn).catch(e=>toast(e.message))
      })
      attend(42)
      status(batch.melody?'在听你哼…':'在听你说…')
    }else if(data.kind==='speech'&&session.batch?.capturing){
      finish(session.batch,data).catch(e=>{if(valid()){cancel();toast(e.message)}})
    }
  }
  $('finish-phrase').onclick=()=>{
    if(session.batch?.capturing)node.port.postMessage({finish:true})
  }
  session.watch=setInterval(()=>{
    if(!valid())return
    const now=performance.now()
    if(now-session.lastFrame>3400){
      endConversation()
      toast('麦克风数据流已暂停，请检查设备，再重新开启连续语音')
    }else if(session.batch?.capturing){
      const elapsed=Math.floor((now-session.batch.since)/1000)
      if(elapsed>=3)status('在听 · '+elapsed+' 秒')
    }else if(!session.batch&&now-session.quietSince>8000){
      session.noInput=true
      status('没有声音 · 检查麦克风')
    }
  },500)
  node.onprocessorerror=()=>{
    if(continuous===session){endConversation();toast('音频处理已停止，请重新打开连续语音')}
  }
  stream.getAudioTracks()[0].onended=()=>{if(continuous===session)endConversation()}
}
$('continuous').onclick=endConversation
document.addEventListener('visibilitychange',()=>{
  if(document.hidden){thinkingSounds.stop();roomNoise.stop();respiration.stop();releaseTest();endConversation();stopCamera();space.stop();endRecord(true)}
})


nativeVoice=setupNativeVoice({
  onNeedKey:()=>{
    openDrawer('settings')
    $('native-voice-key')?.scrollIntoView({block:'center'})
    $('native-voice-key')?.focus({preventScroll:true})
  },
  micOptions,
  onLevel:talking=>{if(talking){thinkingSounds.stop();endTrailingVoice();if(playing?.murmur&&!playing.handover)hush();attend(.28)}},
  position:()=>playbackPosition(playing,audioContext),
  remaining:()=>speechRemaining(playing,audioContext),
  easeAt:()=>speechBoundary(playing,audioContext),
  wasPlaying:()=>!!playing,
  handover:(text,delivery)=>{
    if(!playing&&soundEnabled()&&!document.hidden)
      play(text,null,null,delivery,false,false,true,true).catch(()=>toast('让话时的短音未能播放'))
  },
  // When the render thread has faded out an interrupted word, the same
  // clock and word boundaries used by ordinary speech define its receipt.
  cut:()=>{
    const pos=playbackPosition(playing,audioContext)
    if(pos)playing.taken=true
    hush()
    return pos
  },
  onInterrupt:()=>stopTurn().catch(e=>toast(e.message)),
  beforeStart:async()=>{
    if(!snapshot?.model?.configured)throw Error('请先在连接设置中接通 DeepSeek MAX。')
    if(qwenVoice(selectedVoice)&&!snapshot?.qwen?.configured)throw Error('请先在声音设置中连接龙安灵心，或选择可用音色。')
    if(continuous)endConversation()
    if(voiceRecording)endRecord(true)
    releaseTest()
    await audioReady()
    if(!audioContext.audioWorklet)throw Error('当前浏览器不支持实时语音处理，请更新系统浏览器或使用录音模式。')
    if(!navigator.mediaDevices?.getUserMedia)throw Error('浏览器无法访问麦克风，请检查 HTTPS 和麦克风权限。')
    await loadListener()
    if(playing||snapshot.phase==='speaking'||snapshot.phase==='thinking')await stopTurn()
    else hush()
    return {ctx:audioContext,speaker,prior:snapshot.messages.at(-1)?.id}
  },
  onActive: active=>{
    const el=$('mic');
    if(active){glyph(el,'stop');el.title='结束通话';el.setAttribute('aria-label',el.title);el.classList.add('listening')}
    else{glyph(el,'mic');el.classList.remove('listening');attend(0)}
    refreshAudio();voiceCapability()
  },
});
