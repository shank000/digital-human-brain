'use strict'
const field=document.getElementById('code'),problem=document.getElementById('problem')
const submit=document.querySelector('button[type=submit]')
const scanned=location.hash.slice(1)
if(location.hash)history.replaceState(null,'',location.pathname)
if(/^[A-HJ-NP-Z2-9]{20}$/.test(scanned)){
  field.value=scanned.match(/.{5}/g).join(' ')
  field.type='password'
  document.getElementById('helper').textContent='已读取二维码。请确认这是你电脑上显示的画室地址。配对成功会替换之前的手机。'
}
if(document.documentElement.dataset.paused){
  document.querySelector('.lead').textContent='电脑正在进行临时对话，手机同步已暂停。'
  field.hidden=true
  document.querySelector('label').hidden=true
  document.getElementById('helper').textContent='电脑恢复保留对话后，可以重新进入画室。'
  submit.type='button'
  submit.textContent='重新检查'
  submit.onclick=()=>location.reload()
}
document.getElementById('enter').onsubmit=async e=>{
  e.preventDefault()
  if(submit.disabled)return
  if(!window.isSecureContext){problem.textContent='请从电脑上设置的 HTTPS 地址打开。';return}
  const code=field.value.replace(/[\s-]+/g,'').toUpperCase()
  if(!/^[A-HJ-NP-Z2-9]{20}$/.test(code)){problem.textContent='配对码共 20 位，请检查是否少了一段。';return}
  submit.disabled=true
  problem.textContent='正在连接…'
  try{
    const r=await fetch('/mobile/connect',{method:'POST',headers:{'Content-Type':'application/json','X-DigitalHuman-Mobile':'pair'},body:JSON.stringify({code})})
    const data=await r.json()
    if(!r.ok||!data.paired){problem.textContent=data.detail||'配对未完成，请回到电脑上重新生成。';field.value='';field.type='text';return}
    field.value=''
    location.replace('/')
  }catch{problem.textContent='连接中断。请确认电脑上的数字人服务和 HTTPS 入口都在运行。'}
  finally{submit.disabled=false}
}
