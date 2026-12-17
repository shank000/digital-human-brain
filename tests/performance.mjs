import test from 'node:test'
import assert from 'node:assert/strict'
import {performanceTrack} from '../web/portrait.js'

const track=(expression='soft',coexisting=[])=>{
  const actor=performanceTrack(()=>.45)
  actor.update({phase:'idle',state:{presence:'here'},emotion:{expression,intensity:.5,coexisting}})
  return actor
}
const frames=(p,n,reduced=false)=>Array.from({length:n},()=>({...p.step(1/30,0,0,0,reduced)}))
const extent=(a,key)=>Math.max(...a.map(p=>p[key]))-Math.min(...a.map(p=>p[key]))

test('idle, accessibility, listening, explicit nod and tilt',()=>{
  const normal=frames(track(),300)
  assert.ok(extent(normal,'blink')>.92&&extent(normal,'chest')>12&&extent(normal,'lookX')>2)
  const still=frames(track(),300,true)
  for(const key of ['x','y','blink','chest','lookX'])assert.equal(extent(still,key),0)
  for(const [name,channel,min] of [['tilt','roll',.06],['nod','pitch',.083],['blink','blink',.91]]){
    const p=track()
    p.act('gesture',{name})
    const shot=frames(p,55,true)
    assert.ok(extent(shot,channel)>min,name)
    assert.ok(Math.abs(shot.at(-1)[channel])<.001,name)
  }
  const p=track()
  p.attend(2)
  const listening=frames(p,18)
  assert.ok(listening.at(-1).lean>.014&&listening.at(-1).brow>.12)
})
test('eyes lead a look, lips follow actual energy and stop immediately',()=>{
  const p=track()
  p.act('gaze',{yaw:35,pitch:-9})
  const shot=frames(p,24)
  assert.ok(shot[1].lookX>5&&shot[1].yaw<shot.at(-1).yaw*.5)
  const vowel=p.step(.045,.68,.84,.1)
  assert.ok(vowel.jaw>.6&&vowel.round>vowel.wide)
  p.act('stop',{})
  assert.equal(vowel.jaw,0)
  assert.equal(vowel.round,0)
})
test('mixed feelings soften joy and lift the inner brow',()=>{
  const end=p=>frames(p,60).at(-1)
  const happy=end(track('joy')), mixed=end(track('joy',['欣喜','担心'])),sad=end(track('sad'))
  assert.ok(happy.smile>.8&&sad.smile<-.8&&mixed.smile<0&&mixed.smile>sad.smile)
  assert.ok(mixed.inner>happy.inner+.5&&sad.pitch>happy.pitch)
})

let Listener
globalThis.sampleRate=16000
globalThis.AudioWorkletProcessor=class{constructor(){this.port={postMessage:m=>this.events.push(m)};this.events=[]}}
globalThis.registerProcessor=(_,f)=>{Listener=f}
await import('../web/listen.js')
function feed(p,n,level){
  for(let f=0;f<n;f++){
    const amp=typeof level==='function'?level(f):level
    const samples=Float32Array.from({length:320},(_,i)=>Math.SQRT2*amp*Math.sin(2*Math.PI*(i+f*320)*208/16000))
    p.process([[samples]])
  }
}
const sigh=f=>.004*(1-Math.exp(-f*.78))*Math.exp(-.057*f)
test('quiet sustained envelope triggers a turn with pre-roll, trailing silence and no duplicate',()=>{
  const p=new Listener()
  feed(p,80,.00025)
  feed(p,43,sigh)
  feed(p,65,0)
  assert.deepEqual(p.events.map(m=>m.kind),['start','speech'])
  assert.ok(p.events.at(-1).samples.length>=16000)
  p.port.onmessage({data:{reset:true}})
  feed(p,50,.00026)
  assert.equal(p.events.length,2)
})
test('steady background, short clicks, loudspeaker signal and disabled soft mode do not trigger',()=>{
  const p=new Listener()
  feed(p,100,.005)
  feed(p,65,.00025)
  feed(p,2,.065)
  feed(p,70,0)
  p.port.onmessage({data:{output:true}})
  feed(p,40,f=>.017*(.9+.5*Math.sin(f)))
  p.port.onmessage({data:{output:false}})
  feed(p,10,.003)
  feed(p,40,0)
  assert.equal(p.events.length,0)
  const q=new Listener({processorOptions:{soft:false}})
  feed(q,55,sigh);feed(q,40,0)
  assert.equal(q.events.length,0)
  feed(q,35,f=>.047*(.9+.5*Math.sin(f)));feed(q,40,0)
  assert.deepEqual(q.events.map(m=>m.kind),['start','speech'])
})

