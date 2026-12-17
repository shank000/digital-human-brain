// One turn of the room's DeepSeek Harness. No daemon, conversation log or network requests.
// Text enters via stdin only. The scratch index uses fresh keyed tokens, never plain messages.
import {createHmac, randomBytes} from 'node:crypto'
import {readFileSync,writeFileSync} from 'node:fs'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import * as remember from 'dsh-remember'
import {sections,bestMatch} from './section-match.mjs'
import {renderBootBlock,searchMemory} from 'dsh-plugin-memory'
import {renderInjection} from './node_modules/dsh-chain-shared/lib/format.js'
import {createEngine as affect} from './node_modules/dsh-memory-persona-affect/affect/core/engine.js'
import {createEngine as persona} from './node_modules/dsh-memory-persona-affect/persona/core/engine.js'

const dir=process.cwd()
const input=JSON.parse(readFileSync(0,'utf8'))
// Mnemon compares the same three held-out scenes before/after. Only opaque
// synthetic case IDs, model metadata and binary rubric results enter this path.
if(input.skillTrial){
  const {skillCaseSignature,compareAutomaticSkillRuns}=await import('./mnemon-auto.mjs')
  const {model,cases:ids,baseline,draft}=input.skillTrial
  const checks=['context','echo','opening','closing'].map(id=>({id,text:id,must:true}))
  const cases=ids.map(id=>({id,skillName:'natural-talk',enabled:true,title:id,prompt:id,checks}))
  const casesHash=skillCaseSignature(cases)
  function run(rows){
    const results=rows.map((row,i)=>({
      caseId:ids[i],fullyGraded:true,score:row.filter(v=>v===true).length/checks.length,
      verdict:row.every(v=>v===true)?'pass':'fail',
      checks:row.map((pass,k)=>({checkId:checks[k]?.id,pass}))
    }))
    return {status:'completed',casesHash,model,caseIds:ids,results,progress:{total:ids.length,done:results.length}}
  }
  const audit=ids.length===3?compareAutomaticSkillRuns(cases,run(baseline),run(draft),casesHash):{outcome:'unmeasured'}
  writeFileSync(1,JSON.stringify({audit})+'\n')
  process.exit(0)
}
// Background practice receives only closed activity codes and binary receipts.
if(Array.isArray(input.activities)){
  const {activities}=await import('./growth.mjs')
  const results=await activities(input.activities)
  writeFileSync(1,JSON.stringify({results})+'\n')
  process.exit(0)
}
const salt=randomBytes(32)
const terms=words=>words.map(w=>'k'+createHmac('sha256',salt).update(w).digest('hex').slice(0,24)).join(' ')
const trustId=id=>/^[EGL][0-9]{1,15}$/.test(id)
const unique=values=>[...new Set(values)]
const activity=[],errors=[]
function use(name,fn,empty){
  try{
    const result=fn()
    activity.push(name)
    return result
  }catch(e){
    errors.push([name,String(e.code||e.name).slice(0,42)])
    return empty
  }
}

// Only the project can supply identifiers, relevance and source timestamps.
// A matching key can change the order, never grant a new memory reference.
const rows=input.rows.filter(r=>trustId(r.id)).slice(0,12)
const query=terms(input.query)
const memory=use('dsh-plugin-memory',()=>{
  for(const r of rows)writeFileSync(join(dir,r.id+'.md'),terms(r.terms))
  const matches=searchMemory(dir,query,{limit:4,includeSnippet:false}).map(hit=>hit.title)
  const soul=renderBootBlock(fileURLToPath(new URL('.',import.meta.url)),{
    // Budget includes the plugin's header and absolute directory, not just SOUL.md.
    bootFiles:['SOUL.md'],bootMaxChars:2048,includeRecentActivity:false
  }).split('### SOUL.md\n\n')[1]?.trim().replace(/\r\n/g,'\n')
  if(!soul)throw Error('SOUL')
  return {matches,soul}
},{matches:[]})

const selected=use('dsh-chain-shared',()=>{
  const events=rows.map(r=>({
    id:r.id,ts:new Date(r.at*1000).toISOString(),judgement:r.id,
    weight:memory.matches.includes(r.id)?.91:r.weight,
    poolOverride:r.pool, superseded:r.superseded
  }))
  const body=renderInjection(events)
  return unique(body.match(/\b[EGL]\d+\b/g)||[]).filter(id=>rows.some(r=>r.id===id))
},[])

