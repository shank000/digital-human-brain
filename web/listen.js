// The two inputs never mix at the speaker. Input 0 is the microphone after
// browser AEC. Only input 1 (DigitalHuman's rendered voice) can reach the output.
class Listener extends AudioWorkletProcessor {
  constructor(options={}){
    super()
    this.frame=new Int16Array(Math.round(sampleRate*.02))
    this.live=!!options.processorOptions?.live
    this.immediate=!!options.processorOptions?.immediate
    this.liveGain=this.targetGain=1
    this.liveHold=this.liveQuiet=this.playingFrames=this.mixAge=0
    this.soft=options.processorOptions?.soft!==false
    this.reference=options.processorOptions?.reference?new Float32Array(15*this.frame.length):null
    this.output=false
    this.muted=false
    this.health=options.processorOptions?.health
    this.clock=this.skip=0
    this.tail=0
    this.floor=.001
    this.lag=0
    this.candidate=-1
    this.locked=false
    this.reset()
    this.port.onmessage=({data})=>{
      if(this.live){
        if('immediate' in data)this.immediate=!!data.immediate
        if(data.yield){this.liveHold=2;this.targetGain=0;this.liveQuiet=0}
        if('phrase' in data){
          this.phrase=!!data.phrase
          if(!this.phrase){this.overlap=false;this.liveHold=0;this.targetGain=1;this.playingFrames=0;this.releaseAt=0}
        }
        if(this.phrase&&Number.isFinite(data.releaseMs)&&data.releaseMs>=0)
          this.releaseAt=Math.max(1,Math.round((data.releaseMs-85)/20))
        if('muted' in data)this.speakerMuted=data.muted
        return
      }
      if('output' in data){
        if(this.output&&!data.output)this.tail=14
        this.output=data.output
        if(this.output&&!this.talking)this.muted=false
      }
      if(data.reset)this.reset()
      if(data.finish&&this.talking)this.finish('manual')
    }
  }
  reset(){
    this.held=[]
    this.pos=this.hot=this.low=this.quiet=this.voiced=this.peak=this.previous=this.bedFrames=0
    this.levels=[]
    this.onset=[]
    this.overlap=false
    this.talking=false
    this.strong=false
  }
  process(inputs,outputs){
    const samples=inputs[0]?.[0],play=inputs[1]?.[0],out=outputs?.[0]?.[0]
    if(!this.live&&out&&play&&!this.muted)out.set(play)
    if(!samples&&!play&&!out)return true
    const ref=this.reference,N=this.frame.length
    for(let i=0;i<(samples||play||out).length;i++){
      let rendered=play?.[i]||0
      if(this.live&&out){
        // Both signals stay on the same rendering clock. The mic is never
        // routed to the output. A user onset does not gate off the model.
        const tau=this.targetGain===0?(this.immediate||this.liveHold===2?.002:.034):this.targetGain<this.liveGain?.065:.085
        this.liveGain+=(this.targetGain-this.liveGain)/(sampleRate*tau)
        this.playPower=(this.playPower||0)+rendered*rendered
        rendered*=this.speakerMuted?0:this.liveGain
        out[i]=rendered
      }
      if(ref)ref[ref.length-N+this.pos]=rendered
      this.frame[this.pos++]=Math.max(-32767,Math.min(32767,(samples?.[i]||0)*32767))
      if(this.pos===N){
        this.pos=0
        this.analyze()
        if(ref)ref.copyWithin(0,N)
      }
    }
    return true
  }

  // Compare with the actual PCM sent to the speaker over the previous 280 ms.
  // Estimate delay sparsely, refine at sample resolution, then subtract only
  // the coherent part. An independent, quieter voice can occupy the same frame.
  residual(rms){
    if(rms<.001)return rms
    const ref=this.reference,x=this.frame,N=x.length,end=ref.length-N
    const step=Math.max(1,Math.round(sampleRate/5000)),stride=Math.max(1,Math.floor(N/78))
    let best=-1,match=0
    const score=(at,inc)=>{
      let xy=0,yy=0
      for(let j=0;j<N;j+=inc){
        const v=ref[at+j]
        xy+=x[j]*v
        yy+=v*v
      }
      return yy>1e-6?xy*xy/yy:0
    }
    // Stable device latency normally needs only a single full-frame check.
    const expected=rms*rms*32767*32767*N
    // Once an echo path is confirmed, use that delay even with added
    // room noise. Searching anew can mistake another cycle for the echo.
    if(score(end-this.lag,1)>(this.locked?.28:.965)*expected)best=end-this.lag
    else{
      for(let at=end;at>=0;at-=step){
        const v=score(at,stride)
        if(v>match){match=v;best=at}
      }
      if(best<0||match*stride<.22*expected)return rms
      const from=Math.max(0,best-step),to=Math.min(end,best+step)
      match=0
      for(let at=from;at<=to;at++){
        const v=score(at,1)
        if(v>match){match=v;best=at}
      }
      // Unrelated vowels sometimes align by chance. A real speaker path has
      // nearly constant delay across adjacent frames.
      const lag=end-best
      const stable=Math.abs(lag-this.lag)<sampleRate*.0015||Math.abs(lag-this.candidate)<sampleRate*.0015
      this.candidate=lag
      if(match<(stable?.28:.965)*expected)return rms
    }
    this.locked=true
    this.lag=end-best
    let xy=0,yy=0
    for(let j=0;j<N;j++){const v=ref[best+j];xy+=x[j]*v;yy+=v*v}
    const gain=xy/yy
    let power=0
    for(let j=0;j<N;j++){
      const v=x[j]-gain*ref[best+j]
      x[j]=Math.max(-32767,Math.min(32767,v))
      power+=v*v
    }
    return Math.sqrt(power/N)/32767
  }