import {bearing} from '../web/glance.js'
test('localized motion, not global exposure or a single bad pixel, has a direction',()=>{
  const before=new Uint8ClampedArray(40*24*4).fill(120)
  const after=before.slice()
  after.fill(250,0,4)
  assert.equal(bearing(before,after,40),'')
  for(const [x,dir] of [[1,'left'],[15,'center'],[33,'right']]){
    after.set(before)
    for(let y=6;y<13;y++)after.fill(5,(y*40+x)*4,(y*40+x+4)*4)
    assert.equal(bearing(before,after,40),dir)
  }
  assert.equal(bearing(before,after.fill(249),40),'')
})

test('sleep, wake and reading drive the same face, a spoken turn reopens the eyes',()=>{
  const p=track()
  const update=(mode,phase)=>p.update({phase,state:{life:{mode}},emotion:{expression:'soft'}})
  update('sleep','idle')
  let end=frames(p,60).at(-1)
  assert.ok(end.blink>.98&&end.pitch>.08)
  update('awake','speaking')
  assert.ok(frames(p,18).at(-1).blink<.05)
  update('awake','reading')
  end=frames(p,30).at(-1)
  assert.ok(end.lookY>2&&end.pitch>.04)
})

test('eyebrows react before the smile, then relax without another message',()=>{
  const actor=track()
  const surprise={name:'欣喜',expression:'joy',baseline:'soft',floor:.2,intensity:.99,
    pulse:{at:1,seq:1,peak:.99,hold:1.6,age:0,decay:4.2,expression:'joy'}}
  actor.act('expression',surprise)
  const first=frames(actor,30,true)
  const half=(key,level)=>first.findIndex(p=>p[key]>=level)
  assert.ok(half('brow',.14)>=0 && half('brow',.14)<half('smile',.475))
  assert.ok(first[16].smile>.9 && first[24].smile>.94 && first[1].smile<.03)
  const softer=frames(actor,90,true).at(-1)
  assert.ok(softer.smile<.7&&softer.smile>.47)
  actor.act('expression',surprise)
  assert.ok(frames(actor,30,true).at(-1).smile<softer.smile)
  assert.ok(frames(actor,470,true).at(-1).smile<.025)
})
test('a new event overrides even an unfinished smile and keeps the gaze continuous',()=>{
  const actor=track()
  function change(face,id) {
    actor.update({phase:'thinking',state:{},emotion:{expression:face,baseline:'warm',floor:.24,intensity:1,
       pulse:{at:id,seq:id,peak:1,hold:1.6,age:0,decay:4.2,expression:face}}})
  }
  change('joy',1)
  const high=frames(actor,19,true).at(-1)
  change('sad',2)
  const frames2=frames(actor,20,true)
  assert.ok(high.smile>.8 && frames2[0].smile>-.05 && frames2[18].smile<-.87)
  assert.ok(frames2[6].inner>.7 && frames2[6].inner>frames2[0].inner)
})

test('a real card change drives the hand once and interrupts on speech',()=>{
  const actor=track()
  function phone(cursor,at){
    actor.update({phase:'reading',state:{presence:'here',activity:'翻手机',phone:{screen:{stage:'scroll',at,cursor}}},
                  emotion:{expression:'soft',intensity:.32,coexisting:[]}})
  }
  phone(0,1)
  const pose=frames(actor,30).at(-1)
  assert.ok(pose.lookY>3&&pose.lookX<0&&pose.pitch>.06&&pose.aperture<-.1&&pose.phone>.95)
  phone(1,2)
  const sweep=frames(actor,32)
  assert.ok(extent(sweep,'swipe')>.86)
  phone(1,2)
  assert.ok(Math.max(...frames(actor,12).map(p=>p.swipe))<.001)
  actor.attend(2)
  const listen=frames(actor,14).at(-1)
  assert.ok(listen.phone<.03&&Math.abs(listen.lookY)<.7)
})

