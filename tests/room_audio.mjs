import test from 'node:test'
import assert from 'node:assert/strict'
import {roomAudio,soundFor} from '../web/room_audio.js'

test('body sounds have an actual, bounded waveform and a quieter tired version',()=>{
  for(const op of ['tea','taste','water','fan','read','draw','write','open','shut','sand','chime','meal','scroll']){
    const prng=()=>{let x=11;return ()=>((x=16807*x%2147483647)/2147483647)}
    const calm=soundFor(op,{name:'平静'},prng())
    const tired=soundFor(op,{name:'疲倦',intensity:.9},prng())
    assert.ok(calm.length===tired.length&&calm.length<48000)
    const power=x=>x.reduce((a,v)=>a+v*v,0)
    assert.ok(power(calm)>power(tired)&&power(tired)>0)
    assert.ok(calm.every(v=>Math.abs(v)<.191))
  }
  assert.equal(soundFor('unknown'),null)
})

test('silence on first sync, delayed replays, failures and closed window, stop on barge-in',()=>{
  let ok=true,plays=0,stops=0
  const noop=()=>{}
  const ctx={state:'running',currentTime:11,createBuffer:()=>({copyToChannel:noop}),
    createBufferSource:()=>({start:()=>plays++,stop:()=>stops++,connect:x=>x,playbackRate:{}}),
    createGain:()=>({connect:noop,gain:{value:1,cancelScheduledValues:noop,setValueAtTime:noop,linearRampToValueAtTime:noop}})}
  const effects=roomAudio({permitted:()=>ok,soundscape:()=>({ctx,speaker:{}}),output:noop})
  const snap=(op,at,success=true,ajar=false)=>({state:{home:{episodes:[{op,at,ok:success,after:{ajar}}]}},emotion:{},now:ctx.currentTime})
  assert.ok(!effects.observe(snap('read',11)))
  assert.ok(!effects.observe(snap('read',11)))
  ctx.currentTime=17
  assert.ok(!effects.observe(snap('water',12)))
  assert.ok(!effects.observe(snap('tea',17,false)))
  assert.ok(!effects.observe(snap('chime',16.6)))
  assert.ok(effects.observe(snap('open',17,true,true)))
  assert.equal(plays,1)
  ok=false;effects.observe(snap('open',17,true,true))
  assert.equal(stops,1)
  assert.ok(!effects.swipe({}))
  ctx.currentTime=22;ok=true
  effects.observe(snap('open',17,true,true))
  assert.ok(effects.swipe({name:'害怕'}))
  assert.equal(plays,2)
})
