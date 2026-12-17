// A restrained performance for the original bust. Times are in seconds, angles in radians.
// Facial channels: lip corner pull, brow raise, inner brow raise, aperture, head inclination.
import {focusAt,sweepAt} from './reading.js'
const moods={
  soft:    [ .00, .00, .00, .00, .00],
  warm:    [ .48, .15, .02,-.06, .15],
  joy:     [ .95, .28, .00,-.19, .08],
  curious: [-.13, .52, .08, .14, .62],
  concern: [-.80,-.18, .86, .08, .44],
  sad:     [-1.05,-.35, .84,-.16, .26],
  puzzled: [-.27, .37, .35, .05, .68],
  impatient:[-.65,-.33,-.29,-.23,-.34],
  firm:    [-.87,-.59,-.42,-.09,-.24],
  surprise:[-.34,1.16,.31,.40,-.09],
  startle: [-.82, .83, .98, .37,-.38],
  fear:    [-.95, .46,1.14, .29,-.29],
  rest:    [-.22,-.22, .03,-.17, .26]
}
const clamp=(v,limit=1)=>Math.max(-limit,Math.min(limit,v))
const ease=v=>{v=Math.min(1,Math.max(0,v));return v*v*(3-2*v)}
const pulse=(t,a,b,c,d)=>ease((t-a)/(b-a))*(1-ease((t-c)/(d-c)))
const follow=(x,y,s,dt)=>x+(y-x)*(1-Math.exp(-s*dt))