test('puzzled asymmetry, a short side glance, a firm frown and real recovery',()=>{
  const actor=track()
  const change=(expression,seq)=>actor.act('expression',{
    expression,baseline:'soft',floor:.19,intensity:.91,
    pulse:{at:seq,seq,expression,age:0,peak:.96,hold:1.5,decay:4.6}
  })
  change('puzzled',1)
  const asking=frames(actor,16).at(-1)
  assert.ok(asking.skeptic>.8&&asking.brow>.3&&asking.aperture>0)
  change('impatient',2)
  const hesitant=frames(actor,34)
  assert.ok(hesitant[15].brow<-.24&&hesitant[15].aperture<-.16&&hesitant[15].skeptic<-.48&&extent(hesitant,'lookX')>3)
  change('firm',3)
  const firm=frames(actor,17).at(-1)
  assert.ok(firm.smile<-.72&&firm.brow<-.47)
  change('warm',4)
  const ok=frames(actor,17).at(-1)
  assert.ok(ok.smile>.4&&ok.brow>0&&Math.abs(ok.skeptic)<.01)
})

test('multiple sudden onsets widen the eyes, and late speech cannot undo a newer event',()=>{
  const actor=track()
  actor.act('voicing',{expression:'firm',intensity:.96,seq:4})
  const reading=Array.from({length:16},()=>({...actor.step(1/30,.57,.1,.1)})).at(-1)
  assert.ok(reading.smile<-.37&&reading.brow<-.12)
  actor.act('expression',{expression:'startle',baseline:'soft',floor:.15,intensity:.99,
    pulse:{at:1,seq:5,expression:'startle',age:0,peak:.99,hold:1.72,decay:4.35}})
  const alarm=frames(actor,14).at(-1)
  assert.ok(alarm.inner>.75&&alarm.aperture>.24&&alarm.jaw>.08&&alarm.lean<-.01)
  actor.act('stop',{})
  actor.act('expression',{expression:'soft',baseline:'soft',floor:.17,intensity:.3})
  const reset=frames(actor,30).at(-1)
  assert.ok(Math.abs(reset.smile)<.01&&reset.jaw<.004)
})

test('echo is rejected, quiet double-talk cuts the speaker and capture can continue',()=>{
  const saved=globalThis.sampleRate
  try{
    for(const sr of [16000,44100,48000]){
      globalThis.sampleRate=sr
      const node=new Listener({processorOptions:{reference:true}})
      node.port.onmessage({data:{output:true}})
      const onset=[],delay=Math.floor(.073*sr)
      const play=i=>i<=0?0:.12*Math.sin(2*Math.PI*(166*i/sr+.71*Math.sin(27*i/sr)))+.022*Math.sin(i*2*Math.PI*421/sr)
      let count=0
      for(let k=0;k<4.6*sr;k+=128){
        const speaker=Float32Array.from({length:128},(_,i)=>play(k+i))
        const microphone=Float32Array.from(speaker,(_,i)=>{
          const t=(k+i)/sr
          const user=t>=1&&t<1.58||t>=2.82&&t<3.51
          return .16*play(k+i-delay)+(user?.024*(1+Math.sin(42*t)*.25)*Math.sin(t*2*Math.PI*262):0)
        })
        const out=new Float32Array(128)
        node.process([[microphone],[speaker]],[[out]])
        if(k<sr)assert.deepEqual(out,speaker)
        if(k>1.25*sr)assert.ok(!out.some(Boolean))
        if(node.events.length!==count){
          if(node.events.at(-1).kind==='start')onset.push((k+128)/sr)
          count=node.events.length
        }
      }
      assert.deepEqual(node.events.map(e=>e.kind),['start','speech','start','speech'])
      assert.ok(onset[0]>=1&&onset[0]<1.20&&onset[1]>=2.82&&onset[1]<3.03,JSON.stringify(onset))
      assert.ok(node.events[1].samples.length<1.42*sr)
    }
  }finally{globalThis.sampleRate=saved}
})

