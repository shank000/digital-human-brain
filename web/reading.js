// One verified line schedule for the gaze target, mirror and grip.
let current=null,received=0,asOf=0,visible=0,pending=0
let moved=0,sign=0,lastTick=0
export function locate(path,now){
  if(!path||now<path.start||now>=path.end)return null
  let since=now-path.start
  for(let index=0;index<path.rows.length;index++){
    const [y,l,r,span]=path.rows[index]
    if(since>=span){since-=span;continue}
    // A few saccades per line. Keep the last fixation, then return to
    // the left edge of the next actual line, including wrapped text.
    const stops=Math.max(2,Math.round((r-l)*6))
    const step=Math.min(stops-1,since/span*stops)
    const u=Math.floor(step)+Math.min(1,Math.max(0,(step%1-.76)/.24))
    return {x:l+(r-l)*(.5+u)/stops,y,l,r,index:index+path.offset}
  }
  return null
}

export function focusAt(ms=performance.now()){
  if(!visible||current?.page!==visible||ms-received>7600||sign&&ms<moved+410)return null
  return locate(current,asOf+(ms-received)*.001)
}
export function sweepAt(ms=performance.now()){
  if(!current||!sign||visible!==current.page||ms<moved||ms>moved+570)return 0
  const p=(ms-moved)/570
  return sign*Math.sin(Math.PI*p)**1.5
}
function tick(ms){
  pending=0
  if(!current||document.hidden||!visible)return hide()
  if(ms-lastTick>32){
    lastTick=ms
    const pos=focusAt(ms)
    for(const img of document.querySelectorAll('[data-android]')){
      const root=img.parentElement
      let cue=root.querySelector('.reading-cue')
      if(!pos||img.hidden||Number(img.dataset.page)!==current.page){cue?.remove();continue}
      if(!cue){
        cue=document.createElement('i')
        cue.className='reading-cue'
        cue.setAttribute('aria-hidden','true')
        root.append(cue)
      }
      cue.dataset.line=String(pos.index)
      cue.style.top=(100*pos.y)+'%'
      cue.style.left=(100*pos.l)+'%'
      cue.style.width=(100*(pos.r-pos.l))+'%'
      cue.style.setProperty('--reading-x',((pos.x-pos.l)/(pos.r-pos.l)*100)+'%')
    }
    if(!pos&&ms>moved+460)return
  }
  pending=requestAnimationFrame(tick)
}
function hide(){
  for(const cue of document.querySelectorAll('.reading-cue'))cue.remove()
}
export function syncAttention(snapshot){
  const phone=snapshot.state.phone
  current=(snapshot.phase==='reading'&&phone?.held&&phone.screen?.on_device&&
        ['public','discussion','preview'].includes(phone.android?.state))?phone.reading_path:null
  received=performance.now()
  asOf=snapshot.now
  if(!current){hide();sign=0;return}
  if(!pending&&visible)pending=requestAnimationFrame(tick)
}
export function clearReading(){
  visible=sign=0
  for(const item of document.querySelectorAll('.reading-cue,.reading-slide'))item.remove()
}
function layer(img){
  const copy=img.cloneNode(false)
  copy.removeAttribute('data-android')
  copy.removeAttribute('hidden')
  copy.alt=''
  return copy
}
function animate(img,old,dy){
  const root=img.parentElement
  root.querySelector('.reading-slide')?.remove()
  const slide=document.createElement('div')
  slide.className='reading-slide'
  slide.setAttribute('aria-hidden','true')
  const fresh=layer(img)
  slide.append(old,fresh)
  root.append(slide)
  const frames=(el,from,to)=>el.animate([{transform:'translateY('+from+'%)'},
    {transform:'translateY('+to+'%)'}],{duration:425,easing:'cubic-bezier(.28,.07,.22,1)',fill:'forwards'})
  frames(old,0,-100*dy)
  const a=frames(fresh,100*dy,0)
  a.onfinish=a.oncancel=()=>slide.remove()
}

export function presentFrame(images,url,page,measured=null){
  const prior=visible
  const proof=measured?.previous?measured:(current?.page===page&&current.change)
  const change=proof?.previous===prior?proof:null
  const move=change&&prior&&page!==prior&&Math.abs(change.delta)<.56&&Math.abs(change.delta)>.02
  const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches
  visible=page
  if(move&&!reduced){
    moved=performance.now()
    sign=Math.sign(change.delta)
  }else if(page!==prior)sign=0
  for(const img of images){
    const old=move&&!reduced&&img.complete&&img.naturalWidth>0&&Number(img.dataset.page)===prior?layer(img):null
    img.src=url
    img.dataset.page=String(page)
    img.hidden=false
    if(old)animate(img,old,change.delta)
    else if(page!==prior)img.parentElement.querySelector('.reading-slide')?.remove()
  }
  if(current&&visible&&!pending)pending=requestAnimationFrame(tick)
  return !!move
}
