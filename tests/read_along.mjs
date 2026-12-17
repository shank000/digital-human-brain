import test from 'node:test'
import assert from 'node:assert/strict'
import {locate,focusAt,sweepAt,syncAttention,presentFrame,clearReading} from '../web/reading.js'

const path={start:5,end:8,offset:3,page:2,rows:[[.3,.1,.9,1],[.6,.1,.6,2]]}
test('measured line widths bound each fixation and a line break returns the eyes',()=>{
  assert.equal(locate(path,4.99),null)
  const a=locate(path,5),b=locate(path,5.98),c=locate(path,6)
  assert.equal(a.index,3)
  assert.ok(b.x>a.x && a.x>.1 && b.x<.9)
  assert.ok(c.x<b.x && c.index===4 && c.y===.6)
  assert.equal(locate(path,8),null)
})
test('public frame id, focused attention, timing and confirmed gesture must agree',()=>{
  globalThis.requestAnimationFrame=()=>1
  globalThis.matchMedia=()=>({matches:false})
  globalThis.document={querySelectorAll:()=>[]}
  const phone={held:true,screen:{on_device:true},android:{state:'public'},reading_path:path}
  const s={state:{phone},now:5.2,phase:'reading'}
  syncAttention(s)
  presentFrame([],null,1)
  assert.equal(focusAt(),null)
  presentFrame([],null,2,{previous:1,delta:.29})
  let t=performance.now()
  assert.ok(sweepAt(t+270)>.9)
  assert.equal(focusAt(t),null)
  assert.equal(focusAt(t+510).index,3)
  assert.equal(sweepAt(t+630),0)
  assert.equal(focusAt(t+7900),null)
  presentFrame([],null,3,{previous:1,delta:-.29})
  assert.equal(sweepAt(performance.now()+200),0)
  phone.reading_path={...path,page:4}
  syncAttention(s)
  presentFrame([],null,4,{previous:3,delta:-.29})
  assert.ok(sweepAt(performance.now()+270)<-.9)
  syncAttention({...s,phase:'thinking'})
  assert.equal(sweepAt(performance.now()+270),0)
  assert.equal(focusAt(),null)
  clearReading()
})
