"""Validate the paired PWA end to end over loopback TLS and an isolated room.

Pass --caddy with a local executable. No LAN bind, public certificate, cloud
credential, system trust store change, or production room is used.
"""
import argparse
import base64
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import time
from unittest.mock import patch

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.sync_api import sync_playwright,expect

from browser_check import ROOT,isolated_server
from duplex_check import Wire
from digitalhuman import live_voice,live_hearing,handset,server,voice
import numpy as np


def free():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        return s.getsockname()[1]


@contextmanager
def local_tls(exe,folder,site,port):
    password="loopback-test"
    handset.certificate("127.0.0.1",folder,password)
    cert=x509.load_pem_x509_certificate((folder/"tls.crt").read_bytes())
    pub=cert.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
    spki=base64.b64encode(sha256(pub).digest()).decode()
    key=serialization.load_pem_private_key((folder/"tls.key").read_bytes(),password.encode())
    (folder/"tls.key").write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    env={k:v for k,v in os.environ.items() if k.upper() in ("WINDIR","PATH","SYSTEMROOT","TEMP","TMP","COMSPEC")}
    env.update(DIGITALHUMAN_MOBILE_ORIGIN=site,DIGITALHUMAN_MOBILE_PORT=str(port),APPDATA=str(folder),HOME=str(folder),LOCALAPPDATA=str(folder))
    fixture=(ROOT/"deploy"/"Caddyfile.mobile").read_text("utf-8").replace(
        "{$DIGITALHUMAN_MOBILE_ORIGIN} {","{$DIGITALHUMAN_MOBILE_ORIGIN} {\n    bind 127.0.0.1\n    tls tls.crt tls.key")
    assert "bind 127.0.0.1" in fixture and "127.0.0.1:" in fixture and "8765" not in fixture
    (folder/"Caddyfile").write_text("{\n admin off\n auto_https off\n persist_config off\n servers {\n  protocols h1 h2\n }\n}\n"+fixture,"utf-8")
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cafile=str(folder/"tls.crt"))
    with (folder/"proxy.log").open("w",encoding="utf-8") as log:
        proc=subprocess.Popen([str(exe),"run","--config","Caddyfile"],env=env,cwd=folder,
                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),stdout=log,stderr=log)
        try:
            with httpx.Client(base_url=site,verify=ctx,trust_env=False) as client:
                for _ in range(80):
                    if proc.poll() is not None:raise RuntimeError((folder/"proxy.log").read_text("utf-8")[-680:])
                    try:
                        if client.get("/api/state").status_code==401:break
                    except httpx.TransportError:pass
                    time.sleep(.1)
                else:raise RuntimeError("TLS test proxy did not return an unauthenticated 401")
                yield spki,client
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)


async def sample_voice(request,api):
    """Neither a credential nor a real conversation is used for this clip."""
    wave=(np.sin(np.arange(15567)*(2*np.pi*217/voice.RATE))*11000).astype("<i2")
    yield voice.TimedPCM(wave[:1038].tobytes(),[(371,1)])
    yield voice.TimedPCM(wave[1038:8141].tobytes(),[(7103,2)])
    yield {"kind":"pause","scheduled":True,"seconds":.18}
    yield voice.TimedPCM(wave[8141:].tobytes(),[(7426,3)])


def check_playback(pg):
    with patch.object(server.Speech,"render",sample_voice):
        report=pg.evaluate("""async()=>{
          const {streamVoice}=await import('/sound.js')
          const ctx=new AudioContext()
          await ctx.resume()
          const store=window.fetch,wire=[]
          const create=ctx.createBufferSource.bind(ctx)
          const decoded=[]
          ctx.createBufferSource=()=>{
            const node=create(),play=node.start.bind(node)
            node.start=(...args)=>{
              const samples=node.buffer.getChannelData(0)
              for(let i=0;i<samples.length;i+=node.buffer.sampleRate/24000)decoded.push(samples[i])
              play(...args)
            }
            return node
          }
          window.fetch=async(...args)=>{
            const r=await store(...args)
            wire.push(r.headers.get('X-Voice-Codec'))
            return r
          }
          const speak=(control,started,level,cue)=>streamVoice(ctx,{text:'测试音',voice_id:'stella',
            timing:true,cues:true},control.signal,started,level,'plain',ctx.destination,cue)
          const results=[]
          try{
            const Decoder=window.AudioDecoder
            for(const allow of [true,false]){
              if(!allow)window.AudioDecoder=undefined
              const cues=[]
              decoded.length=0
              let start=0,max=0
              await speak(new AbortController(),t=>start=t,n=>max=Math.max(n,max),cue=>cues.push(cue))
              let xy=0,xx=0,yy=0
              decoded.forEach((x,i)=>{
                const y=Math.sin(i*217*2*Math.PI/24000)
                xy+=x*y;xx+=x*x;yy+=y*y
              })
              results.push({mode:wire.at(-1),energy:max,correlation:xy/Math.sqrt(xx*yy),count:decoded.length,
                ends:cues.filter(q=>q.kind==='boundary').map(q=>[q.end,q.at-start]),
                seconds:cues.find(q=>q.kind==='tail')?.at-start})
              window.AudioDecoder=Decoder
            }
            const cut=new AbortController()
            try{await speak(cut,()=>cut.abort(),()=>{},()=>{})}
            catch(error){if(error.name!=='AbortError')throw error}
            if(!cut.signal.aborted)throw Error('missing cut')
          }finally{window.fetch=store;await ctx.close()}
          return results
        }""")
    for mode,record in zip(("opus","pcm"),report):
        assert record["mode"]==mode and record["energy"]>.05,report
        assert record['count']==15567 and record['correlation']>.98,report
        assert [m[0] for m in record["ends"]]==[1,2,3],report
        for (_,heard),ideal in zip(record["ends"],(371/voice.RATE,8141/voice.RATE,15567/voice.RATE+.18)):
            assert abs(heard-ideal)<.005,report
        assert abs(record["seconds"]-15567/voice.RATE-.18)<.005,report
    assert pg.evaluate("""async()=>{
        const bank=await (await fetch('/assets/phone-breath.json')).json(),ctx=new AudioContext()
        const tones=await (await fetch('/assets/thought-voice.json')).json()
        try{
          const entries=[...Object.values(bank),...Object.values(tones)]
          for(const encoded of entries){
            const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0))
            const track=await ctx.decodeAudioData(bytes.buffer)
            if(!(track.duration>0&&track.duration<6))return false
          }
          return entries.length===18&&Object.keys(tones).length===8
        }finally{await ctx.close()}
    }""")
    print("Opus and PCM waveform, 3 word marks, pause, cut, 10 body sounds and 8 vocal takes PASS")


