// A device frame is an actual screenshot. Web search and local data have separate views.
const icons={bili:'video',zhihu:'知',news:'新',culture:'澎',douyin:'music',science:'orbit',
  wechat:'history',moments:'aperture',memo:'note',wish:'heart',practice:'learn',gallery:'image',schedule:'clock',
  weather:'rain',saved:'bookmark',music:'headphones',room:'home',journal:'book'}
const tips={wechat:'她和你的私聊。草稿由专用手机转交给个人微信。',moments:'数字人自己写动态，在手机微信里确认发表。',memo:'生活里偶然想到的小事',wish:'她想做的事，或希望手机能有的功能',practice:'她写下、试用和修订的相处经验',gallery:'画室里已经完成的作品',
  music:'她会唱的歌和自己的小曲。试听沿用「声音与动作」里的歌声选择。',schedule:'吃饭与休息的记录',weather:'画室窗外的天气',saved:'她从已读资料中自己挑出的收藏'}
export const stages={home:'看桌面',open:'打开应用',type:'写字',saved:'看记录',search:'找一找',scroll:'上滑浏览',choose:'挑选内容',read:'停下来读',dwell:'慢慢看'}
export const appName=(p,app)=>p.android?.apps?.[app]||p.apps?.[app]||p.desk?.apps?.[app]||({home:'桌面',room:'房间',journal:'手记',web:'网页',document:'附件'})[app]||'手机'

