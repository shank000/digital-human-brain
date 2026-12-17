import {test} from 'node:test'
import assert from 'node:assert/strict'
import {turnSounds} from '../web/turn-sounds.js'
import {bodyAudio} from '../web/breath.js'
import fs from 'node:fs'

function fixture({random=.6,voice='lingxin'}={}){
  let time=10,allowed=true
  const events=[],jobs=new Map()
  const audio={play:async(name,opts)=>{events.push({name,time,opts});return true},stopThought(){}}
  const clock=turnSounds({audio,voice:()=>voice,allowed:()=>allowed,random:()=>random,now:()=>time,
    later:(f,delay)=>{jobs.set(f,time+delay);return f},cancel:f=>jobs.delete(f)})
  const observe=(patch={},first=false)=>clock.observe({now:30,phase:'thinking',
    state:{presence:'here'},messages:[{id:1,role:'user',source:'speech',text:'你怎么看这件事？',at:30}],
    ...patch},first)
  async function pass(d){
    time+=d
    for(const [job,due] of jobs)if(due<=time){jobs.delete(job);await job()}
  }
  return {clock,observe,pass,events,setAllowed:v=>allowed=v}
}
test('a slow turn may breathe then hesitate once, no matter how many snapshots arrive',async()=>{
  const f=fixture()
  f.observe();await f.pass(610);f.observe();assert.equal(f.events.length,0)
  await f.pass(270);f.observe();await f.pass(3500)
  assert.equal(f.events.length,2)
  assert.ok(['nose','light'].includes(f.events[0].name))
  assert.match(f.events[1].name,/^lingxin-(hum|muse)-/)
  assert.ok(f.events.every(x=>x.opts.thought&&!x.opts.lead))
  for(let i=0;i<50;i++){f.observe();await f.pass(500)}
  assert.equal(f.events.length,2)
})
test('no fillers during a real reply, new speech, privacy, missing turn or an explicit hold',async()=>{
  for(const patch of [{phase:'speaking'},{phase:'idle'},{messages:[]},{attention:{holding:true}},
    {state:{retain:false,presence:'here'}},{state:{quiet:true,presence:'here'}},{state:{presence:'here',life:{mode:'sleep'}}},{listening_elsewhere:true},
    {actions:[{kind:'murmur',status:'pending'}]},
    {messages:[{role:'user',source:'speech',text:'等我说完',id:1,at:30}]}]){
    const f=fixture();f.observe();f.observe(patch);await f.pass(950);assert.deepEqual(f.events,[])
  }
  for(const mode of ['cancel','stale','muted','open','delayed timer']){
    const f=fixture()
    f.observe(mode==='stale'?{now:51}:{},mode==='open')
    if(mode==='muted')f.setAllowed(false)
    if(mode==='cancel')f.clock.stop()
    await f.pass(mode==='delayed timer'?8000:980)
    f.observe();await f.pass(1000)
    assert.deepEqual(f.events,[])
  }
})
test('only fresh feelings change the first sound, no cheerful voice for distress, no borrowed voice',async()=>{
  for(const [cue,at,voice,expected] of [['good_news',30,'lingxin',/bright/],['puzzled',30,'lingxin',/wonder/],
    ['alarm',30,'lingxin',/startled/],['good_news',20,'lingxin',/^lingxin-(muse|hum)/],
    ['loss',30,'lingxin',/^nose/],['good_news',30,'tide',/^gasp/]]){
    const f=fixture({random:.05,voice})
    f.observe({state:{presence:'here',response:{cue,at,peak:.9}}})
    await f.pass(cue==='loss'?860:760)
    assert.match(f.events[0].name,expected)
    await f.pass(2680)
    assert.equal(f.events.length,1)
  }
})
test('late decoding cannot put a sound over the answer, and no response clip delays actual speech',async()=>{
  const bank=JSON.parse(fs.readFileSync(new URL('../web/assets/thought-voice.json',import.meta.url)))
  assert.equal(Object.keys(bank).length,8)
  for(const [key,data] of Object.entries(bank)){
    assert.match(key,/^lingxin-(?:hum|muse|wonder|bright|startled)-[012]$/)
    assert.equal(Buffer.from(data,'base64').subarray(0,4).toString(),'OggS')
  }
  const scheduled=[]
  const ctx={currentTime:3,state:'running',
    createBufferSource:()=>({playbackRate:{},connect(){},start(){scheduled.push(true)},stop(t){scheduled.push(t)}}),
    createGain:()=>({gain:{setValueAtTime(){},cancelScheduledValues(){},linearRampToValueAtTime(){}},connect(){}})}
  let ready
  const audio=bodyAudio({permitted:()=>true,motion:()=>{},output:()=>{},soundscape:()=>({ctx,speaker:{}}),
    load:()=>new Promise(r=>ready=r)})
  const late=audio.play('lingxin-hum-1',{thought:true})
  audio.stopThought();ready({duration:1})
  assert.equal(await late,false)
  assert.equal(await audio.play('lingxin-hum-1'),false)
  assert.equal(await audio.play('lingxin-hum-1',{thought:true}),true)
  assert.equal(audio.leading,false)
  audio.stopThought()
  assert.deepEqual(scheduled,[true,3.022])
})

test('duplex cue accounts for speech endpointing and waits for a reserved spoken preface', async()=>{
  const f=fixture()
  const busy={harness:{reflecting:true}}
  f.observe(busy)
  await f.pass(650)
  assert.equal(f.events.length,1)
  await f.pass(3500)
  assert.equal(f.events.length,1)
  f.observe({harness:{reflecting:false}})
  await f.pass(350)
  assert.equal(f.events.length,2)
  assert.match(f.events[1].name,/^lingxin-(hum|muse)-/)
  const g=fixture()
  g.observe(busy);await g.pass(650);await g.pass(3500)
  g.observe({actions:[{kind:'murmur',status:'pending'}]})
  g.observe({harness:{reflecting:false}})
  await g.pass(350)
  assert.equal(g.events.length,1)
  const typed=fixture()
  typed.observe({messages:[{id:6,role:'user',source:'text',text:'画些什么好呢',at:30}]})
  await typed.pass(650)
  assert.equal(typed.events.length,0)
})
