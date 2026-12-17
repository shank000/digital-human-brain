"""Controlled poses of the live rig on the real stage. No active conversation is used."""
import sys,tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from browser_check import ROOT,isolated_server

def check(tag):
    out=ROOT/"var"/tag
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as folder,isolated_server(Path(folder)/"portrait.db") as url,sync_playwright() as pw:
        browser=pw.chromium.launch(args=["--disable-gpu","--disable-webgl"])
        page=browser.new_page(viewport={"width":1260,"height":910},device_scale_factor=2)
        errors=[]
        page.on("pageerror",lambda err:errors.append(str(err)))
        page.goto(url,wait_until="networkidle")
        page.wait_for_selector("#live-face:not([hidden])",timeout=12000)
        page.evaluate("""async()=>{
            const {anime}=await import('./anime.js'),{performanceTrack}=await import('./portrait.js')
            const image=document.getElementById('character')
            const old=document.getElementById('live-face')
            const c=document.createElement('canvas')
            c.id="pose";old.parentNode.append(c);c.style.cssText="display:block;position:absolute;inset:-3.125%;width:106.25%;height:106.25%"
            old.style.opacity=0
            const pose=anime(c,image,console.error)
            window.renderCase=(face,reading,level,special={})=>{
                const actor=performanceTrack(()=>.26)
                actor.update({state:{presence:'here',life:{mode:'awake'}},phase:reading?'reading':'idle',emotion:{expression:face,intensity:.65,coexisting:[]}})
                let p
                for(let n=0;n<28;n++)p=actor.step(.033,level,.19,.07)
                Object.assign(p,special)
                for(let k=0;k<5;k++)pose(p,.034)
                return p
            }
            renderCase('soft',true,0)
        }""")
        page.wait_for_timeout(720)
        cases=[('reading','soft',True,0,{}),('idle','soft',False,0,{}),('laugh','joy',False,.48,{}),
            ('blink','soft',False,0,{'blink':1}),('surprise','surprise',False,.4,{}),('sad','sad',False,0,{}),
            ('turn','curious',False,0,{'yaw':-.1,'roll':.066,'pitch':-.048,'lookX':-4.25}),
            ('swipe','soft',True,0,{'swipe':1}),('speak','warm',False,.38,{'round':.67,'wide':.04})]
        for label,mood,reading,level,pose in cases:
            page.evaluate("a=>renderCase(...a)",[mood,reading,level,pose])
            page.screenshot(path=out/(label+".jpg"),scale='css',quality=94,clip=dict(x=120,y=38,width=760,height=741))
            page.screenshot(path=out/(label+'-face.png'),clip=dict(x=336,y=270,width=250,height=226))
        page.set_viewport_size({"width":390,"height":844})
        page.wait_for_timeout(220)
        page.evaluate("renderCase('soft',true,0)")
        page.screenshot(path=out/"narrow.jpg",scale="css",quality=91)
        assert not errors,errors
        browser.close()

if __name__=="__main__":check(sys.argv[1])
