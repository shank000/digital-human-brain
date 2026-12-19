"""Reproducible browser views on an isolated, synthetic conversation. No device, voice or account."""
import argparse
from pathlib import Path
import tempfile
from unittest.mock import patch

from browser_check import isolated_server
from digitalhuman.agent import Brain
from playwright.sync_api import sync_playwright,expect


def run(out):
    out.mkdir(parents=True,exist_ok=True)
    real=Brain.snapshot
    def snapshot(b):
        data=real(b)
        data["phase"]="reading"
        data["emotion"].update(name="生气",tone="克制",shade="生气")
        s=data["state"]
        s["life"]["mode"]="awake"
        s["life"]["tired"]=.43
        s["activity"]="翻手机"
        s["phone"]["screen"]=dict(app="bili",at=data["now"]-2,stage="read",cursor=0,cards=[
            dict(title="雨停以后，河边的那座桥",snippet="水面上的反光摇摇晃晃，看起来像一串没串好的小珠子。")])
        s["phone"]["reading"]="光和影子"
        data["psyche"].update(core={"欣喜":.06,"生气":.72,"难过":.3,"害怕":.0,"惊讶":.1,"亲近":.26,"好奇":.12,"不耐烦":.51},
                              feelings={"生气":.72,"不耐烦":.51,"疲倦":.56,"委屈":.29},
                              degrees={k:dict(level=l,word=w) for k,l,w in
                                [("生气",5,"愤怒"),("疲倦",4,"很困"),("委屈",2,"有些委屈"),("不耐烦",4,"不太耐烦")]},
                              aims={"设限":.75,"休息":.68,"亲近":.33},anger=.72,conflict=["亲近","设限"],
                              social={"缘由":"已经表达过自己的难处，随后又受到催促"})
        data["harness"]["review"]=dict(checked=36,flagged=3,semantic=8,status="空闲时复盘",
                active=[dict(area="近况",rule="挑自己真正喜欢的那一点讲，别报一串参数。",id=2)],
                last=dict(area="近况",state="在用",reason="换序复核通过"),
                recent=[dict(at=data["now"]-38,reply=101,area="近况",issue="参数口播")])
        data["messages"]=[dict(id=101,at=data["now"]-38,source="model",role="assistant",text="画了张明信片，用了 #83b3bb。")]
        return data
    with patch.object(Brain,"snapshot",snapshot),tempfile.TemporaryDirectory() as tmp,isolated_server(Path(tmp)/"fixture.db",test_controls=False) as url,sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=["--disable-webgl","--disable-gpu"])
        errors=[]
        for w,h in [(1192,1616),(596,808),(799,900),(390,844),(1350,820)]:
            pg=browser.new_page(viewport={"width":w,"height":h},locale="zh-CN")
            pg.on("pageerror",lambda e:errors.append(str(e)))
            pg.goto(url,wait_until="networkidle")
            expect(pg.locator("#mirror")).to_be_visible()
            pg.wait_for_timeout(950)
            pg.screenshot(path=out/f"read-{w}.jpg",quality=91)
            def show(name):
                pg.locator(f'[data-open="{name}"]').first.evaluate("el=>el.click()")
                expect(pg.locator("#drawer")).to_be_visible()
                pg.wait_for_timeout(300)
            def capture(name):
                pg.locator("#drawer").screenshot(path=out/f"{name}-{w}.png")
                assert pg.locator("#detail").evaluate("x=>x.scrollWidth<=x.clientWidth+2")
                pg.click("#close")
            show("mood")
            expect(pg.locator('.mind-arc [aria-label="生气的强度"]')).to_have_attribute("aria-valuenow","72")
            capture("mood")
            show("trace")
            pg.locator(".review-rows summary").click()
            expect(pg.locator(".review-rows")).to_contain_text("参数口播")
            expect(pg.locator(".review-rows")).to_contain_text("#83b3bb")
            capture("review")
            pg.close()
            print("PASS",w,h,flush=True)
        browser.close()
        assert not errors,errors


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("var/presence-check"))
    run(parser.parse_args().out)