  // Reuse the vowel check for barge-in. Reject rumble and high-frequency
  // ringing before searching for a periodic component in a 20 ms frame.
  pitched(onset=false){
    const x=this.frame,N=x.length,step=Math.max(1,Math.floor(sampleRate/8000))
    if(onset){
      let crossings=0
      for(let j=step;j<N;j+=step)if((x[j]<0)!==(x[j-step]<0))crossings++
      if(crossings<4||crossings>54)return false
    }
    for(let lag=Math.floor(sampleRate/450);lag<sampleRate/78;lag+=step){
      let cross=0,left=0,right=0
      for(let j=lag;j<N;j+=step){
        const a=x[j],b=x[j-lag]
        cross+=a*b;left+=a*a;right+=b*b
      }
      if(cross>0&&cross*cross>.38*left*right)return true
    }
    return false
  }

  // A start immediately mutes the real speaker. Require independent voiced
  // frames *before* giving away the floor, with longer evidence for soft input.
  interruption(rms,high,blind){
    const loud=rms>Math.max(blind?.044:.012,this.floor*4)
    const voiced=high&&this.pitched(true)
    this.onset.push(voiced?loud?2:1:0)
    if(this.onset.length>9)this.onset.shift()
    const n=this.onset.length
    if(!voiced||n<5||(blind&&this.hot<10))return false
    let speech=0,strong=0
    for(let i=0;i<n;i++){
      if(this.onset[i])speech++
      if(i>=n-5&&this.onset[i]===2)strong++
    }
    return (loud&&strong>=4&&this.hot>=6)||(speech>=6&&this.onset.slice(0,-6).some(Boolean))
  }

  // Native Live needs *every* 20 ms, including pauses and speech overlap.
  // VAD controls the local mix, never text, personality or a reply.
  liveFrame(rms,level){
    const packet=new Int16Array(320)
    const n=this.frame.length
    for(let p=0,k=0;p<320;p++){
      const end=Math.round((p+1)*n/320),begin=k
      let sum=0
      while(k<end)sum+=this.frame[k++]
      packet[p]=Math.round(sum/(end-begin))
    }
    if(level>.0026){
      this.playingFrames=Math.min(this.playingFrames+1,100)
      this.liveQuiet=0
    }else if(++this.liveQuiet>=14&&!this.phrase)this.playingFrames=0
    const wasTalking=this.talking
    const high=rms>Math.max(.0048,this.floor*3.2)
    this.hot=high?this.hot+1:Math.max(0,this.hot-2)
    if(!this.talking){
      if(!high)this.floor=.94*this.floor+.06*Math.min(.022,rms)
      if(this.interruption(rms,high,false)){
        this.talking=true
        this.quiet=0
        this.mixAge=0
        this.overlap=this.playingFrames>0||!!this.phrase
        if(this.overlap&&this.immediate)this.liveHold=1
      }
    }else{
      this.mixAge++
      this.quiet=rms>Math.max(.0028,this.floor*2.4)?0:this.quiet+1
      if(this.quiet>12){
        this.talking=false
        this.overlap=false
        this.onset.length=0
        this.hot=0
      }
    }
    // Release after her existing phrase ends. If DigitalHuman starts speaking
    // while the user already has the floor, let her voice come through.
    if(this.liveQuiet>=14&&!this.phrase){
      this.liveHold=0
      this.overlap=false
    }
    // Independent speech can soften the mix but never ends a natural turn.
    // Only the room's decision may release it at a scheduled word boundary.
    const duck=this.overlap&&this.talking&&this.mixAge>=6&&this.quiet<6
    if(this.releaseAt>0&&--this.releaseAt===0)this.liveHold=1
    this.targetGain=this.liveHold?0:duck?.79:1
    const yielded=this.liveHold===1&&(this.immediate||this.liveGain<.045)
    if(yielded)this.liveHold=3
    const speaker=this.speakerMuted?0:level*this.liveGain
    this.port.postMessage({kind:'frame',pcm:packet,rms,speaker,talking:this.talking,
        overlap:this.overlap,yielded,started:!wasTalking&&this.talking,held:!!this.liveHold},[packet.buffer])
  }

