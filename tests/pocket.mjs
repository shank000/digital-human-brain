import {test} from 'node:test'
import assert from 'node:assert/strict'
import {pocketView} from '../web/pocket.js'

test('a timed out Android frame stays distinct from a live image and web material',()=>{
  const ui=pocketView({esc:v=>v,icon:()=>''})
  const p={screen:{app:'bili',cards:[{title:'网页上的标题'}],cursor:0},
    android:{connected:true,state:'read_timeout',label:'安卓已连接，当前页面读取超时'}}
  const view=ui.device(p,{},0,true)
  assert.match(view,/安卓已连接，当前页面读取超时/)
  assert.match(view,/img hidden data-android/)
  assert.doesNotMatch(view,/网页上的标题/)
  p.android.connected=false
  assert.match(ui.device(p,{},0,true),/网页检索/)
})