def main(exe,out,engine="chromium"):
    with tempfile.TemporaryDirectory() as tmp,patch.object(live_voice,"connect",Wire),patch.object(live_hearing,"connect",Wire):
        folder=Path(tmp)
        port=free()
        site="https://127.0.0.1:"+str(free())
        out.mkdir(parents=True,exist_ok=True)
        with isolated_server(folder/"room.db",mobile_origin=site,mobile_port=port,test_controls=False) as desk,\
             local_tls(exe,folder,site,port) as (pin,client),sync_playwright() as p:
            chrome=p.chromium.launch(headless=True,args=["--ignore-certificate-errors-spki-list="+pin,"--mute-audio"])
            try:
                owner=chrome.new_page(viewport={"width":1310,"height":890})
                owner.goto(desk)
                expect(owner.locator('#connection')).to_contain_text("Flash 在线",timeout=10000)
                owner.locator('[aria-label="连接与设置"]').click()
                owner.locator('[data-do="mobile"]').click()
                owner.locator('[data-do="mobile-pair"]').click()
                code=owner.locator('.mobile-ticket strong').inner_text().replace(" ","")
                assert len(code)==20
                owner.keyboard.press("Escape")
                resp=owner.request.put(desk+"/api/native-voice/key",data="sk-not-a-real-cloud-key",headers={"Origin":desk,"X-DigitalHuman-Key":"native"})
                assert resp.ok,resp.status
                # Only the short-lived local fixture has a self-signed certificate.
                # Test WebKit in its own browser context; desktop stays in Chromium.
                phone=chrome if engine=="chromium" else p.webkit.launch(headless=True)
                pg=phone.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,
                                  ignore_https_errors=engine=="webkit")
                pg.set_default_timeout(9000)
                problems=[]
                pg.on("pageerror",lambda e:problems.append(str(e)[:160]))
                pg.on("console",lambda m:problems.append(m.text[:130]) if "Content Security Policy" in m.text else None)
                pg.add_init_script("""if(navigator.mediaDevices)navigator.mediaDevices.getUserMedia=async()=>{
                    const ctx=new AudioContext(), out=ctx.createMediaStreamDestination()
                    window.micStreamForTest=out.stream
                    return out.stream
                }""")
                pg.goto(site)
                expect(pg.locator("#code")).to_be_visible()
                assert pg.evaluate("isSecureContext")
                pg.screenshot(path=out/"pair.png")
                pg.goto(site+"/pair#"+code)
                expect(pg.locator('#code')).to_have_value(" ".join(code[i:i+5] for i in range(0,len(code),5)))
                assert "#" not in pg.url
                pg.locator("#enter button").click()
                expect(pg.locator("#connection")).to_contain_text("已连接")
                assert pg.evaluate("document.cookie===''&&document.documentElement.dataset.client==='mobile'")
                assert client.get("/api/state").status_code==401
                assert pg.evaluate("async()=> (await fetch('/api/model/connect')).status")==403
                assert pg.evaluate("async()=> (await fetch('/api/mobile')).status")==403
                assert pg.evaluate("async()=> (await (await fetch('/manifest.webmanifest')).json()).display")=='standalone'
                pg.wait_for_timeout(750)
                pg.screenshot(path=out/"phone.png")
                pg.locator("#connection").click()
                pg.locator('#detail [data-do="performance"]').click()
                pg.locator('#detail [data-do="portrait"]').click()
                expect(pg.locator("#photo-face")).to_be_visible()
                assert pg.locator("#photo-face").get_attribute("data-engine") in ("webgl","canvas")
                assert pg.evaluate("performance.getEntriesByType('resource').some(r=>r.name.includes('/visemes.js'))")
                pg.screenshot(path=out/"portrait.png")
                # Simulate switching from Wi-Fi to cellular without reloading
                # the tab. Keep edits in place and don't re-submit messages.
                if engine=="chromium":
                    pg.locator('#input').fill('出门时写到一半')
                    pg.context.set_offline(True)
                    try:
                        expect(pg.locator('#link-notice')).to_be_visible()
                        expect(pg.locator('#connection')).not_to_contain_text('已连接')
                    finally:
                        pg.context.set_offline(False)
                    expect(pg.locator('#connection')).to_contain_text('已连接')
                    expect(pg.locator('#link-notice')).to_be_hidden()
                    expect(pg.locator('#input')).to_have_value('出门时写到一半')
                    assert not any('写到一半' in item['text'] for item in owner.request.get(desk+'/api/state').json()['messages'])
                    pg.locator('#input').fill('')
                pg.locator('#add-media').click()
                expect(pg.locator('#media-options')).to_be_visible()
                pg.locator('#add-media').click()
                pg.locator('#input').fill("天亮之前，窗边的颜色会变吗？")
                # Focus alone doesn't occupy space when the keyboard is closed.
                expect(pg.locator('#day')).to_be_visible()
                pg.locator('#send').click()
                pg.wait_for_function("""async()=> (await (await fetch('/api/state')).json()).messages.some(m=>m.text.includes('天亮之前'))""")
                pg.reload()
                expect(pg.locator('#connection')).to_contain_text("已连接")
                pg.locator('[aria-label="连接与设置"]').click()
                assert pg.locator('#native-voice-key').count()==0
                pg.keyboard.press('Escape')
                for w,h in [(320,674),(360,760),(430,932),(780,390),(390,844)]:
                    pg.set_viewport_size({"width":w,"height":h})
                    pg.wait_for_timeout(200)
                    assert pg.evaluate("""()=>{let rect=id=>document.querySelector(id).getBoundingClientRect()
                        return document.documentElement.scrollWidth<=innerWidth+1&&rect('#mic').right<=rect('#send').left+1
                            &&rect('#composer').right<=innerWidth+1&&rect('#send').bottom<=innerHeight+1
                            &&rect('#input').width>70}"""),(w,h)
                    if w in (320,780):pg.screenshot(path=out/f"phone-{w}.png")
                if engine=='chromium':
                    check_playback(pg)
                pg.locator('#voice-mode').click()
                pg.locator('#choose-live').click()
                pg.locator('#mic').click()
                if engine=="webkit" and not pg.evaluate("Boolean(window.AudioContext || window.webkitAudioContext)"):
                    # The Windows WebKit port can ship without Web Audio. In that
                    # case check the actual UI fallback + WSS separately, never
                    # report this as rendered sound or iPhone mic acceptance.
                    expect(pg.locator("#native-voice-status")).to_contain_text("不支持实时音频")
                    voice="no Web Audio in this runner, unsupported status and WSS only"
                    signal=pg.evaluate("""()=>new Promise((resolve,reject)=>{
                        const s=window.testCall=new WebSocket(location.origin.replace('https:','wss:')+'/api/native-voice')
                        s.onopen=()=>s.send(JSON.stringify({type:'start',emotion:true,output:'room'}))
                        s.onmessage=e=>{
                            const d=JSON.parse(e.data)
                            if(d.type==='ready')for(let i=0;i<18;i++)s.send(new Int16Array(320))
                            if(d.type==='text'&&d.who==='你')resolve(d.value)
                            if(d.type==='end')reject(Error(d.message))
                        }
                        setTimeout(()=>reject(Error('WSS timed out')),7000)
                    })""")
                    assert signal=="你今天过得怎么样？"
                else:
                    voice="duplex test audio"
                    expect(pg.locator('#live-strip')).to_be_visible()
                    expect(pg.locator('#live-visitor')).to_have_text("你今天过得怎么样？")
                    pg.screenshot(path=out/"talk.png")
                expect(owner.locator('#connection')).to_contain_text("手机在听")
                assert owner.request.get(desk+"/api/state").json()["live"]["active"]
                assert owner.request.delete(desk+"/api/mobile/pair",headers={"Origin":desk,"X-DigitalHuman-Device":"mobile"}).ok
                expect(pg.locator('#code')).to_be_visible()
                owner.wait_for_function("async()=>!(await(await fetch('/api/state')).json()).live.active")
                assert pg.evaluate("async()=> (await fetch('/api/state')).status")==401
                assert not problems,problems
                if phone!=chrome:phone.close()
                print(engine,"PASS paired over loopback HTTPS / WSS, five sizes, text, reconnect, live revocation, no public bind",voice)
            finally:chrome.close()


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--caddy",type=Path,required=True)
    ap.add_argument("--out",type=Path,default=ROOT/"var"/"mobile-check")
    ap.add_argument("--engine",choices=("chromium","webkit"),default="chromium")
    args=ap.parse_args()
    main(args.caddy.resolve(),args.out,args.engine)
