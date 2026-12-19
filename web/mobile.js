// The same room and voice implementation run on both displays.
export const mobileClient=document.documentElement.dataset.client==='mobile'

export function updateSnapshot(data,last){
  if(!data.mobile_update)return data
  if(!last)throw Error('需要重新连接画室')
  const next={...last}
  for(const [path,value] of data.mobile_update){
    let into=next
    for(let i=0;i<path.length;i++){
      const key=path[i]
      if(['__proto__','constructor','prototype'].includes(key))throw Error('无法更新页面')
      if(i===path.length-1)into[key]=value
      else into=into[key]={...into[key]}
    }
  }
  return next
}

export function phonePanel({api,esc,title,note,btn,group,openDrawer,refreshDetail,isOpen,toast}){
  let status,timer,serial=0,confirm=false
  function clear(){
    serial++
    clearTimeout(timer)
    status=null
    confirm=false
    const area=document.querySelector('#detail .mobile-ticket')
    area?.remove()
  }
  function panel(){
    if(mobileClient)return title('这台手机')+
      note('手机与电脑共用同一份对话和记忆。关掉页面或切到后台会结束本次通话。')+
      note('如需加到主屏幕，请在系统浏览器菜单选择「添加到主屏幕」。独立打开时可能需要重新配对。')+
      (confirm?group(btn('先保留','mobile-cancel','back'),btn('确认断开','mobile-off','lock','danger')):
        btn('解除这台手机的配对','mobile-confirm','lock','wide'))
    if(!status)return note('正在核对手机连接…')
    const header=title('在自己的手机上聊天')
    if(!status.listening)return header+note(status.error||'远程入口已关闭。电脑上的画室照常使用。')+
      note('启用后，可以用手机流量打开画室。电脑需要保持开机联网。')+
      '<details class="mobile-info"><summary>远程入口怎样启用</summary><p>在电脑配置自己的 HTTPS 域名，将反向代理指向独立的手机版端口。重启后在这里生成一次性配对码。</p><p>请参考项目里的《手机版与远程部署》说明。画室管理端口 8765 仅供本机使用。</p></details>'+
      btn('重新检查','mobile','refresh','wide')
    if(status.paused)return header+note('电脑上的画室已切换到临时对话。手机同步已暂停。')+
      (status.paired?(confirm?btn('确认撤销','mobile-off','lock'):btn('撤销配对','mobile-confirm','lock')):'')
    const temporary=/\.(?:trycloudflare\.com|lhr\.life)$/.test(new URL(status.origin).hostname)
    const invite=status.image?'<div class="mobile-ticket"><img width="208" height="208" src="'+esc(status.image)+'" alt="一次性配对二维码"><strong>'+esc(status.code)+'</strong></div>'+
      note('用系统相机扫码，或在手机打开上面的地址，手动输入这组码。五分钟内有效，成功后立即失效。请勿分享。'):''
    return header+note(status.viewing?'手机正在查看画室':status.paired?'已配对一台手机':'还没有配对手机')+
      '<p class="mobile-url">'+esc(status.origin)+'</p>'+invite+
      note('手机能看对话、记忆、画面和日常，也可以发消息和使用语音。'+
        (temporary?'临时网址关闭后就无法连接，网址更换后需要重新扫码。':'每次配对有效 30 天。')+'新配对会替换旧手机。')+
      (confirm?group(btn('先保留','mobile-cancel','back'),btn('确认撤销','mobile-off','lock','danger')):
        group(btn(status.image?'换一组码':'生成配对码','mobile-pair','phone'),status.paired||status.image?btn('撤销配对','mobile-confirm','lock'):''))
  }
  async function run(action){
    if(action==='mobile-confirm'||action==='mobile-cancel'){
      confirm=action==='mobile-confirm'
      refreshDetail()
      return
    }
    if(mobileClient){
      if(action==='mobile-off'&&confirm){
        const res=await fetch('/mobile/leave',{method:'POST'})
        if(!res.ok)throw Error('连接没有完全关闭，请在电脑端检查。')
        location.replace('/')
      }else openDrawer('mobile')
      return
    }
    if(action==='mobile-off'&&!confirm)return
    clear()
    const rev=serial
    openDrawer('mobile')
    const local=(method='GET')=>api('mobile'+(method==='GET'?'':'/pair'),undefined,method,undefined,{'X-DigitalHuman-Device':'mobile'})
    try{
      const data=await local(action==='mobile-pair'?'POST':action==='mobile-off'?'DELETE':'GET')
      if(!isOpen()||serial!==rev)return
      status=data
      refreshDetail()
      if(!status.image)return
      const expires=performance.now()+status.ttl*1000
      async function check(){
        if(!isOpen()||serial!==rev)return
        if(performance.now()>=expires){
          clear()
          status={...data,image:'',code:''}
          refreshDetail()
          toast('配对码已过期')
          return
        }
        try{
          const now=await local()
          if(!isOpen()||serial!==rev)return
          if(!now.inviting){
            clear()
            status=now
            refreshDetail()
            if(now.paired)toast('手机已连接')
            return
          }
        }catch{/* Never extend the local lifetime on a lost request. */}
        if(serial===rev)timer=setTimeout(check,1800)
      }
      timer=setTimeout(check,1400)
    }catch(e){
      if(serial===rev){status={error:e.message};refreshDetail()}
    }
  }
  return {panel,clear,run}
}

export function configureSmallScreen(){
  const compact=matchMedia('(max-width: 620px)')
  const more=document.getElementById('add-media')
  const menu=document.getElementById('media-options')
  function show(on){
    more.setAttribute('aria-expanded',String(on))
    menu.hidden=!on
  }
  more.onclick=()=>show(menu.hidden)
  menu.onclick=e=>{
    const id=e.target.closest('[data-trigger]')?.dataset.trigger
    if(id){show(false);document.getElementById(id)?.click()}
  }
  document.addEventListener('pointerdown',e=>{
    if(!menu.hidden&&!menu.contains(e.target)&&!more.contains(e.target))show(false)
  })
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&!menu.hidden){show(false);more.focus();e.stopPropagation()}
  })
  const field=document.getElementById('input')
  const vp=window.visualViewport
  const placeholder=field.placeholder
  function fit(){
    field.placeholder=window.innerWidth<360?'说点什么…':placeholder
    // Android can dismiss its keyboard without blurring the field. Keep
    // the shortcuts reachable then, and with a hardware keyboard.
    const inset=vp&&vp.scale===1&&field===document.activeElement&&compact.matches?
      Math.max(0,Math.round(window.innerHeight-vp.height-vp.offsetTop)):0
    document.documentElement.style.setProperty('--keyboard-offset',inset+'px')
    document.body.classList.toggle('typing-mobile',inset>0)
    if(!compact.matches)show(false)
  }
  field.addEventListener('focus',fit)
  field.addEventListener('blur',fit)
  vp?.addEventListener('resize',fit)
  vp?.addEventListener('scroll',fit)
  window.addEventListener('resize',fit)
  fit()
}
