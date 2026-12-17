// Build only the DSH World section matcher. Its full runtime includes calendars,
// model clients and a second scheduler that the room does not need.
import {build} from 'esbuild'
import {resolve} from 'node:path'
import {readFileSync,writeFileSync} from 'node:fs'
const source=resolve('harness/node_modules/dsh-world/lib/memoryMatch.js')
const meta=JSON.parse(readFileSync('harness/node_modules/dsh-world/package.json','utf8'))
if(meta.version!=='0.8.11'||meta.license!=='MIT')throw Error('Check dsh-world before upgrading')
const result=await build({
  stdin:{contents:"export {sections,bestMatch} from './memoryMatch.js'",resolveDir:resolve(source,'..')},
  bundle:true,treeShaking:true,format:'esm',write:false,platform:'node',target:'node24',
  plugins:[{name:'section-only',setup(b){
    b.onResolve({filter:/.*/},arg=>{
      if(arg.importer===source&&arg.path==='./memoryStore.js')return {path:arg.path,external:true,sideEffects:false}
    })
  }}],
  banner:{js:'// dsh-world 0.8.11, MIT. See licenses/dsh-world.txt. Regenerate with node scripts/learning_assets.mjs.'}
})
const dest='harness/section-match.mjs',code=result.outputFiles[0].text
if(/\b(?:import|require|fetch|process)\b/.test(code)||code.length>3200)throw Error('The matcher must remain pure')
if(process.argv.includes('--check')){
  if(!readFileSync(dest).equals(Buffer.from(code)))throw Error('Rebuild '+dest)
}else writeFileSync(dest,code)
console.log(dest,code.length)