test('a surprise can settle into uncertainty and fear has its own face',()=>{
  const a=track()
  a.act('expression',{expression:'surprise',baseline:'soft',floor:.2,
    pulse:{at:1,seq:1,expression:'puzzled',age:0,flash:.98,peak:.93,decay:3,hold:1.3}})
  const series=frames(a,38)
  assert.ok(series[7].brow>1&&series[7].jaw>.16&&series[7].aperture>.27)
  assert.ok(series[36].skeptic>.8&&series[36].brow<.52&&series[36].jaw<.03)
  a.act('expression',{expression:'fear',baseline:'soft',floor:.2,
    pulse:{at:3,seq:2,expression:'fear',age:0,peak:.97,decay:3,hold:1.5}})
  const scared=frames(a,63)
  assert.ok(scared[17].inner>.92&&scared[17].smile<-.7)
  assert.ok(scared[10].jaw>.26)
  // Measure only after the initial 1.17 s intake of breath has settled.
  const shake=extent(scared.slice(36),'jaw')
  assert.ok(shake>.014&&shake<.1)
})

test('a reassuring smile does not erase the worry in the brows',()=>{
  const make=(expressions,reserved=0)=>{
    const a=track('warm')
    a.act('expression',{expression:'warm',intensity:.8,expressions,reserved})
    return frames(a,33,true).at(-1)
  }
  const plain=make({})
  const worried=make({warm:.68,concern:.66,sad:.15})
  const quieter=make({warm:.68,concern:.66,sad:.15},.9)
  assert.ok(worried.inner>plain.inner+.16)
  assert.ok(worried.smile>0 && quieter.smile<worried.smile)
  assert.ok([worried.brow,worried.roll,worried.pitch].every(Number.isFinite))
})

test('a discrete typing event moves the wrist once; a new snapshot is not another keystroke',()=>{
  const a=track()
  const key=at=>a.update({phase:'reading',state:{phone:{screen:{stage:'type',at}}},emotion:{expression:'soft'}})
  key(7)
  const lift=frames(a,27)
  assert.ok(lift[0].phone<.05&&lift.at(-1).phone>.98)
  assert.ok(extent(lift,'tapping')>.89)
  key(7)
  assert.equal(extent(frames(a,15),'tapping'),0)
  key(8)
  assert.ok(extent(frames(a,9),'tapping')>.89)
  a.attend(2)
  const lower=frames(a,15)
  assert.ok(lower.at(-1).phone<.02&&Math.abs(lower.at(-1).lookY)<.5)
})

test('steady voiced syllables do not reclassify a softer spoken ending as noise',()=>{
  const saved=globalThis.sampleRate
  try{
    for(const rate of [16000,24000,44100,48000]){
      globalThis.sampleRate=rate
      for(const gain of [.8,1,1.7]){
        const listener=new Listener()
        const frame=Math.round(rate*.02)
        for(let f=0;f<146;f++){
          const level=f<20?0:f<42?.022*(1+.28*Math.sin(.4*f)):f<62?.009:
            f<112?.005*(1+.47*Math.cos(f*.57)):0
          const wave=Float32Array.from({length:frame},(_,i)=>gain*Math.SQRT2*level*
              Math.sin(2*Math.PI*(i+f*frame)*182/rate))
          listener.process([[wave]])
          if(f===110)assert.equal(listener.talking,true,'last syllable should still belong to this turn')
        }
        assert.deepEqual(listener.events.map(e=>e.kind),['start','speech'])
        assert.ok(listener.events.at(-1).samples.length>2*rate)
      }
    }
  }finally{globalThis.sampleRate=saved}
})

test('night fatigue, late inhale and release, speech and reduced motion suppress yawns',()=>{
  const setup=()=>{
    const p=track('rest')
    p.update({phase:'idle',state:{presence:'here',life:{mode:'awake',tired:.92}},emotion:{expression:'rest'}})
    return p
  }
  const p=setup()
  assert.ok(frames(p,28).at(-1).aperture<-.25)
  p.act('gesture',{name:'yawn',duration:4.25})
  const arc=frames(p,150)
  assert.ok(arc[53].jaw>.85&&arc[53].blink>.85&&arc[53].round>.48)
  assert.ok(arc[53].chest<arc[0].chest-3&&arc[53].pitch<arc[0].pitch-.06)
  assert.ok(arc[3].jaw<.1&&arc[146].jaw<.02&&arc[146].yawning<.02)
  p.act('gesture',{name:'yawn'})
  frames(p,48);p.attend(3)
  assert.ok(frames(p,10).at(-1).jaw<.01)
  const q=setup()
  q.act('gesture',{name:'yawn'})
  assert.ok(frames(q,135,true).every(x=>x.yawning===0))
})


