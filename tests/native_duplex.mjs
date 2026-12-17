import test from 'node:test'
import assert from 'node:assert/strict'
import {speechBoundary,speechRemaining} from '../web/sound.js'

let Listener
globalThis.AudioWorkletProcessor=class{
  constructor(){this.port={postMessage:frame=>this.frames.push(frame)};this.frames=[]}
}
globalThis.registerProcessor=(name,type)=>{Listener=type}
await import('../web/listen.js')
function room(rate=48000,fast=false){
  globalThis.sampleRate=rate
  const node=new Listener({processorOptions:{live:true,reference:true,immediate:fast}})
  const N=rate/50
  let step=0
  const tone=(hz,amp)=>Float32Array.from({length:N},(_,k)=>amp*Math.sin(2*Math.PI*hz*(step*N+k)/rate))
  function feed(length,mic=0,play=0,echo=false){
    for(let i=0;i<length;i++,step++){
      const ref=tone(157,play)
      const input=echo?ref.map(x=>.41*x):tone(219,mic)
      const out=new Float32Array(N)
      node.process([[input],[ref]],[[out]])
      if(!play)assert.ok(out.every(x=>x===0),'microphone never loops into the speaker')
    }
  }
  const phrase=active=>node.port.onmessage({data:{phrase:active}})
  return {node,feed,phrase}
}

for(const rate of [16000,44100,48000]){
  test('uplink clock runs through silence, two voices, a quiet backchannel, and speaker-only playback at '+rate,()=>{
    const {node,feed}=room(rate)
    feed(14)
    feed(23,.05)
    feed(40,.05,.085)
    feed(18,0,.085)
    assert.equal(node.frames.length,95)
    assert.ok(node.frames.every(f=>f.pcm instanceof Int16Array&&f.pcm.length===320))
    assert.ok(node.frames.slice(38,74).some(f=>f.talking&&f.rms>.01&&f.speaker>.01))
    assert.ok(node.frames.every(f=>!f.yielded&&!f.held))
  })
}
test('tap, short acknowledgement and render echo do not cut a reply',()=>{
  const {node,feed,phrase}=room()
  phrase(true)
  feed(14,0,.07)
  feed(3,.06,.07)
  feed(20,0,.07)
  feed(12,.041,.07)
  feed(30,0,.07)
  feed(50,0,.07,true)
  assert.ok(node.frames.every(f=>!f.yielded&&!f.held))
  assert.ok(node.frames.slice(-42).every(f=>!f.talking&&f.rms<.001))
})
test('a long interruption alone never stops a natural response',()=>{
  const {node,feed,phrase}=room()
  phrase(true);feed(12,0,.08);feed(260,.058,.08)
  assert.ok(node.frames.every(f=>!f.held&&!f.yielded))
  assert.ok(node.frames.at(-1).talking&&node.frames.at(-1).speaker>.038)
})
test('only a requested yield fades to a word boundary, fires once and can resume under live speech',()=>{
  const {node,feed,phrase}=room()
  phrase(true)
  feed(12,0,.08)
  feed(17,.06,.08)
  assert.ok(node.frames.at(-1).speaker>.02)
  node.port.onmessage({data:{releaseMs:260}})
  feed(14,.06,.08)
  feed(31,.06,.08)
  const at=node.frames.findIndex(f=>f.yielded)-12
  assert.ok(at>=19&&at<38,at)
  assert.equal(node.frames.filter(f=>f.yielded).length,1)
  assert.ok(node.frames.at(-1).speaker<.001)
  phrase(false);feed(10,.06)
  phrase(true);feed(26,.06,.08)
  assert.ok(node.frames.at(-1).speaker>.04&&node.frames.at(-1).talking)
  assert.equal(node.frames.filter(f=>f.yielded).length,1)
})
test('fast cut still needs independent speech, mute never disables input',()=>{
  const {node,feed,phrase}=room(48000,true)
  phrase(true)
  feed(10,0,.08)
  feed(26,.045,.08)
  const at=node.frames.findIndex(f=>f.yielded)-10
  assert.ok(at>=4&&at<=8,at)
  assert.equal(node.frames.filter(f=>f.yielded).length,1)
  phrase(false)
  node.port.onmessage({data:{muted:true}})
  feed(20,.045,.08)
  assert.ok(node.frames.slice(-20).every(f=>!f.speaker&&f.rms>.01))
})

test('tail estimate requires a finished stream, prefer punctuation, ignore late releases',()=>{
  const ctx={currentTime:2,outputLatency:.05}
  const p={actionId:9,started:1,characters:Array.from("等一下，我还有点话想说。"),
    ends:[{at:2.24,end:1},{at:2.54,end:3}]}
  assert.equal(speechRemaining(p,ctx),null)
  assert.equal(speechBoundary(p,ctx),240)
  p.endAt=3.48
  assert.equal(speechRemaining(p,ctx),1530)
  assert.equal(speechBoundary(p,ctx),240,'more than five characters remain')
  p.ends=[{at:1.85,end:7}]
  p.endAt=3.1
  assert.equal(speechBoundary(p,ctx),null,'the last few words can finish')
  p.ends=[]
  p.endAt=2.34
  assert.equal(speechBoundary(p,ctx),null,'brief measured audio tail without word timestamps')
  p.endAt=3.35
  assert.equal(speechBoundary(p,ctx),210,'long unmarked audio fades promptly')
  const {node,phrase,feed}=room()
  phrase(true);node.port.onmessage({data:{releaseMs:550}})
  feed(5,0,.08)
  phrase(false);phrase(true);feed(36,0,.08)
  assert.ok(node.frames.every(f=>!f.held&&!f.yielded))
})
