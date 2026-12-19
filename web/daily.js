import {pocketView,stages as phases,appName} from './pocket.js'
export function dailyView({btn,icon,esc,fmt,date,note,title,group,meter,toggle,mobileClient}){
  const {device,panel,recent}=pocketView({btn,icon,esc,fmt,date,note,title,mobileClient})
  const stations={pendulum:'clock',longswing:'clock',sand:'clock',chime:'wind',tea:'coffee',plant:'fern',mix:'palette',music:'music',window:'rain',read:'book',write:'pen',listen:'headphones',taste:'food',fan:'wind',water:'fern',draw:'image'}
  const label={pendulum:'数短摆',longswing:'数长摆',sand:'翻沙漏',chime:'听风铃',tea:'泡茶',plant:'看盆土',mix:'调色',music:'编曲',window:'看窗外',read:'翻书',write:'随笔',listen:'听雨',taste:'试茶温',fan:'扇风',water:'浇水',draw:'画画'}
  const preview=(large=false)=>`<span class="studio ${large?'big':'tiny'}"><canvas data-studio aria-hidden="true"></canvas>
    <span class="studio-live"><i></i>房间</span><span class="studio-where" data-where></span>
    ${large?'<span data-experiment></span>':icon('expand')}</span>`
  function recentTrial(h){
    const item=h.episodes?.find(e=>e.test)
    if(!item)return ''
    const x=item.test
    return `<details class="note experiment-card"><summary>${esc(x.question)}</summary>
       <p>${fmt(item.at)} · 当时估计 ${esc(String(x.expected)+x.unit)}，实际观察 ${esc(String(x.measured)+x.unit)}。</p>
       ${x.comparison?`<p>${esc(x.comparison)}</p>`:''}</details>`
  }
  function learningView(h,archive){
    const progress=h.study?.progress
    const items=[['读过的摘录',archive?.read],['对话用过',archive?.used],
      ['可按原文查',progress?.indexed],['独立答对',progress?.passed]].filter(([,n])=>Number.isInteger(n))
    const learned=progress?.methods||[]
    const cross=h.study?.cross
    const stats=items.map(([k,n])=>`<div><strong>${n}</strong><small>${k}</small></div>`).join('')
    const when=h.plans_today>=h.limit?'今天的云端自学与构思次数已用完，本机仍可整理旧资料。':
      h.study_at>0&&h.study_at>h.paused_until?'空闲时可再学，时间由她自己安排。':''
    return `<section class="study-progress" aria-label="学习进展">
      ${stats?`<div class="study-counts">${stats}</div>`:''}
      ${progress?`<p>可查 ${progress.topics} 个主题。阅读自测过 ${progress.checked} 题，其中 ${progress.corrected} 题曾在纠错后独立答对。${progress.assisted?'还有 '+progress.assisted+' 题正在纠错，尚未独立通过。':''}</p>`:''}
      ${cross?.checked?`<div class="study-cross"><b>跨平台回查</b><p>遮住关键词查了 ${cross.checked} 篇，在其他平台找到相同词的有 ${cross.linked} 篇，其中 ${cross.retry} 篇换了查法才找到。</p>
        ${cross.topics.length?`<p>查${esc(cross.topics.slice(0,3).join('、'))}时，带上前后文更容易找到。下次先这样查。</p>`:''}
        <small>只比对原文里的词，不算独立答对。${cross.pending?'还有 '+cross.pending+' 篇待整理。':''}</small></div>`:''}
      ${learned.length?`<div class="study-methods"><b>复习方法</b>${learned.map(x=>`<span>${esc(x.name)} · ${esc(x.stage)}${x.trials?' · '+x.trials+' 题':''}</span>`).join('')}</div>`:''}
      ${h.limit?`<small>今日自学与构思　${h.plans_today||0} / ${h.limit}　${when}</small>`:''}
      </section>`
  }
  function inbox(h,lab){
    if(!lab)return (h.requests||[]).slice(0,3).map(r=>`<article class="wish"><span>${icon('lock')} ${esc(r.platform)} · 有点兴趣</span><p>${esc(r.reason)}</p><small>账号状态请到对应平台核对</small></article>`).join('')
    const status={pending:'等你决定',manual:'已交你处理',decline:'已搁置',reported:'你已反馈处理完成'}
    return (h?.requests||[]).map(r=>`<article class="wish">
      <span>${icon('lock')} ${esc(r.platform)} · ${status[r.status]}</span>
      <p>${esc(r.reason)}</p>
      ${r.status==='pending'?group(btn('我来处理','wish:'+r.platform+':manual'),btn('先搁置','wish:'+r.platform+':decline')):''}
      ${r.status==='manual'?`
        ${r.draft?`<small>可选昵称与简介草稿</small><p>${esc(r.draft.nickname)}<br>${esc(r.draft.bio)}</p>`:''}
        <a href="${esc(h.sites[r.platform])}" target="_blank" rel="noopener noreferrer">打开${esc(r.platform)}官网 ${icon('external')}</a>
        ${btn('我已在平台处理','wish:'+r.platform+':reported')}`:''}
      <small>${r.status==='reported'?'仅记录你的反馈，未核验账户。':'仅为使用意愿。'}请在平台官网验证，不要把登录信息写进聊天。</small></article>`).join('')
  }
  function body(s,now,tab,topic,app,audio=''){ 
    const p=s.phone,l=s.life,h=s.home
    const tabs=`<nav class="daily-tabs">${[['phone','手机','phone'],['room','房间','home'],['works','作品','palette'],['study','学习','book'],['life','作息','moon']].map(([k,n,i])=>
      btn(n+(k==='works'&&h?.works.length?' '+h.works.length:''),'day:'+k,i,tab===k?'active':'')).join('')}</nav>`
    if(tab==='study'){
      const book=h.study||{}
      if(!s.retain)return tabs+note('临时交谈期间不读取学习记录。')
      const cards=(book.items||[]).map(item=>{
        const code=item.kind==='编程'
        const detail=code?'<code>'+esc(item.answer)+'</code>':'<p>'+esc(item.excerpt)+'</p>'
        const progress=item.tries?'试过 '+item.tries+' 次 · '+item.status:'读过，尚未自测'
        const review=item.due<=now?'待复习':'下次可复习　'+date(item.due)
        const link=/^https?:\/\//i.test(item.url)?`<a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">${esc(code?'Python 入门参考':item.title)} ${icon('external')}</a>`:''
        return `<article class="work study-entry">
          <div><span>${esc(progress)}</span><time>${date(item.at)}</time></div>
          <h3>${esc(code?'Python · '+item.title:item.topic)}</h3>
          ${item.interest?`<p class="study-wish">${esc(item.interest)}</p>`:''}
          ${item.reading?`<small>回读 · ${esc(item.app)}摘录</small>`:''}
          ${item.outlook?.length>1?`<p class="study-wish">后来 · ${esc(item.outlook.at(-1))}</p>`:''}
          ${code?`<p>${esc(item.problem)}</p>`:''}${detail}
          ${!code&&item.method?`<small>${esc(item.exercise)} · ${esc(item.method)}</small>`:''}
          ${!code&&item.answer?`<p>填空时写下了「${esc(item.answer)}」</p>`:''}
          ${item.feedback?`<p class="study-result">${esc(item.feedback)}</p>`:''}
          ${item.previous?`<details><summary>上一次尝试</summary><p>${esc(item.previous.problem)}</p><code>${esc(item.previous.answer)}</code><p>${esc(item.previous.feedback)}</p></details>`:''}
          ${link}<small>${esc(review)}</small>
        </article>`
      }).join('')
      return tabs+`<div class="study-heading"><p class="plan-kicker">${icon('book')} 自学手记 · ${book.total||0} 篇</p>
        <h3>${esc(['翻学习手记','回读手机摘录','查阅公开资料','写 Python 小练习','合上资料复习'].includes(s.activity)?s.activity+' · '+s.goal:'最近在琢磨什么')}</h3>
        ${h.study_error?note(h.study_error):''}</div>`+
        learningView(h,p.archive)+
        (cards?'<div class="study-shelf">'+cards+'</div>':note('空闲时，她可以自己选题、查资料或写一小段程序。第一篇手记会留在这里。'))+
        note('显示最近五篇。阅读按填空是否符合原文判定，对照改对不计独立通过。编程按实际用例判题。')
    }
    if(tab==='life'){
      const activity=l.mode==='sleep'?'睡着了':l.mode==='meal'?'正在吃'+l.food:s.activity
      return tabs+`<section class="day-two"><div>${preview(true)}<div class="day-head"><small>${l.night?'夜里':'今天'}　·　模拟作息</small><h3>${esc(activity)}</h3>
        ${l.until?`<small>预计 ${fmt(l.until)} ${l.mode==='sleep'?'醒来':'吃完'}</small>`:''}</div>
        ${meter('饥饿感',l.hungry)}${meter('困意',l.tired)}</div><div>
        ${s.test_controls?toggle('跟着时间吃饭、睡觉','routine_on',s.routine_on)+toggle('自主探索和创作','living_on',s.living_on)+toggle('关掉页面也继续生活','background',s.background):note(s.background?'离开页面后，数字人也会继续生活。':'页面关闭时，探索和创作会暂停。')}
        ${note('后台活动需要本机服务运行。自动构思和自学合计每天最多 '+h.limit+' 次，另有阅读和语音费用。关掉后台活动后，时钟和约定仍运行。')}
        ${title('最近的日常')}${l.log.length?l.log.slice().reverse().map(e=>`<div class="day-line"><time>${date(e.at)}</time>${esc(e.label)}</div>`).join(''):note('今天还没有作息记录。')}
        ${btn('看看她的手记','journal','book','wide')}</div></section>`
    }
    if(tab==='room'){
      const plan=h.plan
      return tabs+`<div class="home-focus"><div class="window-zone">${preview(true)}
        ${h.actions?.open?`<div class="window-sound"><span>${icon('rain')} ${h.ajar?'窗开了一条缝':'窗户合着'} · ${s.world.rain.value==='on'?'雨中':'雨停了'}</span>
          ${s.world.rain.value==='on'?btn('听听雨声','room-rain','sound'):''}
          ${s.test_controls?btn(h.ajar?'关窗':'开条缝',h.ajar?'home:shut':'home:open'):''}</div>`:''}
        </div><div class="home-stats">
        <span>${icon('coffee')} ${h.degrees==null?'茶杯空着':h.degrees+' °C'}</span>
        <span>${icon('fern')} 盆土 ${Math.round(h.wet*100)}%</span>
        <span>${h.swatch?`<i style="background:${h.swatch}"></i> ${h.swatch}`:icon('palette')+' 等待调色'}</span></div>
        ${h.inventory?`<details class="note"><summary>茶水台 · 食盒还剩 ${Object.keys(h.inventory.food).length} 份</summary><p>${Object.values(h.inventory.food).map(esc).join("、")||"今天的食物已取完"}。每天补充一次，都是现成的。${h.inventory.in_hand?"手里拿着"+esc(h.inventory.in_hand)+"。":""}</p></details>`:""}
        ${recentTrial(h)}
        <div class="home-below"><section>
        <p class="plan-kicker"><i class="dot"></i> ${esc(s.activity)}</p>
        ${plan?`<h3>${esc(plan.title)}</h3><p>${esc(plan.purpose)}</p>
          <ol>${plan.steps.map((k,i)=>`<li class="${i<plan.index?'past':i===plan.index?'next':''}">${plan.missed?.includes(i)?'未完成 ·':i<plan.index?'✓':i+1} ${esc(h.actions[k])}</li>`).join('')}</ol>
          ${plan.adjusted?note('刚才的结果改变了接下来的步骤。'):''}`:`<h3>${esc(h.job?.label||h.location||'她有一间自己的画室。')}</h3>`}
        ${plan?.earlier?note('接着《'+plan.earlier.title+'》想下去　'+plan.earlier.question):
          !plan&&h.pursuit?note('还惦记着 · '+h.pursuit.when+'　'+h.pursuit.question):''}
        ${h.favorite?note('最近想再'+h.favorite):''}
        ${h.last_error?note('上次创作　'+h.last_error):''}
        ${s.test_controls?(plan||h.job||['想自己的事','创作中'].includes(s.activity)?btn('先歇一会','home:stop','pause','wide'):btn('让她自己决定','home:self','spark','wide strong')):''}
        </section><section><p class="plan-kicker">${s.test_controls?'邀请她试试':'最近的足迹'}</p>
        ${s.test_controls?`<div class="things">${Object.entries(label).map(([k,x])=>btn(x,'home:'+k,k==='fan'?'motion':stations[k])).join('')}</div>`:
          h.episodes.slice(0,4).map(e=>`<p class="day-line"><time>${fmt(e.at)}</time>${esc(e.label)}${!e.ok?' · 没成功':''}</p>`).join('')||note('她在房间里走走，偶尔会试试新鲜事。')}
        </section></div></div>
        ${title('房间里的发现　·　模拟环境')}
        ${h.episodes.map(e=>`<p class="day-line"><time>${fmt(e.at)}</time>${esc(e.effect)}${e.lesson?`<small>${esc(e.lesson)}　·　${h.skills[e.lesson]?.count||1} 次</small>`:''}</p>`).join('')||note('她会记下自己的尝试和结果。')}`
    }
    if(tab==='works')return tabs+portfolio(h,s)
    const peek=Object.hasOwn(p.desk?.apps||{},app)
    const screen=`<div class="phone-side">${device(p,s,now,false,peek?app:'')}</div>`
    if(peek)return tabs+`<section class="phone-two">${screen}<div class="notes-side">${panel(p,app,audio)}</div></section>`
    const filter=!s.test_controls&&p.apps[app]?app:''
    const visible=filter?p.notes.filter(n=>(n.app||'bili')===filter):p.notes
    const rows=visible.map(n=>{
      const disputed=n.status==='questioned'
      return `<article class="entry reading-note"><h3>${esc(n.term||n.topic)}${disputed?'<em>待核实</em>':n.aged?'<em>往期</em>':''}<time>${esc(p.apps[n.app||'bili'])}　${date(n.at)}</time></h3>
        ${n.published?`<small>发表于 ${esc(n.published)}${n.term?'　·　'+esc(n.occasion):''}</small>`:''}
        ${n.parent?`<small>顺着上次的问题　${esc(n.studied)}</small>`:''}<p>「${esc(n.take)}」</p>${n.question?'<small>还想知道　'+esc(n.question)+'</small>':''}
         ${n.device?'<small>安卓 · '+esc(n.device['状态'])+(n.device['内容核对']?' · 读到相同原文':n.device['核对到同一标题']?' · 同名页面已核对':n.device['核对到同一标题']===false?' · 未核对到同名页面':'')+'</small>':''}
        ${n.comments?.length?'<details><summary>公开留言 · '+n.comments.length+' 条，仅供参考</summary>'+n.comments.map(t=>'<p>'+esc(t)+'</p>').join('')+'</details>':
          ''}
        ${n.device?.['评论入口']?'<small>'+esc(n.device['评论入口'])+(n.device['可见留言数']===0&&n.device['评论入口']!=='这页没显示留言'?' · 没有可用摘录':'')+'</small>':''}
        <details><summary>查看${n.title_only?'标题':n.term?'摘录':'公开摘要'}出处</summary>
        <a href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">${esc(n.title)} ${icon('external')}</a>
        </details></article>`
    }).join('')
    const q=p.screen
    const sub=q?appName(p,q.app)+' · '+phases[q.stage]:p.want?'现在想弄明白':p.follow?'还想看看 · '+p.follow:'手机里的小事'
    const line=q?q.title||q.cards[q.cursor]?.title||(q.local?'正在'+phases[q.stage]:'在找和「'+p.reading+'」有关的内容…'):p.curiosity||p.notes[0]?.question||'有时候，会为了一件小事翻上半天。'
    return tabs+`<section class="phone-two">${screen}
      <div class="notes-side"><div class="day-head"><small>${esc(sub)}</small><h3>${esc(line)}</h3><small>${esc(p.reason&&p.want?p.reason:'今天自行浏览 '+p.today+' 次')}</small></div>
      ${!s.test_controls?(filter?btn('全部已读','archive:','book'):''):q?btn('放下手机','put-down','pause','wide'):`<div class="read-next">
        <select id="phone-app" aria-label="选择应用">${Object.entries({...p.apps,auto:'她来挑'}).map(([k,v])=>`<option value="${k}" ${app===k?'selected':''}>${esc(v)}</option>`).join('')}</select>
        <select id="phone-topic" aria-label="选择阅读方向"><option value="">让她自己选</option>${p.choices.map(t=>`<option ${topic===t?'selected':''}>${esc(t)}</option>`).join('')}</select>
        ${btn('现在读一条','read-now','book','strong')}</div>`}
      ${p.archive?.read?note(`长期留存 ${p.archive.read} 条公开摘录，涉及 ${p.archive.subjects} 个话题。已在对话中用过 ${p.archive.used} 条。`):''}
      ${p.error?note('上次没有写进笔记　'+p.error):''}
      ${s.test_controls?toggle('空闲时自己翻手机','phone_on',s.phone_on):''}
      ${note(!s.phone_on?'当前未允许联网阅读。':!s.retain?'临时对话期间暂停阅读。':!s.initiative?'已关闭主动互动，自动阅读也暂停。':'每天最多自主检索 '+p.limit+' 次。网页资料由 DeepSeek 提供。只有在专用安卓上核对过的页面才标注客户端记录。')}
      ${!filter?recent(p):''}${inbox(h,s.test_controls)}${title((filter?p.apps[filter]+' · 已读':'她记下的事')+'　·　'+visible.length)}${rows||note('看到有意思又能核对出处的内容时，她会记下来。')}</div></section>`
  }

function plate(w){
    if(w.kind==='旋律')return `<div class="scores">${w.tune.map((n,i)=>`<i style="height:${12+n*1.9}px;animation-delay:-${i*.16}s"></i>`).join('')}</div>`+btn('听这段旋律','tune:'+w.id,'play')
    if(w.kind!=='明信片')return ''
    const hue=w.color, sky=w.colors[0]||'#efb590',lake=w.colors[1]||'#23536b'
    const id='card-'+w.id
    return `<svg class="little-art" viewBox="0 0 560 216" role="img" aria-label="用她画板里的颜色绘制的桥">
      <defs><linearGradient id="${id}" x1=".3" x2=".4" y1="0" y2="1">
      <stop stop-color="${hue}"/><stop offset=".63" stop-color="${sky}"/><stop offset="1" stop-color="${lake}"/></linearGradient></defs>
      <path d="M0 0H560V216H0Z" fill="url(#${id})"/><circle cx="359" cy="68" r="34" fill="#fff2c0"/>
      <path fill="${hue}" d="M0 74L72 55L160 101L212 88L303 114L398 99L483 60L560 81V151H0Z" opacity=".86"/>
      <path d="M0 145H560V216H0Z" fill="${lake}" opacity=".42"/>
      <g stroke="#ffe7bc" fill="none" stroke-width="2.8">
      <path d="M110 155V45M446 155V45M0 119Q42 120 110 52Q278 173 446 52Q519 121 560 119M0 125H560"/>
      ${Array.from({length:23},(_,j)=>`<path d="M${124+14*j} 125V${53+59*(1-((j-11)/12)**2)}" stroke-width=".82"/>`).join('')}
      ${Array.from({length:29},(_,j)=>`<path d="M${j%3===1?297+((j*31)%88):((j*133)%520)} ${155+j*2}h${5+j%7*5}" opacity=".5"/>`).join('')}
      </g></svg>`
  }
  function portfolio(h,s){
    const sourceOf=w=>{
      const n=w.reading&&s.phone?.notes?.find(x=>x.id===w.reading)
      if(!n)return ''
      if(n.status!=='read'||s.phone.interest[n.topic]<-1)return '<small>这份阅读材料已暂停引用</small>'
      return `<a href="${esc(n.url)}" rel="noopener noreferrer" target="_blank">灵感来自${esc(s.phone.apps[n.app])} · ${esc(n.topic)} ${icon('external')}</a>`
    }
    function thread(w){
      if(!w.question)return ''
      const status=w.continued_by?'后来做了《'+w.continued_by+'》':w.dropped?'先放下了':
        h.plan?.earlier?.id===w.id?'正在接着试':h.pursuit?.id===w.id?h.pursuit.when:w.when
      return `<small class="own-question">${icon('book')} ${esc(status)}<br>${esc(w.question)}</small>`
    }
    function produced(w){
      if(!w.asset)return plate(w)
      const url='/api/studio/asset/'+Number(w.asset)
      const media=w.format==='loop'?`<video class="program-art" controls loop muted playsinline preload="metadata" src="${url}"></video>`:
        w.format==='plot'?`<img class="program-art" src="${url}" loading="lazy" alt="${esc(w.title)}">`:''
      const ref=w.reference
      return media+`<a href="${url}" download="${esc(w.title)}.${{plot:'png',loop:'mp4',timer:'json'}[w.format]}">下载${w.format==='timer'?'自测记录':'作品'} ${icon('external')}</a>`+
        (ref&&ref.url.startsWith('https://github.com/')?`<a href="${esc(ref.url)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">参考 ${esc(ref.repo)} · ${esc(ref.license)}</a>`:'')
    }
    const works=h.works.map(w=>`<article class="work"><div><span>${esc(w.kind)}${w.feeling?'　·　'+esc(w.feeling):''}</span><time>${date(w.at)}</time></div>
      ${w.earlier?`<small class="own-question">从《${esc(w.earlier.title)}》接着想<br>${esc(w.earlier.question)}</small>`:''}
      <h3>${esc(w.title)}</h3>${produced(w)}<p>${esc(w.body)}</p>${w.imagination?`<small>由此想象的画面</small><p>${esc(w.imagination)}</p>`:''}<small>${esc(w.source)}</small>
      ${w.evidence?.length&&!w.imagination?`<details><summary>看看她做了什么</summary>${w.evidence.map(v=>`<p class="seen-word">${esc(v)}</p>`).join('')}${sourceOf(w)}</details>`:sourceOf(w)}
      ${thread(w)}</article>`).join('')
    return `<div class="art-intro"><p>${esc(h.plan?.purpose||h.pursuit?.question||h.question||'她在画室里做的小东西，都留在这里。')}</p>
      ${s.test_controls&&!h.plan?btn('由她自己构思','home:self','spark'):btn('去看她的房间','day:room','home')}</div>
      ${h.workshop?.status?note(h.workshop.status):''}
      ${h.workshop?.tools?.length?`<details class="note"><summary>亲手写过的工具 · ${h.workshop.tools.length}</summary>${h.workshop.tools.map(t=>`<p>${esc(t.title)} · 第 ${t.revision} 版 · 实际运行 ${t.uses} 次</p>`).join('')}</details>`:''}
      <a class="creator-link" href="/creator.html" target="_blank" rel="noopener noreferrer">抖音创作${h.works.some(w=>w.share)?' · 看她挑出的作品':''} ${icon('external')}</a>
      ${note('作品先保存在这台电脑上。创作可以包含想象，实际操作见每件作品的记录。')}
      <div class="work-shelf">${works||`<button data-do="day:room">${preview(true)}</button>`}</div>`
  }
  return {preview,body,device}
}
