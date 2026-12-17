// Only sound design. Speech, including any spoken preface, stays with MAX.
// A turn can own one intake and one different sound during a long wait.
// Use server time only for freshness, and a monotonic local clock for playback.
const noCue=/别(?:说|出声|打断|插话|回答|回我)|安静|静音|不用(?:说|回|答)|等我(?:说|一下)|听我(?:说|讲)完|没(?:讲|说)完|我还在说|不要(?:回|说|出声|插话)|闭嘴|^停[了吧下！。 ]*$|^.{0,2}[…，,]$|听着就好|不许说|你先听|别回|保密|隐私|转账|支付|我去睡|晚安|验证码|密码|自杀|急救/
const held=new Set(['loss','strain','hurt','limit','correction','fear','panic','impatient'])
function profile(s,m){
  const r=s.state.response
  const fresh=r&&!r.external&&r.at>=m.at-.25&&r.at<=m.at+2.5
  const cue=fresh?r.cue:''
  const strong=fresh&&r.peak>.54
  const tired=(s.state.life?.tired||0)>.74
  const careful=held.has(cue)||['难过','担心','害怕','慌张','生气'].includes(s.emotion?.name)
  const rise=!!strong&&!careful&&!tired&&(r.flash>.4||['alarm','good_news'].includes(cue))
  const wonder=!!strong&&!careful&&!tired&&cue==='puzzled'
  return {tired,careful,rise,wonder,cue}
}

export function turnSounds({audio,allowed,voice,random=Math.random,now=()=>performance.now(),later=setTimeout,cancel=clearTimeout}){
  let seen=null,active=null,timer=null,previous='',lastAt=-Infinity,lastVoiced=-Infinity
  function stop(){
    if(timer!==null)cancel(timer)
    timer=null
    active=null
    audio.stopThought()
  }
  function choose(p,voiced){
    if(!voiced)return p.rise?['gasp','light']:p.careful||p.tired?['nose','exhale','light']:['light','nose']
    if(p.rise)return p.cue==='good_news'?['bright-0']:['startled-0']
    if(p.wonder)return ['wonder-0','muse-1']
    return ['hum-0','muse-0','hum-1','hum-2','muse-1']
  }
  async function tick(turn,second=false){
    if(turn!==active)return
    timer=null
    const time=now()
    if(!allowed()||time>turn.due+500||audio.active||time-lastAt<1900){stop();return}
    // Wait for the server to release its spoken preface. Never make two
    // overlapping sounds because a snapshot arrived a few frames later.
    if(second&&turn.reflecting){turn.reserved=time;return}
    const p=turn.p
    const canVoice=voice()==='lingxin'&&!p.careful&&time-lastVoiced>14500
    const voiced=canVoice&&(second?!turn.voiced:p.rise||p.wonder||random()<.36)
    // Don't play an exclamation several seconds after the event.
    if(second&&(!voiced||p.rise||p.wonder||p.tired)){stop();return}
    const choices=choose(p,voiced).map(x=>voiced?'lingxin-'+x:x).filter(x=>x!==previous)
    if(!choices.length)return
    const name=choices[Math.floor(random()*choices.length)]
    const started=await audio.play(name,{thought:true,force:true,
      gain:voiced?(p.tired?.52:.68):p.rise?.72:.57,rate:(p.tired?.93:.98)+random()*.06})
    if(turn!==active||!started)return
    previous=name;lastAt=time;turn.voiced=voiced
    if(voiced)lastVoiced=time
    if(!second&&!voiced&&canVoice&&!p.rise&&!p.wonder&&!p.tired){
      const delay=2600+random()*1400
      turn.due=now()+delay
      timer=later(()=>tick(turn,true),delay)
    }
  }
  function observe(s,first=false){
    const m=s?.messages?.at(-1)
    if(!m||m.role!=='user'||!['speech','text'].includes(m.source)||!m.id){stop();return}
    if(active&&active.id!==m.id)stop()
    const state=s.state
    if(first||s.listening_elsewhere||state.retain===false||state.busy||state.quiet||state.presence!=='here'||
       state.life?.mode==='sleep'||s.attention?.holding||noCue.test(m.text)||
       s.actions?.some(a=>a.status==='pending'&&(a.at==null||a.at>=m.at-.35)&&['breath','murmur','speak','sing'].includes(a.kind))){
      seen=m.id;stop();return
    }
    if(s.phase!=='thinking'){stop();return}
    const p=profile(s,m)
    if(active){
      active.p=p
      active.reflecting=s.harness?.reflecting
      if(active.reserved&&!active.reflecting){
        const turn=active,elapsed=now()-turn.reserved
        turn.reserved=0
        if(elapsed<5000){
          const delay=140+random()*250
          turn.due=now()+delay
          timer=later(()=>tick(turn,true),delay)
        }
      }
    }
    if(seen===m.id)return
    seen=m.id
    if(!allowed()||s.now-m.at>2.5||s.now<m.at-.2||now()-lastAt<4200)return
    // Unlike a typed message, an ASR turn has already waited for endpointing.
    const delay=(p.rise?320:p.wonder?470:p.careful?800:m.source==='speech'?430:660)+random()*320
    const turn=active={id:m.id,p,due:now()+delay,reflecting:s.harness?.reflecting}
    timer=later(()=>tick(turn),delay)
  }
  return {observe,stop}
}