export function pocketView({esc,icon,fmt,date,btn,title,note,mobileClient}){
  function android(p,controls=false){
    const a=p.android||{}
    const state=esc(a.label||'未连接专用安卓')
    if(!a.connected)return `<div class="phone-offline">${icon('phone')}<strong>${state}</strong>
       <small>${esc(a.starting?'正在等待安卓系统就绪…':a.error||'目前没有安卓画面。网页阅读和本机笔记仍可单独使用。')}</small>
       ${a.reconnect?btn('重新连接专用安卓','reconnect-android','refresh'):''}</div>`
    const notice=a.state==='private'?'已隐藏可能含个人信息的画面，回到公开内容后自动恢复':
      a.state==='unsupported'?'这个应用暂不支持预览。切回桌面或已支持的应用后，画面会自动恢复。':
      ['public','home','discussion','preview'].includes(a.state)?'正在同步画面…':state
    const recovery=controls&&a.restart?(mobileClient?'<small>可以在电脑端检查专用安卓</small>':
      btn('重启专用安卓','restart-android','refresh')):''
    return `<div class="avd-monitor"><span>${icon(a.state==='private'?'lock':'phone')}${notice}${recovery}</span>
      <img hidden data-android alt="数字人专用安卓的实时画面"></div>`
  }

  function records(p){
    const items=Object.entries(p.desk?.apps||{})
    const names={wechat:'微信草稿',moments:'朋友圈草稿'}
    const store=p.android?.apps?.fdroid
    const files=p.desk?.downloads||[]
    const downloads=store||files.length?`<section class="market-info">
      <header><b>应用市场</b><span>${store?'F-Droid · 已接入':'下载记录'}</span></header>
      ${files.length?files.slice(0,3).map(f=>`<div class="package-file">
        <span>${esc(f.name)} <small>${esc(f.version)}</small></span>
        <small>${f.downloaded?'已下载':'已核对文件'} · ${(f.bytes/1e6).toFixed(2)} MB · ${date(f.at)}</small>
      </div>`).join('')+'<small>安装包保存在手机的下载目录。安装需要在安卓端另行确认。</small>':'<small>可以浏览免费开源应用，下载后会在这里留下记录。</small>'}
    </section>`:''
    return `${downloads}<section class="mobile-records"><h4>本机记录</h4><div class="record-grid">${items.map(([id,label])=>
       `<button data-do="desk:${esc(id)}">${icon(icons[id])}<span>${esc(names[id]||label)}</span></button>`).join('')}</div>
       <h4>按来源查看已读</h4><div class="reading-filters">${Object.entries(p.apps||{}).map(([k,v])=>
       `<button data-do="archive:${esc(k)}" aria-label="查看已读 · ${esc(v)}">${esc(v)}</button>`).join('')}</div></section>`
  }

  function device(p,s,now,mirror=false,peek=''){
    const q=p.screen,a=p.android||{}
    if(!mirror){
      const name=a.apps?.[a.app]
      const front=a.state==='home'?'桌面':name||'专用安卓'
      const trip=q?.android_agent
      const detail=a.step||(trip&&['public','home','preview','discussion','no_replies'].includes(a.state)&&trip.state)||(a.full_reader&&a.state==='public'?'已核对网页 · 逐帧更新':['public','home'].includes(a.state)?'':a.label)
      const line=a.connected?`<div class="avd-status"><b>${esc(front)}</b>
        <span>${esc(detail||'只读画面')}</span></div>`:''
      const activity=q&&(!a.step||q.local)&&!q.on_device?proof(p,q):''
      const trail=trip?.verified?.length?'<small class="android-progress" aria-live="polite">'+trip.verified.map(esc).join(' → ')+'</small>':''
      return activity+line+android(p,true)+trail+(s.test_controls?'':records(p))
    }
    if(!q)return ''
    if(!q.local&&a.connected&&(a.step||q.on_device||(!a.state||a.state==='read_timeout')&&q.app!=='document')){
      return android(p)
    }
    return proof(p,q)
  }
  function proof(p,q){
    const card=q.cards?.[q.cursor]
    const label=q.local?'本机记录':q.app==='document'?'附件阅读':'网页检索'
    const name=appName(p,q.app)
    if(q.local)return `<div class="reading-proof"><small>${esc(label)} · ${esc(name)}</small><b>${esc(q.title||stages[q.stage])}</b>
      <p>${esc(['wechat','moments'].includes(q.app)?'草稿状态请在记录中查看':q.draft||card?.title||'')}</p></div>`
    const main=card?`<div class="${q.stage==='read'?'reading-page':'feed-item now'}">
        <small>${esc(name)} · ${esc(stages[q.stage]||'公开资料')}</small><b>${esc(card.title)}</b><p>${esc(card.snippet||'')}</p></div>`
        :`<b>${esc(q.app==='document'?'阅读附件':[name,p.reading].filter(Boolean).join(' · '))}</b><p>${esc(q.app==='document'?'整理内容…':q.stage==='choose'?'在挑选公开资料…':'正在核对公开来源…')}</p>`
    return `<div class="reading-proof"><small>${icon(q.app==='document'?'paperclip':'search')}${label}</small>${main}</div>`
  }

  function entries(p,key){
    const rows=p.desk?.content?.[key]||[]
    return key==='saved'?rows.filter(row=>row.marked):rows
  }
  function panel(p,app,audio){
    const view=appName(p,app),cards=entries(p,app)
    const active=p.screen?.local?p.screen:null
    const header=`<div class="section-head">${btn('全部记录','desk:','back')}<small>${cards.length} 条</small></div>
        <section class="pocket-summary">${icon(icons[app])}<div><h3>${esc(view)}</h3>${esc(tips[app])}</div></section>`
    return header+(['wechat','moments'].includes(app)?btn('专用手机连接','handset','phone','wide'):'')+
       (app==='practice'?btn('查看全部基础技能','skills','book'):'')+
       (cards.map(row=>{
         const playing=audio===row.id
         if(app==='music')return `<article class="song-entry"><span class="sleeve art-${row.id}">${icon(playing?'motion':'music')}</span>
           <div><b>${esc(row.title)}</b><small>${esc(row.body)}　·　${Math.round(row.seconds)} 秒</small><small>${esc(row.studio?row.studio+" · 已有歌声":"按谱处理")}</small></div>
           <button class="listen-button" data-do="listen:${row.id}" aria-label="${playing?'停止':'试听'}${esc(row.title+row.body)}">${icon(playing?'stop':'play')}</button></article>`
         return `<article class="entry pocket-entry"><h3>${esc(row.title)}<time>${row.at?date(row.at):''}</time></h3>
           ${row.cue?'<small>'+esc(row.when+'　·　'+row.state+'　·　第 '+row.version+' 版')+'</small>':''}
           <p>${esc(row.body)}</p>${row.cue?'<small>参考 '+row.uses+' 次　明确认可 '+row.yes+' 次　修正 '+row.no+' 次</small>':''}
           ${row.previous?'<details><summary>上一版</summary><p>'+esc(row.previous.body)+'</p></details>':''}
           ${row.label?'<small class="post-state">'+esc(row.label)+'</small>':row.mood?'<small>写下时 · '+esc(row.mood)+'</small>':''}</article>`
       }).join('')||note('这里还没有记录。'))+
       (app==='music'?note('试听只在你的浏览器里播放，不计入数字人的演唱记录。'):'')+
       (app==='wish'?note('她可以准备账号资料，挑选想发的作品。注册由平台验证，抖音同步由账号本人确认。消费已关闭。')+'<a class="creator-link" href="/creator.html" target="_blank" rel="noopener noreferrer">查看抖音创作 '+icon('external')+'</a>':'')+
       (active?note('本机正在更新这项记录。'):'')
  }
  function recent(p){
    const rows=p.desk?.recent||[]
    return (p.desk?.error?note(p.desk.error):'')+
      (rows.length?title('最近用过')+`<div class="visits">${rows.slice(0,3).map(r=>`<button data-do="desk:${r.app}">${esc(appName(p,r.app))}<small>${fmt(r.at)} · ${esc(r.action)}</small></button>`).join('')}</div>`:'')
  }
  return {device,panel,recent}
}
