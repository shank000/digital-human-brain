import test from 'node:test'
import assert from 'node:assert/strict'
import {performanceTrack} from '../web/portrait.js'

const view=(mode='awake',stage='read',at=1)=>({
  phase:'reading',
  state:{presence:'here',life:{mode,tired:.52},activity:'翻手机',
    phone:{screen:{app:'bili',stage,cursor:1,at}}},
  emotion:{name:'平静',expression:'soft',intensity:.3}
})
const frames=(actor,n,fps=60)=>Array.from({length:n},()=>({...actor.step(1/fps,0,0,0,false)}))
test('phone stays in the visual corridor while head moves and eyes scan',()=>{
  for(const fps of [24,30,60]){
    const actor=performanceTrack(()=>.53)
    actor.update(view())
    const pose=frames(actor,4*fps,fps).slice(fps)
    const deviations=pose.map(p=>Math.abs(p.gripX-(546+p.x+130*p.yaw+145*p.roll)))
    assert.ok(Math.max(...deviations)<20)
    assert.ok(pose.every(p=>p.phone>.99&&p.fixation>.98&&p.pitch>.12))
    assert.ok(pose.some(p=>p.scanX>.35)&&pose.some(p=>p.scanX<-.35))
  }
})
test('a real scroll or tap drives a single gesture, attention releases fixation first',()=>{
  const actor=performanceTrack(()=>.67)
  actor.update(view())
  frames(actor,84)
  actor.update(view('awake','scroll',2))
  assert.ok(frames(actor,46).some(p=>p.swipe>.6))
  actor.update(view('awake','scroll',2))
  assert.ok(frames(actor,30).every(p=>p.swipe<.05))
  actor.update(view('awake','open',3))
  assert.ok(frames(actor,22).some(p=>p.tapping>.7))
  actor.attend(1)
  const lookUp=frames(actor,11).at(-1)
  assert.ok(lookUp.fixation<.03&&lookUp.phone>.24)
  assert.ok(frames(actor,27).at(-1).phone<.01)
  assert.ok(frames(actor,120).at(-1).phone>.99)
  actor.update(view('sleep'))
  const lower=frames(actor,60)
  assert.ok(lower.every((p,i)=>!i||p.phone<=lower[i-1].phone+.001))
  assert.ok(lower.at(-1).phone<.01&&lower.at(-1).fixation<.01)
})
