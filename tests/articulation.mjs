import test from 'node:test'
import assert from 'node:assert/strict'
import {articulation,shapeAt,syllable} from '../web/articulation.js'
import {voicePitch} from '../web/sound.js'
import {performanceTrack} from '../web/portrait.js'
import {bust} from '../web/bust.js'

const single=(ch,at=.11,level=.69)=>({characters:[ch],ends:[{end:1,at:.30}],started:0,at,until:.30,hz:221,level})
const rest=()=>({...performanceTrack(()=>.5).step(.03),jaw:.79})
function hold(frame,pose=rest()){
  const act=articulation()
  let p
  for(let i=0;i<4;i++)p=act(pose,1/30,frame)
  return p
}

test('Mandarin voiced movements differ at the same loudness, including closures and diphthongs',()=>{
  const a=hold(single('啊')),i=hold(single('衣')),u=hold(single('呜'))
  assert(a.jaw>i.jaw+.29&&i.wide>a.wide+.37&&u.round>a.round+.5)
  for(const ch of '妈爸怕'){
    assert(hold(single(ch,0)).seal>.9)
    assert(hold(single(ch,.115)).seal<.05)
  }
  assert(hold(single('发',0)).tooth>.85)
  assert(hold(single('嗯')).seal>.9)
  assert(hold(single('爱',.19)).wide>hold(single('爱',.055)).wide+.28)
  assert.equal(shapeAt('🎧'),0)
})

test('Speech intervals keep punctuation, queued future audio and character boundaries separate',()=>{
  const frame={characters:Array.from('啊？你，妈'),ends:[{end:1,at:1.22},{end:3,at:2.5},{end:5,at:2.71}],
    at:1.04,started:1,until:2.71,hz:170,level:.53}
  const at=t=>syllable({...frame,at:t})
  assert.equal(at(.8),undefined)
  assert.equal(at(1.04).code,shapeAt('啊'))
  assert.equal(at(1.7),undefined)
  assert.equal(at(2.26).code,shapeAt('你'))
  assert.equal(at(2.49).code,shapeAt('妈'))
  assert.equal(at(2.9),undefined)
  assert.equal(syllable({...frame,ends:[]}),undefined)
  assert.equal(syllable({...frame,ends:[{at:2.1,end:25}]}),undefined)
})

test('No caption-only speech, no residual frame on stop, no false pitch for silence',()=>{
  assert.equal(voicePitch(new Float32Array(1024),48000),0)
  const act=articulation(),p={...rest(),jaw:0}
  const silent=act(p,.033,single('啊',.15,0))
  assert.equal(silent.jaw,0)
  const value=act(p,.03,single('啊'))
  assert(value.jaw>.2)
  assert.equal(act(p,.03,null),p)
  assert.equal(act(p,.03,{...single('啊'),cancelled:true}),p)
  assert.equal(p.jaw,0)
  assert.equal(hold({...single('啊'),ends:[]},p).jaw,0)
})

test('Pitch is relative to each line and only visible outside reduced motion',()=>{
  for (const rate of [24000,44100,48000]){
    const data=Float32Array.from({length:1024},(_,i)=>.14*Math.sin(i*241*Math.PI*2/rate))
    assert(Math.abs(voicePitch(data,rate)-241)<2)
  }
  const p=rest(),frame=single('爱')
  const act=articulation()
  act(p,.033,frame)
  const raised=act(p,.055,{...frame,hz:310})
  assert(raised.brow>p.brow+.06&&raised.pitch<p.pitch)
  const reduced=act(p,.055,{...frame,hz:320},true)
  assert.equal(reduced.brow,p.brow)
  assert.equal(reduced.pitch,p.pitch)
  const next=act(p,.04,{...single('好'),hz:150})
  assert.equal(next.pitch,p.pitch)
})

test('Closed lip margins meet, asymmetric expressions stay inside the oral texture',()=>{
  const mesh=bust()
  const calc=p=>{
    const data=mesh.pose(p)
    const pairs=[]
    for(let i=0;i<data.length;i+=4){
      assert(Number.isFinite(data[i]+data[i+1]+data[i+2]+data[i+3]))
      assert(data[i+3]>=0&&data[i+3]<=1620)
      if(data[i+3]>1536&&data[i+7]>1536)pairs.push(data[i+5]-data[i+1])
    }
    return Math.max(...pairs)
  }
  const neutral={...rest(),jaw:0,wide:0,round:0}
  assert.equal(calc(neutral),0)
  const aa=calc(hold(single('啊')))
  assert(aa>17&&aa<36)
  assert(calc(hold(single('妈',0)))<1.5)
  assert(calc(hold(single('呜')))<aa*.57)
  calc({...neutral,aperture:-.31,blink:1,lookY:6,skeptic:.92,smile:-1})
})

test('a continuing wait makes and releases one glance, independent of repeated snapshots',()=>{
  const actor=performanceTrack(()=>.42)
  const update=()=>actor.update({phase:'thinking',state:{},emotion:{expression:'curious',intensity:.7}})
  const values=[]
  update()
  actor.act('gaze',{yaw:0,pitch:0})
  for(let n=0;n<76;n++){update();values.push(actor.step(1/30,0).lookX)}
  assert(Math.abs(values[30])>1.5)
  assert(Math.abs(values[75])<.6)
  actor.attend(1)
  const listening=actor.step(.1,0)
  assert(Math.abs(listening.lookX)<.4)
})