export function performanceTrack(random=Math.random){
  let routine='awake', reading=false, onDevice=false, held=false, glancing=false, eyelids=0,swipeAt=-10,tapAt=-10,pageAt=null
  let t=0,face='soft',mixed=false,scale=1,phase='idle',quiet=false
  let gesture='',age=5,gazeAge=9,gazeX=0,gazeY=0,listenTo=0,listenSince=-5
  let blinkAt=1.04,freeAt=2.6,freeUntil=0,dx=0,dy=0,blinkLength=.22
  let speechBeat=0,beatAt=-2,lastLevel=0,changed=-10,seen=false,replyAge=8,smileEyes=false
  const p={yaw:0,pitch:0,roll:0,x:0,y:0,chest:0,phone:0,gripX:546,gripY:1080,fixation:0,scanX:0,scanY:0,swipe:0,blink:0,lookX:0,lookY:0,
           yawning:0,smile:0,brow:0,inner:0,skeptic:0,aperture:0,jaw:0,round:0,wide:0,lean:0}
  let pauseAt=-100,pauseLength=.5,pauseSide=1,drowsy=0,yawnAt=-10,yawnSpan=4.25,softYawn=false
  let foreground=null, onset=0, base='soft', floor=.2, layered=false,considerAt=-100
  let voiced=null,spokenAt=0,liftSpeed=0,emphasisAt=-10
  let pride=0,conflicted=0,facets=[],privately=0,facetsAt=0,inhaleAt=-20,breathSpan=1,breathKind="",shyAt=-20,shyLevel=0,shyToken=null
  function emotion(value){
    const next=value.expression in moods?value.expression:'soft'
    const wave=value.pulse
    facets=Object.entries(value.expressions||{}).filter(([k,a])=>k in moods&&a>0)
    privately=value.reserved||0
    pride=value.pride||0
    conflicted=value.hesitation||0
    const token=wave?.seq??value.shade
    if(['害羞','尴尬','心虚','难为情','羞怯','胆怯','难堪','忐忑'].includes(value.shade)&&shyToken!==token){
      shyToken=token;shyAt=t;shyLevel=.42+.55*privately
    }else if(!['害羞','尴尬','心虚','难为情','羞怯','胆怯','难堪','忐忑'].includes(value.shade))shyToken=null
    facetsAt=t
    layered=value.baseline in moods
    if(wave && wave.expression in moods && wave.decay>0){
      const elapsed=Math.max(0,wave.age||0)
      if(foreground?.seq!==wave.seq||foreground?.at!==wave.at){
        onset=t-elapsed
        changed=onset
        // A startled look opens before it blinks. Don't freeze it closed at the peak.
        if(elapsed<.2&&blinkAt>=t&&blinkAt<t+.58)blinkAt=t+.64+random()*.35
      }else if(t-onset+.14<elapsed)onset=t-elapsed
      foreground=wave
    }else{
      if(seen&&face!==next&&!layered)changed=t
      foreground=null
    }
    base=layered?value.baseline:'soft'
    floor=value.floor??.22
    seen=true
    face=next
    mixed=value.coexisting?.[0]==='欣喜'&&value.coexisting.length>1
    scale=layered?floor:.72+.49*(value.intensity??.52)
  }
  function update(s){
    if(s.phase==='speaking'&&phase!=='speaking')replyAge=0
    if(s.phase==='thinking'&&phase!=='thinking')considerAt=t
    phase=s.phase
    routine=s.state.life?.mode||'awake'
    drowsy=s.state.routine_on===false||routine!=='awake'?0:ease(((s.state.life?.tired??0)-.54)/.41)
    held=!!(s.state.phone?.held&&s.state.phone.screen)
    glancing=held&&s.state.phone.together&&s.state.target==='user'
    reading=routine==='awake'&&(held||s.phase==='reading'&&s.state.phone?.screen?.app!=='document'||s.state.activity==='翻手机')
    if(routine!=='awake'||reading||phase!=='idle')yawnAt=-10
    const screen=s.state.phone?.screen
    onDevice=!!(screen?.on_device||s.state.phone?.android?.step)
    if(screen&&screen.at!==pageAt){
      if(screen.stage==='scroll'&&screen.cursor>0)swipeAt=t
      if(['type','open','choose','read','saved'].includes(screen.stage))tapAt=t
    }
    pageAt=screen?.at
    quiet=s.state.quiet||s.state.busy||s.state.presence==='away'
    emotion(s.emotion)
  }
  function attend(seconds){
    if(seconds>0 && t>=listenTo){
      yawnAt=-10
      listenSince=t
      freeUntil=t
      gazeX=gazeY=0
      freeAt=t+3
    }
    listenTo=t+seconds
  }
  function act(kind,a){
    if(kind==='expression')emotion(a)
    if(kind==='breath'){
      inhaleAt=a.name==='stop'?-20:t
      breathSpan=Math.max(.25,a.seconds||.74)
      breathKind=a.name
    }
    if(kind==='hesitate'){
      pauseAt=t
      pauseLength=Math.max(.16,Math.min(35,a.seconds||.42))
      pauseSide=random()<.5?-1:1
      if(blinkAt-t>.16&&random()<.46)blinkAt=t+.09
    }
    if(kind==='accent')emphasisAt=t
    if(kind==='voicing'){
      emphasisAt=-10
      pauseAt=-100
      voiced=a.expression in moods?a:null
      spokenAt=t
    }
    if(kind==='gaze'){
      gazeX=clamp((a.yaw||0)/39)
      gazeY=clamp(-(a.pitch||0)/34)
      gazeAge=0
      freeUntil=t
      freeAt=t+5
    }
    if(kind==='gesture'){
      gesture=a.name
      age=0
      if(gesture==='yawn'&&phase==='idle'&&routine==='awake'&&!reading){
        yawnAt=t
        softYawn=Boolean(a.soft)
        yawnSpan=Math.min(6,Math.max(3.1,a.duration||4.25))
      }else yawnAt=-10
      smileEyes=gesture==='smile'&&Math.abs(t-blinkAt)>.58
      if(smileEyes&&blinkAt-t<1.6)blinkAt=t+2.4
      if(gesture==='blink'){blinkAt=t+.04;blinkLength=.30}
    }
    if(kind==='stop'){
      voiced=null;pauseAt=-100;yawnAt=-10;inhaleAt=-20;emphasisAt=-10
      gesture='';age=4;gazeX=gazeY=0;gazeAge=8
      freeUntil=t;listenTo=t;speechBeat=0
      p.jaw=p.round=p.wide=0
    }
  }
  function step(dt,level=0,o=0,i=0,reduced=false){
    dt=Math.min(.12,dt)
    t+=dt;age+=dt;gazeAge+=dt;replyAge+=dt
    const listening=t<listenTo
    const asleep=routine==='sleep'&&!listening&&phase==='idle'&&level<.04
    const eating=routine==='meal'&&!listening&&phase==='idle'&&level<.04
    const thinking=phase==='thinking'||phase==='initiating'||phase==='writing'||phase==='planning'||phase==='creating'||phase==='studying'
    const drift=reduced?0:quiet?.58:1
    const talk=level>.04
    if(listening||talk||asleep||reading)yawnAt=-10
    const u=(t-yawnAt)/yawnSpan
    // The softer take contains a brief intake, then an earlier voiced release.
    const yawn=reduced?0:softYawn?.88*pulse(u,.05,.31,.50,.82):pulse(u,.04,.42,.55,.87)
    const inhale=reduced?0:softYawn?pulse(u,0,.23,.34,.79):pulse(u,0,.34,.48,.94)
    const sleepy=drowsy*(listening?.65:talk?.77:1)*(reduced?.45:1)
    const shy=reduced||asleep||reading?0:shyLevel*pulse(t-shyAt,.12,.67,1.03,2.36)
    const airAt=(t-inhaleAt)/breathSpan
    const air=reduced||talk||listening?0:pulse(airAt,0,.25,.53,1)
    const liftAir=breathKind==='cycle'?air*(1-1.8*ease((airAt-.37)/.34)):['gasp','light'].includes(breathKind)?air:-air
    const gasp=breathKind==='gasp'?air:0, release=breathKind==='release'?air:0
    const droop=drift*sleepy**2*pulse((t+1.4)%8.4,3.5,4.66,5.09,6.65)
    if(t>blinkAt+blinkLength){
      blinkAt=t+2.15+random()*3.55
      blinkLength=.187+random()*.065+.32*sleepy
    }
    const closing=Math.max(pulse((t-blinkAt)/blinkLength,0,.37,.49,1),smileEyes&&gesture==='smile'?pulse(age,.42,.59,.72,.94):0)
    eyelids=follow(eyelids,asleep?1:0,asleep?4.4:10,dt)
    p.blink=Math.max(eyelids,(reading?.16:.32)*droop,.19*shy,reduced&&gesture!=='blink'?0:closing,reduced?0:pulse(u,.12,.36,.62,.86)*.96)
    if(t>freeAt){
      freeAt=t+3.9+random()*4.3
      freeUntil=t+.57+random()*.98
      dx=(random()>.48?1:-1)*(.33+random()*.31)
      dy=.08+random()*.34
    }
    const explicit=gazeAge<3.8
    const free=!listening&&!thinking&&!talk&&!explicit&&t<freeUntil&&age>1.45
    // Use the event's age, never restart a smile when the websocket sends another snapshot.
    const elapsed=t-onset
    const decay=foreground?foreground.peak*Math.exp(-Math.max(0,elapsed-foreground.hold)/foreground.decay):0
    const swelled=foreground?.expression||face
    const flash=(foreground?.flash||0)*pulse(elapsed,0,.10,.39,.93)
    const spark=flash>0||swelled==='surprise'||swelled==='startle'||swelled==='fear'||swelled==='firm'||swelled==='impatient'
    const upper=ease(elapsed/(spark?.12:.21))
    const lower=ease((elapsed-(spark?.018:.073))/(spark?.19:swelled==='sad'?.48:.37))
    const moment=mixed&&foreground && decay>.14
    const reaction=layered&&foreground?swelled:face
    const touched=!mixed&&reaction==='joy'?pulse(t-changed,0,.21,.38,.88)*drift:0
    const alert=drift*Math.max(flash,reaction==='startle'||reaction==='fear'?1.25*pulse(t-changed,0,.11,.37,1.17):
      reaction==='surprise'?1.13*pulse(t-changed,0,.12,.31,.74):0)
    const tremble=drift*(reaction==='fear'?1:reaction==='startle'?.57:0)*decay
    const catchBreath=tremble*(.6*Math.sin(t*26.4+.61*Math.sin(t*8.9))+.4*Math.sin(t*32.7))
    const reflective=(reaction==='sad'||mixed||reaction==='rest')?pulse(t-changed,.2,.49,1.17,1.8)*drift:0
    const swipe=reading&&!listening?(onDevice?sweepAt():pulse(t-swipeAt,0,.19,.26,.59))*drift:0
    const tap=reading&&!listening?pulse(t-tapAt,0,.063,.084,.19)*drift:0
    const glance=(!reading&&!asleep&&!listening&&reaction==='impatient')?pulse(elapsed,.14,.29,.63,1.11)*drift:0
    const pauseAge=t-pauseAt
    const wandering=pauseLength>2.2?.66+.34*Math.cos(2.35*pauseAge):1
    const pondering=listening||asleep||reading||talk?0:drift*wandering*pulse(pauseAge,0,.18,Math.max(.18,pauseLength-.42),pauseLength+.08)
    // Eye contact and putting the device down are separate choices.
    const meet=held&&(listening||glancing&&(phase!=='speaking'||replyAge<2.65))
    // A short break in eye contact, then a look back. During long waits
    // use the existing irregular glance schedule rather than a looping nod.
    const directed=explicit&&(Math.abs(gazeX)+Math.abs(gazeY)>.03)
    const forming=thinking&&!talk&&!listening&&!reading&&phase==='thinking'&&!directed
    const pauseLook=forming?pulse(t-considerAt,.2,.52,1.37,2.32):0
    const laterLook=forming&&t-considerAt>2.45&&t<freeUntil
    const thoughtX=phase==='thinking'?-.44*pauseLook+(laterLook?.84*dx:0):-.32
    const thoughtY=phase==='thinking'?.43*pauseLook+(laterLook?dy:0):.37
    const gx=listening||meet||asleep?0:shy>.02?-.53*shy:pondering>.01?pauseSide*.57*pondering:glance>0?.69*glance:reading?-.07+.036*Math.sin(2.1*t)*drift:thinking&&!directed?thoughtX*drift:explicit?gazeX:free?dx*drift:0
    const gy=listening||meet?0:shy>.02?.69*shy:pondering>.01?(reaction==='sad'?.56:-.42)*pondering:glance>0?-.63*glance:asleep?.64:reading?1.6-.15*swipe:eating?.62*drift:thinking&&!directed?thoughtY*drift:explicit&&gazeY?gazeY:free?dy*drift:reflective*.61
    const bite=eating?drift*pulse(t%9,0,.5,3.1,4.2):0
    const breath=(Math.sin((asleep?1.01:1.49)*t+.2*Math.sin(t*.53))+.13*Math.sin(2.98*t-.6))*drift*(1-inhale)
    const engage=listening?pulse(t-listenSince,0,.33,.46,1.03):0
    const e=pulse(age,0,.26,.65,1.25)
    const smile=gesture==='smile'?pulse(age,0,.47,1.49,2.29):0
    const response=!talk&&gesture==='listen'&&!listening?pulse(replyAge,.02,.25,.31,.68)*drift:0
    const nod=gesture==='nod'?pulse(age,.02,.31,.35,.76)-.31*pulse(age,.4,.78,.82,1.26):0
    const shake=gesture==='shake'?e*Math.sin(age*11.2):0
    const attentive=listening?1:gesture==='listen'?e:0
    const pause=gesture==='pause'?e:0
    const tilt=gesture==='tilt'?e:0
    if(talk&&level>.22&&lastLevel<.18&&t>beatAt+.43){
      beatAt=t
      speechBeat=.34+level*.66
    }
    lastLevel=level
    const beat=speechBeat*pulse(t-beatAt,0,.106,.12,.39)*drift
    const mixReturn=moment?pulse(elapsed,.48,1.2,2.25,4.15):0
    const channel=index=>{
      if(!layered)return moods[face][index]*scale
      const background=moods[base][index]*floor
      if(!foreground)return background
      const attack=index===0?lower:upper
      let target=moods[reaction][index]
      if(moment&&index===0)target=-.43+.86*mixReturn
      if(moment&&index===2)target=.83-.16*mixReturn
      const weight=attack*Math.min(1,decay*1.14)
      const result=background*(1-weight)+target*weight
      return result+(moods.surprise[index]-result)*flash
    }
    // A delayed utterance keeps a trace of its original feeling as the eyes
    // settle. Do not replay the startle or override a newer event.
    if(voiced&&foreground&&voiced.seq!==undefined&&voiced.seq!==foreground.seq)voiced=null
    const speaking=(index)=>{
      let now=channel(index)
      if(facets.length&&!asleep&&!moment){
        // Express conflicting impulses in different muscles. The brows can
        // betray worry while the mouth is trying to reassure someone.
        let weight=0, target=0
        for(const [key,amount] of facets){
          const value=moods[key][index]
          const emphasis=index===2&&value>.3?1.8:index===0&&value>0?1.36:1
          weight+=amount*emphasis
          target+=value*amount*emphasis
        }
        const influence=Math.min(.60,.48*weight)*(1-flash)*Math.exp(-Math.max(0,t-facetsAt-4)/36)
        if(weight>0)now+=(target/weight-now)*influence
        if(index===0)now*=1-.35*privately
      }
      if(!voiced||asleep||moment)return now
      const strength=Math.min(.74,(voiced.intensity??.48)*(.41+.26*level+.1*beat))*ease((t-spokenAt)/.22)
      const emotional=moods[voiced.expression][index]
      return now+(emotional-now)*strength*Math.max(0,1-decay)
    }
    const shade=voiced?.nuance
    const vocalDrive=voiced&&!asleep&&!moment?Math.min(1,shade?.force??Math.max(shade?.depth||0,voiced.intensity||.5))*ease((t-spokenAt)/.26)*(1-.45*privately):0
    const accent=asleep||listening||reading&&!meet||reduced?0:pulse(t-emphasisAt,0,.09,.15,.38)
    const inquiry=voiced?.inquiry&&(!reading||meet)&&!listening&&!reduced?.94*vocalDrive:0
    const ironic=(voiced?.color==='反讽'?1:voiced?.color==='冷幽默' ? .52 : 0)*vocalDrive
    const firmVoice=(voiced?.color==='严肃'?1:voiced?.color==='认真' ? .45 : 0)*vocalDrive
    const dread=vocalDrive*(shade?.alarm||0),hollow=vocalDrive*(shade?.hollow||0)
    const stuck=voiced?.color==='僵住'?vocalDrive:0
    const lip=speaking(0)+.14*ironic-.13*firmVoice-.12*dread-.15*hollow
    const brow=speaking(1)+.14*ironic-.16*firmVoice+.11*dread
    const inner=speaking(2)+.18*hollow+.12*dread
    const aperture=speaking(3)+.16*dread-.12*hollow-.09*ironic
    const incline=speaking(4)-.025*ironic+.032*hollow
    const set=(key,target,speed)=>{p[key]=follow(p[key],target,speed,dt)}
    // The eyes acquire a target first. The neck follows and the eyes partially re-centre.
    set('lookX',gx*8.2-p.yaw*25,24)
    set('lookY',gy*3.9-p.pitch*12,22)
    set('swipe',swipe,25)
    p.tapping=tap
    // Accelerate from rest and brake at reading height. Reversing halfway
    // through a lift keeps the velocity and grip continuous.
    const raise=reading&&(!listening||held)
    const height=raise?(meet?.953:1):0
    const rate=raise?8:13
    const delta=p.phone-height,v=liftSpeed+rate*delta,fall=Math.exp(-rate*dt)
    p.phone=height+(delta+v*dt)*fall
    liftSpeed=(liftSpeed-rate*v*dt)*fall
    // Read along short lines. Return to the person before lowering the wrists.
    set('fixation',raise&&!meet?ease((p.phone-.06)/.6):0,raise?22:27)
    const point=raise&&!meet&&onDevice?focusAt():null
    set('scanX',raise&&!meet?drift*(point?2*point.x-1:onDevice?0:.64*Math.sin(t*3.2)-.25*Math.sin(t*6.4)):0,25)
    set('scanY',point?drift*(2*point.y-1):0,17)
    set('yaw',gx*.098+shake*.085+drift*(.013*Math.sin(t*1.24)+.007*Math.cos(t*.79)),shake?18:6.3)
    set('pitch',.026*p.scanY+(1-p.phone)*(.029*conflicted-.048*pride)+.038*accent-.015*inquiry+.049*sleepy+.040*droop+.047*shy-.015*liftAir-.111*inhale+(meet?.012:.061)*p.phone+.061*eyelids+.021*bite+gy*.065+nod*.104+.033*response-.028*touched-.051*alert+.028*pause+.023*beat+.034*engage-.011*breath+(reaction==='sad'?.032*(layered?decay:1):0),11)
    set('roll',.03*inquiry+.033*inhale-.015*p.phone+.059*eyelids+.078*tilt+.03*attentive+.023*incline+.014*smile+.011*breath+drift*.009*Math.sin(.87*t),7.6)
    set('lean',.023*firmVoice-.029*dread-.023*stuck-.026*inhale+.017*attentive-.047*alert-.014*tremble+.012*e+.006*beat+.005*breath,alert?10:6.7)
    set('x',drift*(3.5*Math.sin(.72*t)+1.6*Math.sin(1.51*t)),5)
    set('y',4*sleepy-6*inhale-breath*3.8+nod*5.1+pause*3,9)
    set('chest',-6.7*liftAir-14*inhale-breath*8.1-3.7*pondering-attentive*3.6-alert*6.4+catchBreath*2.1,10)
    set('skeptic',Math.min(1,.37*inquiry+.67*ironic+(reaction==='puzzled'?upper*decay*(1-flash):reaction==='impatient'?-.6*upper*decay:0)),17)
    set('smile',(1-yawn)*(.096*pride+.12*shy+smile*(1-.32*sleepy)+(1-smile)*(mixed&&!layered?-.13:lip))-(.14-.12*decay)*thinking-.046*attentive,layered?12:6)
    set('brow',Math.min(1.29,brow+.18*accent+.19*inquiry-.14*sleepy+.29*yawn+.2*pondering+.35*touched+.24*engage+.25*beat+.16*tilt+.12*smile),layered?23:8)
    set('inner',(mixed&&!layered?.67:inner)+.12*conflicted+(.21-.15*decay)*thinking+.15*attentive,layered?15:6.8)
    // A sharp intake lifts even heavy lids. Relax them briefly on the outward
    // breath without replacing the continuing expression or forcing a smile.
    const lids=.17*gasp*(1-Math.max(0,aperture)/.5)-.17*release
    set('aperture',aperture+lids-(reading?.15:.29)*sleepy-(reading?.08:.13)*droop-.04*shy-.17*p.phone+.2*touched-.06*smile+.11*engage-.06*pause,layered?21:10)
    const part=asleep?0:Math.max(.24*flash,.26*alert,
      ['surprise','startle'].includes(reaction)?.17*(layered?decay:1):.09*tremble+.048*catchBreath)
    const partLips=Math.max(.21*gasp,.14*release,breathKind==='hum'?.055*air:0,breathKind==='exhale'?.10*air:breathKind==='cycle'?-.10*liftAir:0)
    set('jaw',Math.min(1,Math.max(.96*yawn,partLips,part,level*(1.28+.12*decay+.12*lip-.16*sleepy)))+.042*bite*(1+Math.cos(t*8)),level>p.jaw?34:20)
    set('yawning',yawn,14)
    set('round',Math.max(.60*yawn,.18*gasp,.10*release,breathKind==='hum'?.085*air:0,o*p.jaw),21)
    set('wide',i*p.jaw,21)
    p.gripX=533+p.x*.76+p.yaw*42+3*p.swipe-39*(1-p.phone)
    p.gripY=1084+.44*p.chest+880*(1-p.phone)-7*p.swipe+2.4*p.tapping
    return p
  }
  return {act,attend,step,update}
}
