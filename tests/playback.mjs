import test from 'node:test'
import assert from 'node:assert/strict'
import {playbackPosition,speechLine} from '../web/sound.js'

test('only elapsed playback, not buffered audio, contributes to the heard prefix',()=>{
  const speaking={actionId:31,started:1,ends:[{end:2,at:1.16},{end:5,at:1.60},{end:8,at:2.31}]}
  const ctx={currentTime:1.68,outputLatency:.1}
  assert.deepEqual(playbackPosition(speaking,ctx),{playing:31,played_ms:580,in_pause:false,heard:2})
  assert.equal(playbackPosition(speaking,ctx,1.0).heard,0)
  assert.equal(playbackPosition(speaking,ctx,9).heard,2)
  assert.equal(playbackPosition({actionId:31},ctx).played_ms,0)
  assert.equal(playbackPosition(null,ctx),undefined)
})

test('a held breath does not extend the audible prefix',()=>{
  const current={actionId:77,started:4,pauseAt:5,gap:8,ends:[{end:3,at:4.99},{end:4,at:13.15}]}
  const ctx={currentTime:11.5}
  assert.equal(playbackPosition(current,{currentTime:5.02,outputLatency:.06}).played_ms,960)
  assert.deepEqual(playbackPosition(current,ctx),{playing:77,played_ms:1000,in_pause:true,heard:3})
  current.pauseAt=null
  ctx.currentTime=13.22
  assert.deepEqual(playbackPosition(current,ctx),{playing:77,played_ms:1220,in_pause:false,heard:4})
})

import {listeningGap,heardBatch} from '../web/sound.js'
test('a title may still be coming, but a free choice and stop are actionable',()=>{
  const utterance=text=>({kind:'speech',text,prosody:{发声跨度秒:1.4}})
  assert.ok(listeningGap(utterance('给我唱一首。'),false,1)>1000)
  assert.ok(listeningGap(utterance('你给我唱周杰伦的'),false,1)>1000)
  assert.equal(listeningGap(utterance('随便唱一首'),false,1),0)
  assert.equal(listeningGap(utterance('停一下'),true,1),0)
  assert.equal(heardBatch([{result:null}]),null)
  assert.deepEqual(heardBatch([{result:{kind:'unclear'},previous:'唱一首'}]),{kind:'review',text:'唱一首',lost:true})
  assert.deepEqual(heardBatch([{result:utterance('给我唱一首送别'),previous:'唱一首'}]),
    {kind:'speech',text:'给我唱一首送别'})
  assert.deepEqual(heardBatch([{result:utterance('刚刚')},{result:utterance('没听清')}]),
    {kind:'speech',text:'刚刚 没听清'})
  assert.equal(heardBatch([{result:{kind:'error'}}]).kind,'review')
  assert.equal(heardBatch([{result:{kind:'faint'}},{result:{kind:'silent'}}]).kind,'faint')
})

test('Mandarin restarts and hesitation retain the floor without slowing clear turns',()=>{
  const utterance=text=>({kind:'speech',text,prosody:{发声跨度秒:1.8}})
  for(const text of ['不是，不是。','不是不是，我现在呢，想，嗯。','我刚刚想说，呃。','怎么说呢。','我想问，嗯。']){
    assert.equal(listeningGap(utterance(text),false,1),1480,text)
  }
  for(const text of ['停一下，嗯。','我已经跑通了。','你说到哪了？','你今天晚上吃啥了？','不是。']){
    assert.equal(listeningGap(utterance(text),false,1),0,text)
  }
})

test('streaming subtitles hide buffered words and respect audio latency, pauses and Unicode',()=>{
  const chars=Array.from('咦，🌙亮了。')
  const talk={characters:chars,actionId:9,started:1,line:'',visible:0,
    ends:[{end:1,at:1.16},{end:3,at:1.7},{end:6,at:8.31}]}
  function show(currentTime,through=9){
    return talk.line=speechLine(talk,{currentTime,outputLatency:.12},through)
  }
  assert.equal(show(1.05),'')
  assert.equal(show(1.25),'')
  assert.equal(show(1.38),'咦')
  assert.equal(show(1.95),'咦，🌙')
  talk.pauseAt=1.8
  assert.equal(show(6.4),'咦，🌙')
  talk.pauseAt=null
  assert.equal(show(8.46),'咦，🌙亮了。')
  talk.ends=[];talk.line='';talk.visible=0
  assert.equal(show(3,1.31),'咦')
  assert.equal(playbackPosition(talk,{currentTime:3}).heard,0)
  assert.notEqual(show(5),chars.join(''))
})

import {captionPhrases} from '../web/sound.js'

test('silent reading keeps choices, graphemes and punctuation intact without an audio clock',()=>{
  const line='读到《夜里，海边》那一段，🙂我有点不舍得翻页了。'
  assert.deepEqual(captionPhrases(line),['读到《夜里，海边》那一段，','🙂我有点不舍得翻页了。'])
  assert.deepEqual(captionPhrases('我还想再留一阵子听你把故事讲完',[8]),['我还想再留一阵子','听你把故事讲完'])
  assert.deepEqual(captionPhrases('啊？'),['啊？'])
  assert.deepEqual(playbackPosition({actionId:31,displayed:7},null),{playing:31,displayed:7})
  assert.deepEqual(playbackPosition({actionId:31,displayed:0},{currentTime:12}),{playing:31,displayed:0})
})
