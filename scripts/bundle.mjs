import fs from 'node:fs'
import {build} from 'esbuild'

const names = {
  paperclip:'paperclip',aperture:'aperture',qr:'qr-code',archive:'archive',heart:'heart',bookmark:'bookmark',signal:'signal',search:'search',
  rain:'cloud-rain',mute:'volume-x',sound:'volume-2',settings:'settings-2',expand:'maximize',minimize:'minimize',
  heartpulse:'heart-pulse',close:'x', stop:'square',image:'image',camera:'camera',mic:'mic',up:'arrow-up',
  history:'messages-square',room:'sliders-horizontal',moon:'moon',collapse:'panel-right-close',
  eye:'eye',spark:'sparkles',motion:'audio-lines',pulse:'activity',chevron:'chevron-right',plus:'plus',
  delete:'trash-2',memory:'book-heart',task:'calendar-clock',light:'lamp-desk',sun:'sun',door:'door-closed',
  enter:'door-open',clock:'clock',coffee:'coffee',focus:'scan-eye',quiet:'moon',send:'arrow-up-right',
  refresh:'refresh-cw',cube:'box',person:'user-round',cloud:'cloud',lock:'lock',learn:'leaf',model:'cpu',
  source:'braces',levels:'chart-no-axes-column',hand:'hand',bell:'bell',edit:'pencil-line',left:'arrow-left',
  home:'house',palette:'palette',pen:'pen-line',sign:'signpost',music:'music',fern:'sprout',note:'notebook',radio:'radio',battery:'battery-full',wifi:'wifi',back:'chevron-left',orbit:'orbit',video:'tv-minimal-play',scroll:'move-up',phone:'smartphone',food:'soup',book:'book-open',external:'arrow-up-right',
  headphones:'headphones',new:'message-square-plus',clear:'eraser',ear:'ear',play:'play',pause:'pause'
}
let items={}
for(const [name,file] of Object.entries(names)){
  items[name]=fs.readFileSync('node_modules/lucide-static/icons/'+file+'.svg','utf8')
    .replace(/<!--.*?-->/g,'').replace(/\s+/g,' ').trim().replace('<svg ','<svg aria-hidden="true" ')
}
fs.writeFileSync('web/icons.js','// Generated via npm run build. See THIRD-PARTY.txt.\nexport default '+JSON.stringify(items,null,1)+'\n')
const vendors=['lucide-static','three','@pixiv/three-vrm']
fs.writeFileSync('web/THIRD-PARTY.txt',vendors.map(p=>p+'\n\n'+fs.readFileSync('node_modules/'+p+'/LICENSE','utf8')).join('\n\n'))
if (fs.existsSync('scripts/rig.js')) {
  await build({entryPoints:['scripts/rig.js'], bundle:true, outfile:'web/rig.js', minify:true, format:'esm', target:'es2022'})
}

const aruco = (await import('js-aruco2')).default
const markers = new aruco.AR.Dictionary('ARUCO_MIP_36h12')
for(const n of [14,27]){
  fs.writeFileSync('web/card-'+n+'.svg',markers.generateSVG(n).replace('<svg ','<svg shape-rendering="crispEdges" '))
}
fs.appendFileSync('web/THIRD-PARTY.txt','\n\njs-aruco2\n\n'+fs.readFileSync('node_modules/js-aruco2/LICENSE.txt','utf8'))
await build({entryPoints:['scripts/markers.js'],bundle:true,outfile:'web/cards-worker.js',minify:true,format:'iife',target:'es2022'})

await import('./mobile_assets.mjs')
