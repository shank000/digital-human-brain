// This function runs in the ephemeral loopback test page. No live user state is read.
async ({rows,levels,segments,fps})=>{
  const {performanceTrack}=await import('./portrait.js')
  const {anime}=await import('./anime.js')
  const [room,actor,mark]=await Promise.all(['assets/rain-studio.png','assets/digitalhuman-ginkgo.png','mark.svg'].map(async path=>{
    const image=new Image()
    image.src='./'+path
    await image.decode()
    return image
  }))
  const screen=document.createElement('canvas')
  screen.width=1280;screen.height=720
  document.body.replaceChildren(screen)
  const g=screen.getContext('2d',{alpha:false})
  const bust=document.createElement('canvas')
  const draw=anime(bust,actor)
  let seed=6154
  const rand=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296)
  const track=performanceTrack(rand)
  const drops=Array.from({length:72},()=>[rand()*630+210,rand()*550,23+rand()**2*177])
  let step=-1,mood={name:'平静',expression:'soft',intensity:.41},energy=0
  const label=(s,x,y,size,color,strong=false)=>{
    g.fillStyle=color
    g.font=(strong?'600 ':'')+size+'px "Microsoft YaHei UI","Microsoft YaHei",sans-serif'
    g.fillText(s,x,y)
  }
  function lines(s,y,size,color){
    let line=''
    g.font=size+'px "Microsoft YaHei UI","Microsoft YaHei",sans-serif'
    for(const ch of s){
      if(g.measureText(line+ch).width>426&&!/[，。！？”…；、]/.test(ch)){
        label(line,776,y,size,color)
        y+=size*1.65
        line=''
      }
      line+=ch
    }
    if(line)label(line,776,y,size,color)
  }
  const tint=g.createLinearGradient(525,0,1210,0)
  tint.addColorStop(0,'#08181900');tint.addColorStop(.37,'#09191edc');tint.addColorStop(1,'#0b1519fb')
  const shadow=g.createLinearGradient(0,0,0,720)
  shadow.addColorStop(0,'#08111670');shadow.addColorStop(.17,'#08111600')
  shadow.addColorStop(.65,'#040b0e00');shadow.addColorStop(1,'#07151bdd')
  const dt=1/fps
  window.render=n=>{
    const begin=segments[step+1]?.at===n
    if(begin)step++
    const {mode,index,at}=segments[step],r=rows[index]
    const age=(n-at)/fps,t=n/fps
    const speaking=mode==='reply'
    if(begin){
      if(mode==='hear')track.attend(.96)
      if(speaking||mode==='quiet'){
        mood=r.emotion
        track.attend(0)
        for(const move of r.moves)track.act(move.kind,move.args)
      }
      track.update({phase:speaking?'speaking':mode==='think'?'thinking':mode==='reading'?'reading':'idle',state:{presence:'here',life:{mode:mode==='sleep'?'sleep':'awake'}},emotion:mood})
    }
    const [level,round,wide]=levels[n]
    const pose=track.step(dt,level,round,wide)
    draw(pose,dt)
    g.drawImage(room,0,0,1280,720)
    for(const [x,y,v] of drops){
      g.fillStyle='rgba(206,243,253,'+(.05+v*.00053)+')'
      g.fillRect(x,(y+t*v)%525,1,v*.07)
    }
    g.drawImage(bust,44,1,649,865)
    g.fillStyle=tint;g.fillRect(0,0,1280,720)
    g.fillStyle=shadow;g.fillRect(0,0,1280,720)
    g.drawImage(mark,46,38,38,38)
    label('数 字 人',96,67,23,'#fff1e3',true)
    label('D I G I T A L  H U M A N',169,66,13,'#ffe2c0',true)
    label(r.day?'她 的 日 常   /   回 放':'动 漫 互 动 回 放',776,69,16,'#ecd9c5')
    label('0'+(index+1)+'   /   0'+rows.length,1138,69,15,'#dbd1c4')
    g.fillStyle='#ffffff42';g.fillRect(776,96,437,1)
    g.fillStyle='#ffcca4';g.fillRect(776,95,437*(n+1)/levels.length,2)
    const show=mode!=='idle'&&mode!=='reset'
    g.globalAlpha=mode==='hear'?Math.min(1,.2+age*5):1
    if(show){
      label(r.topic?'空闲时 · 主动阅读':r.day&&index===0?'麦克风 · 模拟输入':'你',776,179,18,'#b9d7d8',true)
      lines(r.line,230,28,'#f2fafd')
    }else label(mode==='idle'?(r.day?'房间里的一天':'初次见面'):'新一轮对话',776,237,29,'#f7e5d4')
    g.globalAlpha=1
    energy=energy*.68+level*.32
    for(let i=0;i<10;i++){
      const h=2+(.3+Math.sin(i*13-t*8)**2)*(3+energy*24)
      g.fillStyle='#ffcca2';g.fillRect(777+i*4.5,344-h/2,2.1,h)
    }
    label('数字人',836,350,19,'#ffcca2',true)
    const subtitle=mode==='reading'?'读一条关于「'+r.topic+'」的视频简介':mode==='sleep'?'睡着了…':speaking||mode==='end'?r.reply:mode==='think'?'在想你刚才说的话':mode==='quiet'&&!r.holding?'看向窗外':'在听'
    if(show){
      g.globalAlpha=(speaking||mode==='think')?Math.min(1,.25+age*6):1
      lines(subtitle,404,speaking||mode==='end'?25:23,speaking||mode==='end'?'#ffefe3':'#9eb0b4')
    }
    g.globalAlpha=1
    g.fillStyle='#ffffff26';g.fillRect(776,605,437,1)
    label('心 境',776,655,16,'#9eafb0')
    label(mode==='sleep'?'小憩':mood.coexisting?.length?mood.coexisting.join(' · '):mood.name,844,656,20,'#f5e6d7')
    label('合成语音',1146,655,15,'#b2bfc1')
    return screen.toDataURL('image/jpeg',.946).split(',')[1]
  }
}