// Run the upstream reader under the room's lifetime. Do not expose import/export,
// its developer-oriented wrapper, or a second scheduler to the conversation model.
const ids=use('dsh-remember',()=>{
  const dispose=[]
  let section
  const ctx={
    effect(setup){dispose.push(setup())},
    on(){},provide(){},tools:{register(){}},
    systemPrompt:{context(s){section=s}}
  }
  writeFileSync(join(dir,'memory_summary.md'),JSON.stringify(selected))
  try{
    remember.apply(ctx,remember.Config({
      workspaceDir:dir,dbPath:join(dir,'view.sqlite'),enabled:true,useMemories:true,
      generateMemories:false,runPhase2OnStartup:false,summaryTokenLimit:250
    }))
    const block=section.text().split('========= MEMORY_SUMMARY BEGINS =========')[1]?.split('========= MEMORY_SUMMARY ENDS =========')[0]
    return JSON.parse(block).filter(id=>selected.includes(id))
  }finally{for(const release of dispose.reverse())release?.()}
},selected)

// Rerank only previously admitted hits. DSH World sees per-turn hashes,
// never raw transcripts or the paths of its own memory store.
const matched=memory.matches.filter(id=>ids.includes(id))
if(query && matched.length)use('dsh-world',()=>{
  const keys=unique(query.split(' ')).filter(Boolean)
  const scores=new Map(rows.filter(r=>matched.includes(r.id)&&!r.superseded)
    .map(r=>[r.id,bestMatch(sections(terms(r.terms)),keys).hits]))
  matched.sort((a,b)=>(scores.get(b)||0)-(scores.get(a)||0))
},null)

// These modules have no access to the scheduler or memory writers. Retain no
// grudge ledger, free-text interpretations, relationship label or hidden thoughts.
const signals=use('dsh-memory-persona-affect',()=>{
  const events=input.events.slice(-6)
  if(!events.length)return {}
  let clock=events[0].at*1000
  const now=()=>clock
  const mind=persona({now}),feel=affect({now})
  let m,f
  for(const event of events){
    clock=Math.max(clock,event.at*1000)
    m=mind.tick([event])
    f=feel.tick([event])
  }
  const scalar=x=>Number.isFinite(x)?Math.round(100*x)/100:0
  return {cue:m.reads.str.top?.[0]?.cue||'',script:m.reads.tpj.script,
    arousal:scalar(f.arousal),valence:scalar(f.eventValence),empathy:scalar(f.empathy),
    withdrawal:scalar(f.withdraw),repair:scalar(f.repair)}
},{})
const growth={}
if(input.growth){
  // One verified correction per source turn. The review queue lives only
  // during this pass. Never grant the plugin any write/commit hooks.
  const {turns,rules}=input.growth
  const fixes=new Map()
  for(const row of turns){
    const rule=rules[row.signal]
    if(Number.isSafeInteger(row.id)&&/^rsi-[a-z-]+$/.test(rule?.key))fixes.set(row.id,rule)
  }
  if(fixes.size){
    try{
      const {enqueueSuggestion}=await import('./node_modules/dsh-memory-evolve/lib/review.js')
      const entries=[],queue={mutate:fn=>fn(entries)}
      for(const rule of fixes.values()){
        if(rule.opposite){
          const idx=entries.findIndex(e=>e.content==='['+rule.opposite+']')
          if(idx>=0)entries.splice(idx,1)
        }
        enqueueSuggestion(queue,'memory','['+rule.key+']','')
      }
      growth.corrections=Object.fromEntries(entries.map(e=>[e.content.slice(1,-1),e.hits]))
      activity.push('dsh-memory-evolve')
    }catch(e){
      errors.push(['dsh-memory-evolve',String(e.code||e.name).slice(0,42)])
    }
  }
  try{
    const {pulse,rehearse,compare}=await import('./growth.mjs')
    growth.pulse=use('dsh-emotion-engine',()=>pulse(input.growth),null)
    growth.lessons=await rehearse(input.growth)
    growth.pair=compare(input.growth.notes)
    activity.push('dsh-rsi')
  }catch(e){
    errors.push(['dsh-rsi',String(e.code||e.name).slice(0,42)])
  }
}
process.stdout.write(JSON.stringify({activity,errors,ids,soul:memory.soul,signals,growth,matched})+'\n')
