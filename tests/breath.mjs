import {test} from 'node:test'
import assert from 'node:assert/strict'
import {bodyAudio} from '../web/breath.js'
import {performanceTrack} from '../web/portrait.js'

test('the same reference bus owns inhale, yawn and cancellation',async()=>{
  let audible=true,events=[],started=[],pending
  const ctx={currentTime:21,state:'running',createBufferSource:()=>({onended:null,playbackRate:{},
    connect(){},disconnect(){},start(){started.push(this)},stop(t){events.push(['stop',t])}}),
    createGain:()=>({gain:{value:0,cancelScheduledValues(){},setValueAtTime(){},linearRampToValueAtTime(){}},
      connect(){},disconnect(){}})}
  const out=bodyAudio({permitted:()=>audible,soundscape:()=>({ctx,speaker:{}}),motion:(k,a)=>events.push([k,a.name]),
    output:on=>events.push(['aec',on]),load:async(_,key)=>key==='light'?new Promise(r=>{pending=r}):{duration:2}})
  assert.equal(await out.play('yawn'),true)
  assert.deepEqual(events,[['aec',true]])
  assert.equal(await out.play('nose'),false)
  out.stop()
  assert.equal(events[1][0],'stop')
  assert.ok(events[1][1]-ctx.currentTime<.03)
  assert.deepEqual(events[2],['aec',false])
  ctx.currentTime+=11
  const delayed=out.play('light')
  out.stop()
  pending({duration:.4})
  assert.equal(await delayed,false)
  assert.equal(started.length,1)
  audible=false
  assert.equal(await out.play('yawn',{force:true}),false)
  audible=true
  assert.equal(await out.play('../../private'),false)
  assert.equal(await out.play('nose'),true)
  assert.deepEqual(events.slice(-2),[['breath','nose'],['aec',true]])
  started.at(-1).onended()
  assert.equal(out.active,'')
  assert.deepEqual(events.at(-1),['aec',false])
})

test('sleep pressure remains during speech, shame has a distinct look-away, inhale raises shoulders',()=>{
  const sample=(d,shade='',air=false)=>{
    const p=performanceTrack(()=>.4)
    p.update({phase:'speaking',state:{presence:'here',life:{mode:'awake',tired:d}},
      emotion:{expression:'warm',shade,reserved:.69}})
    if(air)p.act('breath',{name:'gasp',seconds:1.7})
    let r
    for(let i=0;i<24;i++)r=p.step(1/30,air?0:.3)
    return r
  }
  const bright=sample(.2),tired=sample(.92),shy=sample(.2,'害羞'),air=sample(.2,'',true)
  assert.ok(tired.aperture<bright.aperture-.15)
  assert.ok(tired.jaw<bright.jaw)
  assert.ok(shy.pitch>bright.pitch+.015&&shy.lookX<bright.lookX)
  assert.ok(air.chest<bright.chest-3)
})

test('a sleeping breath expands before it falls and a soft yawn crests early',()=>{
  function framesFor(kind,body){
    const track=performanceTrack(()=>.57)
    track.update({phase:'idle',state:{presence:'here',life:{mode:'awake',tired:.89}},emotion:{expression:'rest'}})
    for(let i=0;i<34;i++)track.step(1/30,0)
    track.act(kind,body)
    return Array.from({length:132},()=>({...track.step(1/30,0)}))
  }
  const plain=framesFor('gaze',{}),cycle=framesFor('breath',{name:'cycle',seconds:1.684})
  assert.ok(cycle[16].chest<plain[16].chest-4)
  assert.ok(cycle[36].chest>plain[36].chest+2)
  assert.ok(Math.abs(cycle[75].chest-plain[75].chest)<.1)
  const soft=framesFor('gesture',{name:'yawn',soft:true}),long=framesFor('gesture',{name:'yawn'})
  assert.ok(soft[32].jaw>long[32].jaw+.08)
  assert.ok(soft[32].chest<long[32].chest-1)
  assert.ok(soft[80].jaw<long[80].jaw-.15)
  assert.ok(soft[115].jaw<.01)
})

test('a sigh and a sharp intake move lids and lips differently, then let go',()=>{
  function face(name,reduced=false){
    const track=performanceTrack(()=>.57)
    track.update({phase:'thinking',state:{life:{mode:'awake',tired:.62}},emotion:{expression:'soft'}})
    if(name)track.act('breath',{name,seconds:1.14})
    const frames=n=>Array.from({length:n},()=>({...track.step(1/30,0,0,0,reduced)})).at(-1)
    const peak=frames(13)
    track.act('breath',{name:'stop'})
    return [peak,frames(14)]
  }
  const [rest,after]=face(''),[out,still]=face('release'),[start]=face('gasp')
  assert.ok(out.aperture<rest.aperture-.12 && start.aperture>rest.aperture+.12)
  assert.ok(start.round>out.round && out.round>.07 && out.jaw>.12)
  assert.ok(Math.abs(still.aperture-after.aperture)<.01 && still.round<.01)
  assert.deepEqual(face('gasp',true),face('',true))
})
