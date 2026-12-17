// Project the current *played* syllable onto the portrait's independent jaw,
// lip and brow controls. Never change a transcript, cue, or delivery receipt.
import {shapes} from './visemes.js'

const sat=x=>Math.max(0,Math.min(1,x))
const ease=v=>{const u=sat(v);return u*u*(3-2*u)}
const blend=(a,b,t)=>a+(b-a)*t
// Jaw aperture, pucker, lateral spread. The last eight entries move between
// vowel targets instead of holding one mouth position for a whole syllable.
const targets=[null,[1,.03,.17],[.60,.09,.17],[.35,0,.89],[.66,.95,0],[.27,1,0],[.29,.1,.55],[0,.07,.02]]
const glide=[[1,3],[1,5],[4,5],[2,3],[3,5],[5,3],[3,2],[5,2]]
const pause=/[，。！？、…,.!?;；：\s]/u

export function shapeAt(ch){
  return ch?shapes[ch.codePointAt(0)-0x4e00]||0:0
}

export function syllable(frame){
  const {at,started,ends,characters}=frame
  if(!characters?.length||!ends?.length||!Number.isFinite(started)||at<started-.04)return
  // Visual anticipation compensates for the jaw and lip muscles' smoothing.
  // Only look ahead when the corresponding sound is already in the queue.
  const t=at+.031
  let prev=started,pos=0
  for(const cue of ends){
    if(cue.at<=prev||cue.end<=pos||cue.end>characters.length)continue
    if(cue.at>t){
      let begin=pos,end=cue.end
      while(begin<end&&pause.test(characters[begin]))begin++
      while(end>begin&&pause.test(characters[end-1]))end--
      if(begin===end)return
      // A boundary following punctuation can include the preceding pause.
      // Don't stretch a vowel over a gap or invent timings for a long clause.
      const count=end-begin
      if(count>4||cue.at-prev<.045*count)return
      const onset=Math.max(prev,cue.at-count*(begin>pos?.32:.48))
      if(t<onset-.025)return
      const span=(cue.at-onset)/count
      const where=Math.max(0,(t-onset)/span)
      const index=begin+Math.min(count-1,Math.floor(where))
      const code=shapeAt(characters[index])
      if(!code)return
      return {code,span,phase:sat(where-(index-begin)),next:shapeAt(characters[index+1]),
              last:index+1===characters.length||pause.test(characters[index+1])}
    }
    prev=cue.at
    pos=cue.end
  }
}

function shape({code,phase,span,next,last}){
  const kind=code&15
  const [a,b]=kind>=8?glide[kind-8]:[kind,kind]
  const from=targets[a],to=targets[b],shift=ease((phase-.38)/.57)
  const onset=1-ease((phase-.09)/.31)
  const ending=ease((phase-.69)/.31)
  const seal=(code&16?1-ease((phase-.085)/.185):0)+(next&16?.73*ending:0)
  const tooth=code&32?onset:0
  const smallLead=code&64?.72*onset:0
  const wideLead=code&128?.50*onset:0
  const purse=Math.max(blend(from[1],to[1],shift),smallLead,next&64?.38*ending:0)
  const spread=Math.max(blend(from[2],to[2],shift),wideLead)
  // Retain some jaw momentum at a lip closure. Aperture is gated separately.
  const aperture=blend(from[0],to[0],shift)*(1-.44*smallLead-.32*wideLead)
  return {jaw:aperture*(1-(last?.45:.14)*ending)*(span<.105?.84:1),purse,spread,
    seal:kind===7?1:seal,tooth}
}

export function articulation(){
  let previous,baseline=0,lilt=0,peak=0,smoothed=null
  return (p,dt,frame,reduced=false)=>{
    if(!frame||frame.cancelled||frame.at>frame.until+.065){
      previous=null;smoothed=null;baseline=lilt=peak=0
      return p
    }
    if(previous!==frame.ends){
      previous=frame.ends;baseline=lilt=peak=0;smoothed=null
    }
    const step=Math.max(.001,Math.min(.1,dt))
    const {hz,level}=frame
    const active=frame.at>=frame.started?ease((level-.012)/.115):0
    const cue=syllable(frame)
    const pose={...p}
    if(cue){
      const target=shape(cue)
      const force=sat(.32+.56*Math.sqrt(level)+.12*p.jaw)
      const strength=active*(reduced?.65:1)
      // Articulation follows loudness, not the count of letters in a caption.
      const jaw=blend(p.jaw,target.jaw*force,strength*.86)
      const seal=target.seal*Math.max(active,sat(p.jaw*3))
      const tooth=target.tooth*strength
      const round=blend(p.round,target.purse*force,strength*.91)
      const wide=blend(p.wide,target.spread*force,strength*.89)
      if(!smoothed)smoothed={jaw:p.jaw,round:p.round,wide:p.wide,seal:0,tooth:0}
      const solutions={jaw,round,wide,seal,tooth}
      for(const key of Object.keys(solutions)){
        const speed=key==='seal'||key==='tooth'?66:key==='jaw'?42:33
        pose[key]=smoothed[key]=blend(smoothed[key],solutions[key],1-Math.exp(-speed*step))
      }
    }else smoothed=null
    if(reduced||p.phone>.45||p.blink>.87)return pose
    // Track pitch relative to *this utterance*, never assign a mood or
    // identity from pitch. Ignore noise, missing periods and octave jumps.
    let rise=0
    if(hz>100&&hz<465&&level>.06){
      if(!baseline)baseline=hz
      const ratio=hz/baseline
      if(ratio>.64&&ratio<1.58){
        rise=Math.min(1,Math.max(-1,Math.log2(ratio)*2.55))
        baseline=blend(baseline,hz,1-Math.exp(-1.5*step))
      }
    }
    lilt=blend(lilt,rise,1-Math.exp(-10*step))
    peak=blend(peak,Math.min(1,level*1.4),1-Math.exp(-6*step))
    pose.brow+=.21*lilt+.05*peak
    pose.aperture+=.063*lilt
    pose.pitch-=.018*lilt
    pose.roll+=.009*lilt
    pose.smile*=1-.12*peak
    return pose
  }
}
