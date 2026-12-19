// Keep the room, media and speech code shared. Only packaging differs on high-latency links.
import {build} from 'esbuild'
import {writeFileSync,readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
const pack = await build({
 entryPoints:['web/app.js'], bundle:true,format:'esm',minify:true,target:'es2022',write:false,
 external:['./rig.js','./skin.js'],legalComments:'none'
})
const css=await build({
 stdin:{loader:'css',contents:['style','daily','live','mobile'].map(name=>readFileSync('web/'+name+'.css','utf8')).join('\n')},
 bundle:false, minify:true, write:false, target:['chrome100','safari15']
})
function emit(name,data){
 const hash=createHash('sha256').update(data).digest('hex').slice(0,12)
 console.log(name,data.length,hash)
 if(process.argv.includes('--check')){
  if(!readFileSync('web/'+name).equals(Buffer.from(data)))throw new Error('Refresh web/'+name+' with node scripts/mobile_assets.mjs')
 }else writeFileSync('web/'+name,data)
 return './'+name+'?v='+hash
}

// Keep the desktop's source modules and PNGs untouched. Start the mobile entry
// in the HTML parser, before fetching the lower-priority character layers.
const js=emit('phone-main.js',pack.outputFiles[0].contents)
const sheet=emit('room-layout.css',css.outputFiles[0].contents)
const preview=what=>'data:image/webp;base64,'+readFileSync('web/assets/'+what+'-preview.webp').toString('base64')
const page=readFileSync('web/index.html','utf8').replace(/\r\n/g,'\n')
 .replace('<html lang="zh-CN">','<html lang="zh-CN" data-client="mobile">')
 .replace(/  <link rel="stylesheet" href="\.\/style.css">[\s\S]*?<script type="module" src="\.\/app.js"><\/script>/,[
  '  <style>html{background:#102326;color:#ffe1c1}#boot-state{position:fixed;z-index:99;left:50%;top:71%;width:max-content;max-width:90%;transform:translate(-50%,-50%);padding:12px 20px;border-radius:20px;background:#102326ed;color:#ffe1c1;font:15px/1.6 system-ui,sans-serif;text-align:center;pointer-events:none}</style>',
  '  <script type="module" fetchpriority="high" src="'+js+'"></script>',
  '  <link rel="stylesheet" href="'+sheet+'">'
 ].join('\n'))
 .replace('<body>', '<body>\n  <div id="boot-state" role="status">正在加载画室…<a href="/">重新加载</a></div>\n  <div id="link-notice" role="status" hidden></div>')
 .replace('<div id="apartment">','<div id="apartment" style="--room-preview:url('+preview('rain')+')">')
 .replace('src="./assets/digitalhuman-ginkgo.png"', 'src="'+preview('digitalhuman')+'" data-src="./assets/digitalhuman-ginkgo.webp" fetchpriority="low"')
if(!page.includes(js)||!page.includes('digitalhuman-ginkgo.webp')||!page.includes('data-client="mobile"'))throw Error('Check index.html mobile entry points')
emit('phone.html',Buffer.from(page))
