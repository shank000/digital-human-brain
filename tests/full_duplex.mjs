import test from 'node:test'
import assert from 'node:assert/strict'

test('explicit start opens both media directions and delegates through the local backend', async()=>{
  const elements=new Map()
  const element=id=>{
    if(!elements.has(id))elements.set(id,Object.assign(new EventTarget(),{disabled:true,textContent:'',play:async()=>{}}))
    return elements.get(id)
  }
  const events=[]
  const requests=[]
  let trackStopped=false
  const track={stop(){trackStopped=true}}
  class Peer extends EventTarget {
    constructor(){super();globalThis.testPeer=this;this.iceGatheringState='complete';this.connectionState='connected'}
    addTrack(t){this.outgoing=t}
    createDataChannel(label){
      this.label=label
      this.channel=Object.assign(new EventTarget(),{
        readyState:'open',send(data){events.push(JSON.parse(data))},close(){this.readyState='closed'},
      })
      return this.channel
    }
    async createOffer(){return {type:'offer',sdp:'v=0 fake-offer'}}
    async setLocalDescription(offer){this.localDescription=offer}
    async setRemoteDescription(answer){this.answer=answer}
    close(){this.closed=true}
  }
  const stream={getAudioTracks:()=>[track],getTracks:()=>[track]}
  Object.defineProperty(globalThis,'navigator',{configurable:true,value:{mediaDevices:{getUserMedia:async()=>{
    requests.push('mic')
    return stream
  }}}})
  globalThis.document={getElementById:element}
  globalThis.window=new EventTarget()
  globalThis.RTCPeerConnection=Peer
  globalThis.MediaStream=class {constructor(tracks){this.tracks=tracks}}
  globalThis.fetch=async(url,opts)=>{
    const body=opts?.body?JSON.parse(opts.body):undefined
    requests.push({url,body})
    const data=url.endsWith('/status')?{configured:true}
      :url.endsWith('/session')?{sdp:'v=0 fake-answer',ticket:'fake-ticket'}
      :url.endsWith('/think')?{answer:'DeepSeek 的答复'}:{ok:true}
    return {ok:true,json:async()=>data}
  }
  const wait=async(predicate)=>{
    for(let i=0;i<80;i++){if(predicate())return;await new Promise(r=>setTimeout(r,10))}
    assert.fail('expected browser event did not happen')
  }
  await import('../web/full-duplex.js')
  await wait(()=>!element('start').disabled)
  assert.ok(!requests.includes('mic'))
  element('start').dispatchEvent(new Event('click'))
  await wait(()=>globalThis.testPeer?.answer)
  const peer=globalThis.testPeer
  assert.equal(peer.outgoing,track)
  assert.equal(peer.label,'oai-events')
  assert.equal(peer.answer.sdp,'v=0 fake-answer')
  const incoming={remote:true}
  peer.dispatchEvent(Object.assign(new Event('track'),{track:incoming}))
  assert.equal(element('audio').srcObject.tracks[0],incoming)
  const event=e=>peer.channel.dispatchEvent(new MessageEvent('message',{data:JSON.stringify(e)}))
  assert.equal(track.enabled,false)
  event({type:'session.created'})
  assert.equal(events.at(-1).session.turn_detection.type,'smart_turn_v2')
  event({type:'session.updated'})
  assert.equal(track.enabled,true)
  event({type:'conversation.item.input_audio_transcription.completed',transcript:'你怎么看？'})
  event({type:'response.function_call_arguments.done',call_id:'d1',name:'ask_deepseek',arguments:JSON.stringify({question:'你怎么看？'})})
  await wait(()=>events.some(e=>e.type==='conversation.item.create'))
  assert.deepEqual(requests.find(r=>r.url?.endsWith('/think')).body,
    {ticket:'fake-ticket',fragments:['你怎么看？']})
  assert.equal(events.find(e=>e.type==='conversation.item.create').item.call_id,'d1')
  assert.equal(events.at(-1).type,'response.create')
  element('stop').dispatchEvent(new Event('click'))

  assert.equal(trackStopped,true)
  assert.equal(peer.closed,true)
  assert.ok(requests.some(r=>r.url?.endsWith('/end')))
})
