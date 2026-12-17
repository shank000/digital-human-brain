// The speech engine and the local speaker keep their original PCM. Only a
// paired phone with a native Opus codec negotiates the lighter wire format.
const phone=typeof document!=='undefined'&&document.documentElement?.dataset?.client==='mobile'
const down={codec:'opus',sampleRate:48000,numberOfChannels:1}
const up={...down,sampleRate:16000,bitrate:40000,opus:{format:'opus',frameDuration:20000}}
let canListen,canSpeak
export function phoneAudio(){
  if(!phone||!globalThis.AudioDecoder||!globalThis.EncodedAudioChunk)return false
  return canListen??=AudioDecoder.isConfigSupported(down).then(r=>r.supported).catch(()=>false)
}

export function phoneSpeaker(ctx){
  let decoder,time=0,buffer,offset=0,complete,fail
  const close=()=>{if(decoder&&decoder.state!=='closed')decoder.close()}
  const output=frame=>{
    try{
      if(frame.sampleRate!==48000||frame.numberOfChannels!==1||offset+frame.numberOfFrames>buffer.length){
        fail();return
      }
      frame.copyTo(buffer.subarray(offset),{planeIndex:0,format:'f32-planar'})
      offset+=frame.numberOfFrames
      if(offset===buffer.length)complete()
    }catch{fail()}
    finally{frame.close()}
  }
  async function decode({opus,skip=0,samples}){
    try{
      if(!Array.isArray(opus)||!opus.length||opus.length>4||!Number.isInteger(skip)||skip<0||
        !Number.isInteger(samples)||samples<=0||skip+samples>480*opus.length)throw Error()
      if(skip||!decoder){
        close()
        decoder=new AudioDecoder({output,error:()=>fail?.()})
        decoder.configure(down)
      }
      buffer=new Float32Array(960*opus.length);offset=0
      // Chromium flush() resets the predictive Opus decoder. Preserve its
      // history between chunks and wait for the known 20 ms frame count.
      let timer
      try{
        await new Promise((resolve,reject)=>{
          complete=resolve;fail=reject
          timer=setTimeout(reject,2000)
          for(const packet of opus){
            const data=Uint8Array.from(atob(packet),v=>v.charCodeAt(0))
            decoder.decode(new EncodedAudioChunk({type:'key',timestamp:time,duration:20000,data}))
            time+=20000
          }
        })
      }finally{clearTimeout(timer)}
      const out=ctx.createBuffer(1,samples*2,48000)
      out.copyToChannel(buffer.subarray(skip*2,2*(skip+samples)),0)
      return out
    }catch{
      canListen=false
      throw Error('手机语音解码中断，已保留字幕。下一句将使用原始音频。')
    }
  }
  return {decode,close}
}

export async function phoneMic(onPacket,onFailure){
  if(!phone||!globalThis.AudioEncoder||!globalThis.AudioData)return null
  if(!await (canSpeak??=AudioEncoder.isConfigSupported(up).then(r=>r.supported).catch(()=>false)))return null
  let encoder,closed=false,time=0
  function close(){
    closed=true
    if(encoder&&encoder.state!=='closed')encoder.close()
  }
  function fail(){
    if(closed)return
    canSpeak=false
    close()
    onFailure()
  }
  try{
    encoder=new AudioEncoder({output:chunk=>{
      if(closed)return
      if(chunk.duration!==20000||chunk.byteLength>1275)return fail()
      const packet=new Uint8Array(chunk.byteLength)
      chunk.copyTo(packet)
      onPacket(packet)
    },error:fail})
    encoder.configure(up)
  }catch{close();canSpeak=false;return null}
  return {close,send(pcm){
    if(closed)return
    if(encoder.encodeQueueSize>=20)return fail()
    let frame
    try{
      frame=new AudioData({format:'s16',sampleRate:16000,numberOfFrames:320,numberOfChannels:1,timestamp:time,data:pcm})
      time+=20000
      encoder.encode(frame)
    }catch{fail()}finally{frame?.close()}
  }}
}