test('delivery changes skeptical brow, focus, and defensive posture without a new face rig',()=>{
  const pose=(color,nuance={})=>{
    const actor=track()
    actor.act('voicing',{expression:'soft',intensity:.86,color,nuance:{...nuance,force:.94}})
    return frames(actor,25).at(-1)
  }
  const base=pose(''),dry=pose('反讽'),plain=pose('严肃'),tight=pose('僵住',{alarm:.91}),sad=pose('无力',{hollow:.95})
  assert.ok(dry.skeptic>base.skeptic+.3 && plain.smile<dry.smile)
  assert.ok(tight.lean<base.lean && sad.aperture<tight.aperture)
  assert.ok(sad.inner>base.inner)
})

test('spoken emphasis is brief, visual and cancellable',()=>{
  const actor=track()
  const silent=track()
  actor.act('voicing',{expression:'soft',intensity:.78,inquiry:'check'})
  silent.act('voicing',{expression:'soft',intensity:.78})
  frames(actor,12);frames(silent,12)
  actor.act('accent',{})
  const strong=frames(actor,6).at(-1),plain=frames(silent,6).at(-1)
  assert.ok(strong.brow>plain.brow+.13&&strong.skeptic>plain.skeptic+.12)
  actor.act('stop',{})
  silent.act('stop',{})
  const end=frames(actor,45).at(-1),other=frames(silent,45).at(-1)
  assert.ok(Math.abs(end.brow-other.brow)<.002)
  assert.ok(Math.abs(end.skeptic-other.skeptic)<.002)
})

test('public reading keeps both hands on the phone through a glance and a sentence',()=>{
  for(const hz of [24,30,60]){
    const actor=track()
    const pose=(phase,target,held=true)=>actor.update({phase,state:{target,presence:'here',
      phone:{held,together:phase!=='reading',screen:held?{stage:'dwell',at:12}:null}},
      emotion:{expression:'soft',intensity:.51,coexisting:[]}})
    const move=(secs,energy=0)=>Array.from({length:Math.round(secs*hz)},()=>({...actor.step(1/hz,energy)}))
    pose('reading','desk')
    const read=move(1.5).at(-1)
    assert.ok(read.phone>.98&&read.fixation>.96)
    actor.attend(.72)
    pose('idle','user')
    const glance=move(.61)
    assert.ok(glance.every(x=>x.phone>.94)&&glance.at(-1).fixation<.08)
    pose('speaking','user')
    const words=move(1.7,.51)
    assert.ok(words.at(-1).fixation<.12&&words.at(-1).pitch<read.pitch-.05)
    pose('speaking','desk')
    const resume=move(1,.5)
    assert.ok(resume.at(-1).fixation>.96&&resume.at(-1).phone>.98)
    pose('idle','user',false)
    assert.ok(move(.65).at(-1).phone<.02)
  }
})

test('a failed recognition trial can extend only the uncertain joining window',async()=>{
  const {hearingWindow}=await import('../web/sound.js')
  const id=15
  assert.deepEqual(hearingWindow(id,'unclear',540,100,340,'pause',false),
                   {wait:520,trial:{id,after:640,until:860}})
  assert.deepEqual(hearingWindow(id,'faint',540,100,670,'pause',false),
                   {wait:190,trial:{id,after:670,until:860}})
  for(const kind of ['speech','sound','silent','breath'])
    assert.deepEqual(hearingWindow(id,kind,540,100,340,'pause',false),{wait:300})
  assert.deepEqual(hearingWindow(id,'unclear',540,100,340,'manual',false),{wait:0})
  assert.deepEqual(hearingWindow(id,'unclear',540,100,340,'pause',true),{wait:300})
  assert.deepEqual(hearingWindow(0,'unclear',540,100,340,'pause',false),{wait:300})
  assert.deepEqual(hearingWindow(id,'unclear',540,100,910,'pause',false),{wait:0})
})