  analyze(){
    let sum=0
    for(const val of this.frame)sum+=val*val
    const level=this.live?Math.sqrt((this.playPower||0)/this.frame.length):0
    if(this.live){
      this.playPower=0
      if(level>.001)this.tail=14
    }
    const echo=this.output||this.tail>0
    if(this.tail>0)this.tail--
    if(!echo)this.locked=false
    const raw=Math.sqrt(sum/this.frame.length)/32767
    const rms=echo&&this.reference?this.residual(raw):raw
    if(this.live)return this.liveFrame(rms,level)
    this.levels.push(rms)
    if(this.levels.length>12)this.levels.shift()
    const flat=this.levels.length>=4&&Math.max(...this.levels)<Math.min(...this.levels)*1.32
    if(this.health&&++this.clock%10===0)this.port.postMessage({kind:'level',rms})
    // A fan and automatic gain control can raise the room floor after speech
    // starts. Use the middle of recent frames so isolated key clicks don't
    // hold the mic open or distort the estimate.
    const band=this.levels.length===12?[...this.levels].sort((a,b)=>a-b):null
    const bed=band&&band[9]<band[2]*1.46&&band[2]>.00035
    // Give the falling edge of a new soft sound two more frames before
    // learning its peak as the room's noise floor.
    const softOnset=!this.talking&&this.low>=7&&this.low<11
    if(bed&&!echo&&!softOnset&&(!this.talking||band[6]<this.peak*.55||flat)){
      if(!this.talking||band[6]<=this.floor)this.floor=Math.min(.035,band[6])
      else{
        // One unvoiced consonant inside a steady vowel run is not a new
        // noise floor. Require consecutive unpitched windows before raising it.
        this.bedFrames=this.pitched()?0:this.bedFrames+1
        if(this.bedFrames>=4)this.floor=Math.min(.035,band[6])
      }
    }else this.bedFrames=0
    if(this.skip>0){this.skip--;return}
    const blind=echo&&!this.reference
    const threshold=blind?.044:echo&&this.soft?.0045:.008
    const high=rms>Math.max(threshold,this.floor*(echo?3:2.7))
    const low=this.soft&&!echo&&rms>Math.max(.00135,this.floor*2.25)
    this.held.push(this.frame.slice())
    if(!this.talking){
      if(echo!==this.overlap){
        this.hot=this.low=0
        this.onset.length=0
        this.overlap=echo
      }
      this.hot=high?this.hot+1:Math.max(0,this.hot-2)
      this.low=low?this.low+1:0
      if(!echo&&!high&&!low)this.floor=.94*this.floor+.06*Math.min(.035,rms)
      if(this.held.length>16)this.held.shift()
      let start
      if(echo){
        start=this.interruption(rms,high,blind)
      }else{
        const recent=this.levels.slice(-8)
        const uneven=Math.max(...recent)>Math.min(...recent)*1.25
        // After 180 ms the initial rise of a quiet sigh may have left this
        // window. Compare two 60 ms bands. A single clipped first frame from
        // an otherwise steady fan is not a fading breath. Idle listening only.
        const fading=this.low>=9&&recent[1]+recent[2]+recent[3]>
          (recent[5]+recent[6]+recent[7])*1.11
        start=fading||(this.hot>=5&&this.pitched(true))||(uneven&&(this.low>=9||this.hot>=9))
      }
      if(!flat&&start){
        this.talking=true
        this.peak=Math.max(...this.levels.slice(-4))
        this.strong=this.hot>=4
        // Stop at the next render quantum even if the UI thread is blocked.
        this.muted=true
        this.port.postMessage({kind:'start',at:typeof currentTime==='number'?currentTime:0})
      }
      return
    }
    this.strong||=high
    this.peak=Math.max(this.peak*.991,Math.min(rms,this.previous))
    this.previous=rms
    const release=Math.max(this.strong?.0026:.0012,this.floor*1.81,Math.min(.016,this.peak*.17))
    if(rms>release){
      if(++this.voiced>=3||this.voiced>=2&&!echo&&this.pitched())this.quiet=0
    }else{
      this.voiced=0
      this.quiet++
    }
    if(this.quiet>=(this.strong?19:27)&&!this.voiced)this.finish('pause')
    else if(this.held.length>=600)this.finish('limit')
  }
  finish(reason){
    if(reason==='manual')this.skip=12
    if(this.levels.length>=8){
      const band=[...this.levels].sort((a,b)=>a-b)
      const base=band[Math.floor(band.length*.3)]
      if(reason==='pause'||reason==='manual')this.floor=Math.max(this.floor*.64,Math.min(.024,base))
    }
    const samples=new Int16Array(this.held.length*this.frame.length)
    this.held.forEach((frame,i)=>samples.set(frame,i*this.frame.length))
    this.port.postMessage({kind:'speech',samples,rate:sampleRate,reason},[samples.buffer])
    // Capture the next breath immediately. Cloud inference never gates the mic.
    this.reset()
  }
}
registerProcessor('digitalhuman-listener',Listener)
