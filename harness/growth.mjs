// Two pure project integrations. No plugin daemon, command adapters or writable lesson store.
import {baselineAt, derive, FEELINGS, HORMONES} from './node_modules/dsh-emotion-engine/engine.js'
import {PracticeLoop, validateTransitions, jaccard, hasPolarityConflict} from 'dsh-rsi/core'

const clamp=(x,lo,hi)=>Math.max(lo,Math.min(hi,x))
const rounded=x=>Math.round(x*100)/100

// Rebuild from the character's actual events every turn. Reading a snapshot never
// stimulates it again, and deleting an event also removes its after-effect.
export function pulse({now,events,trust}){
  const at=now*1000
  const hormones=baselineAt(at)
  for(const event of events){
    const change=FEELINGS[event.feel]?.delta
    if(!change || !(event.age>=0))continue
    for(const {key,tau} of HORMONES){
      if(change[key])hormones[key]+=change[key]*clamp(event.weight,0,1.6)*Math.exp(-event.age*1000/tau)
    }
  }
  for(const {key} of HORMONES)hormones[key]=clamp(hormones[key],0,100)
  const r=derive({hormones,closeness:trust},at)
  return {mood:r.mood.key,valence:rounded(r.valence),arousal:rounded(r.arousal),energy:Math.round(r.energy)}
}

// Replay two *different delivered turns*, with the person's later, explicit
// verdict. An unanswered trial is never submitted to an artificial verifier.
async function review(key,first,last,objective=false){
  const loop=new PracticeLoop({maxAttempts:2,drivers:{
    attempt:async({attempt,lessons})=>attempt===1 ? first :
      (lessons[0]?.procedure===key && last.card===key && last.id>first.id ? last : null),
    verify:async({report})=>{
      if(!report)return null
      const ok=objective?report.passed===true:report.signal==='认可'
      return {verdict:ok?'PASS':'FAIL',doubts:ok?'none':objective?'failed check':'explicit correction',evidence:String(report.id)}
    },
    distill:async({report})=>report && {procedure:key,evidence:String(report.id)},
    practice:async()=>({confirmed:last.card===key,refinedProcedure:key,evidence:String(last.id)})
  }})
  const record=await loop.run()
  if(!validateTransitions(record.transitions).valid || record.attemptsUsed!==2)throw Error('RSI sequence')
  return record.finalState==='DONE' && record.finalVerdict==='PASS'
}

// One lesson per kind of correction. Only the matching experiment is scored.
// A later unrelated compliment, silence, an interruption or a successful tool
// call is not evidence that a procedure helped.
export async function rehearse({turns,rules}){
  const state=new Map()
  for(const row of turns){
    for(const [key,lesson] of state){
      if(lesson.stage==='retired')continue
      if(row.signal && rules[row.signal]?.opposite===key){
        lesson.stage='retired'
        continue
      }
      if(row.card!==key || row.id<=lesson.first.id)continue
      lesson.tries++
      if(row.signal==='认可'||rules[row.signal]?.key===key){
        const accepted=await review(key,lesson.first,row)
        lesson.stage=accepted?'kept':'retired'
        lesson.verified++
      }else if(lesson.tries>=3 && lesson.stage==='trial')lesson.stage='paused'
    }
    const key=rules[row.signal]?.key
    if(key && row.card!==key && (!state.has(key) || ['retired','paused'].includes(state.get(key).stage))){
      state.set(key,{first:row,stage:'trial',tries:0,verified:0})
    }
  }
  return [...state].map(([key,{stage,tries,verified}])=>({key,stage,tries,verified}))
}

export function compare(notes){
  if(!notes.length)return null
  const [base,...others]=notes
  const a=new Set(base.terms)
  let best
  for(const [i,item] of others.entries()){
    const b=new Set(item.terms)
    const common=[...a].filter(x=>b.has(x)).length
    const score=jaccard(a,b)
    // Reject tangential matches and near-identical syndicated excerpts.
    if(common<3 || score<.08 || score>.78 || (best && score<=best.score))continue
    best={index:i+1,score,contrast:hasPolarityConflict(base.quote,item.quote)}
  }
  return best ? {index:best.index,contrast:best.contrast} : null
}

// Objective checks have their own track. They can validate a change in
// procedure, never affection, human approval, truth or a character trait.
export async function activities(rows){
  const tracks=new Map()
  let last=0
  for(const row of rows){
    if(!Number.isSafeInteger(row.id)||row.id<=last||typeof row.passed!=='boolean')throw Error('unordered result')
    last=row.id
    const key=row.area
    const current=tracks.get(key)
    if(!row.basis){
      if(!row.passed && (!current||current.stage!=='trial')){
        tracks.set(key,{key,first:row,stage:'trial',verified:0})
      }
      continue
    }
    if(!current||current.stage==='retired'||current.first.id!==row.basis)continue
    const checked=await review(key,current.first,{...row,card:key},true)
    current.stage=checked?'kept':'retired'
    current.verified++
  }
  return [...tracks.values()].map(({key,first,stage,verified})=>({key,basis:first.id,stage,verified}))
}