test('room noise and short sounds never mute playback, even when a delayed echo is present',()=>{
  const saved=globalThis.sampleRate
  try{
    for(const rate of [16000,24000,44100,48000]){
      globalThis.sampleRate=rate
      const play=t=>t<0?0:.12*Math.sin(2*Math.PI*(164*t+.9*Math.sin(25*t)))+.023*Math.sin(t*2425)
      for(const echo of [0,.13]){
        const node=new Listener({processorOptions:{reference:true}})
        node.port.onmessage({data:{output:true}})
        let seed=42
        const noise=()=>((seed=(Math.imul(1664525,seed)+1013904223)>>>0)/4294967296-.5)*3.464
        const frame=Math.round(rate*.02)
        for(let f=0;f<164;f++){
          const speaker=new Float32Array(frame),mic=new Float32Array(frame),out=new Float32Array(frame)
          for(let j=0;j<frame;j++){
            const t=(f+j/frame)*.02
            speaker[j]=play(t)
            const room=f<26?0:f<31?.027*noise():f<41?0:f<61?.012*noise()*Math.sin(13*t)**2:
              f<71?0:f<87?.095*Math.exp(-24*(t-1.42))*Math.sin(1175*t):
              f<105?.009*noise():f<116?.014*Math.sin(377*t):f<121?.01*Math.sin(1426*t):
              f<136?.008*noise():f<150?0:.011*Math.sin(1515*t)*(1+.2*Math.sin(t*41))
            mic[j]=echo*play(t-.073)+room+.00025*noise()
          }
          node.process([[mic],[speaker]],[[out]])
          if(f<150){
            assert.deepEqual(node.events,[],String([rate,echo,f]))
            assert.deepEqual(out,speaker)
            assert.equal(node.muted,false)
          }
        }
        assert.deepEqual(node.events.map(e=>e.kind),['start'])
        assert.ok(node.muted)
        node.port.onmessage({data:{output:false}})
        for(let f=0;f<40;f++)node.process([[new Float32Array(frame)]])
        assert.deepEqual(node.events.map(e=>e.kind),['start','speech'])
        assert.ok(node.events[1].samples.length>rate*.65)
      }
    }
  }finally{globalThis.sampleRate=saved}
})

test('a short bump cannot carry its level over from listening into playback or its echo tail',()=>{
  const node=new Listener({processorOptions:{reference:true}})
  feed(node,24,0)
  feed(node,3,.024)
  node.port.onmessage({data:{output:true}})
  feed(node,3,.028)
  feed(node,12,0)
  node.port.onmessage({data:{output:false}})
  feed(node,5,.009)
  feed(node,30,0)
  assert.deepEqual(node.events,[])
  feed(node,43,sigh)
  feed(node,35,0)
  assert.deepEqual(node.events.map(e=>e.kind),['start','speech'])
})

test('quiet speech and sighs survive frame alignment only while listening',()=>{
  const old=globalThis.sampleRate
  try{
    for(const rate of [16000,24000,44100,48000]){
      globalThis.sampleRate=rate
      for(const mode of ['sigh','quiet voice','fan','tap','while speaking']){
        for(const offset of [0,3,7,11,15,19]){
          const p=new Listener({processorOptions:{soft:true,reference:true}})
          if(mode==='while speaking')p.port.onmessage({data:{output:true}})
          let seed=16
          const frames=Math.round(rate*.02)
          const samples=Float32Array.from({length:frames*48},(_,index)=>{
            const t=(index-rate*.34)/rate-offset/1000
            if(t<0)return 0
            seed=(Math.imul(seed,1664525)+1013904223)>>>0
            const carrier=mode==='quiet voice'?Math.sin(2*Math.PI*201*t):(seed/4294967296-.5)*3.4
            const shape=mode==='fan'?1:mode==='tap'?Number(t<.095):(1-Math.exp(-32*t))*Math.exp(-2.4*t)
            return carrier*.005*shape
          })
          for(let i=0;i<samples.length;i+=128)p.process([[samples.subarray(i,i+128)]])
          assert.equal(p.events.filter(e=>e.kind==='start').length,Number(['sigh','quiet voice'].includes(mode)),
                       [mode,rate,offset].join(' '))
        }
      }
    }
  }finally{globalThis.sampleRate=old}
})
