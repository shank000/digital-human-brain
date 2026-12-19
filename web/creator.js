const by=id=>document.getElementById(id)
const modal=document.querySelector('dialog')
const agree=by('agree'),submit=by('submit'),reload=by('reload'),message=by('message')
let pending=null,sending=false,busy=false

function element(tag,text='',className=''){
  const el=document.createElement(tag)
  el.textContent=text
  if(className)el.className=className
  return el
}
function media(item){
  const video=item.op==='loop'
  const el=element(video?'video':'img','','media')
  if(video){el.controls=true;el.muted=true;el.loop=true;el.playsInline=true;el.preload='metadata'}
  else el.alt=item.caption
  el.src='/api/studio/asset/'+Number(item.id)
  return el
}
async function request(route='',body){
  const opts={cache:'no-store'}
  if(body!==undefined){
    opts.method='POST'
    opts.headers={'Content-Type':'application/json','X-DigitalHuman-Creator':'owner'}
    opts.body=JSON.stringify(body)
  }
  const res=await fetch('/api/creator'+route,opts)
  const data=await res.json()
  if(!res.ok)throw new Error(typeof data.detail==='string'?data.detail:'未收到可核对的结果，请刷新。')
  return data
}
async function load(){
  if(busy||sending)return
  reload.disabled=busy=true
  const shelf=by('items')
  try{
    const state=await request()
    by('status').textContent=state.detail
    by('account').open=!state.authorized
    shelf.replaceChildren()
    if(!state.drafts.length){
      const empty=element('div','','empty')
      const mark=element('img')
      mark.src='/mark.svg';mark.width=46;mark.alt=''
      empty.append(mark,element('p','她还没挑出想发的作品。'))
      shelf.append(empty)
    }
    for(const item of state.drafts){
      const card=element('article','','item')
      card.append(media(item),element('h3',item.title),
        element('small',item.status+(item.receipt?' · 回执指纹 '+item.receipt:'')))
      if(state.authorized&&item.status==='本机待选'){
        const btn=element('button','核对账号与作品')
        btn.onclick=()=>preview(item,btn)
        card.append(btn)
      }
      shelf.append(card)
    }
  }catch(error){
    by('status').textContent='暂时无法核对本机状态。'
    shelf.replaceChildren()
    message.textContent=error.message
  }finally{busy=reload.disabled=false}
}
async function preview(item,btn){
  if(busy||sending)return
  reload.disabled=btn.disabled=busy=true
  message.textContent='正在核对抖音账号…'
  try{
    const data=await request('/preview/'+Number(item.id),{})
    message.textContent=''
    if(item.id!==data.id||item.caption!==data.caption||item.op!==data.op)throw new Error('作品有变化，请刷新后重选。')
    by('identity').textContent='抖音「'+data.nickname+'」 · 账号指纹 '+data.account
    by('caption').textContent=data.caption
    by('reply').textContent='正在读取素材…'
    agree.checked=false
    agree.disabled=submit.disabled=true
    const sample=media(data)
    const ready=()=>{
      if(sample!==by('sample').firstChild)return
      agree.disabled=false
      by('reply').textContent=''
    }
    sample.addEventListener(data.op==='loop'?'loadeddata':'load',ready,{once:true})
    if(data.op==='loop')sample.preload='auto'
    sample.onerror=()=>{
      agree.disabled=submit.disabled=true
      by('reply').textContent='未能预览，无法同步。'
    }
    by('sample').replaceChildren(sample)
    document.querySelectorAll('.item video').forEach(v=>v.pause())
    pending=data.ticket
    modal.showModal()
  }catch(error){message.textContent=error.message}
  finally{busy=btn.disabled=reload.disabled=false}
}
agree.onchange=()=>{submit.disabled=agree.disabled||!agree.checked||!pending||sending}
by('back').onclick=()=>modal.close()
modal.oncancel=e=>{if(sending)e.preventDefault()}
modal.onclose=()=>{
  pending=null
  by('sample').replaceChildren()
  agree.checked=false
  submit.disabled=true
}
submit.onclick=async()=>{
  if(!pending||sending||!agree.checked||agree.disabled)return
  const ticket=pending
  pending=null
  sending=by('back').disabled=agree.disabled=submit.disabled=true
  by('reply').textContent='正在提交，请不要关闭页面。'
  try{
    const result=await request('/submit',{ticket,sync:true})
    message.textContent=result.status+' · 回执指纹 '+result.receipt
  }catch(error){
    message.textContent=error instanceof TypeError?'连接中断，请先在抖音核对投稿记录。':error.message
  }finally{
    sending=by('back').disabled=false
    modal.close()
    await load()
  }
}
reload.onclick=()=>{message.textContent='';load()}
load()
